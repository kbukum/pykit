"""Tests for OpenAI LLM and embedding providers."""

from __future__ import annotations

import json

import httpx
import pytest
from pykit_tool import Definition

from pykit_ai import ToolUseBlock
from pykit_embedding.provider import EmbeddingError, EmbeddingProvider
from pykit_llm import (
    CompletionRequest,
    LLMConfig,
    LLMProvider,
    MessageStop,
    StreamEvent,
    TextDelta,
    ToolChoice,
    ToolUseStop,
    user,
)
from pykit_llm.errors import LLMError, LLMErrorCode
from pykit_llm_openai import OpenAIConfig, OpenAIEmbeddingProvider, OpenAIProvider
from pykit_resilience import Policy, PolicyConfig, RetryConfig


def _mock_transport(handler):
    return httpx.MockTransport(handler)


def _assemble_tool_calls(events: list[StreamEvent]) -> list[ToolUseBlock]:
    return [event.block for event in events if isinstance(event, ToolUseStop) and event.block]


def _openai_response(
    content: str = "Hello!",
    model: str = "gpt-4",
    finish_reason: str = "stop",
) -> dict:
    return {
        "id": "chatcmpl-test",
        "object": "chat.completion",
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": finish_reason,
            }
        ],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
    }


def _sse_lines(*chunks: str, done: bool = True) -> str:
    lines: list[str] = []
    for i, c in enumerate(chunks):
        data = {
            "id": f"chatcmpl-{i}",
            "object": "chat.completion.chunk",
            "model": "gpt-4",
            "choices": [{"index": 0, "delta": {"content": c}, "finish_reason": None}],
        }
        lines.append(f"data: {json.dumps(data)}\n\n")
    if done:
        lines.append("data: [DONE]\n\n")
    return "".join(lines)


def _embedding_response(vectors: list[list[float]]) -> dict:
    return {
        "object": "list",
        "data": [{"object": "embedding", "index": i, "embedding": v} for i, v in enumerate(vectors)],
        "model": "text-embedding-3-small",
        "usage": {"prompt_tokens": 10, "total_tokens": 10},
    }


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------


class TestOpenAIConfig:
    def test_defaults(self):
        cfg = OpenAIConfig()
        assert cfg.base_url == "https://api.openai.com/v1"
        assert cfg.api_key == ""
        assert cfg.model == "gpt-4o"
        assert cfg.embedding_model == "text-embedding-3-small"
        assert cfg.embedding_dimensions == 1536
        assert cfg.timeout == 120.0

    def test_custom(self):
        cfg = OpenAIConfig(
            base_url="https://my.endpoint.com/v1",
            api_key="sk-test",
            model="gpt-4o-mini",
            embedding_model="text-embedding-ada-002",
            embedding_dimensions=768,
            timeout=30.0,
        )
        assert cfg.base_url == "https://my.endpoint.com/v1"
        assert cfg.api_key == "sk-test"
        assert cfg.model == "gpt-4o-mini"
        assert cfg.embedding_model == "text-embedding-ada-002"
        assert cfg.embedding_dimensions == 768
        assert cfg.timeout == 30.0


# ---------------------------------------------------------------------------
# LLM Provider
# ---------------------------------------------------------------------------


class TestOpenAIProviderProtocol:
    def test_implements_llm_provider(self):
        cfg = LLMConfig(api_key="test")
        provider = OpenAIProvider(cfg)
        assert isinstance(provider, LLMProvider)

    def test_accepts_openai_config(self):
        cfg = OpenAIConfig(api_key="test", model="gpt-4o")
        provider = OpenAIProvider(cfg)
        assert isinstance(provider, LLMProvider)


