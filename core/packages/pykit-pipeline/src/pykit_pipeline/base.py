"""Core pipeline types, constructors, operators, and terminals."""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import time
from collections import deque
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from typing import cast

from pykit_provider import BoxIterator


class _End:
    """Marks the end of an internal work queue, so ``None`` stays a value."""


_END = _End()


class Pipeline[T]:
    """A lazy, pull-based async data pipeline."""

    def __init__(self, create: Callable[[], BoxIterator[T]]) -> None:
        self._create = create

    @classmethod
    def from_list(cls, items: Iterable[T]) -> Pipeline[T]:
        """Create a pipeline from an iterable of values."""
        return cls(lambda: _SliceIter(list(items)))

    @classmethod
    def from_fn(cls, factory: Callable[[], BoxIterator[T]]) -> Pipeline[T]:
        """Create a pipeline from a factory that produces an iterator."""
        return cls(factory)

    @classmethod
    def from_iter(cls, iterator: BoxIterator[T]) -> Pipeline[T]:
        """Create a pipeline from an existing iterator (consumed once)."""
        taken: list[BoxIterator[T] | None] = [iterator]

        def _factory() -> BoxIterator[T]:
            it = taken[0]
            taken[0] = None
            if it is None:
                return _EmptyIter()
            return it

        return cls(_factory)

    def iter(self) -> BoxIterator[T]:
        """Return the raw iterator. Caller manages its lifecycle."""
        return self._create()

    def map[U](self, fn: Callable[[T], U]) -> Pipeline[U]:
        """Transform each value using a function."""
        create = self._create
        return Pipeline(lambda: _MapIter(create(), fn))

    def filter(self, predicate: Callable[[T], bool]) -> Pipeline[T]:
        """Keep only values that satisfy the predicate."""
        create = self._create
        return Pipeline(lambda: _FilterIter(create(), predicate))

    def tap(self, fn: Callable[[T], None]) -> Pipeline[T]:
        """Call a function for each value, passing it through unchanged."""
        create = self._create
        return Pipeline(lambda: _TapIter(create(), fn))

    def flat_map[U](self, fn: Callable[[T], BoxIterator[U]]) -> Pipeline[U]:
        """Transform each value into an iterator and flatten the results."""
        create = self._create
        return Pipeline(lambda: _FlatMapIter(create(), fn))

    def batch(self, size: int) -> Pipeline[list[T]]:
        """Group values into fixed-size batches."""
        create = self._create
        return Pipeline(lambda: _BatchIter(create(), size))

    def tumbling_window(self, size: int) -> Pipeline[list[T]]:
        """Group values into non-overlapping count-based windows."""
        return self.batch(size)

    def sliding_window(self, size: int, step: int = 1) -> Pipeline[list[T]]:
        """Emit overlapping count-based windows."""
        create = self._create
        return Pipeline(lambda: _SlidingWindowIter(create(), size, step))

    def parallel[U](
        self,
        concurrency: int,
        fn: Callable[[T], U | Awaitable[U]],
    ) -> Pipeline[U]:
        """Apply *fn* concurrently to values. Order is not preserved."""
        concurrency = max(concurrency, 1)
        create = self._create

        def _factory() -> BoxIterator[U]:
            source = create()
            input_queue: asyncio.Queue[T | _End] = asyncio.Queue(maxsize=concurrency)
            output_queue: asyncio.Queue[_QueueMessage[U]] = asyncio.Queue(maxsize=concurrency)
            stop_event = asyncio.Event()

            async def produce() -> None:
                try:
                    async for value in source:
                        await input_queue.put(value)
                        if stop_event.is_set():
                            break
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    await _put_safely(output_queue, _QueueMessage(error=exc))
                    stop_event.set()
                finally:
                    for _ in range(concurrency):
                        if stop_event.is_set():
                            with contextlib.suppress(asyncio.QueueFull):
                                input_queue.put_nowait(_END)
                        else:
                            await input_queue.put(_END)

            async def worker() -> None:
                try:
                    while True:
                        value = await input_queue.get()
                        if isinstance(value, _End):
                            return
                        result = await _resolve_value(fn(value))
                        await output_queue.put(_QueueMessage(value=result))
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    if not stop_event.is_set():
                        stop_event.set()
                        await _put_safely(output_queue, _QueueMessage(error=exc))
                finally:
                    done_message = _QueueMessage[U](done=True)
                    if stop_event.is_set():
                        with contextlib.suppress(asyncio.QueueFull):
                            output_queue.put_nowait(done_message)
                    else:
                        await _put_safely(output_queue, done_message)

            producer = asyncio.create_task(produce())
            workers = [asyncio.create_task(worker()) for _ in range(concurrency)]
            return _QueueIter(
                output_queue,
                workers,
                lambda: _close_background(source, stop_event, producer, workers),
            )

        return Pipeline(_factory)

    def merge(self, *others: Pipeline[T]) -> Pipeline[T]:
        """Combine multiple pipelines concurrently. Order is not preserved."""
        pipelines = (self, *others)

        def _factory() -> BoxIterator[T]:
            iterators = [pipeline.iter() for pipeline in pipelines]
            output_queue: asyncio.Queue[_QueueMessage[T]] = asyncio.Queue(maxsize=max(len(iterators), 1))
            stop_event = asyncio.Event()

            async def forward(iterator: BoxIterator[T]) -> None:
                try:
                    async for value in iterator:
                        await output_queue.put(_QueueMessage(value=value))
                        if stop_event.is_set():
                            return
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    if not stop_event.is_set():
                        stop_event.set()
                        await _put_safely(output_queue, _QueueMessage(error=exc))
                finally:
                    done_message = _QueueMessage[T](done=True)
                    if stop_event.is_set():
                        with contextlib.suppress(asyncio.QueueFull):
                            output_queue.put_nowait(done_message)
                    else:
                        await _put_safely(output_queue, done_message)

            tasks = [asyncio.create_task(forward(iterator)) for iterator in iterators]
            return _QueueIter(
                output_queue,
                tasks,
                lambda: _close_merge(iterators, stop_event, tasks),
            )

        return Pipeline(_factory)

    def fan_out[U](self, *fns: Callable[[T], U | Awaitable[U]]) -> Pipeline[list[U]]:
        """Apply multiple functions to each value concurrently."""
        create = self._create
        return Pipeline(lambda: _FanOutIter(create(), fns))

    def throttle(self, interval: float) -> Pipeline[T]:
        """Drop values that arrive faster than *interval* seconds."""
        if interval <= 0:
            return self
        create = self._create
        return Pipeline(lambda: _ThrottleIter(create(), interval))

    def debounce(self, interval: float) -> Pipeline[T]:
        """Emit only the latest value after *interval* seconds of silence."""
        if interval <= 0:
            return self
        create = self._create

        def _factory() -> BoxIterator[T]:
            source = create()
            queue: asyncio.Queue[_QueueMessage[T]] = asyncio.Queue(maxsize=1)
            stop_event = asyncio.Event()

            async def produce() -> None:
                try:
                    async for value in source:
                        await queue.put(_QueueMessage(value=value))
                        if stop_event.is_set():
                            break
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    await _put_safely(queue, _QueueMessage(error=exc))
                finally:
                    done_message = _QueueMessage[T](done=True)
                    if stop_event.is_set():
                        with contextlib.suppress(asyncio.QueueFull):
                            queue.put_nowait(done_message)
                    else:
                        await _put_safely(queue, done_message)

            producer = asyncio.create_task(produce())
            return _DebounceIter(
                queue,
                interval,
                lambda: _close_background(source, stop_event, producer, []),
            )

        return Pipeline(_factory)

    def distinct(self) -> Pipeline[T]:
        """Emit only the first occurrence of each value."""
        create = self._create
        return Pipeline(lambda: _DistinctIter(create()))

    def take(self, n: int) -> Pipeline[T]:
        """Emit at most *n* values."""
        if n <= 0:
            return Pipeline(_EmptyIter)
        create = self._create
        return Pipeline(lambda: _TakeIter(create(), n))

    def skip(self, n: int) -> Pipeline[T]:
        """Skip the first *n* values."""
        if n <= 0:
            return self
        create = self._create
        return Pipeline(lambda: _SkipIter(create(), n))

    def partition(
        self,
        predicate: Callable[[T], bool],
        *,
        max_buffered: int = 10_000,
    ) -> tuple[Pipeline[T], Pipeline[T]]:
        """Split values into matching and non-matching pipelines.

        Both sides share one pass over the source. Iteration fails once the unread
        side holds more than *max_buffered* values.
        """
        if max_buffered < 1:
            raise ValueError("max_buffered must be at least 1")
        state = _PartitionState(self._create, predicate, max_buffered)
        return (
            Pipeline(lambda: _PartitionIter(state, True)),
            Pipeline(lambda: _PartitionIter(state, False)),
        )

    def buffer(self, size: int) -> Pipeline[T]:
        """Insert an async buffer between producer and consumer."""
        size = max(size, 1)
        create = self._create

        def _factory() -> BoxIterator[T]:
            source = create()
            queue: asyncio.Queue[_QueueMessage[T]] = asyncio.Queue(maxsize=size)
            stop_event = asyncio.Event()

            async def produce() -> None:
                try:
                    async for value in source:
                        await queue.put(_QueueMessage(value=value))
                        if stop_event.is_set():
                            break
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    await _put_safely(queue, _QueueMessage(error=exc))
                finally:
                    done_message = _QueueMessage[T](done=True)
                    if stop_event.is_set():
                        with contextlib.suppress(asyncio.QueueFull):
                            queue.put_nowait(done_message)
                    else:
                        await _put_safely(queue, done_message)

            producer = asyncio.create_task(produce())
            return _QueueIter(
                queue,
                [producer],
                lambda: _close_background(source, stop_event, producer, []),
            )

        return Pipeline(_factory)


