"""Push-based accumulator with flush triggers and TTL cleanup."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from pykit_stateful.trigger import FlushTrigger, TimeTrigger

logger = logging.getLogger(__name__)


@dataclass
class AccumulatorConfig:
    """Configuration for an Accumulator.

    ``ttl`` is the idle time after which buffered items are flushed and the
    accumulator counts as expired.
    """

    max_size: int = 1000
    ttl: float | None = None
    flush_interval: float | None = None


class Accumulator[V]:
    """Push-based buffer with idle expiry, FIFO eviction, and flush triggers.

    Items are only dropped by FIFO eviction at ``max_size`` (counted in
    ``dropped``) or by ``clear``; a failed flush keeps them for the next attempt.
    Prefer ``async with Accumulator(...)`` or call :meth:`aclose` explicitly to
    flush and stop the lazily-started timer task.
    """

    def __init__(
        self,
        config: AccumulatorConfig,
        on_flush: Callable[[list[V]], Awaitable[None]],
        triggers: list[FlushTrigger[V]] | None = None,
    ) -> None:
        self._config = config
        self._on_flush = on_flush
        self._buffer: list[V] = []
        self._lock = asyncio.Lock()
        self._flush_lock = asyncio.Lock()
        self._closed = False
        self._dropped = 0
        self._last_activity = time.monotonic()
        self._triggers: list[FlushTrigger[V]] = list(triggers) if triggers else []

        if config.flush_interval is not None:
            self._triggers.append(TimeTrigger[V](config.flush_interval))

        periods = [t.interval for t in self._triggers if isinstance(t, TimeTrigger)]
        if config.ttl is not None:
            periods.append(config.ttl)
        self._tick = max(min(periods) / 4, 0.01) if periods else None
        self._timer_task: asyncio.Task[None] | None = None

    @property
    def count(self) -> int:
        return len(self._buffer)

    @property
    def dropped(self) -> int:
        """Items evicted because the buffer was full."""
        return self._dropped

    @property
    def closed(self) -> bool:
        return self._closed

    async def __aenter__(self) -> Accumulator[V]:
        return self

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> None:
        await self.aclose()

    async def push(self, item: V) -> None:
        """Add an item to the buffer, evicting oldest if at max_size.

        If the push triggers a flush, the flush error propagates and the items stay buffered.
        """
        async with self._lock:
            if self._closed:
                raise RuntimeError("accumulator is closed")
            if self._timer_task is None and self._tick is not None:
                self._timer_task = asyncio.create_task(self._timer_loop(self._tick))
            self._buffer.append(item)
            self._trim_locked()
            self._last_activity = time.monotonic()
            should_flush = self._should_flush_locked()
        # A running flush picks up later items; not waiting also allows re-entrant pushes.
        if should_flush and not self._flush_lock.locked():
            await self.flush()

    async def flush(self) -> None:
        """Flush the buffer and invoke the on_flush callback."""
        async with self._flush_lock:
            async with self._lock:
                items = self._buffer
                self._buffer = []
                for trigger in self._triggers:
                    if isinstance(trigger, TimeTrigger):
                        trigger.reset()
            if not items:
                return
            try:
                await self._on_flush(list(items))
            except BaseException:
                async with self._lock:
                    self._buffer[:0] = items
                    self._trim_locked()
                raise

    async def clear(self) -> None:
        """Clear the buffer without flushing."""
        async with self._lock:
            self._buffer.clear()
            self._last_activity = time.monotonic()

    def is_expired(self) -> bool:
        """Whether the accumulator has been idle for ``ttl``."""
        if self._config.ttl is None:
            return False
        return (time.monotonic() - self._last_activity) >= self._config.ttl

    async def aclose(self) -> None:
        """Stop the timer and flush remaining items.

        Raises if that flush fails; items stay buffered and ``aclose`` can be retried.
        """
        async with self._lock:
            self._closed = True
        async with self._flush_lock:
            task, self._timer_task = self._timer_task, None
            if task is not None:
                task.cancel()
        if task is not None:
            await asyncio.gather(task, return_exceptions=True)
        await self.flush()

    async def close(self) -> None:
        """Alias for :meth:`aclose`. Prefer ``async with`` for ownership."""
        await self.aclose()

    def _trim_locked(self) -> None:
        excess = len(self._buffer) - self._config.max_size
        if self._config.max_size > 0 and excess > 0:
            del self._buffer[:excess]
            self._dropped += excess

    def _should_flush_locked(self) -> bool:
        return any(trigger.should_flush(self._buffer) for trigger in self._triggers)

    async def _timer_loop(self, tick: float) -> None:
        while True:
            await asyncio.sleep(tick)
            async with self._lock:
                due = bool(self._buffer) and (self.is_expired() or self._should_flush_locked())
            if due:
                try:
                    await self.flush()
                except Exception:
                    logger.exception("Background flush failed; %d items retained", self.count)
