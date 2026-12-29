"""Tests for Anthropic LLM provider."""

from __future__ import annotations

import json

import httpx
import pytest
from pykit_tool import Definition

from pykit_ai import FinishReason, ToolUseBlock
from pykit_llm import (
    CompletionRequest,
    LLMProvider,
    MessageStop,
    StreamEvent,
    TextDelta,
    ToolChoice,
    ToolUseStop,
    system,
    user,
)
from pykit_llm.errors import LLMError, LLMErrorCode
from pykit_llm_anthropic import AnthropicConfig, AnthropicProvider


def _mock_transport(handler):
    return httpx.MockTransport(handler)


def _assemble_tool_calls(events: list[StreamEvent]) -> list[ToolUseBlock]:
    return [event.block for event in events if isinstance(event, ToolUseStop) and event.block]


def _anthropic_response(
    content: str = "Hello!",
    model: str = "claude-sonnet-4-20250514",
    stop_reason: str = "end_turn",
) -> dict:
    return {
        "id": "msg-test",
        "type": "message",
        "role": "assistant",
        "model": model,
        "content": [{"type": "text", "text": content}],
        "stop_reason": stop_reason,
        "usage": {"input_tokens": 10, "output_tokens": 5},
    }


def _sse_stream(*chunks: str, done: bool = True) -> str:
    """Build Anthropic-style SSE events from content chunks."""
    lines: list[str] = []

    start = {
        "type": "message_start",
        "message": {
            "id": "msg-test",
            "type": "message",
            "role": "assistant",
            "model": "claude-sonnet-4-20250514",
            "usage": {"input_tokens": 10, "output_tokens": 0},
        },
    }
    lines.append(f"event: message_start\ndata: {json.dumps(start)}\n\n")

    block_start = {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}}
    lines.append(f"event: content_block_start\ndata: {json.dumps(block_start)}\n\n")

    for c in chunks:
        delta = {
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": "text_delta", "text": c},
        }
        lines.append(f"event: content_block_delta\ndata: {json.dumps(delta)}\n\n")

    block_stop = {"type": "content_block_stop", "index": 0}
    lines.append(f"event: content_block_stop\ndata: {json.dumps(block_stop)}\n\n")

    if done:
        msg_delta = {
            "type": "message_delta",
            "delta": {"stop_reason": "end_turn"},
            "usage": {"output_tokens": 5},
        }
        lines.append(f"event: message_delta\ndata: {json.dumps(msg_delta)}\n\n")

        msg_stop = {"type": "message_stop"}
        lines.append(f"event: message_stop\ndata: {json.dumps(msg_stop)}\n\n")

    return "".join(lines)


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------


class TestAnthropicConfig:
    def test_defaults(self):
        cfg = AnthropicConfig()
        assert cfg.base_url == "https://api.anthropic.com"
        assert cfg.api_key == ""
        assert cfg.model == "claude-sonnet-4-20250514"
        assert cfg.api_version == "2023-06-01"
        assert cfg.timeout == 120.0
        assert cfg.max_tokens == 4096

    def test_custom(self):
        cfg = AnthropicConfig(
            api_key="sk-ant-test",
            model="claude-opus-4-20250514",
            max_tokens=8192,
        )
        assert cfg.api_key == "sk-ant-test"
        assert cfg.model == "claude-opus-4-20250514"
        assert cfg.max_tokens == 8192


# ---------------------------------------------------------------------------
# Protocol
# ---------------------------------------------------------------------------


class TestAnthropicProviderProtocol:
    def test_implements_llm_provider(self):
        cfg = AnthropicConfig(api_key="test")
        provider = AnthropicProvider(cfg)
        assert isinstance(provider, LLMProvider)


# ---------------------------------------------------------------------------
# Complete
# ---------------------------------------------------------------------------


