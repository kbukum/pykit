"""BaseServer binds loopback by default and requires TLS or an explicit plaintext opt-in."""

from __future__ import annotations

import datetime
import ipaddress

import grpc
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from grpc_health.v1 import health_pb2, health_pb2_grpc

from pykit_errors import AppError, ErrorCode
from pykit_server import BaseServer


def _self_signed() -> tuple[bytes, bytes]:
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    now = datetime.datetime.now(datetime.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=1))
        .not_valid_after(now + datetime.timedelta(hours=1))
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), False
        )
        .sign(key, hashes.SHA256())
    )
    key_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    return key_pem, cert.public_bytes(serialization.Encoding.PEM)


async def _check(channel: grpc.aio.Channel) -> int:
    stub = health_pb2_grpc.HealthStub(channel)
    response = await stub.Check(health_pb2.HealthCheckRequest(service=""), timeout=5)
    return int(response.status)


def test_default_host_is_loopback() -> None:
    assert BaseServer(insecure=True).host == "127.0.0.1"


@pytest.mark.parametrize("insecure", [False, True])
def test_requires_exactly_one_transport_choice(insecure: bool) -> None:
    credentials = grpc.ssl_server_credentials([_self_signed()]) if insecure else None

    with pytest.raises(AppError) as exc_info:
        BaseServer(credentials=credentials, insecure=insecure)

    assert exc_info.value.code is ErrorCode.INVALID_INPUT


async def test_credentials_serve_tls_only() -> None:
    key_pem, cert_pem = _self_signed()
    server = BaseServer(port=0, credentials=grpc.ssl_server_credentials([(key_pem, cert_pem)]))
    await server.start()
    try:
        target = f"127.0.0.1:{server.bound_port}"
        async with grpc.aio.secure_channel(target, grpc.ssl_channel_credentials(cert_pem)) as channel:
            assert await _check(channel) == health_pb2.HealthCheckResponse.SERVING
        async with grpc.aio.insecure_channel(target) as channel:
            with pytest.raises(grpc.aio.AioRpcError):
                await _check(channel)
    finally:
        await server.stop()


async def test_insecure_opt_in_serves_plaintext() -> None:
    server = BaseServer(port=0, insecure=True)
    await server.start()
    try:
        async with grpc.aio.insecure_channel(f"127.0.0.1:{server.bound_port}") as channel:
            assert await _check(channel) == health_pb2.HealthCheckResponse.SERVING
    finally:
        await server.stop()
