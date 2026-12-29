"""gRPC server interceptors — logging, metrics, and error handling.

All four RPC shapes are intercepted. Synchronous handlers (such as the standard
health servicer) run in gRPC's thread pool and are passed through unchanged.
"""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import json
import time
from collections.abc import AsyncIterator, Callable
from typing import Any

import grpc
from grpc import aio

import pykit_logging as log
from pykit_errors import AppError

_Around = Callable[[Any], contextlib.AbstractAsyncContextManager[None]]


def _wrap_handler(handler: Any, around: _Around) -> Any:
    """Return *handler* with every async behavior running inside ``around(context)``."""
    request, response = bool(handler.request_streaming), bool(handler.response_streaming)
    shape = f"{'stream' if request else 'unary'}_{'stream' if response else 'unary'}"
    behavior = getattr(handler, shape)
    if behavior is None:
        return handler

    wrapped: Callable[..., Any]
    if inspect.isasyncgenfunction(behavior):

        async def stream(request: Any, context: Any) -> AsyncIterator[Any]:
            async with around(context):
                async for item in behavior(request, context):
                    yield item

        wrapped = stream
    elif inspect.iscoroutinefunction(behavior):

        async def call(request: Any, context: Any) -> Any:
            async with around(context):
                return await behavior(request, context)

        wrapped = call
    else:
        return handler

    factory = getattr(grpc, f"{shape}_rpc_method_handler")
    return factory(
        wrapped,
        request_deserializer=handler.request_deserializer,
        response_serializer=handler.response_serializer,
    )


class LoggingInterceptor(aio.ServerInterceptor):  # type: ignore[misc]  # ServerInterceptor is from untyped grpc library
    """Logs every gRPC request with method, duration, and status."""

    def __init__(self) -> None:
        self.logger = log.get_logger("pykit.interceptor.logging")

    async def intercept_service(
        self,
        continuation: Any,
        handler_call_details: grpc.HandlerCallDetails,
    ) -> Any:
        method = handler_call_details.method
        handler = await continuation(handler_call_details)
        if handler is None:
            return handler

        @contextlib.asynccontextmanager
        async def around(_context: Any) -> AsyncIterator[None]:
            start = time.perf_counter()
            self.logger.info("gRPC request started", method=method)
            try:
                yield
            except Exception as exc:
                self.logger.error(
                    "gRPC request failed",
                    method=method,
                    duration_ms=round((time.perf_counter() - start) * 1000, 2),
                    error=str(exc),
                )
                raise
            self.logger.info(
                "gRPC request completed",
                method=method,
                duration_ms=round((time.perf_counter() - start) * 1000, 2),
                status="OK",
            )

        return _wrap_handler(handler, around)


class ErrorHandlingInterceptor(aio.ServerInterceptor):  # type: ignore[misc]  # ServerInterceptor is from untyped grpc library
    """Catches AppError exceptions and translates them to proper gRPC status codes."""

    def __init__(self) -> None:
        self.logger = log.get_logger("pykit.interceptor.error")

    async def intercept_service(
        self,
        continuation: Any,
        handler_call_details: grpc.HandlerCallDetails,
    ) -> Any:
        handler = await continuation(handler_call_details)
        if handler is None:
            return handler

        @contextlib.asynccontextmanager
        async def around(context: Any) -> AsyncIterator[None]:
            try:
                yield
            except (aio.AbortError, asyncio.CancelledError):
                raise  # The handler already chose the status.
            except AppError as exc:
                error_details = json.dumps(
                    {
                        "code": exc.code.value,
                        "message": exc.message,
                        "retryable": exc.retryable,
                        "details": exc.details if exc.details else {},
                    }
                )
                metadata_result = context.set_trailing_metadata(
                    [
                        ("x-error-details-bin", error_details.encode("utf-8")),
                    ]
                )
                if inspect.iscoroutine(metadata_result):
                    await metadata_result
                await context.abort(exc.to_grpc_status(), exc.message)
            except Exception as exc:
                self.logger.exception("Unhandled error in gRPC handler", error=str(exc))
                await context.abort(grpc.StatusCode.INTERNAL, "Internal server error")

        return _wrap_handler(handler, around)


class MetricsInterceptor(aio.ServerInterceptor):  # type: ignore[misc]  # ServerInterceptor is from untyped grpc library
    """Records Prometheus metrics for gRPC calls."""

    def __init__(self, collector: Any = None) -> None:
        self._collector: Any = collector

    async def intercept_service(
        self,
        continuation: Any,
        handler_call_details: grpc.HandlerCallDetails,
    ) -> Any:
        handler = await continuation(handler_call_details)
        if handler is None or self._collector is None:
            return handler

        method = handler_call_details.method

        @contextlib.asynccontextmanager
        async def around(_context: Any) -> AsyncIterator[None]:
            start = time.perf_counter()
            try:
                yield
            except Exception:
                self._collector.observe_request(method, "ERROR", time.perf_counter() - start)
                raise
            self._collector.observe_request(method, "OK", time.perf_counter() - start)

        return _wrap_handler(handler, around)
