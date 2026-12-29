from __future__ import annotations

import asyncio
import threading
from typing import Any

import pytest

from pykit_schema import ValidationResult
from pykit_tool import (
    Annotations,
    BatchOptions,
    Context,
    DataClassification,
    Definition,
    Envelope,
    ExecutionHint,
    FilesystemMode,
    FilesystemRule,
    NetworkPolicy,
    NetworkRule,
    Registry,
    Result,
    Safety,
    SensitiveMatcher,
    SensitivePredicate,
    SubprocessRule,
    chain,
    tool,
)


def test_definition_has_default_deny_envelope() -> None:
    definition = Definition(name="demo", description="Demo")
    assert definition.envelope.scopes == ()
    assert definition.envelope.network.rules == ()
    assert definition.envelope.filesystem == ()
    assert definition.envelope.subprocess == ()
    assert definition.envelope.safety is Safety.READ_ONLY
    assert definition.envelope.data_classification is DataClassification.PUBLIC


def test_annotations_are_non_executable_metadata() -> None:
    definition = Definition(
        name="ui_picker",
        description="Pick in UI",
        annotations=Annotations(title="Picker", execution_hint=ExecutionHint.UI),
    )
    assert definition.annotations.title == "Picker"
    assert definition.annotations.execution_hint is ExecutionHint.UI
    assert definition.envelope.safety is Safety.READ_ONLY


def test_envelope_models_for_normative_schema() -> None:
    envelope = Envelope(
        scopes=("db:read",),
        network=NetworkPolicy(rules=(NetworkRule(host=".example.com", port=443),)),
        filesystem=(FilesystemRule(path="/data/**", mode=FilesystemMode.READ),),
        subprocess=(SubprocessRule(argv_pattern=("git", "status"), env_allow=("LANG",)),),
        safety=Safety.MUTATING,
        sensitive_invocations=(SensitivePredicate(jsonpath="$.email", matcher=SensitiveMatcher.EXISTS),),
        data_classification=DataClassification.PII,
    )
    assert envelope.network.rules[0].scheme == "https"
    assert envelope.safety is Safety.MUTATING


@pytest.mark.asyncio
async def test_registry_call_batch_uses_caller_concurrency() -> None:
    active = 0
    peak = 0

    @tool(description="Sleep", envelope=Envelope(safety=Safety.READ_ONLY))
    async def sleep_tool(n: int) -> int:
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.01)
        active -= 1
        return n

    registry = Registry()
    registry.register(sleep_tool.as_callable())
    results = await registry.call_batch(
        [("sleep_tool", {"n": 1}), ("sleep_tool", {"n": 2}), ("sleep_tool", {"n": 3})],
        Context(),
        BatchOptions(concurrency=2, fail_fast=False),
    )
    assert [result.content for result in results] == ["1", "2", "3"]
    assert peak == 2


def test_filter_by_typed_execution_hint() -> None:
    @tool(description="Search", annotations=Annotations(execution_hint=ExecutionHint.UI))
    async def search(query: str) -> str:
        return query

    registry = Registry()
    registry.register(search.as_callable())
    assert [definition.name for definition in registry.filter_by_execution_hint(ExecutionHint.UI)] == [
        "search"
    ]
    assert registry.filter_by_execution_hint(ExecutionHint.BACKEND) == []


def test_chain_without_local_policy_middleware() -> None:
    def identity(callable_tool):
        return callable_tool

    combined = chain(identity)
    assert callable(combined)


class _BrokenTool:
    """A Callable that lets a raw exception escape."""

    definition = Definition(name="broken", description="Raise")

    def validate(self, input_data: dict[str, Any]) -> ValidationResult:
        return ValidationResult(valid=True)

    async def call(self, ctx: Context, input_data: dict[str, Any]) -> Result:
        raise KeyError("internal-secret")


def _batch_registry() -> tuple[Registry, list[str]]:
    finished: list[str] = []

    @tool(description="Wait")
    async def slow(n: int) -> int:
        await asyncio.sleep(0.1)
        finished.append("slow")
        return n

    registry = Registry()
    registry.register(_BrokenTool())
    registry.register(slow.as_callable())
    return registry, finished


@pytest.mark.asyncio
async def test_call_batch_answers_every_call_when_a_tool_crashes() -> None:
    registry, _ = _batch_registry()

    results = await registry.call_batch(
        [("broken", {"n": 1}), ("slow", {"n": 2})], Context(), BatchOptions(concurrency=2)
    )

    assert [r.is_error for r in results] == [True, False]
    assert "not found" not in results[0].content
    assert "internal-secret" not in results[0].content


@pytest.mark.asyncio
async def test_call_batch_fail_fast_cancels_siblings() -> None:
    registry, finished = _batch_registry()

    with pytest.raises(KeyError):
        await registry.call_batch(
            [("broken", {"n": 1}), ("slow", {"n": 2})],
            Context(),
            BatchOptions(concurrency=2, fail_fast=True),
        )
    await asyncio.sleep(0.2)

    assert finished == []


@pytest.mark.asyncio
async def test_call_batch_times_out_each_call_separately() -> None:
    registry, finished = _batch_registry()

    results = await registry.call_batch(
        [("slow", {"n": 1}), ("slow", {"n": 2})],
        Context(),
        BatchOptions(concurrency=1, timeout=0.02),
    )

    assert [r.is_error for r in results] == [True, True]
    assert finished == []


@pytest.mark.asyncio
async def test_sync_tools_do_not_block_the_event_loop() -> None:
    release = threading.Event()

    @tool(description="Block")
    def blocking(n: int) -> bool:
        return release.wait(timeout=1.0)

    async def unblock() -> None:
        release.set()

    result, _ = await asyncio.gather(blocking.as_callable().call(Context(), {"n": 1}), unblock())

    assert result.output is True
