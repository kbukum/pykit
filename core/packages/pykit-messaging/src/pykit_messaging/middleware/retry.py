"""Retry middleware for message handlers."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace

from pykit_messaging.handler import MessageHandlerProtocol
from pykit_messaging.types import Message
from pykit_resilience import RetryConfig as ResilienceRetryConfig
from pykit_resilience import RetryExhaustedError
from pykit_resilience import retry as retry_async


@dataclass
class RetryConfig(ResilienceRetryConfig):
    """Configuration for retry middleware."""

    on_exhausted: Callable[[Message, Exception], Awaitable[None]] | None = None


class RetryHandler:
    """Retries failed message handling using pykit-resilience.

    Retried deliveries carry an ``x-retry-count`` header on a copy of the message.
    """

    def __init__(
        self,
        inner: MessageHandlerProtocol,
        config: RetryConfig | None = None,
    ) -> None:
        self._inner = inner
        self._config = config or RetryConfig()

    async def handle(self, msg: Message) -> None:
        """Handle a message with retry logic."""
        cfg = self._config
        delivery = replace(msg, headers=dict(msg.headers))
        attempt = 0

        async def _handle() -> None:
            nonlocal attempt
            attempt += 1
            if attempt > 1:
                delivery.headers["x-retry-count"] = str(attempt - 1)
            await self._inner.handle(delivery)

        try:
            await retry_async(_handle, cfg)
        except RetryExhaustedError as exc:
            if cfg.on_exhausted is not None:
                await cfg.on_exhausted(delivery, exc.last_error)
            # Always re-raise terminal error so outer middleware (circuit breaker, metrics)
            # knows this was a failure, even if on_exhausted() succeeds (e.g., DLQ handling).
            raise exc.last_error from exc


def retry(
    config: RetryConfig | None = None,
) -> Callable[[MessageHandlerProtocol], MessageHandlerProtocol]:
    """Return a middleware function implementing canonical retry behavior."""

    def _middleware(handler: MessageHandlerProtocol) -> MessageHandlerProtocol:
        return RetryHandler(handler, config)

    return _middleware
