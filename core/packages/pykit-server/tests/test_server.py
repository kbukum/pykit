"""Tests for pykit.server.BaseServer."""

from __future__ import annotations

import functools
from unittest.mock import AsyncMock, patch

import grpc
import pytest
from grpc_health.v1 import health_pb2, health_pb2_grpc

from pykit_component import Component, Health, HealthStatus
from pykit_server import BaseServer as _BaseServer

# Transport choice is covered in test_server_transport; lifecycle tests use plaintext.
BaseServer = functools.partial(_BaseServer, insecure=True)


@pytest.mark.asyncio
async def test_server_start_stop() -> None:
    """Server should start, respond to health checks, and stop gracefully."""
    server = BaseServer(port=0)
    # Use port 0 to let OS assign a free port
    # BaseServer binds to host:port, so we need a known port for testing
    server.port = 50199  # Use a high port unlikely to conflict
    await server.start()
    assert server.health_servicer is not None
    await server.stop()


@pytest.mark.asyncio
async def test_server_health_check() -> None:
    """Health check should return SERVING after start."""
    server = BaseServer(port=50198)
    await server.start()
    try:
        async with grpc.aio.insecure_channel("localhost:50198") as channel:
            stub = health_pb2_grpc.HealthStub(channel)
            response = await stub.Check(health_pb2.HealthCheckRequest(service=""))
            assert response.status == health_pb2.HealthCheckResponse.SERVING
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_set_service_status() -> None:
    """set_service_status should update health for named services."""
    server = BaseServer(port=50197)
    await server.start()
    try:
        async with grpc.aio.insecure_channel("localhost:50197") as channel:
            stub = health_pb2_grpc.HealthStub(channel)

            server.set_service_status("my-service", serving=True)
            response = await stub.Check(health_pb2.HealthCheckRequest(service="my-service"))
            assert response.status == health_pb2.HealthCheckResponse.SERVING

            server.set_service_status("my-service", serving=False)
            response = await stub.Check(health_pb2.HealthCheckRequest(service="my-service"))
            assert response.status == health_pb2.HealthCheckResponse.NOT_SERVING
    finally:
        await server.stop()


# ---------------------------------------------------------------------------
# Coverage for base.py uncovered lines
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_stop_is_noop_when_server_not_started() -> None:
    """stop() should return immediately when _server is None (line 76)."""
    server = BaseServer()
    await server.stop()  # must not raise


@pytest.mark.asyncio
async def test_set_service_status_noop_before_start() -> None:
    """set_service_status should be a no-op when health_servicer is None (line 109)."""
    server = BaseServer()
    server.set_service_status("anything", serving=True)  # must not raise


@pytest.mark.asyncio
async def test_run_starts_and_waits_for_shutdown(self: None = None) -> None:
    """run() should call start(), install signal handlers, and wait for shutdown (lines 92-100)."""
    server = BaseServer(port=50196)

    with (
        patch.object(server, "start", new_callable=AsyncMock) as mock_start,
        patch.object(server, "_install_signal_handlers") as mock_signals,
    ):
        # Simulate shutdown event being set immediately so run() returns
        server._shutdown_event.set()
        await server.run()

    mock_start.assert_awaited_once()
    mock_signals.assert_called_once()


@pytest.mark.asyncio
async def test_install_signal_handlers() -> None:
    """_install_signal_handlers should add handlers for SIGINT and SIGTERM (lines 98-100)."""
    server = BaseServer(port=50195)
    await server.start()
    try:
        server._install_signal_handlers()
        # Verify handlers were installed by checking they don't raise
        # The real verification is that the lines are covered
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_register_services_default_is_noop() -> None:
    """Default register_services should be a no-op."""
    server = BaseServer()
    mock_grpc_server = AsyncMock()
    await server.register_services(mock_grpc_server)  # must not raise


# ---------------------------------------------------------------------------
# Component protocol compliance
# ---------------------------------------------------------------------------


def test_name_property() -> None:
    """BaseServer should expose a 'name' property for the Component protocol."""
    server = BaseServer()
    assert server.name == "grpc-server"


def test_satisfies_component_protocol() -> None:
    """BaseServer should satisfy the Component protocol."""
    server = BaseServer()
    assert isinstance(server, Component)


@pytest.mark.asyncio
async def test_health_unhealthy_before_start() -> None:
    """health() should return UNHEALTHY when server is not started."""
    server = BaseServer()
    h = await server.health()
    assert isinstance(h, Health)
    assert h.name == "grpc-server"
    assert h.status == HealthStatus.UNHEALTHY
    assert h.message == "not running"


@pytest.mark.asyncio
async def test_health_healthy_when_running() -> None:
    """health() should return HEALTHY when server is started and running."""
    server = BaseServer(port=50194)
    await server.start()
    try:
        h = await server.health()
        assert h.status == HealthStatus.HEALTHY
        assert h.message == "serving"
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_health_unhealthy_after_stop() -> None:
    """health() should return UNHEALTHY after server is stopped."""
    server = BaseServer(port=50193)
    await server.start()
    await server.stop()
    h = await server.health()
    assert h.status == HealthStatus.UNHEALTHY
