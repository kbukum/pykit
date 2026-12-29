"""Universal LLM types built on canonical pykit_ai messages."""

from __future__ import annotations

from dataclasses import dataclass, field

from pykit_ai import (
    AssistantMessage,
    ContentBlock,
    ContentPart,
    FileBlock,
    FinishReason,
    ImageBlock,
    Message,
    Model,
    SystemMessage,
    TextBlock,
    ToolResultBlock,
    ToolResultMessage,
    ToolUseBlock,
    Usage,
    UserMessage,
    assistant,
    system,
    text_content,
    text_of,
    tool_result_msg,
    user,
)
from pykit_llm.errors import LLMError, LLMErrorCode
from pykit_tool import Definition

ThinkingBlock = TextBlock


@dataclass(frozen=True)
class ToolChoice:
    """Tool selection policy: ``auto``, ``none``, ``required`` or ``specific``."""

    mode: str = "auto"
    function: str | None = None

    def __post_init__(self) -> None:
        if self.mode not in {"auto", "none", "required", "specific"}:
            raise _invalid_request(f"unknown tool choice mode: {self.mode!r}")
        if (self.mode == "specific") != bool(self.function):
            raise _invalid_request("a function name is required for, and only for, specific tool choice")

    @classmethod
    def auto(cls) -> ToolChoice:
        return cls(mode="auto")

    @classmethod
    def none(cls) -> ToolChoice:
        return cls(mode="none")

    @classmethod
    def required(cls) -> ToolChoice:
        return cls(mode="required")

    @classmethod
    def specific(cls, name: str) -> ToolChoice:
        return cls(mode="specific", function=name)


@dataclass
class CompletionRequest:
    """Internal LLM completion request. Consumers should use pykit_ai types at boundaries."""

    messages: list[Message]
    model: str = ""
    temperature: float = 0.7
    max_tokens: int | None = None
    stream: bool = False
    stop: list[str] | None = None
    tools: list[Definition] | None = None
    tool_choice: ToolChoice | None = None
    extra: dict[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        choice = self.tool_choice
        if choice is None or choice.mode in {"auto", "none"}:
            return
        names = {tool.name for tool in self.tools or []}
        if not names or (choice.function is not None and choice.function not in names):
            raise _invalid_request(f"tool choice {choice.mode!r} requires a matching tool")


@dataclass
class CompletionResponse:
    """Internal LLM completion response. Consumers should use pykit_ai messages at boundaries."""

    message: AssistantMessage
    model: str = ""
    usage: Usage = field(default_factory=Usage)
    stop_reason: FinishReason = FinishReason.STOP

    def has_tool_calls(self) -> bool:
        """Return True if the response contains tool call requests."""
        return self.message.has_tool_calls()

    def text(self) -> str:
        """Extract concatenated text from the assistant message."""
        return self.message.text()


def _invalid_request(message: str) -> LLMError:
    return LLMError(message, code=LLMErrorCode.INVALID_REQUEST)


__all__ = [
    "AssistantMessage",
    "CompletionRequest",
    "CompletionResponse",
    "ContentBlock",
    "ContentPart",
    "FileBlock",
    "ImageBlock",
    "Message",
    "Model",
    "SystemMessage",
    "TextBlock",
    "ThinkingBlock",
    "ToolChoice",
    "ToolResultBlock",
    "ToolResultMessage",
    "ToolUseBlock",
    "Usage",
    "UserMessage",
    "assistant",
    "system",
    "text_content",
    "text_of",
    "tool_result_msg",
    "user",
]
