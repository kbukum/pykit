"""Tests for redirect handling and resilience integration."""

from __future__ import annotations

from collections import deque

import httpx
import pytest

from pykit_httpclient import AuthConfig, HttpClient, HttpConfig, Request
from pykit_httpclient.errors import ErrorCode, HttpError
from pykit_resilience import CircuitBreakerConfig, CircuitOpenError, PolicyConfig, RetryConfig


def _transport(handler):
    return httpx.MockTransport(handler)


@pytest.mark.asyncio
async def test_cross_origin_redirect_strips_authorization() -> None:
    seen_auth: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_auth.append(request.headers.get("authorization"))
        if request.url.host == "origin.example.com":
            return httpx.Response(302, headers={"location": "https://other.example.com/final"})
        return httpx.Response(200, json={"ok": True})

    client = HttpClient(
        HttpConfig(
            base_url="https://origin.example.com",
            auth=AuthConfig(type="bearer", token="secret-token"),
            follow_redirects=True,
            max_redirects=3,
        ),
        transport=_transport(handler),
    )

    response = await client.get("/start")
    await client.close()

    assert response.status_code == 200
    assert seen_auth == ["Bearer secret-token", None]


@pytest.mark.asyncio
async def test_resilience_retry_retries_retryable_http_errors() -> None:
    attempts: deque[int] = deque([1, 2, 3])

    def handler(request: httpx.Request) -> httpx.Response:
        attempt = attempts.popleft()
        if attempt < 3:
            return httpx.Response(503, text="retry")
        return httpx.Response(200, json={"attempt": attempt})

    client = HttpClient(
        HttpConfig(
            base_url="https://api.example.com",
            resilience=PolicyConfig(retry=RetryConfig(max_attempts=3, initial_backoff=0.0, jitter=0.0)),
        ),
        transport=_transport(handler),
    )

    response = await client.get("/retry")
    await client.close()

    assert response.json() == {"attempt": 3}
    assert not attempts


@pytest.mark.asyncio
async def test_non_idempotent_requests_are_not_retried_by_default() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.method)
        return httpx.Response(503)

    client = HttpClient(
        HttpConfig(
            base_url="https://api.example.com",
            resilience=PolicyConfig(retry=RetryConfig(max_attempts=3, initial_backoff=0.0)),
        ),
        transport=_transport(handler),
    )

    with pytest.raises(HttpError) as exc_info:
        await client.post("/orders")
    assert exc_info.value.status_code == 503
    assert calls == ["POST"]

    calls.clear()
    with pytest.raises(HttpError):
        await client.request(Request(method="POST", path="/orders", idempotent=True))
    assert calls == ["POST"] * 3
    await client.close()


@pytest.mark.asyncio
async def test_client_errors_do_not_open_the_circuit() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404 if request.url.path == "/missing" else 500)

    client = HttpClient(
        HttpConfig(
            base_url="https://api.example.com",
            resilience=PolicyConfig(circuit_breaker=CircuitBreakerConfig(max_failures=2)),
        ),
        transport=_transport(handler),
    )

    for _ in range(5):
        with pytest.raises(HttpError):
            await client.get("/missing")
    for _ in range(2):
        with pytest.raises(HttpError):
            await client.get("/broken")
    with pytest.raises(CircuitOpenError):
        await client.get("/broken")
    await client.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error", [httpx.ReadError("reset"), httpx.RemoteProtocolError("bad")], ids=["read", "protocol"]
)
async def test_transport_errors_are_classified(error: httpx.TransportError) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise error

    client = HttpClient(HttpConfig(base_url="https://api.example.com"), transport=_transport(handler))

    with pytest.raises(HttpError) as exc_info:
        await client.get("/x")
    assert exc_info.value.code == ErrorCode.CONNECTION
    assert exc_info.value.__cause__ is error
    await client.close()


@pytest.mark.asyncio
async def test_too_many_redirects_are_validation_errors() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "https://api.example.com/loop"})

    client = HttpClient(
        HttpConfig(
            base_url="https://api.example.com",
            follow_redirects=True,
            max_redirects=1,
        ),
        transport=_transport(handler),
    )

    with pytest.raises(HttpError) as exc_info:
        await client.get("/start")
    await client.close()

    assert exc_info.value.code == ErrorCode.VALIDATION
    assert exc_info.value.retryable is False