class TestAnthropicComplete:
    @pytest.fixture
    def config(self):
        return AnthropicConfig(api_key="sk-ant-test", model="claude-sonnet-4-20250514")

    async def test_complete_success(self, config):
        def handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            assert body["model"] == "claude-sonnet-4-20250514"
            assert body["max_tokens"] == 4096
            assert body["messages"][0]["role"] == "user"
            return httpx.Response(200, json=_anthropic_response())

        provider = AnthropicProvider(config, transport=_mock_transport(handler))
        try:
            resp = await provider.complete(CompletionRequest(messages=[user("Hi")]))
            assert resp.text() == "Hello!"
            assert resp.model == "claude-sonnet-4-20250514"
            assert resp.usage.input_tokens == 10
            assert resp.usage.output_tokens == 5
            assert resp.usage.input_tokens + resp.usage.output_tokens == 15
            assert resp.stop_reason == FinishReason.STOP
        finally:
            await provider.close()

    async def test_complete_with_system_message(self, config):
        def handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            assert body["system"] == "You are helpful"
            for msg in body["messages"]:
                assert msg["role"] != "system"
            return httpx.Response(200, json=_anthropic_response())

        provider = AnthropicProvider(config, transport=_mock_transport(handler))
        try:
            resp = await provider.complete(
                CompletionRequest(messages=[system("You are helpful"), user("Hi")])
            )
            assert resp.text() == "Hello!"
        finally:
            await provider.close()

    async def test_complete_sends_anthropic_headers(self, config):
        def handler(request: httpx.Request) -> httpx.Response:
            assert request.headers["x-api-key"] == "sk-ant-test"
            assert request.headers["anthropic-version"] == "2023-06-01"
            return httpx.Response(200, json=_anthropic_response())

        provider = AnthropicProvider(config, transport=_mock_transport(handler))
        try:
            await provider.complete(CompletionRequest(messages=[user("Hi")]))
        finally:
            await provider.close()

    async def test_complete_401(self, config):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(401, json={"error": {"message": "Invalid API key"}})

        provider = AnthropicProvider(config, transport=_mock_transport(handler))
        try:
            with pytest.raises(LLMError) as exc_info:
                await provider.complete(CompletionRequest(messages=[user("Hi")]))
            assert exc_info.value.code == LLMErrorCode.AUTH
        finally:
            await provider.close()

    async def test_complete_429(self, config):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(429, json={"error": {"message": "Rate limited"}})

        provider = AnthropicProvider(config, transport=_mock_transport(handler))
        try:
            with pytest.raises(LLMError) as exc_info:
                await provider.complete(CompletionRequest(messages=[user("Hi")]))
            assert exc_info.value.code == LLMErrorCode.RATE_LIMIT
            assert exc_info.value.retryable is True
        finally:
            await provider.close()

    async def test_complete_500(self, config):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(500, json={"error": {"message": "Internal error"}})

        provider = AnthropicProvider(config, transport=_mock_transport(handler))
        try:
            with pytest.raises(LLMError) as exc_info:
                await provider.complete(CompletionRequest(messages=[user("Hi")]))
            assert exc_info.value.code == LLMErrorCode.SERVER
            assert exc_info.value.retryable is True
        finally:
            await provider.close()

    async def test_complete_custom_max_tokens(self, config):
        def handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            assert body["max_tokens"] == 1024
            return httpx.Response(200, json=_anthropic_response())

        provider = AnthropicProvider(config, transport=_mock_transport(handler))
        try:
            resp = await provider.complete(CompletionRequest(messages=[user("Hi")], max_tokens=1024))
            assert resp.text() == "Hello!"
        finally:
            await provider.close()


# ---------------------------------------------------------------------------
# Stream
# ---------------------------------------------------------------------------


class TestAnthropicStream:
    @pytest.fixture
    def config(self):
        return AnthropicConfig(api_key="sk-ant-test", model="claude-sonnet-4-20250514")

    async def test_stream_chunks(self, config):
        def handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            assert body["stream"] is True
            sse = _sse_stream("Hello", " world", "!")
            return httpx.Response(200, content=sse.encode(), headers={"content-type": "text/event-stream"})

        provider = AnthropicProvider(config, transport=_mock_transport(handler))
        try:
            events = [event async for event in provider.stream(CompletionRequest(messages=[user("Hi")]))]
            assert [e.text for e in events if isinstance(e, TextDelta)] == ["Hello", " world", "!"]
            assert sum(isinstance(e, MessageStop) for e in events) == 1
        finally:
            await provider.close()

    async def test_stream_error_event_raises(self, config):
        def handler(request: httpx.Request) -> httpx.Response:
            sse = 'data: {"type": "error", "error": {"type": "overloaded_error"}}\n\n'
            return httpx.Response(200, content=sse.encode())

        provider = AnthropicProvider(config, transport=_mock_transport(handler))
        try:
            with pytest.raises(LLMError) as exc_info:
                async for _ in provider.stream(CompletionRequest(messages=[user("Hi")])):
                    pass
            assert exc_info.value.retryable is True
        finally:
            await provider.close()

    async def test_stream_timeout(self, config):
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.TimeoutException("read timed out")

        provider = AnthropicProvider(config, transport=_mock_transport(handler))
        try:
            with pytest.raises(LLMError) as exc_info:
                async for _ in provider.stream(CompletionRequest(messages=[user("Hi")])):
                    pass
            assert exc_info.value.code == LLMErrorCode.TIMEOUT
            assert exc_info.value.retryable is True
        finally:
            await provider.close()

    async def test_stream_connect_error(self, config):
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("connection refused")

        provider = AnthropicProvider(config, transport=_mock_transport(handler))
        try:
            with pytest.raises(LLMError) as exc_info:
                async for _ in provider.stream(CompletionRequest(messages=[user("Hi")])):
                    pass
            assert exc_info.value.code == LLMErrorCode.CONNECTION
            assert exc_info.value.retryable is True
        finally:
            await provider.close()

    async def test_stream_tool_use(self, config):
        """Tool use deltas in the SSE stream assemble into canonical tool blocks."""
        lines: list[str] = []

        start = {
            "type": "message_start",
            "message": {
                "id": "msg-test",
                "type": "message",
                "role": "assistant",
                "model": "claude-sonnet-4-20250514",
                "usage": {"input_tokens": 10, "output_tokens": 0},
            },
        }
        lines.append(f"event: message_start\ndata: {json.dumps(start)}\n\n")

        block_start = {
            "type": "content_block_start",
            "index": 0,
            "content_block": {
                "type": "tool_use",
                "id": "toolu_123",
                "name": "get_weather",
            },
        }
        lines.append(f"event: content_block_start\ndata: {json.dumps(block_start)}\n\n")

        delta1 = {
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": "input_json_delta", "partial_json": '{"loc'},
        }
        lines.append(f"event: content_block_delta\ndata: {json.dumps(delta1)}\n\n")

        delta2 = {
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": "input_json_delta", "partial_json": 'ation":"NYC"}'},
        }
        lines.append(f"event: content_block_delta\ndata: {json.dumps(delta2)}\n\n")

        block_stop = {"type": "content_block_stop", "index": 0}
        lines.append(f"event: content_block_stop\ndata: {json.dumps(block_stop)}\n\n")

        msg_delta = {
            "type": "message_delta",
            "delta": {"stop_reason": "tool_use"},
            "usage": {"output_tokens": 5},
        }
        lines.append(f"event: message_delta\ndata: {json.dumps(msg_delta)}\n\n")
        lines.append('event: message_stop\ndata: {"type": "message_stop"}\n\n')

        sse = "".join(lines)

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, content=sse.encode(), headers={"content-type": "text/event-stream"})

        provider = AnthropicProvider(config, transport=_mock_transport(handler))
        try:
            chunks = [chunk async for chunk in provider.stream(CompletionRequest(messages=[user("weather")]))]
            assert _assemble_tool_calls(chunks) == [
                ToolUseBlock(id="toolu_123", name="get_weather", input={"location": "NYC"})
            ]
            assert sum(isinstance(chunk, MessageStop) for chunk in chunks) == 1
        finally:
            await provider.close()

    async def test_stream_401(self, config):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(401, json={"error": {"message": "Unauthorized"}})

        provider = AnthropicProvider(config, transport=_mock_transport(handler))
        try:
            with pytest.raises(LLMError) as exc_info:
                async for _ in provider.stream(CompletionRequest(messages=[user("Hi")])):
                    pass
            assert exc_info.value.code == LLMErrorCode.AUTH
        finally:
            await provider.close()


