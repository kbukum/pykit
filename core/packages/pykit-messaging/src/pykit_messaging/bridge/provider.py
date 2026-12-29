"""Bridge adapters between pykit-messaging and pykit-provider."""

from __future__ import annotations

import asyncio
import contextlib
from dataclasses import dataclass

from pykit_messaging.protocols import MessageConsumer, MessageProducer
from pykit_messaging.types import Message

try:
    from pykit_provider import BoxIterator
except ImportError as _err:
    raise ImportError(
        "pykit-provider is required for pykit_messaging.bridge.provider — "
        "install the pykit-messaging[bridges] extra"
    ) from _err


class ProducerSink:
    """Wraps a MessageProducer as a provider ``Sink[Message]``.

    Adapts the messaging producer to satisfy the pykit-provider Sink protocol,
    allowing message producers to be used in provider-based architectures.

    Args:
        name: Unique name for this sink provider.
        producer: The message producer to wrap.
        topic: The topic to publish messages to.
    """

    def __init__(self, name: str, producer: MessageProducer, topic: str) -> None:
        self._name = name
        self._producer = producer
        self._topic = topic

    @property
    def name(self) -> str:
        """Return the provider's unique name."""
        return self._name

    async def is_available(self) -> bool:
        """Check if the producer is ready."""
        return True

    async def send(self, input: Message) -> None:
        """Send a message through the wrapped producer.

        Args:
            input: The message to publish.
        """
        await self._producer.send(
            self._topic,
            input.value,
            key=input.key,
            headers=input.headers if input.headers else None,
        )


@dataclass(frozen=True)
class _Failure:
    error: Exception


class _ConsumerBoxIterator(BoxIterator[Message]):
    """Async iterator that pulls messages from a consumer via a bounded queue.

    A full queue blocks the consumer's handler. Iteration ends only when
    consumption ends cleanly and re-raises the consumer's failure otherwise.
    """

    def __init__(self, consumer: MessageConsumer, max_buffered: int) -> None:
        if max_buffered < 1:
            raise ValueError("max_buffered must be at least 1")
        self._consumer = consumer
        self._queue: asyncio.Queue[Message | _Failure | None] = asyncio.Queue(maxsize=max_buffered)
        self._task: asyncio.Task[None] | None = None
        self._terminal: _Failure | None = None
        self._ended = False

    async def start(self) -> None:
        """Start the background consume loop."""
        self._task = asyncio.create_task(self._run())

    async def _run(self) -> None:
        try:
            await self._consumer.consume(self._queue.put)
        except Exception as exc:
            await self._queue.put(_Failure(exc))
        else:
            await self._queue.put(None)

    async def next(self) -> Message:
        """Return the next message; raise ``StopAsyncIteration`` when exhausted."""
        if not self._ended:
            item = await self._queue.get()
            if isinstance(item, Message):
                return item
            self._ended = True
            self._terminal = item
        if self._terminal is not None:
            raise self._terminal.error
        raise StopAsyncIteration

    async def close(self) -> None:
        """Stop consuming and release resources."""
        try:
            await self._consumer.close()
        finally:
            if self._task is not None and not self._task.done():
                self._task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await self._task
            if self._queue.empty():
                self._queue.put_nowait(None)


class ConsumerStream:
    """Wraps a MessageConsumer as a ``Stream[None, Message]``.

    Adapts the messaging consumer to satisfy the pykit-provider Stream
    protocol, allowing message consumers to be used in provider-based
    architectures.

    Args:
        name: Unique name for this stream provider.
        consumer: The message consumer to wrap.
        max_buffered: Messages buffered before the consumer is paused.
    """

    def __init__(self, name: str, consumer: MessageConsumer, *, max_buffered: int = 100) -> None:
        self._name = name
        self._consumer = consumer
        self._max_buffered = max_buffered

    @property
    def name(self) -> str:
        """Return the provider's unique name."""
        return self._name

    async def is_available(self) -> bool:
        """Check if the consumer is ready."""
        return True

    async def execute(self, input: None) -> BoxIterator[Message]:
        """Start consuming and return a stream of messages.

        Args:
            input: Unused (always ``None`` for consumer streams).

        Returns:
            An async iterator yielding messages from the consumer.
        """
        it = _ConsumerBoxIterator(self._consumer, self._max_buffered)
        await it.start()
        return it
