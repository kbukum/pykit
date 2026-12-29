"""Tests for TickerWorker."""

from __future__ import annotations

import asyncio

import pytest

from pykit_component import HealthStatus
from pykit_worker.ticker import TickerWorker


@pytest.mark.asyncio
async def test_runs_on_interval() -> None:
    second_tick = asyncio.Event()
    count = 0

    async def handler() -> None:
        nonlocal count
        count += 1
        if count == 2:
            second_tick.set()

    tw = TickerWorker("test", interval=0.02, handler=handler)
    await tw.start()
    await asyncio.wait_for(second_tick.wait(), timeout=5)
    await tw.stop()


@pytest.mark.asyncio
async def test_health_before_start() -> None:
    tw = TickerWorker("h", interval=1.0, handler=_noop)
    h = await tw.health()
    assert h.status == HealthStatus.UNHEALTHY


@pytest.mark.asyncio
async def test_health_after_start() -> None:
    tw = TickerWorker("h", interval=0.01, handler=_noop)
    await tw.start()
    await asyncio.sleep(0.03)
    h = await tw.health()
    assert h.status == HealthStatus.HEALTHY
    await tw.stop()


@pytest.mark.asyncio
async def test_health_degraded_on_error() -> None:
    ticked = asyncio.Event()

    async def boom() -> None:
        ticked.set()
        raise RuntimeError("boom")

    tw = TickerWorker("err", interval=0.01, handler=boom)
    await tw.start()
    await asyncio.wait_for(ticked.wait(), timeout=5)
    h = await tw.health()
    assert h.status == HealthStatus.DEGRADED
    assert "boom" in h.message
    await tw.stop()


@pytest.mark.asyncio
async def test_stop_idempotent() -> None:
    tw = TickerWorker("idem", interval=1.0, handler=_noop)
    await tw.stop()  # before start
    await tw.start()
    await tw.stop()
    await tw.stop()  # double stop


def test_name() -> None:
    tw = TickerWorker("my-worker", interval=1.0, handler=_noop)
    assert tw.name == "my-worker"


@pytest.mark.asyncio
async def test_run_count() -> None:
    second_tick = asyncio.Event()
    calls = 0

    async def handler() -> None:
        nonlocal calls
        calls += 1
        if calls == 2:
            second_tick.set()

    tw = TickerWorker("cnt", interval=0.01, handler=handler)
    await tw.start()
    await asyncio.wait_for(second_tick.wait(), timeout=5)
    await tw.stop()
    assert tw.run_count >= 2


async def _noop() -> None:
    pass