class TestOpenAIComplete:
    @pytest.fixture
    def config(self):
        return LLMConfig(api_key="sk-test", model="gpt-4")

    async def test_complete_success(self, config):
        def handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            assert body["model"] == "gpt-4"
            assert body["messages"][0]["role"] == "user"
            assert body["stream"] is False
            return httpx.Response(200, json=_openai_response())

        provider = OpenAIProvider(config, transport=_mock_transport(handler))
        try:
            req = CompletionRequest(messages=[user("Hi")])
            resp = await provider.complete(req)
            assert resp.text() == "Hello!"
            assert resp.model == "gpt-4"
            assert resp.usage.input_tokens == 10
            assert resp.stop_reason == "stop"
        finally:
            await provider.close()

    async def test_complete_sends_auth_header(self, config):
        def handler(request: httpx.Request) -> httpx.Response:
            assert request.headers["authorization"] == "Bearer sk-test"
            return httpx.Response(200, json=_openai_response())

        provider = OpenAIProvider(config, transport=_mock_transport(handler))
        try:
            await provider.complete(CompletionRequest(messages=[user("Hi")]))
        finally:
            await provider.close()

    async def test_complete_401(self, config):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(401, json={"error": {"message": "Unauthorized"}})

        provider = OpenAIProvider(config, transport=_mock_transport(handler))
        try:
            with pytest.raises(LLMError) as exc_info:
                await provider.complete(CompletionRequest(messages=[user("Hi")]))
            assert exc_info.value.code == LLMErrorCode.AUTH
        finally:
            await provider.close()

    async def test_complete_429(self, config):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(429, json={"error": {"message": "Rate limited"}})

        provider = OpenAIProvider(config, transport=_mock_transport(handler))
        try:
            with pytest.raises(LLMError) as exc_info:
                await provider.complete(CompletionRequest(messages=[user("Hi")]))
            assert exc_info.value.code == LLMErrorCode.RATE_LIMIT
            assert exc_info.value.retryable is True
        finally:
            await provider.close()


class TestOpenAIStream:
    @pytest.fixture
    def config(self):
        return LLMConfig(api_key="sk-test", model="gpt-4")

    async def test_stream_chunks(self, config):
        def handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            assert body["stream"] is True
            sse = _sse_lines("Hello", " world", "!")
            return httpx.Response(200, content=sse.encode(), headers={"content-type": "text/event-stream"})

        provider = OpenAIProvider(config, transport=_mock_transport(handler))
        try:
            events = [event async for event in provider.stream(CompletionRequest(messages=[user("Hi")]))]
            assert [e.text for e in events if isinstance(e, TextDelta)] == ["Hello", " world", "!"]
            assert isinstance(events[-1], MessageStop)
        finally:
            await provider.close()

    async def test_stream_truncated_raises(self, config):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, content=_sse_lines("Hel", done=False).encode())

        provider = OpenAIProvider(config, transport=_mock_transport(handler))
        try:
            with pytest.raises(LLMError) as exc_info:
                async for _ in provider.stream(CompletionRequest(messages=[user("Hi")])):
                    pass
            assert exc_info.value.code == LLMErrorCode.STREAM
        finally:
            await provider.close()

    async def test_stream_timeout(self, config):
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.TimeoutException("read timed out")

        provider = OpenAIProvider(config, transport=_mock_transport(handler))
        try:
            with pytest.raises(LLMError) as exc_info:
                async for _ in provider.stream(CompletionRequest(messages=[user("Hi")])):
                    pass
            assert exc_info.value.code == LLMErrorCode.TIMEOUT
            assert exc_info.value.retryable is True
        finally:
            await provider.close()


