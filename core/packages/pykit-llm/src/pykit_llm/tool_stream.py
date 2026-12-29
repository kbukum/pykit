"""Turn provider tool-call fragments into canonical stream events."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from pykit_ai import JsonValue, ToolUseBlock, ToolUseDelta, ToolUseStart, ToolUseStop
from pykit_llm.errors import LLMError, LLMErrorCode


def parse_tool_input(raw: str) -> dict[str, JsonValue]:
    """Decode tool-call arguments, keeping undecodable or non-object values visible to validation."""
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return {"raw": raw}
    return value if isinstance(value, dict) else {"value": value}


def truncated_stream(provider: str) -> LLMError:
    """Error for a stream that ended before the provider signalled completion."""
    return LLMError(f"{provider} stream ended before completion", code=LLMErrorCode.STREAM, retryable=True)


@dataclass
class _Call:
    id: str
    name: str
    fragments: list[str] = field(default_factory=list)


class ToolCallAssembler:
    """Track in-flight tool calls by the provider's block index."""

    def __init__(self) -> None:
        self._calls: dict[int, _Call] = {}

    def __contains__(self, index: object) -> bool:
        return index in self._calls

    def start(self, index: int, call_id: str, name: str) -> ToolUseStart:
        self._calls[index] = _Call(call_id, name)
        return ToolUseStart(id=call_id, name=name)

    def delta(self, index: int, fragment: str) -> ToolUseDelta:
        call = self._calls[index]
        call.fragments.append(fragment)
        return ToolUseDelta(id=call.id, input_delta=fragment)

    def stop(self, index: int) -> ToolUseStop:
        call = self._calls.pop(index)
        block = ToolUseBlock(id=call.id, name=call.name, input=parse_tool_input("".join(call.fragments)))
        return ToolUseStop(id=call.id, block=block)

    def stop_all(self) -> list[ToolUseStop]:
        return [self.stop(index) for index in sorted(self._calls)]
