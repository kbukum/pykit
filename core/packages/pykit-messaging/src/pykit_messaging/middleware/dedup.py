"""Deduplication middleware for message handlers."""

from __future__ import annotations

import asyncio
import logging
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass

from pykit_messaging.handler import MessageHandlerProtocol
from pykit_messaging.types import Message

logger = logging.getLogger(__name__)


def _default_key_func(msg: Message) -> str | None:
    """Use the ``message-id`` header, else the broker position; ``None`` disables dedup."""
    if msg_id := msg.headers.get("message-id"):
        return msg_id
    if msg.offset is None:
        return None
    return f"{msg.topic}:{msg.partition}:{msg.offset}"


@dataclass(frozen=True)
class DedupConfig:
    """Configuration for deduplication middleware.

    Args:
        key_func: Function to extract a dedup key from a message, or ``None`` to
            process it without deduplication. Defaults to the ``message-id`` header,
            then ``topic:partition:offset``.
        window_size: Maximum number of keys to keep in the dedup window.
        ttl: Time-to-live in seconds for dedup entries.
    """

    key_func: Callable[[Message], str | None] | None = None
    window_size: int = 10000
    ttl: float = 300.0


class DedupHandler:
    """Skips messages already handled successfully within a sliding window.

    Failed deliveries are not recorded, so redelivery is processed again. A duplicate
    that arrives while the first delivery is in flight waits for its outcome.

    Args:
        inner: The handler to delegate non-duplicate messages to.
        config: Optional dedup configuration; defaults to ``DedupConfig()``.
    """

    def __init__(
        self,
        inner: MessageHandlerProtocol,
        config: DedupConfig | None = None,
    ) -> None:
        self._inner = inner
        self._config = config or DedupConfig()
        self._key_func = self._config.key_func or _default_key_func
        self._seen: OrderedDict[str, float] = OrderedDict()
        self._in_flight: dict[str, asyncio.Future[None]] = {}

    async def handle(self, msg: Message) -> None:
        """Handle a message, skipping duplicates.

        Args:
            msg: The message to handle.
        """
        key = self._key_func(msg)
        if key is None:
            await self._inner.handle(msg)
            return

        while True:
            self._evict_expired(time.monotonic())
            if key in self._seen:
                logger.debug("Duplicate message skipped: %s", key)
                return
            pending = self._in_flight.get(key)
            if pending is None:
                break
            await asyncio.shield(pending)

        done = asyncio.get_running_loop().create_future()
        self._in_flight[key] = done
        try:
            await self._inner.handle(msg)
            self._seen[key] = time.monotonic()
            while len(self._seen) > self._config.window_size:
                self._seen.popitem(last=False)
        finally:
            del self._in_flight[key]
            done.set_result(None)

    def _evict_expired(self, now: float) -> None:
        """Remove entries older than TTL from the front of the window."""
        cutoff = now - self._config.ttl
        while self._seen:
            _oldest_key, oldest_time = next(iter(self._seen.items()))
            if oldest_time <= cutoff:
                self._seen.popitem(last=False)
            else:
                break


def dedup(
    config: DedupConfig | None = None,
) -> Callable[[MessageHandlerProtocol], MessageHandlerProtocol]:
    """Return a middleware function that wraps a handler with deduplication.

    Args:
        config: Optional dedup configuration.

    Returns:
        A middleware function compatible with ``chain_handlers``.
    """

    def _middleware(inner: MessageHandlerProtocol) -> MessageHandlerProtocol:
        return DedupHandler(inner, config)

    return _middleware