class TestOpenAIStreamToolCalls:
    @pytest.fixture
    def config(self):
        return LLMConfig(api_key="sk-test", model="gpt-4")

    async def test_stream_tool_calls(self, config):
        """Tool call deltas in the SSE stream assemble into canonical tool blocks."""
        chunks_data: list[dict] = [
            {
                "id": "chatcmpl-0",
                "object": "chat.completion.chunk",
                "model": "gpt-4",
                "choices": [
                    {
                        "index": 0,
                        "delta": {
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "id": "call_abc",
                                    "function": {
                                        "name": "get_weather",
                                        "arguments": '{"loc',
                                    },
                                }
                            ]
                        },
                        "finish_reason": None,
                    }
                ],
            },
            {
                "id": "chatcmpl-1",
                "object": "chat.completion.chunk",
                "model": "gpt-4",
                "choices": [
                    {
                        "index": 0,
                        "delta": {
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "id": "",
                                    "function": {
                                        "name": "",
                                        "arguments": 'ation":"NYC"}',
                                    },
                                }
                            ]
                        },
                        "finish_reason": None,
                    }
                ],
            },
        ]
        sse = ""
        for data in chunks_data:
            sse += f"data: {json.dumps(data)}\n\n"
        sse += "data: [DONE]\n\n"

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, content=sse.encode(), headers={"content-type": "text/event-stream"})

        provider = OpenAIProvider(config, transport=_mock_transport(handler))
        try:
            chunks = [chunk async for chunk in provider.stream(CompletionRequest(messages=[user("weather")]))]
            assert _assemble_tool_calls(chunks) == [
                ToolUseBlock(id="call_abc", name="get_weather", input={"location": "NYC"})
            ]
            assert sum(isinstance(chunk, MessageStop) for chunk in chunks) == 1
        finally:
            await provider.close()


class TestOpenAIWithUnifiedConfig:
    async def test_complete_with_openai_config(self):
        cfg = OpenAIConfig(api_key="sk-unified", model="gpt-4o")

        def handler(request: httpx.Request) -> httpx.Response:
            assert request.headers["authorization"] == "Bearer sk-unified"
            body = json.loads(request.content)
            assert body["model"] == "gpt-4o"
            return httpx.Response(200, json=_openai_response(model="gpt-4o"))

        provider = OpenAIProvider(cfg, transport=_mock_transport(handler))
        try:
            resp = await provider.complete(CompletionRequest(messages=[user("Hi")]))
            assert resp.model == "gpt-4o"
        finally:
            await provider.close()


# ---------------------------------------------------------------------------
# Embedding Provider
# ---------------------------------------------------------------------------


