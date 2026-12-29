"""Consumer runner for asyncio task management."""

from __future__ import annotations

import asyncio
import logging

from pykit_messaging.handler import MessageHandlerProtocol
from pykit_messaging.protocols import MessageConsumer
from pykit_messaging.types import Message

logger = logging.getLogger(__name__)


class ConsumerRunner:
    """Manages the consumption loop as an asyncio task.

    Provides a blocking ``run`` coroutine that consumes messages until
    ``stop`` is called. A runner is single-use: after ``stop``, ``run`` returns
    immediately.

    Args:
        consumer: The consumer to drive.
        handler: The handler to dispatch messages to.
        drain_timeout: Seconds ``stop`` lets the loop finish before cancelling it.
    """

    def __init__(
        self,
        consumer: MessageConsumer,
        handler: MessageHandlerProtocol,
        *,
        drain_timeout: float = 30.0,
    ) -> None:
        self._consumer = consumer
        self._handler = handler
        self._drain_timeout = drain_timeout
        self._task: asyncio.Task[None] | None = None
        self._stop_requested = False

    async def run(self) -> None:
        """Start the consumption loop (blocks until stopped).

        Raises:
            RuntimeError: If the runner is already running.
        """
        if self._task is not None:
            msg = "ConsumerRunner is already running"
            raise RuntimeError(msg)
        if self._stop_requested:
            return

        async def _dispatch(msg: Message) -> None:
            await self._handler.handle(msg)

        async def _consume() -> None:
            await self._consumer.consume(_dispatch)

        task = self._task = asyncio.create_task(_consume())
        logger.debug("ConsumerRunner started")
        try:
            await asyncio.wait({task})
        finally:
            if not task.done():
                task.cancel()
                await asyncio.wait({task})
            self._task = None
            logger.debug("ConsumerRunner stopped")
        if not task.cancelled():
            task.result()

    async def stop(self) -> None:
        """Stop the consumption loop, cancelling it if it outlives ``drain_timeout``."""
        self._stop_requested = True
        await self._consumer.close()
        task = self._task
        if task is None:
            return
        await asyncio.wait({task}, timeout=self._drain_timeout)
        if not task.done():
            task.cancel()
            await asyncio.wait({task})

    @property
    def is_running(self) -> bool:
        """Whether the runner is currently running."""
        return self._task is not None and not self._task.done()
