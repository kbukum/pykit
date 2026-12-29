"""Server interceptors over a real loopback channel, including streaming RPCs."""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import AsyncIterator

import grpc
import pytest
from grpc_health.v1 import health_pb2, health_pb2_grpc

from pykit_errors import NotFoundError
from pykit_server import BaseServer
from pykit_server.interceptors import ErrorHandlingInterceptor, LoggingInterceptor


class _Server(BaseServer):
    async def register_services(self, server: grpc.aio.Server) -> None:
        async def stream(request: bytes, context: grpc.aio.ServicerContext) -> AsyncIterator[bytes]:
            yield b"first"
            raise NotFoundError("thing")

        async def denied(request: bytes, context: grpc.aio.ServicerContext) -> bytes:
            await context.abort(grpc.StatusCode.PERMISSION_DENIED, "no")

        server.add_generic_rpc_handlers(
            (
                grpc.method_handlers_generic_handler(
                    "test.Svc",
                    {
                        "Stream": grpc.unary_stream_rpc_method_handler(stream),
                        "Denied": grpc.unary_unary_rpc_method_handler(denied),
                    },
                ),
            )
        )


async def test_interceptors_cover_streams_and_keep_sync_health() -> None:
    server = _Server(port=0, insecure=True, interceptors=[LoggingInterceptor(), ErrorHandlingInterceptor()])
    await server.start()
    try:
        async with grpc.aio.insecure_channel(f"127.0.0.1:{server.bound_port}") as channel:
            health = await health_pb2_grpc.HealthStub(channel).Check(health_pb2.HealthCheckRequest())
            assert health.status == health_pb2.HealthCheckResponse.SERVING

            received: list[bytes] = []
            with pytest.raises(grpc.aio.AioRpcError) as stream_error:
                async for item in channel.unary_stream("/test.Svc/Stream")(b""):
                    received.append(item)
            assert received == [b"first"]
            assert stream_error.value.code() == grpc.StatusCode.NOT_FOUND

            with pytest.raises(grpc.aio.AioRpcError) as denied_error:
                await channel.unary_unary("/test.Svc/Denied")(b"")
            assert denied_error.value.code() == grpc.StatusCode.PERMISSION_DENIED
    finally:
        await server.stop()


async def test_max_workers_bounds_synchronous_handlers() -> None:
    lock = threading.Lock()
    running = peak = 0

    def slow(request: bytes, context: grpc.ServicerContext) -> bytes:
        nonlocal running, peak
        with lock:
            running += 1
            peak = max(peak, running)
        time.sleep(0.05)
        with lock:
            running -= 1
        return b""

    class _Slow(BaseServer):
        async def register_services(self, server: grpc.aio.Server) -> None:
            handler = grpc.unary_unary_rpc_method_handler(slow)
            server.add_generic_rpc_handlers(
                (grpc.method_handlers_generic_handler("test.Slow", {"Call": handler}),)
            )

    server = _Slow(port=0, insecure=True, max_workers=1)
    await server.start()
    try:
        async with grpc.aio.insecure_channel(f"127.0.0.1:{server.bound_port}") as channel:
            call = channel.unary_unary("/test.Slow/Call")
            await asyncio.gather(call(b""), call(b""), call(b""))
        assert peak == 1
    finally:
        await server.stop()