class TestOpenAIEmbeddingProvider:
    @pytest.fixture
    def config(self) -> OpenAIConfig:
        return OpenAIConfig(
            api_key="sk-test",
            embedding_model="text-embedding-3-small",
            embedding_dimensions=3,
        )

    async def test_embed_single(self, config: OpenAIConfig) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            assert body["model"] == "text-embedding-3-small"
            assert body["input"] == ["hello"]
            return httpx.Response(200, json=_embedding_response([[0.1, 0.2, 0.3]]))

        from pykit_ai import Model
        from pykit_embedding import EmbedRequest, Text
        from pykit_httpclient import AuthConfig, HttpClient, HttpConfig

        http_config = HttpConfig(
            name="test-embedding",
            base_url="https://api.openai.com/v1",
            timeout=30.0,
            auth=AuthConfig(type="bearer", token="sk-test"),
        )
        client = HttpClient(http_config, transport=_mock_transport(handler))
        provider = OpenAIEmbeddingProvider(config, client=client)
        try:
            result = await provider.embed(
                EmbedRequest(model=Model(name="text-embedding-3-small"), inputs=[Text(text="hello")])
            )
            assert len(result.embeddings) == 1
            assert result.embeddings[0].vector == [0.1, 0.2, 0.3]
            assert result.usage.input_tokens == 10
        finally:
            await provider.close()

    async def test_embed_batch(self, config: OpenAIConfig) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            assert len(body["input"]) == 2
            return httpx.Response(
                200,
                json=_embedding_response([[0.1, 0.2, 0.3], [0.4, 0.5, 0.6]]),
            )

        from pykit_ai import Model
        from pykit_embedding import EmbedRequest, Text
        from pykit_httpclient import AuthConfig, HttpClient, HttpConfig

        http_config = HttpConfig(
            name="test-embedding",
            base_url="https://api.openai.com/v1",
            timeout=30.0,
            auth=AuthConfig(type="bearer", token="sk-test"),
        )
        client = HttpClient(http_config, transport=_mock_transport(handler))
        provider = OpenAIEmbeddingProvider(config, client=client)
        try:
            result = await provider.embed(
                EmbedRequest(
                    model=Model(name="text-embedding-3-small"),
                    inputs=[Text(text="hello"), Text(text="world")],
                )
            )
            assert len(result.embeddings) == 2
        finally:
            await provider.close()

    async def test_embed_empty(self, config: OpenAIConfig) -> None:
        from pykit_ai import Model
        from pykit_embedding import EmbedRequest

        provider = OpenAIEmbeddingProvider(config)
        try:
            result = await provider.embed(EmbedRequest(model=Model(name="text-embedding-3-small"), inputs=[]))
            assert result.embeddings == []
        finally:
            await provider.close()

    async def test_api_error(self, config: OpenAIConfig) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(500, text="Internal Server Error")

        from pykit_ai import Model
        from pykit_embedding import EmbedRequest, Text
        from pykit_httpclient import AuthConfig, HttpClient, HttpConfig

        http_config = HttpConfig(
            name="test-embedding",
            base_url="https://api.openai.com/v1",
            timeout=30.0,
            auth=AuthConfig(type="bearer", token="sk-test"),
        )
        client = HttpClient(http_config, transport=_mock_transport(handler))
        provider = OpenAIEmbeddingProvider(config, client=client)
        try:
            with pytest.raises(EmbeddingError) as exc_info:
                await provider.embed(
                    EmbedRequest(model=Model(name="text-embedding-3-small"), inputs=[Text(text="hello")])
                )
            assert exc_info.value.retryable is True
        finally:
            await provider.close()

    async def test_auth_error(self, config: OpenAIConfig) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(401, text="Unauthorized")

        from pykit_ai import Model
        from pykit_embedding import EmbedRequest, Text
        from pykit_httpclient import AuthConfig, HttpClient, HttpConfig

        http_config = HttpConfig(
            name="test-embedding",
            base_url="https://api.openai.com/v1",
            timeout=30.0,
            auth=AuthConfig(type="bearer", token="sk-test"),
        )
        client = HttpClient(http_config, transport=_mock_transport(handler))
        provider = OpenAIEmbeddingProvider(config, client=client)
        try:
            with pytest.raises(EmbeddingError) as exc_info:
                await provider.embed(
                    EmbedRequest(model=Model(name="text-embedding-3-small"), inputs=[Text(text="hello")])
                )
            assert exc_info.value.retryable is False
        finally:
            await provider.close()

    async def test_embed_uses_resilience_policy(self, config: OpenAIConfig) -> None:
        attempts = 0

        def handler(_request: httpx.Request) -> httpx.Response:
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                return httpx.Response(500, text="try again")
            return httpx.Response(200, json=_embedding_response([[0.1, 0.2, 0.3]]))

        from pykit_ai import Model
        from pykit_embedding import EmbedRequest, Text
        from pykit_httpclient import AuthConfig, HttpClient, HttpConfig

        http_config = HttpConfig(
            name="test-embedding",
            base_url="https://api.openai.com/v1",
            timeout=30.0,
            auth=AuthConfig(type="bearer", token="sk-test"),
        )
        client = HttpClient(http_config, transport=_mock_transport(handler))
        policy = Policy(PolicyConfig(retry=RetryConfig(max_attempts=2, initial_backoff=0.001)))
        provider = OpenAIEmbeddingProvider(config, client=client, policy=policy)
        try:
            result = await provider.embed(
                EmbedRequest(model=Model(name="text-embedding-3-small"), inputs=[Text(text="hello")])
            )
            assert len(result.embeddings) == 1
            assert attempts == 2
        finally:
            await provider.close()

    def test_implements_protocol(self, config: OpenAIConfig) -> None:
        provider = OpenAIEmbeddingProvider(config)
        assert isinstance(provider, EmbeddingProvider)


