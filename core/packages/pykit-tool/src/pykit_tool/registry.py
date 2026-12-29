"""Registry — concurrent-safe collection of callable tools."""

from __future__ import annotations

import asyncio
import builtins
import logging
import threading
from dataclasses import dataclass

from opentelemetry import trace
from opentelemetry.trace import Tracer

from pykit_ai import JsonValue
from pykit_ai.semconv import GENAI_OPERATION_NAME, GENAI_OPERATION_TOOL_CALL, GENAI_TOOL_NAME
from pykit_component import Health, HealthStatus
from pykit_resilience import Policy
from pykit_tool.callable import Callable
from pykit_tool.context import Context
from pykit_tool.definition import Definition, ExecutionHint
from pykit_tool.result import Result, error_result
from pykit_tool.sensitivity import (
    Decision,
    DenyHumanApproval,
    DenyOnSensitiveEvaluator,
    HumanApproval,
    SensitivityEvaluator,
    ToolCall,
    evaluate_envelope,
)
from pykit_tool.tool import ToolExecutionError, ToolInputError

JsonObject = dict[str, JsonValue]

_logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class BatchOptions:
    """Caller-owned batch execution policy.

    ``timeout`` bounds each call, not the whole batch.
    """

    concurrency: int = 1
    fail_fast: bool = False
    timeout: float | None = None


class SensitivityDeniedError(RuntimeError):
    """Raised when a sensitivity evaluator denies a tool invocation."""


class HumanApprovalDeniedError(RuntimeError):
    """Raised when a human approver refuses an escalated invocation."""


def _failure_message(tool_name: str, exc: Exception) -> str:
    """Return the model-facing text for a failed batch call."""
    if isinstance(exc, TimeoutError):
        return f"tool {tool_name!r} timed out"
    if isinstance(exc, (SensitivityDeniedError, HumanApprovalDeniedError, ToolExecutionError)):
        return str(exc)
    _logger.error("tool %r raised", tool_name, exc_info=exc)
    return f"tool {tool_name!r} failed"