async def collect[T](pipeline: Pipeline[T]) -> list[T]:
    """Collect all values from a pipeline into a list."""
    iterator = pipeline.iter()
    try:
        return [value async for value in iterator]
    finally:
        await iterator.close()


async def drain[T](pipeline: Pipeline[T], sink: Callable[[T], None | Awaitable[None]]) -> None:
    """Pull all values from a pipeline and send each to a sink function."""
    iterator = pipeline.iter()
    try:
        async for value in iterator:
            result = sink(value)
            if inspect.isawaitable(result):
                await result
    finally:
        await iterator.close()


async def for_each[T](pipeline: Pipeline[T], fn: Callable[[T], None | Awaitable[None]]) -> None:
    """Pull all values and call a function for each."""
    await drain(pipeline, fn)


def concat[T](*pipelines: Pipeline[T]) -> Pipeline[T]:
    """Join multiple pipelines sequentially."""
    creators = [pipeline._create for pipeline in pipelines]
    return Pipeline(lambda: _ConcatIter([creator() for creator in creators]))


def reduce[T, R](pipeline: Pipeline[T], init: R, fn: Callable[[R, T], R]) -> Pipeline[R]:
    """Accumulate all values into a single result."""
    create = pipeline._create
    return Pipeline(lambda: _ReduceIter(create(), init, fn))


