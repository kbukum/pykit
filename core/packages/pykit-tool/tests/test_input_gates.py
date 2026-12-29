"""Registry.call validates input before sensitivity predicates, and type mismatches deny."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest

from pykit_tool import (
    Context,
    Decision,
    DenyOnSensitiveEvaluator,
    Envelope,
    Registry,
    RequireApprovalEvaluator,
    SensitiveMatcher,
    SensitivePredicate,
    SensitivityEvaluator,
    ToolCall,
    ToolInputError,
    evaluate_envelope,
    tool,
)


@pytest.mark.parametrize("arguments", [{"amount": "200", "to": "x"}, {"to": "x"}])
async def test_invalid_input_is_rejected_before_predicates_and_handler(arguments: dict[str, Any]) -> None:
    calls: list[int] = []
    envelope = Envelope(
        sensitive_invocations=(SensitivePredicate(jsonpath="amount", matcher=SensitiveMatcher.GT, value=100),)
    )

    @tool(envelope=envelope)
    async def transfer(ctx: Context, amount: int, to: str) -> str:
        calls.append(amount)
        return "sent"

    registry = Registry()
    registry.register(transfer.as_callable())

    with pytest.raises(ToolInputError):
        await registry.call("transfer", Context(), arguments)

    assert calls == []


@pytest.mark.parametrize("evaluator", [DenyOnSensitiveEvaluator(), RequireApprovalEvaluator()])
@pytest.mark.parametrize(
    ("predicate", "arguments"),
    [
        (SensitivePredicate(jsonpath="amount", matcher=SensitiveMatcher.GT, value=100), {"amount": "200"}),
        (SensitivePredicate(jsonpath="amount", matcher=SensitiveMatcher.LT, value=0), {"amount": [-1]}),
        (SensitivePredicate(jsonpath="cmd", matcher=SensitiveMatcher.REGEX, value="rm"), {"cmd": ["rm"]}),
        (
            SensitivePredicate(jsonpath="env", matcher=SensitiveMatcher.EQUALS, value="prod"),
            {"env": ["prod"]},
        ),
        (
            SensitivePredicate(jsonpath="force", matcher=SensitiveMatcher.EQUALS, value=True),
            {"force": "true"},
        ),
        (SensitivePredicate(jsonpath="config.region", matcher=SensitiveMatcher.EXISTS), {"config": "eu"}),
    ],
)
async def test_type_mismatch_denies(
    evaluator: SensitivityEvaluator, predicate: SensitivePredicate, arguments: dict[str, Any]
) -> None:
    call = ToolCall("x", arguments, Envelope(sensitive_invocations=(predicate,)))

    assert await evaluate_envelope(evaluator, call) is Decision.DENY


@dataclass
class Transfer:
    amount: int


async def test_dataclass_input_is_validated_against_its_own_fields() -> None:
    @tool()
    async def pay(ctx: Context, order: Transfer) -> str:
        return f"paid {order.amount}"

    registry = Registry()
    registry.register(pay.as_callable())

    assert pay.definition.input_schema["required"] == ["amount"]
    assert (await registry.call("pay", Context(), {"amount": 5})).content == "paid 5"
    with pytest.raises(ToolInputError):
        await registry.call("pay", Context(), {"amount": "5"})