class Registry:
    """Thread-safe registry of callable tools.

    ``with_tool_policy(name, policy)`` registers a per-tool resilience override
    that wraps ``call()`` for the named tool only.
    """

    def __init__(
        self,
        *,
        sensitivity_evaluator: SensitivityEvaluator | None = None,
        human_approval: HumanApproval | None = None,
        policy: Policy | None = None,
        tracer: Tracer | None = None,
    ) -> None:
        self._tools: dict[str, Callable] = {}
        self._tool_policies: dict[str, Policy] = {}
        self._lock = threading.RLock()
        self._sensitivity = sensitivity_evaluator or DenyOnSensitiveEvaluator()
        self._approval = human_approval or DenyHumanApproval()
        self._policy = policy
        self._tracer = tracer or trace.get_tracer("pykit_tool")
        self._started = False

    @property
    def name(self) -> str:
        """Return the registry component name."""
        return "tool-registry"

    async def start(self) -> None:
        """Mark the registry ready for tool calls."""
        self._started = True

    async def stop(self) -> None:
        """Mark the registry stopped."""
        self._started = False

    async def health(self) -> Health:
        """Return the registry lifecycle health."""
        if not self._started:
            return Health(name=self.name, status=HealthStatus.UNHEALTHY, message="not started")
        with self._lock:
            count = len(self._tools)
        return Health(name=self.name, status=HealthStatus.HEALTHY, message=f"tools={count}")

    def register(self, tool: Callable) -> None:
        """Register a tool. Raises ValueError on duplicate names."""
        name = tool.definition.name
        if not name:
            msg = "tool name must be non-empty"
            raise ValueError(msg)
        with self._lock:
            if name in self._tools:
                msg = f"tool already registered: {name!r}"
                raise ValueError(msg)
            self._tools[name] = tool

    def with_tool_policy(self, name: str, policy: Policy) -> None:
        """Register a per-tool resilience policy override."""
        with self._lock:
            self._tool_policies[name] = policy

    def get(self, name: str) -> Callable | None:
        """Get a tool by name, or None if not found."""
        with self._lock:
            return self._tools.get(name)

    def list(self) -> list[Definition]:
        """List all registered tool definitions."""
        with self._lock:
            return [t.definition for t in self._tools.values()]

    def names(self) -> builtins.list[str]:
        """List all registered tool names."""
        with self._lock:
            return list(self._tools.keys())

    def search(self, query: str) -> builtins.list[Definition]:
        """Search tools by name or description substring (case-insensitive)."""
        q = query.lower()
        with self._lock:
            return [
                t.definition
                for t in self._tools.values()
                if q in t.definition.name.lower() or q in t.definition.description.lower()
            ]

    def filter_by_execution_hint(self, hint: ExecutionHint) -> builtins.list[Definition]:
        """Return tools whose annotations match the given execution_hint."""
        with self._lock:
            return [
                t.definition for t in self._tools.values() if t.definition.annotations.execution_hint == hint
            ]

    async def call(self, name: str, ctx: Context, input_data: JsonObject) -> Result:
        """Call a tool by name.

        Order of evaluation: input validation → sensitivity → (if RequireApproval)
        human approval → resilience policy → invoke. Authz is the caller's
        responsibility (e.g., the MCP server applies it before calling here).

        Raises:
            KeyError: If no tool is registered under ``name``.
            ToolInputError: If ``input_data`` does not match the input schema.
            SensitivityDeniedError: If a sensitivity predicate denies the call.
            HumanApprovalDeniedError: If required approval is refused.
        """
        with self._tracer.start_as_current_span("tool.call") as span:
            span.set_attribute(GENAI_OPERATION_NAME, GENAI_OPERATION_TOOL_CALL)
            span.set_attribute(GENAI_TOOL_NAME, name)
            if ctx.tool_use_id:
                span.set_attribute("tool.use_id", ctx.tool_use_id)

            tool = self.get(name)
            if tool is None:
                msg = f"tool not found: {name!r}"
                raise KeyError(msg)

            validation = tool.validate(input_data)
            if not validation.valid:
                errors = "; ".join(f"{e.path}: {e.message}" for e in validation.errors)
                raise ToolInputError(f"invalid input for {name!r}: {errors}")

            call = ToolCall(tool_name=name, arguments=input_data, envelope=tool.definition.envelope)
            decision = await evaluate_envelope(self._sensitivity, call)
            if decision is Decision.DENY:
                raise SensitivityDeniedError(f"sensitive invocation denied: {name!r}")
            if decision is Decision.REQUIRE_APPROVAL and not await self._approval.approve(call):
                raise HumanApprovalDeniedError(f"human approval denied: {name!r}")

            with self._lock:
                policy = self._tool_policies.get(name, self._policy)

            async def _invoke() -> Result:
                return await tool.call(ctx, input_data)

            if policy is None:
                return await _invoke()
            return await policy.execute(_invoke)

    async def call_batch(
        self,
        calls: builtins.list[tuple[str, JsonObject]],
        ctx: Context,
        options: BatchOptions | None = None,
    ) -> builtins.list[Result]:
        """Execute calls with caller-supplied concurrency and fail-fast policy.

        Without ``fail_fast`` every call gets a result; failures and timeouts
        become error results. With ``fail_fast`` the first failure is raised and
        the remaining calls are cancelled.
        """
        opts = options or BatchOptions()
        if opts.concurrency < 1:
            msg = "batch concurrency must be >= 1"
            raise ValueError(msg)
        semaphore = asyncio.Semaphore(opts.concurrency)
        results: list[Result | None] = [None] * len(calls)

        async def _run(index: int, tool_name: str, input_data: JsonObject) -> None:
            async with semaphore:
                if not opts.fail_fast and tool_name not in self:
                    results[index] = error_result(f"tool not found: {tool_name!r}")
                    return
                try:
                    async with asyncio.timeout(opts.timeout):
                        results[index] = await self.call(tool_name, ctx, input_data)
                except Exception as exc:
                    if opts.fail_fast:
                        raise
                    results[index] = error_result(_failure_message(tool_name, exc))

        tasks = [asyncio.create_task(_run(i, n, inp)) for i, (n, inp) in enumerate(calls)]
        try:
            await asyncio.gather(*tasks)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        return [r if r is not None else error_result("tool call did not complete") for r in results]

    def __len__(self) -> int:
        with self._lock:
            return len(self._tools)

    def __contains__(self, name: str) -> bool:
        with self._lock:
            return name in self._tools


__all__ = [
    "BatchOptions",
    "HumanApprovalDeniedError",
    "Registry",
    "SensitivityDeniedError",
]