@dataclass(slots=True)
class _QueueMessage[T]:
    value: T | None = None
    error: Exception | None = None
    done: bool = False


async def _resolve_value[T](value: T | Awaitable[T]) -> T:
    if inspect.isawaitable(value):
        return await value
    return value


async def _put_safely[T](queue: asyncio.Queue[_QueueMessage[T]], message: _QueueMessage[T]) -> None:
    try:
        await queue.put(message)
    except asyncio.CancelledError:
        # The iterator is closing; dropping the terminal queue message is safe.
        return


class _QueueIter[T](BoxIterator[T]):
    def __init__(
        self,
        queue: asyncio.Queue[_QueueMessage[T]],
        tasks: list[asyncio.Task[None]],
        close_fn: Callable[[], Awaitable[None]],
    ) -> None:
        self._queue = queue
        self._tasks = tasks
        self._close_fn = close_fn
        self._done_messages_remaining = len(tasks)
        self._closed = False

    async def next(self) -> T:
        while self._done_messages_remaining > 0:
            message = await self._queue.get()
            if message.error is not None:
                raise message.error
            if message.done:
                self._done_messages_remaining -= 1
                continue
            return cast("T", message.value)
        raise StopAsyncIteration

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        await self._close_fn()


async def _close_background[T](
    source: BoxIterator[T],
    stop_event: asyncio.Event,
    producer: asyncio.Task[None],
    workers: list[asyncio.Task[None]],
) -> None:
    stop_event.set()
    producer.cancel()
    for worker in workers:
        worker.cancel()
    await asyncio.gather(producer, *workers, return_exceptions=True)
    await source.close()


