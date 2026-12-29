"""BaseServer — gRPC server bootstrap with health service and graceful shutdown.

Supports gRPC reflection for service discovery out of the box. With reflection
enabled on a local plaintext server, use ``grpcurl`` to list and call services::

    # List all services
    grpcurl -plaintext localhost:50051 list

    # Describe a service
    grpcurl -plaintext localhost:50051 describe my.package.MyService

    # Call an RPC
    grpcurl -plaintext -d '{"field": "value"}' localhost:50051 my.package.MyService/MyMethod

Servers bind loopback by default and need TLS ``credentials``; plaintext must be
requested with ``insecure=True``. Reflection is disabled by default. Enable it
explicitly for development::

    server = MyServer(insecure=True, reflection_enabled=True)
"""

from __future__ import annotations

import asyncio
import signal
from concurrent.futures import ThreadPoolExecutor

import grpc
from grpc_health.v1 import health, health_pb2, health_pb2_grpc
from grpc_reflection.v1alpha import reflection

import pykit_logging as log
from pykit_component import Health, HealthStatus
from pykit_errors import AppError


class BaseServer:
    """Generic gRPC server with health checking, reflection, and graceful shutdown.

    Subclass and override ``register_services`` to add your gRPC service
    implementations. Reflection stays disabled by default; enable it explicitly
    in development when tools like ``grpcurl`` need service discovery without a
    proto file.

    Parameters
    ----------
    host:
        Bind address (default ``"127.0.0.1"``). Bind other interfaces explicitly.
    port:
        TCP port (default ``50051``); ``0`` picks a free port, see ``bound_port``.
    max_workers:
        Threads for synchronous handlers. Async handlers are not limited by it.
    graceful_shutdown_timeout:
        Seconds to wait for in-flight RPCs during shutdown.
    interceptors:
        Optional list of gRPC server interceptors.
    reflection_service_names:
        Fully-qualified gRPC service names to advertise via reflection.
        The health and reflection services are always included automatically.
    reflection_enabled:
        Whether to enable gRPC server reflection (default ``False``).
    credentials:
        TLS or mTLS server credentials, for example from ``credentials_from_files``.
    insecure:
        Serve plaintext. Exactly one of ``credentials`` and ``insecure`` is required.

    Raises
    ------
    AppError
        If neither or both of ``credentials`` and ``insecure`` are given.
    """

    def __init__(
        self,
        *,
        host: str = "127.0.0.1",
        port: int = 50051,
        max_workers: int = 10,
        graceful_shutdown_timeout: float = 30.0,
        interceptors: list[grpc.aio.ServerInterceptor] | None = None,
        reflection_service_names: list[str] | None = None,
        reflection_enabled: bool = False,
        credentials: grpc.ServerCredentials | None = None,
        insecure: bool = False,
    ) -> None:
        if (credentials is None) != insecure:
            raise AppError.invalid_input(
                "credentials", "pass TLS credentials, or insecure=True for plaintext, but not both"
            )
        self.host = host
        self.port = port
        self.max_workers = max_workers
        self.graceful_shutdown_timeout = graceful_shutdown_timeout
        self.interceptors = interceptors or []
        self.reflection_service_names = reflection_service_names or []
        self.reflection_enabled = reflection_enabled
        self._credentials = credentials
        self._bound_port: int | None = None
        self._server: grpc.aio.Server | None = None
        self._executor: ThreadPoolExecutor | None = None
        self._health_servicer: health.HealthServicer | None = None
        self._shutdown_event = asyncio.Event()
        self._stop_task: asyncio.Task[None] | None = None
        self.logger = log.get_logger(__name__)

    @property
    def name(self) -> str:
        """Component name for registry identification."""
        return "grpc-server"

    async def start(self) -> None:
        """Create, configure, and start the gRPC server."""
        self._executor = ThreadPoolExecutor(max_workers=self.max_workers, thread_name_prefix="grpc-server")
        self._server = grpc.aio.server(
            migration_thread_pool=self._executor,
            interceptors=self.interceptors,
        )

        # Health service
        self._health_servicer = health.HealthServicer()
        health_pb2_grpc.add_HealthServicer_to_server(self._health_servicer, self._server)

        # Let subclasses register their services
        await self.register_services(self._server)

        # Set health status for registered services
        self._health_servicer.set(
            "",
            health_pb2.HealthCheckResponse.SERVING,
        )

        if self.reflection_enabled:
            service_names = [
                *self.reflection_service_names,
                health_pb2.DESCRIPTOR.services_by_name["Health"].full_name,
                reflection.SERVICE_NAME,
            ]
            reflection.enable_server_reflection(service_names, self._server)
            self.logger.info(
                "gRPC reflection enabled",
                services=service_names,
            )

        bind_address = f"{self.host}:{self.port}"
        if self._credentials is None:
            self._bound_port = self._server.add_insecure_port(bind_address)
        else:
            self._bound_port = self._server.add_secure_port(bind_address, self._credentials)
        await self._server.start()
        self.logger.info("gRPC server started", address=bind_address, tls=self._credentials is not None)

    @property
    def bound_port(self) -> int | None:
        """Port the server listens on once started."""
        return self._bound_port

    async def register_services(self, server: grpc.aio.Server) -> None:
        """Override to register gRPC service implementations on the server."""

    async def stop(self) -> None:
        """Gracefully stop the server."""
        if self._server is None:
            return

        self.logger.info("Shutting down gRPC server...")

        if self._health_servicer is not None:
            self._health_servicer.set(
                "",
                health_pb2.HealthCheckResponse.NOT_SERVING,
            )

        await self._server.stop(self.graceful_shutdown_timeout)
        if self._executor is not None:
            # Running synchronous handlers finish on their own; don't block the loop.
            self._executor.shutdown(wait=False, cancel_futures=True)
            self._executor = None
        self._shutdown_event.set()
        self.logger.info("gRPC server stopped")

    async def run(self) -> None:
        """Start the server and wait for shutdown signal."""
        await self.start()
        self._install_signal_handlers()
        await self._shutdown_event.wait()

    def _install_signal_handlers(self) -> None:
        """Install signal handlers for graceful shutdown."""
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, self._schedule_stop)

    def _schedule_stop(self) -> None:
        """Schedule stop() as a task, storing the reference to prevent GC."""
        if self._stop_task is None or self._stop_task.done():
            self._stop_task = asyncio.create_task(self.stop())

    @property
    def health_servicer(self) -> health.HealthServicer | None:
        return self._health_servicer

    def set_service_status(self, service_name: str, serving: bool = True) -> None:
        """Update the health status for a named service."""
        if self._health_servicer is None:
            return
        status = (
            health_pb2.HealthCheckResponse.SERVING if serving else health_pb2.HealthCheckResponse.NOT_SERVING
        )
        self._health_servicer.set(service_name, status)

    async def health(self) -> Health:
        """Return component health based on server state."""
        if self._server is not None and not self._shutdown_event.is_set():
            return Health(name=self.name, status=HealthStatus.HEALTHY, message="serving")
        return Health(name=self.name, status=HealthStatus.UNHEALTHY, message="not running")

    @classmethod
    def credentials_from_files(
        cls,
        cert_file: str,
        key_file: str,
        ca_file: str | None = None,
    ) -> grpc.ServerCredentials:
        """Build ``grpc.ServerCredentials`` from PEM file paths.

        Args:
            cert_file: Path to the server certificate PEM file.
            key_file: Path to the server private key PEM file.
            ca_file: Optional path to the CA certificate for mTLS client verification.

        Returns:
            ``grpc.ServerCredentials`` for the ``credentials`` argument.
        """
        with open(cert_file, "rb") as f:
            cert_chain = f.read()
        with open(key_file, "rb") as f:
            private_key = f.read()
        root_certs: bytes | None = None
        if ca_file:
            with open(ca_file, "rb") as f:
                root_certs = f.read()
        return grpc.ssl_server_credentials(
            [(private_key, cert_chain)],
            root_certificates=root_certs,
            require_client_auth=ca_file is not None,
        )
