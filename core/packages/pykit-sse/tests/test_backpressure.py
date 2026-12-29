"""Tests for bounded SSE client backpressure."""

from __future__ import annotations

import asyncio

import pytest

from pykit_sse import SSEClient, SSEClientClosedError, SSEEvent, SSEHub


@pytest.mark.asyncio
async def test_slow_subscriber_queue_is_bounded() -> None:
    hub = SSEHub()
    slow = SSEClient("slow", max_queue_size=100)
    hub.register(slow)

    for index in range(150):
        await hub.broadcast(SSEEvent(data=str(index)))

    assert slow.queue.qsize() == 100
    assert slow.dropped_events == 50
    first = await slow.receive()
    assert first.data == "50"


@pytest.mark.asyncio
async def test_shutdown_wakes_waiting_receivers() -> None:
    hub = SSEHub()
    client = SSEClient("c")
    hub.register(client)
    receivers = [asyncio.create_task(client.receive()) for _ in range(2)]
    await asyncio.sleep(0)

    await hub.shutdown()

    async with asyncio.timeout(1):
        for receiver in receivers:
            with pytest.raises(SSEClientClosedError):
                await receiver
    with pytest.raises(SSEClientClosedError):
        await client.receive()
