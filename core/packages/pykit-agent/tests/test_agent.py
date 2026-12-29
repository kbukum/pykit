from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import pytest

from pykit_agent import (
    EVENT_ON_LLM_REQUEST,
    EVENT_ON_LLM_RESPONSE,
    EVENT_ON_MCP_REQUEST,
    EVENT_ON_MCP_RESULT,
    EVENT_ON_START,
    EVENT_ON_STEP_COMPLETE,
    EVENT_ON_STOP,
    EVENT_ON_TOOL_CALL,
    EVENT_ON_TOOL_RESULT,
    Agent,
    AgentConfig,
    HookRegistry,
    StopReason,
)
from pykit_ai import ToolUseBlock
from pykit_hook import Event, continue_
from pykit_llm.provider import Capabilities
from pykit_llm.stream_events import MessageStart, MessageStop, StreamEvent, TextDelta, UsageDelta
from pykit_llm.types import (
    AssistantMessage,
    CompletionRequest,
    CompletionResponse,
    Message,
    TextBlock,
    ToolResultMessage,
    Usage,
    user,
)
from pykit_schema import ValidationResult
from pykit_tool import Context, Definition, Registry, Result


class RecordingHooks:
    def __init__(self) -> None:
        self.events: list[str] = []
        self.registry = HookRegistry()
        for event_type in (
            EVENT_ON_START,
            EVENT_ON_LLM_REQUEST,
            EVENT_ON_LLM_RESPONSE,
            EVENT_ON_TOOL_CALL,
            EVENT_ON_TOOL_RESULT,
            EVENT_ON_MCP_REQUEST,
            EVENT_ON_MCP_RESULT,
            EVENT_ON_STEP_COMPLETE,
            EVENT_ON_STOP,
        ):
            self.registry.on(event_type, self._record)

    async def _record(self, event: Event):
        self.events.append(event.type)
        return continue_()


class MockProvider:
    def __init__(self, responses: list[CompletionResponse]) -> None:
        self.responses = responses
        self.requests: list[CompletionRequest] = []

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        self.requests.append(request)
        return self.responses.pop(0)

    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamEvent]:
        yield TextDelta(text="mock")

    def capabilities(self) -> Capabilities:
        return Capabilities()

    def count_tokens(self, messages: list[Message]) -> int:
        return 1


class EchoMCPTool:
    @property
    def definition(self) -> Definition:
        return Definition(name="echo", description="Echo text")

    @property
    def mcp_server(self) -> str:
        return "test-server"

    @property
    def mcp_method(self) -> str:
        return "tools/call"

    def validate(self, input_data: dict[str, Any]) -> ValidationResult:
        return ValidationResult(valid=True)

    async def call(self, ctx: Context, input_data: dict[str, Any]) -> Result:
        return Result(content=str(input_data["text"]))


def response(text: str, usage: Usage | None = None) -> CompletionResponse:
    return CompletionResponse(
        message=AssistantMessage(content=[TextBlock(text=text)]),
        model="mock",
        usage=usage or Usage(input_tokens=1, output_tokens=1),
    )


def tool_call_response() -> CompletionResponse:
    return CompletionResponse(
        message=AssistantMessage(tool_calls=[ToolUseBlock(id="call-1", name="echo", input={"text": "ok"})]),
        model="mock",
        usage=Usage(input_tokens=1, output_tokens=1),
    )


def test_config_defaults() -> None:
    provider = MockProvider([response("ok")])
    cfg = AgentConfig(provider=provider)
    assert cfg.max_turns == 10
    assert cfg.max_tokens == 100_000
    assert cfg.wall_clock_seconds == 60.0
    assert cfg.max_tool_calls == 50
    assert cfg.tool_concurrency == 4
    assert cfg.tool_timeout_seconds == 30.0


@pytest.mark.asyncio
async def test_stream_surfaces_llm_events_and_hooks() -> None:
    hooks = RecordingHooks()
    provider = MockProvider([response("ok")])
    agent = Agent(AgentConfig(provider=provider, hooks=hooks.registry))
    events = [event async for event in agent.stream([user("hi")])]
    assert [type(event) for event in events] == [MessageStart, UsageDelta, MessageStop]
    assert EVENT_ON_START in hooks.events
    assert EVENT_ON_LLM_REQUEST in hooks.events
    assert EVENT_ON_LLM_RESPONSE in hooks.events
    assert EVENT_ON_STEP_COMPLETE in hooks.events
    assert EVENT_ON_STOP in hooks.events