async def _close_merge[T](
    iterators: list[BoxIterator[T]],
    stop_event: asyncio.Event,
    tasks: list[asyncio.Task[None]],
) -> None:
    stop_event.set()
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    for iterator in iterators:
        await iterator.close()


class _SliceIter[T](BoxIterator[T]):
    def __init__(self, items: list[T]) -> None:
        self._items = items
        self._index = 0

    async def next(self) -> T:
        if self._index >= len(self._items):
            raise StopAsyncIteration
        value = self._items[self._index]
        self._index += 1
        return value


class _EmptyIter[T](BoxIterator[T]):
    async def next(self) -> T:
        raise StopAsyncIteration


class _MapIter[T, U](BoxIterator[U]):
    def __init__(self, source: BoxIterator[T], fn: Callable[[T], U]) -> None:
        self._source = source
        self._fn = fn

    async def next(self) -> U:
        return self._fn(await self._source.next())

    async def close(self) -> None:
        await self._source.close()


class _FilterIter[T](BoxIterator[T]):
    def __init__(self, source: BoxIterator[T], predicate: Callable[[T], bool]) -> None:
        self._source = source
        self._predicate = predicate

    async def next(self) -> T:
        while True:
            value = await self._source.next()
            if self._predicate(value):
                return value

    async def close(self) -> None:
        await self._source.close()


class _TapIter[T](BoxIterator[T]):
    def __init__(self, source: BoxIterator[T], fn: Callable[[T], None]) -> None:
        self._source = source
        self._fn = fn

    async def next(self) -> T:
        value = await self._source.next()
        self._fn(value)
        return value

    async def close(self) -> None:
        await self._source.close()


class _FlatMapIter[T, U](BoxIterator[U]):
    def __init__(self, source: BoxIterator[T], fn: Callable[[T], BoxIterator[U]]) -> None:
        self._source = source
        self._fn = fn
        self._current: BoxIterator[U] | None = None

    async def next(self) -> U:
        while True:
            if self._current is not None:
                try:
                    return await self._current.next()
                except StopAsyncIteration:
                    await self._current.close()
                    self._current = None
            self._current = self._fn(await self._source.next())

    async def close(self) -> None:
        if self._current is not None:
            await self._current.close()
        await self._source.close()


class _BatchIter[T](BoxIterator[list[T]]):
    def __init__(self, source: BoxIterator[T], size: int) -> None:
        self._source = source
        self._size = max(size, 1)

    async def next(self) -> list[T]:
        batch: list[T] = []
        async for value in self._source:
            batch.append(value)
            if len(batch) == self._size:
                break
        if not batch:
            raise StopAsyncIteration
        return batch

    async def close(self) -> None:
        await self._source.close()