class TestOpenAIResponseToolCalls:
    @pytest.fixture
    def config(self):
        return LLMConfig(api_key="sk-test", model="gpt-4")

    async def test_complete_parses_tool_use_block_single(self, config):
        data = {
            "id": "chatcmpl-test",
            "object": "chat.completion",
            "model": "gpt-4",
            "choices": [
                {
                    "index": 0,
                    "message": {
                        "role": "assistant",
                        "tool_calls": [
                            {
                                "id": "call_1",
                                "type": "function",
                                "function": {
                                    "name": "get_weather",
                                    "arguments": '{"city":"NYC","units":"metric"}',
                                },
                            }
                        ],
                    },
                    "finish_reason": "tool_calls",
                }
            ],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        }

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json=data)

        provider = OpenAIProvider(config, transport=_mock_transport(handler))
        try:
            resp = await provider.complete(CompletionRequest(messages=[user("weather")]))
            assert len(resp.message.tool_calls) == 1
            tool_call = resp.message.tool_calls[0]
            assert tool_call.id == "call_1"
            assert tool_call.name == "get_weather"
            assert tool_call.input["city"] == "NYC"
            assert tool_call.input["units"] == "metric"
        finally:
            await provider.close()

    async def test_complete_parses_tool_use_block_empty_args(self, config):
        data = {
            "id": "chatcmpl-test",
            "object": "chat.completion",
            "model": "gpt-4",
            "choices": [
                {
                    "index": 0,
                    "message": {
                        "role": "assistant",
                        "tool_calls": [
                            {
                                "id": "c2",
                                "type": "function",
                                "function": {"name": "ping", "arguments": "{}"},
                            }
                        ],
                    },
                    "finish_reason": "tool_calls",
                }
            ],
            "usage": {},
        }

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json=data)

        provider = OpenAIProvider(config, transport=_mock_transport(handler))
        try:
            resp = await provider.complete(CompletionRequest(messages=[user("ping")]))
            assert resp.message.tool_calls[0].input == {}
        finally:
            await provider.close()


class TestOpenAIRequestShape:
    async def _payload(self, request: CompletionRequest) -> dict:
        seen: dict = {}

        def handler(http_request: httpx.Request) -> httpx.Response:
            seen.update(json.loads(http_request.content))
            return httpx.Response(200, json=_openai_response())

        provider = OpenAIProvider(LLMConfig(api_key="k", model="m"), transport=_mock_transport(handler))
        try:
            await provider.complete(request)
        finally:
            await provider.close()
        return seen

    async def test_sends_tools_and_choice(self):
        schema = {"type": "object", "properties": {"city": {"type": "string"}}}
        payload = await self._payload(
            CompletionRequest(
                messages=[user("Hi")],
                tools=[Definition(name="weather", description="Look up", input_schema=schema)],
                tool_choice=ToolChoice.specific("weather"),
            )
        )
        assert payload["tools"] == [
            {
                "type": "function",
                "function": {"name": "weather", "description": "Look up", "parameters": schema},
            }
        ]
        assert payload["tool_choice"] == {"type": "function", "function": {"name": "weather"}}

    async def test_omits_tools_when_none(self):
        payload = await self._payload(CompletionRequest(messages=[user("Hi")]))
        assert "tools" not in payload
        assert "tool_choice" not in payload

    async def test_tool_choice_without_tools_rejected(self):
        with pytest.raises(LLMError) as exc_info:
            await self._payload(CompletionRequest(messages=[user("Hi")], tool_choice=ToolChoice.required()))
        assert exc_info.value.code == LLMErrorCode.INVALID_REQUEST

    async def test_empty_api_key_sends_no_authorization(self):
        def handler(request: httpx.Request) -> httpx.Response:
            assert "authorization" not in request.headers
            return httpx.Response(200, json=_openai_response())

        provider = OpenAIProvider(LLMConfig(model="m"), transport=_mock_transport(handler))
        try:
            await provider.complete(CompletionRequest(messages=[user("Hi")]))
        finally:
            await provider.close()