@pytest.mark.asyncio
async def test_complete_tool_turn_fires_canonical_hook_events() -> None:
    hooks = RecordingHooks()
    provider = MockProvider([tool_call_response(), response("done")])
    tools = Registry()
    tools.register(EchoMCPTool())

    result = await Agent(AgentConfig(provider=provider, tools=tools, hooks=hooks.registry)).run([user("hi")])

    assert result.stop_reason is StopReason.END_TURN
    assert hooks.events == [
        EVENT_ON_START,
        EVENT_ON_LLM_REQUEST,
        EVENT_ON_LLM_RESPONSE,
        EVENT_ON_TOOL_CALL,
        EVENT_ON_MCP_REQUEST,
        EVENT_ON_TOOL_RESULT,
        EVENT_ON_MCP_RESULT,
        EVENT_ON_STEP_COMPLETE,
        EVENT_ON_START,
        EVENT_ON_LLM_REQUEST,
        EVENT_ON_LLM_RESPONSE,
        EVENT_ON_STEP_COMPLETE,
        EVENT_ON_STOP,
    ]


@pytest.mark.asyncio
async def test_run_returns_result() -> None:
    provider = MockProvider([response("ok")])
    result = await Agent(AgentConfig(provider=provider)).run([user("hi")])
    assert result.stop_reason is StopReason.END_TURN


@pytest.mark.asyncio
async def test_token_budget_terminal_error() -> None:
    provider = MockProvider([response("too much", Usage(input_tokens=5))])
    agent = Agent(AgentConfig(provider=provider, max_tokens=1))
    events = [event async for event in agent.stream([user("hi")])]
    assert events[-1].type == "stream.error"


@pytest.mark.asyncio
async def test_zero_budgets_are_runtime_budget_errors() -> None:
    provider = MockProvider([response("unused")])
    token_events = [
        event async for event in Agent(AgentConfig(provider=provider, max_tokens=0)).stream([user("hi")])
    ]
    assert token_events[-1].type == "stream.error"
    assert token_events[-1].code == "MaxTokensExceededError"

    turn_events = [
        event async for event in Agent(AgentConfig(provider=provider, max_turns=0)).stream([user("hi")])
    ]
    assert turn_events[-1].type == "stream.error"
    assert turn_events[-1].code == "MaxTurnsExceededError"


@pytest.mark.asyncio
async def test_cancellation_propagates_promptly() -> None:
    class SlowProvider(MockProvider):
        async def complete(self, request: CompletionRequest) -> CompletionResponse:
            await asyncio.sleep(5)
            return response("late")

    agent = Agent(AgentConfig(provider=SlowProvider([])))
    task = asyncio.create_task(_drain(agent))
    await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, timeout=1.0)


async def _drain(agent: Agent) -> None:
    async for _event in agent.stream([user("hi")]):
        pass


def _registry(*callables: Any) -> Registry:
    registry = Registry()
    for item in callables:
        registry.register(item)
    return registry


@pytest.mark.asyncio
async def test_tool_timeout_is_returned_to_the_model() -> None:
    class HangingTool(EchoMCPTool):
        async def call(self, ctx: Context, input_data: dict[str, Any]) -> Result:
            await asyncio.sleep(5)
            return Result(content="late")

    provider = MockProvider([tool_call_response(), response("done")])
    config = AgentConfig(provider=provider, tools=_registry(HangingTool()), tool_timeout_seconds=0.05)

    result = await Agent(config).run([user("hi")])

    assert result.stop_reason is StopReason.END_TURN
    [tool_result] = [m for m in result.messages if isinstance(m, ToolResultMessage)]
    assert tool_result.is_error
    assert "timed out" in tool_result.content


@pytest.mark.asyncio
async def test_wall_clock_expiry_during_provider_call_is_terminal() -> None:
    class SlowProvider(MockProvider):
        async def complete(self, request: CompletionRequest) -> CompletionResponse:
            await asyncio.sleep(5)
            return response("late")

    result = await Agent(AgentConfig(provider=SlowProvider([]), wall_clock_seconds=0.05)).run([user("hi")])

    assert result.stop_reason is StopReason.WALL_CLOCK


@pytest.mark.asyncio
async def test_budget_stop_answers_every_tool_call() -> None:
    calls = [ToolUseBlock(id=f"call-{i}", name="echo", input={"text": "ok"}) for i in (1, 2)]
    provider = MockProvider(
        [CompletionResponse(message=AssistantMessage(tool_calls=calls), model="mock", usage=Usage())]
    )
    config = AgentConfig(provider=provider, tools=_registry(EchoMCPTool()), max_tool_calls=1)

    result = await Agent(config).run([user("hi")])

    assert result.stop_reason is StopReason.MAX_TOOL_CALLS
    assert result.turn_count == 1
    answered = [m.tool_use_id for m in result.messages if isinstance(m, ToolResultMessage)]
    assert answered == ["call-1", "call-2"]