class _SlidingWindowIter[T](BoxIterator[list[T]]):
    def __init__(self, source: BoxIterator[T], size: int, step: int) -> None:
        self._source = source
        self._size = max(size, 1)
        self._step = max(step, 1)
        self._buffer: list[T] = []
        self._done = False
        self._skip_remaining = 0

    async def next(self) -> list[T]:
        while len(self._buffer) < self._size and not self._done:
            try:
                value = await self._source.next()
            except StopAsyncIteration:
                self._done = True
                break
            if self._skip_remaining > 0:
                self._skip_remaining -= 1
                continue
            self._buffer.append(value)

        if len(self._buffer) < self._size:
            raise StopAsyncIteration

        window = list(self._buffer[: self._size])
        drop_count = min(self._step, len(self._buffer))
        self._buffer = self._buffer[drop_count:]
        if self._step > drop_count:
            self._skip_remaining += self._step - drop_count
        return window

    async def close(self) -> None:
        await self._source.close()


class _FanOutIter[T, U](BoxIterator[list[U]]):
    def __init__(
        self,
        source: BoxIterator[T],
        fns: tuple[Callable[[T], U | Awaitable[U]], ...],
    ) -> None:
        self._source = source
        self._fns = fns

    async def next(self) -> list[U]:
        value = await self._source.next()
        return list(await asyncio.gather(*(_resolve_value(fn(value)) for fn in self._fns)))

    async def close(self) -> None:
        await self._source.close()


class _ThrottleIter[T](BoxIterator[T]):
    def __init__(self, source: BoxIterator[T], interval: float) -> None:
        self._source = source
        self._interval = interval
        self._last_emit = 0.0

    async def next(self) -> T:
        while True:
            value = await self._source.next()
            now = time.monotonic()
            if self._last_emit == 0.0 or now - self._last_emit >= self._interval:
                self._last_emit = now
                return value

    async def close(self) -> None:
        await self._source.close()


class _DebounceIter[T](BoxIterator[T]):
    def __init__(
        self,
        queue: asyncio.Queue[_QueueMessage[T]],
        interval: float,
        close_fn: Callable[[], Awaitable[None]],
    ) -> None:
        self._queue = queue
        self._interval = interval
        self._close_fn = close_fn
        self._closed = False
        self._done = False
        # The pending read and latest value outlive a cancelled ``next`` call.
        self._get: asyncio.Task[_QueueMessage[T]] | None = None
        self._latest: list[T] = []

    async def next(self) -> T:
        while not self._done:
            if self._get is None:
                self._get = asyncio.create_task(self._queue.get())
            done, _ = await asyncio.wait({self._get}, timeout=self._interval if self._latest else None)
            if not done:
                return self._latest.pop()
            message = self._get.result()
            self._get = None
            if message.error is not None:
                raise message.error
            if message.done:
                self._done = True
            else:
                self._latest = [cast("T", message.value)]
        if self._latest:
            return self._latest.pop()
        raise StopAsyncIteration

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._get is not None:
            self._get.cancel()
            await asyncio.gather(self._get, return_exceptions=True)
        await self._close_fn()


class _DistinctTracker[T]:
    def __init__(self) -> None:
        self._hashable_seen: set[object] = set()
        self._unhashable_seen: list[T] = []

    def accept(self, value: T) -> bool:
        try:
            marker = cast("object", value)
            if marker in self._hashable_seen:
                return False
            self._hashable_seen.add(marker)
            return True
        except TypeError:
            if value in self._unhashable_seen:
                return False
            self._unhashable_seen.append(value)
            return True


