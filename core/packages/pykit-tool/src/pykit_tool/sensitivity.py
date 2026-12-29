"""HITL sensitivity evaluation and human approval seams (D10).

A SensitivityEvaluator inspects a tool invocation's validated input against the
tool's declared sensitive-invocation predicates and returns one of:

* ``Decision.ALLOW`` — proceed without elevation.
* ``Decision.DENY`` — refuse the invocation outright.
* ``Decision.REQUIRE_APPROVAL`` — escalate to a human approver.

A HumanApproval seam adjudicates ``REQUIRE_APPROVAL`` decisions. The default
implementations are deny-by-default: they refuse every sensitive invocation
until an operator wires in a real evaluator/approver.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol, cast, runtime_checkable

from pykit_ai import JsonValue
from pykit_tool.definition import Envelope, SensitiveMatcher, SensitivePredicate

JsonObject = dict[str, JsonValue]


class Decision(StrEnum):
    """HITL evaluation outcome."""

    ALLOW = "allow"
    DENY = "deny"
    REQUIRE_APPROVAL = "require_approval"


@dataclass(frozen=True, slots=True)
class ToolCall:
    """Lean view of a tool invocation passed to the evaluator and approver."""

    tool_name: str
    arguments: JsonObject
    envelope: Envelope


@runtime_checkable
class SensitivityEvaluator(Protocol):
    """Adjudicates whether a tool call is sensitive enough to escalate."""

    async def evaluate(self, call: ToolCall, predicate: SensitivePredicate) -> Decision:
        """Return the decision for a tool call and sensitivity predicate."""


@runtime_checkable
class HumanApproval(Protocol):
    """Adjudicates a ``REQUIRE_APPROVAL`` decision via a human-in-the-loop."""

    async def approve(self, call: ToolCall) -> bool:
        """Return whether the human reviewer approves the tool call."""


class DenyOnSensitiveEvaluator:
    """Default: any matching or incomparable predicate denies the invocation."""

    async def evaluate(self, call: ToolCall, predicate: SensitivePredicate) -> Decision:
        if _predicate_matches(predicate, call.arguments) is False:
            return Decision.ALLOW
        return Decision.DENY


class RequireApprovalEvaluator:
    """Optional: matching predicates escalate to ``HumanApproval``; type mismatches deny."""

    async def evaluate(self, call: ToolCall, predicate: SensitivePredicate) -> Decision:
        matched = _predicate_matches(predicate, call.arguments)
        if matched is None:
            return Decision.DENY
        return Decision.REQUIRE_APPROVAL if matched else Decision.ALLOW


class DenyHumanApproval:
    """Default: refuse every escalated invocation."""

    async def approve(self, call: ToolCall) -> bool:
        return False


async def evaluate_envelope(
    evaluator: SensitivityEvaluator,
    call: ToolCall,
) -> Decision:
    """Evaluate every predicate in the envelope; the strongest decision wins.

    Order of strength: ``DENY`` > ``REQUIRE_APPROVAL`` > ``ALLOW``.
    """
    strongest = Decision.ALLOW
    for predicate in call.envelope.sensitive_invocations:
        decision = await evaluator.evaluate(call, predicate)
        if decision is Decision.DENY:
            return Decision.DENY
        if decision is Decision.REQUIRE_APPROVAL:
            strongest = Decision.REQUIRE_APPROVAL
    return strongest


def _predicate_matches(predicate: SensitivePredicate, arguments: JsonObject) -> bool | None:
    """Apply a predicate matcher against the validated arguments dict.

    The ``jsonpath`` field accepts dotted segments (``a.b.c``) into nested dicts.
    Lists are not traversed; compose multiple predicates if richer paths are
    needed. A missing value does not match. Returns ``None`` when a present value
    cannot be compared with the predicate, so callers can fail closed.
    """
    comparable, value = _resolve_path(arguments, predicate.jsonpath)
    if not comparable:
        return None
    expected = predicate.value
    match predicate.matcher:
        case SensitiveMatcher.EXISTS:
            return value is not None
        case SensitiveMatcher.EQUALS:
            if value is None or expected is None:
                return value is None and expected is None
            return value == expected if _kind(value) == _kind(expected) else None
        case SensitiveMatcher.REGEX:
            if value is None:
                return False
            if not isinstance(value, str) or not isinstance(expected, str):
                return None
            return re.search(expected, value) is not None
        case SensitiveMatcher.GT | SensitiveMatcher.LT:
            if value is None:
                return False
            if _kind(value) != "number" or _kind(expected) != "number":
                return None
            left, right = cast("float", value), cast("float", expected)
            return left > right if predicate.matcher is SensitiveMatcher.GT else left < right
        case _:
            return None


def _resolve_path(payload: JsonObject, path: str) -> tuple[bool, JsonValue | None]:
    cursor: JsonValue | None = payload
    for segment in path.split("."):
        if cursor is None:
            return True, None
        if not isinstance(cursor, dict):
            return False, None
        cursor = cursor.get(segment)
    return True, cursor


def _kind(value: object) -> str:
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, (int, float)):
        return "number"
    return type(value).__name__


__all__ = [
    "Decision",
    "DenyHumanApproval",
    "DenyOnSensitiveEvaluator",
    "HumanApproval",
    "RequireApprovalEvaluator",
    "SensitivityEvaluator",
    "ToolCall",
    "evaluate_envelope",
]
