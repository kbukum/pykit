"""Tests for additional pipeline operators."""

from __future__ import annotations

import asyncio

import pytest

from pykit_pipeline import Pipeline, collect
from pykit_provider import BoxIterator as PipelineIterator


class DelayedIterator(PipelineIterator[int]):
    """Iterator that yields values after configurable delays."""

    def __init__(self, items: list[int], delays: list[float]) -> None:
        self._items = items
        self._delays = delays
        self._index = 0

    async def next(self) -> int | None:
        if self._index >= len(self._items):
            raise StopAsyncIteration
        await asyncio.sleep(self._delays[self._index])
        value = self._items[self._index]
        self._index += 1
        return value


class TestPipelineOperators:
    @pytest.mark.asyncio
    async def test_batch_groups_values(self) -> None:
        pipeline = Pipeline.from_list([1, 2, 3, 4, 5]).batch(2)
        assert await collect(pipeline) == [[1, 2], [3, 4], [5]]

    @pytest.mark.asyncio
    async def test_tumbling_window_groups_values(self) -> None:
        pipeline = Pipeline.from_list([1, 2, 3, 4, 5]).tumbling_window(3)
        assert await collect(pipeline) == [[1, 2, 3], [4, 5]]

    @pytest.mark.asyncio
    async def test_sliding_window_overlaps_values(self) -> None:
        pipeline = Pipeline.from_list([1, 2, 3, 4, 5]).sliding_window(3, step=2)
        assert await collect(pipeline) == [[1, 2, 3], [3, 4, 5]]

    @pytest.mark.asyncio
    async def test_parallel_applies_function_concurrently(self) -> None:
        current = 0
        high_water = 0
        lock = asyncio.Lock()

        async def work(value: int) -> int:
            nonlocal current, high_water
            async with lock:
                current += 1
                high_water = max(high_water, current)
            await asyncio.sleep(0.02)
            async with lock:
                current -= 1
            return value * 2

        results = await collect(Pipeline.from_list([1, 2, 3, 4]).parallel(2, work))
        assert sorted(results) == [2, 4, 6, 8]
        assert high_water <= 2

    @pytest.mark.asyncio
    async def test_merge_combines_pipelines(self) -> None:
        left = Pipeline.from_fn(lambda: DelayedIterator([1, 3], [0.0, 0.02]))
        right = Pipeline.from_fn(lambda: DelayedIterator([2, 4], [0.01, 0.0]))
        results = await collect(left.merge(right))
        assert sorted(results) == [1, 2, 3, 4]

    @pytest.mark.asyncio
    async def test_fan_out_collects_results(self) -> None:
        pipeline = Pipeline.from_list([2, 3]).fan_out(lambda value: value + 1, lambda value: value * 2)
        assert await collect(pipeline) == [[3, 4], [4, 6]]

    @pytest.mark.asyncio
    async def test_throttle_drops_rapid_values(self) -> None:
        pipeline = Pipeline.from_list([1, 2, 3]).throttle(0.5)
        assert await collect(pipeline) == [1]

    @pytest.mark.asyncio
    async def test_debounce_emits_latest_value_after_quiet_period(self) -> None:
        source = Pipeline.from_fn(lambda: DelayedIterator([1, 2, 3], [0.0, 0.01, 0.01]))
        assert await collect(source.debounce(0.03)) == [3]

    @pytest.mark.asyncio
    async def test_distinct_take_skip_chain(self) -> None:
        pipeline = Pipeline.from_list([1, 1, 2, 2, 3, 4]).distinct().skip(1).take(2)
        assert await collect(pipeline) == [2, 3]

    @pytest.mark.asyncio
    async def test_partition_splits_source_once(self) -> None:
        source = Pipeline.from_list([1, 2, 3, 4, 5])
        evens, odds = source.partition(lambda value: value % 2 == 0)
        assert await collect(evens) == [2, 4]
        assert await collect(odds) == [1, 3, 5]

    @pytest.mark.asyncio
    async def test_buffer_preserves_values(self) -> None:
        pipeline = Pipeline.from_list([1, 2, 3]).buffer(2)
        assert await collect(pipeline) == [1, 2, 3]

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "build",
        [
            lambda p: p,
            lambda p: p.parallel(2, lambda v: v),
            lambda p: p.buffer(1),
            lambda p: p.merge(Pipeline.from_list([])),
            lambda p: p.debounce(0.001),
            lambda p: p.batch(1).map(lambda b: b[0]),
        ],
    )
    async def test_none_is_a_value_not_end_of_stream(self, build) -> None:
        pipeline = build(Pipeline.from_list([1, None, 3]))
        values = await collect(pipeline)
        assert None in values or values == [3]

    @pytest.mark.asyncio
    async def test_cancelled_debounce_read_keeps_the_value(self) -> None:
        release = asyncio.Event()

        class Gated(PipelineIterator[int]):
            def __init__(self) -> None:
                self.sent = False

            async def next(self) -> int:
                if self.sent:
                    raise StopAsyncIteration
                await release.wait()
                self.sent = True
                return 7

        iterator = Pipeline.from_fn(Gated).debounce(0.001).iter()
        read = asyncio.create_task(iterator.next())
        await asyncio.sleep(0)
        read.cancel()
        with pytest.raises(asyncio.CancelledError):
            await read
        release.set()

        async with asyncio.timeout(1):
            assert await iterator.next() == 7
        await iterator.close()

    @pytest.mark.asyncio
    async def test_partition_bounds_the_unread_side_and_does_not_duplicate_on_failure(self) -> None:
        evens, _odds = Pipeline.from_list(range(10)).partition(lambda v: v % 2 == 0, max_buffered=2)
        with pytest.raises(RuntimeError, match="max_buffered"):
            await collect(evens)

        class Failing(PipelineIterator[int]):
            def __init__(self) -> None:
                self.count = 0

            async def next(self) -> int:
                self.count += 1
                if self.count > 2:
                    raise ValueError("boom")
                return self.count

        evens, odds = Pipeline.from_fn(Failing).partition(lambda v: v % 2 == 0)
        with pytest.raises(ValueError, match="boom"):
            await collect(evens)
        iterator = odds.iter()
        assert await iterator.next() == 1
        with pytest.raises(ValueError, match="boom"):
            await iterator.next()