class TestAnthropicResponseToolCalls:
    @pytest.fixture
    def config(self):
        return AnthropicConfig(api_key="sk-ant-test", model="claude-sonnet-4-20250514")

    async def test_complete_parses_tool_use_block(self, config):
        data = {
            "id": "msg-test",
            "type": "message",
            "role": "assistant",
            "model": "claude-sonnet-4-20250514",
            "content": [
                {
                    "type": "tool_use",
                    "id": "toolu_123",
                    "name": "get_weather",
                    "input": {"city": "NYC"},
                }
            ],
            "stop_reason": "tool_use",
            "usage": {"input_tokens": 10, "output_tokens": 5},
        }

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json=data)

        provider = AnthropicProvider(config, transport=_mock_transport(handler))
        try:
            resp = await provider.complete(CompletionRequest(messages=[user("weather")]))
            assert len(resp.message.tool_calls) == 1
            tool_call = resp.message.tool_calls[0]
            assert tool_call.id == "toolu_123"
            assert tool_call.name == "get_weather"
            assert tool_call.input == {"city": "NYC"}
        finally:
            await provider.close()


class TestAnthropicRequestShape:
    @pytest.mark.parametrize(
        ("choice", "expected"),
        [
            (None, None),
            (ToolChoice.auto(), {"type": "auto"}),
            (ToolChoice.required(), {"type": "any"}),
            (ToolChoice.none(), {"type": "none"}),
            (ToolChoice.specific("weather"), {"type": "tool", "name": "weather"}),
        ],
    )
    async def test_sends_tools_and_choice(self, choice, expected):
        seen: dict = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen.update(json.loads(request.content))
            return httpx.Response(200, json=_anthropic_response())

        provider = AnthropicProvider(AnthropicConfig(api_key="k"), transport=_mock_transport(handler))
        try:
            await provider.complete(
                CompletionRequest(
                    messages=[user("Hi")],
                    tools=[Definition(name="weather", description="Look up")],
                    tool_choice=choice,
                )
            )
        finally:
            await provider.close()
        assert seen["tools"] == [
            {"name": "weather", "description": "Look up", "input_schema": {"type": "object"}}
        ]
        assert seen.get("tool_choice") == expected

    async def test_empty_api_key_sends_no_key_header(self):
        def handler(request: httpx.Request) -> httpx.Response:
            assert "x-api-key" not in request.headers
            return httpx.Response(200, json=_anthropic_response())

        provider = AnthropicProvider(AnthropicConfig(), transport=_mock_transport(handler))
        try:
            await provider.complete(CompletionRequest(messages=[user("Hi")]))
        finally:
            await provider.close()