class _DistinctIter[T](BoxIterator[T]):
    def __init__(self, source: BoxIterator[T]) -> None:
        self._source = source
        self._tracker: _DistinctTracker[T] = _DistinctTracker()

    async def next(self) -> T:
        while True:
            value = await self._source.next()
            if self._tracker.accept(value):
                return value

    async def close(self) -> None:
        await self._source.close()


class _TakeIter[T](BoxIterator[T]):
    def __init__(self, source: BoxIterator[T], limit: int) -> None:
        self._source = source
        self._remaining = limit

    async def next(self) -> T:
        if self._remaining <= 0:
            raise StopAsyncIteration
        value = await self._source.next()
        self._remaining -= 1
        return value

    async def close(self) -> None:
        await self._source.close()


class _SkipIter[T](BoxIterator[T]):
    def __init__(self, source: BoxIterator[T], count: int) -> None:
        self._source = source
        self._remaining = count

    async def next(self) -> T:
        while self._remaining > 0:
            await self._source.next()
            self._remaining -= 1
        return await self._source.next()

    async def close(self) -> None:
        await self._source.close()


class _PartitionState[T]:
    """One shared source, pulled on demand, with a bounded backlog for the unread side."""

    def __init__(
        self,
        create: Callable[[], BoxIterator[T]],
        predicate: Callable[[T], bool],
        max_buffered: int,
    ) -> None:
        self._create = create
        self._predicate = predicate
        self._max_buffered = max_buffered
        self._lock = asyncio.Lock()
        self._source: BoxIterator[T] | None = None
        self._buffers: dict[bool, deque[T]] = {True: deque(), False: deque()}
        self._open = {True, False}
        self._exhausted = False
        self._error: Exception | None = None

    async def next(self, matched: bool) -> T:
        async with self._lock:
            buffer = self._buffers[matched]
            while not buffer:
                if self._error is not None:
                    raise self._error
                if self._exhausted:
                    raise StopAsyncIteration
                await self._pull()
            return buffer.popleft()

    async def close(self, matched: bool) -> None:
        self._open.discard(matched)
        if not self._open:
            async with self._lock:
                await self._finish()

    async def _pull(self) -> None:
        if self._source is None:
            self._source = self._create()
        try:
            value = await self._source.next()
            buffer = self._buffers[self._predicate(value)]
        except StopAsyncIteration:
            await self._finish()
            return
        except Exception as exc:
            self._error = exc
            await self._finish()
            return
        buffer.append(value)
        if len(buffer) > self._max_buffered:
            self._error = RuntimeError(f"partition backlog exceeded max_buffered={self._max_buffered}")
            await self._finish()

    async def _finish(self) -> None:
        self._exhausted = True
        source, self._source = self._source, None
        if source is not None:
            await source.close()


class _PartitionIter[T](BoxIterator[T]):
    def __init__(self, state: _PartitionState[T], matched: bool) -> None:
        self._state = state
        self._matched = matched

    async def next(self) -> T:
        return await self._state.next(self._matched)

    async def close(self) -> None:
        await self._state.close(self._matched)


class _ConcatIter[T](BoxIterator[T]):
    def __init__(self, iters: list[BoxIterator[T]]) -> None:
        self._iters = iters
        self._index = 0

    async def next(self) -> T:
        while self._index < len(self._iters):
            try:
                return await self._iters[self._index].next()
            except StopAsyncIteration:
                self._index += 1
        raise StopAsyncIteration

    async def close(self) -> None:
        for iterator in self._iters:
            await iterator.close()


class _ReduceIter[T, R](BoxIterator[R]):
    def __init__(self, source: BoxIterator[T], init: R, fn: Callable[[R, T], R]) -> None:
        self._source = source
        self._acc = init
        self._fn = fn
        self._done = False

    async def next(self) -> R:
        if self._done:
            raise StopAsyncIteration
        async for value in self._source:
            self._acc = self._fn(self._acc, value)
        self._done = True
        return self._acc

    async def close(self) -> None:
        await self._source.close()
