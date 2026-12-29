"""Managed consumer with lifecycle, handler dispatch, and graceful shutdown."""

from __future__ import annotations

import asyncio
import logging
import time

from pykit_messaging.handler import MessageHandlerProtocol
from pykit_messaging.metrics import MetricsCollector, NoopMetrics
from pykit_messaging.protocols import MessageConsumer
from pykit_messaging.types import Message

logger = logging.getLogger(__name__)


class ManagedConsumer:
    """Wraps a MessageConsumer with lifecycle, handler dispatch, and graceful shutdown.

    Args:
        inner: The underlying consumer to delegate to.
        handler: The handler to dispatch messages to.
        name: A human-readable name for logging.
        metrics: Optional metrics collector; defaults to NoopMetrics.
        drain_timeout: Seconds ``stop`` lets the loop finish before cancelling it.
    """

    def __init__(
        self,
        inner: MessageConsumer,
        handler: MessageHandlerProtocol,
        name: str,
        metrics: MetricsCollector | None = None,
        *,
        drain_timeout: float = 30.0,
    ) -> None:
        self._inner = inner
        self._handler = handler
        self._name = name
        self._metrics: MetricsCollector = metrics or NoopMetrics()
        self._drain_timeout = drain_timeout
        self._task: asyncio.Task[None] | None = None
        self._error: Exception | None = None

    async def start(self) -> None:
        """Start the consumption loop as an asyncio task.

        Raises:
            RuntimeError: If the consumer is already started.
        """
        if self._task is not None:
            msg = f"Consumer '{self._name}' is already running"
            raise RuntimeError(msg)
        self._error = None
        self._task = asyncio.create_task(self._consume_loop(), name=f"consumer-{self._name}")
        logger.debug("Consumer '%s' started", self._name)

    async def stop(self) -> None:
        """Close the consumer and let in-flight handling finish."""
        task, self._task = self._task, None
        if task is None:
            return
        try:
            await self._inner.close()
            await asyncio.wait({task}, timeout=self._drain_timeout)
        finally:
            if not task.done():
                task.cancel()
                await asyncio.wait({task})
        logger.debug("Consumer '%s' stopped", self._name)

    @property
    def is_running(self) -> bool:
        """Whether the consumption loop is running."""
        return self._task is not None and not self._task.done()

    @property
    def error(self) -> Exception | None:
        """The failure that ended the consumption loop, if any."""
        return self._error

    async def _consume_loop(self) -> None:
        """Internal consumption loop that wraps the handler with metrics."""

        async def _metered_handler(msg: Message) -> None:
            start = time.monotonic()
            success = True
            try:
                await self._handler.handle(msg)
            except Exception:
                success = False
                raise
            finally:
                duration_ms = (time.monotonic() - start) * 1000
                self._metrics.record_consume(msg.topic, duration_ms, success=success)

        try:
            await self._inner.consume(_metered_handler)
        except Exception as exc:
            self._error = exc
            logger.exception("Consumer '%s' consumption loop failed", self._name)
