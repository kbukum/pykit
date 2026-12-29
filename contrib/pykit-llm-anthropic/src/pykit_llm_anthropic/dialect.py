"""Anthropic Claude LLM provider backed by httpx."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from pykit_ai import (
    ContentBlock,
    FinishReason,
    MessageStart,
    MessageStop,
    StreamEvent,
    TextBlock,
    TextDelta,
    ToolResultBlock,
    ToolUseBlock,
    Usage,
    UsageDelta,
)
from pykit_llm.config import LLMConfig
from pykit_llm.errors import LLMError, LLMErrorCode, malformed_response
from pykit_llm.provider import ProviderBase
from pykit_llm.tool_stream import ToolCallAssembler, truncated_stream
from pykit_llm.types import (
    AssistantMessage,
    CompletionRequest,
    CompletionResponse,
    Message,
    SystemMessage,
    ToolResultMessage,
    UserMessage,
    text_of,
)
from pykit_llm_anthropic.config import AnthropicConfig

_ANTHROPIC_STOP_MAP: dict[str, FinishReason] = {
    "end_turn": FinishReason.STOP,
    "stop_sequence": FinishReason.STOP,
    "tool_use": FinishReason.TOOL_USE,
    "max_tokens": FinishReason.LENGTH,
}


class AnthropicProvider(ProviderBase):
    """Anthropic Claude chat completion provider."""

    _name = "anthropic"

    def __init__(
        self,
        config: AnthropicConfig,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        super().__init__()
        self._config = config
        self._llm_config = LLMConfig(
            base_url=config.base_url,
            api_key=config.api_key,
            model=config.model,
            timeout=config.timeout,
        )
        headers = {"anthropic-version": config.api_version, "content-type": "application/json"}
        if config.api_key:
            headers["x-api-key"] = config.api_key
        kwargs: dict[str, Any] = {
            "base_url": config.base_url,
            "timeout": config.timeout,
            "headers": headers,
        }
        if transport is not None:
            kwargs["transport"] = transport
        self._client = httpx.AsyncClient(**kwargs)

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        """Send a messages request and return a single response."""
        self._touch()
        payload = _build_payload(request, self._config)
        resp = await self._client.post("/v1/messages", json=payload)
        err = _classify_status(resp.status_code)
        if err is not None:
            raise err
        with malformed_response("Anthropic"):
            return _parse_response(resp.json())

    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamEvent]:
        """Stream canonical events via SSE."""
        self._touch()
        payload = _build_payload(request, self._config)
        payload["stream"] = True
        try:
            async with self._client.stream("POST", "/v1/messages", json=payload) as resp:
                err = _classify_status(resp.status_code)
                if err is not None:
                    raise err
                with malformed_response("Anthropic"):
                    async for event in _iter_sse(resp):
                        yield event
        except httpx.TimeoutException as exc:
            raise LLMError(str(exc), code=LLMErrorCode.TIMEOUT, retryable=True) from exc
        except httpx.ConnectError as exc:
            raise LLMError(str(exc), code=LLMErrorCode.CONNECTION, retryable=True) from exc

    async def close(self) -> None:
        """Close the underlying HTTP client."""
        await self._client.aclose()


def _build_payload(request: CompletionRequest, config: AnthropicConfig) -> dict[str, Any]:
    """Map a universal CompletionRequest to the Anthropic JSON body."""
    model = request.model or config.model
    max_tokens = request.max_tokens or config.max_tokens
    system_text = ""
    messages: list[dict[str, Any]] = []
    for message in request.messages:
        match message:
            case SystemMessage(content=content):
                system_text = content
            case _:
                messages.append(_encode_message(message))
    payload: dict[str, Any] = {
        "model": model,
        "max_tokens": max_tokens,
        "messages": messages,
    }
    if system_text:
        payload["system"] = system_text
    if request.temperature != 0.7:
        payload["temperature"] = request.temperature
    if request.stop:
        payload["stop_sequences"] = request.stop
    if request.tools:
        payload["tools"] = [
            {
                "name": tool.name,
                "description": tool.description,
                "input_schema": tool.input_schema or {"type": "object"},
            }
            for tool in request.tools
        ]
        if choice := request.tool_choice:
            if choice.mode == "specific":
                payload["tool_choice"] = {"type": "tool", "name": choice.function}
            else:
                payload["tool_choice"] = {"type": "any" if choice.mode == "required" else choice.mode}
    if request.extra:
        payload.update(request.extra)
    return payload


def _encode_message(msg: Message) -> dict[str, Any]:
    """Encode a canonical Message to the Anthropic wire format."""
    match msg:
        case UserMessage(content=blocks):
            content_parts: list[dict[str, Any]] = []
            for block in blocks:
                match block:
                    case ToolResultBlock(id=tool_use_id, content=content, is_error=is_error):
                        part: dict[str, Any] = {
                            "type": "tool_result",
                            "tool_use_id": tool_use_id,
                            "content": content,
                        }
                        if is_error:
                            part["is_error"] = True
                        content_parts.append(part)
                    case _:
                        text = text_of([block])
                        if text:
                            content_parts.append({"type": "text", "text": text})
            if len(content_parts) == 1 and content_parts[0].get("type") == "text":
                return {"role": "user", "content": content_parts[0]["text"]}
            return {"role": "user", "content": content_parts}
        case AssistantMessage(content=blocks, tool_calls=tool_calls):
            asst_parts: list[dict[str, Any]] = []
            for block in blocks:
                text = text_of([block])
                if text:
                    asst_parts.append({"type": "text", "text": text})
            for tool_call in tool_calls:
                asst_parts.append(
                    {
                        "type": "tool_use",
                        "id": tool_call.id,
                        "name": tool_call.name,
                        "input": tool_call.input,
                    }
                )
            if len(asst_parts) == 1 and asst_parts[0].get("type") == "text":
                return {"role": "assistant", "content": asst_parts[0]["text"]}
            return {"role": "assistant", "content": asst_parts}
        case ToolResultMessage(tool_use_id=tool_use_id, content=content, is_error=is_error):
            tool_msg_part: dict[str, Any] = {
                "type": "tool_result",
                "tool_use_id": tool_use_id,
                "content": content,
            }
            if is_error:
                tool_msg_part["is_error"] = True
            return {"role": "user", "content": [tool_msg_part]}
        case _:
            raise ValueError(f"Unsupported Anthropic message type: {type(msg).__name__}")


def _parse_response(data: dict[str, Any]) -> CompletionResponse:
    """Parse an Anthropic Messages API response."""
    content_blocks: list[ContentBlock] = []
    tool_calls: list[ToolUseBlock] = []
    for block in data.get("content", []):
        if block["type"] == "text":
            content_blocks.append(TextBlock(text=block["text"]))
        elif block["type"] == "tool_use":
            tool_calls.append(
                ToolUseBlock(
                    id=block.get("id", ""),
                    name=block.get("name", ""),
                    input=block.get("input", {}),
                )
            )
    usage_data = data.get("usage", {})
    usage = Usage(
        input_tokens=usage_data.get("input_tokens", 0),
        output_tokens=usage_data.get("output_tokens", 0),
    )
    stop_reason = _ANTHROPIC_STOP_MAP.get(data.get("stop_reason", "end_turn"), FinishReason.STOP)
    message = AssistantMessage(content=content_blocks, tool_calls=tool_calls, usage=usage)
    return CompletionResponse(
        message=message,
        model=data.get("model", ""),
        usage=usage,
        stop_reason=stop_reason,
    )


def _classify_status(status_code: int) -> LLMError | None:
    """Map an HTTP status code to a typed LLM error."""
    if 200 <= status_code < 300:
        return None
    if status_code in (401, 403):
        return LLMError(f"HTTP {status_code}", status_code=status_code, code=LLMErrorCode.AUTH)
    if status_code == 429:
        return LLMError("HTTP 429", status_code=429, code=LLMErrorCode.RATE_LIMIT, retryable=True)
    if 400 <= status_code < 500:
        return LLMError(f"HTTP {status_code}", status_code=status_code, code=LLMErrorCode.INVALID_REQUEST)
    if status_code >= 500:
        return LLMError(
            f"HTTP {status_code}", status_code=status_code, code=LLMErrorCode.SERVER, retryable=True
        )
    return LLMError(f"HTTP {status_code}", status_code=status_code, code=LLMErrorCode.SERVER)


async def _iter_sse(resp: httpx.Response) -> AsyncIterator[StreamEvent]:
    """Parse an SSE stream of Anthropic-style events into canonical events."""
    calls = ToolCallAssembler()
    finish_reason = FinishReason.STOP
    input_tokens = 0
    async for line in resp.aiter_lines():
        line = line.strip()
        if not line.startswith("data: "):
            continue
        try:
            data = json.loads(line[len("data: ") :])
        except json.JSONDecodeError:
            continue
        index = data.get("index", 0)
        match data.get("type", ""):
            case "message_start":
                message = data.get("message", {})
                input_tokens = message.get("usage", {}).get("input_tokens", 0)
                yield MessageStart(model=message.get("model", ""))
            case "content_block_start":
                block = data.get("content_block", {})
                if block.get("type") == "tool_use":
                    yield calls.start(index, block.get("id", ""), block.get("name", ""))
            case "content_block_delta":
                delta = data.get("delta", {})
                if delta.get("type") == "text_delta":
                    yield TextDelta(text=delta.get("text", ""))
                elif delta.get("type") == "input_json_delta" and delta.get("partial_json"):
                    yield calls.delta(index, delta["partial_json"])
            case "content_block_stop":
                if index in calls:
                    yield calls.stop(index)
            case "message_delta":
                if reason := data.get("delta", {}).get("stop_reason"):
                    finish_reason = _ANTHROPIC_STOP_MAP.get(reason, FinishReason.STOP)
                if usage_data := data.get("usage"):
                    yield UsageDelta(
                        usage=Usage(
                            input_tokens=usage_data.get("input_tokens", input_tokens),
                            output_tokens=usage_data.get("output_tokens", 0),
                        )
                    )
            case "message_stop":
                for stop in calls.stop_all():
                    yield stop
                yield MessageStop(finish_reason=finish_reason)
                return
            case "error":
                kind = str(data.get("error", {}).get("type", "unknown"))
                raise LLMError(
                    f"Anthropic stream error: {kind}",
                    code=LLMErrorCode.SERVER,
                    retryable=kind in {"overloaded_error", "api_error"},
                )
    raise truncated_stream("Anthropic")
