"""Property tests: untrusted Anthropic responses parse or fail with LLMError."""

from __future__ import annotations

import asyncio
import json

import httpx
from hypothesis import given, settings
from hypothesis import strategies as st

from pykit_llm import CompletionRequest, user
from pykit_llm.errors import LLMError
from pykit_llm_anthropic import AnthropicConfig, AnthropicProvider

_KEYS = st.sampled_from(["content", "type", "text", "tool_use", "id", "name", "input", "usage", "delta"])
_JSON = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text() | st.sampled_from(["text", "tool_use"]),
    lambda children: st.lists(children, max_size=3) | st.dictionaries(_KEYS, children, max_size=4),
    max_leaves=12,
)
_EVENTS = st.sampled_from(["content_block_start", "content_block_delta", "message_delta"])


def _provider(body: bytes) -> AnthropicProvider:
    transport = httpx.MockTransport(lambda _request: httpx.Response(200, content=body))
    return AnthropicProvider(AnthropicConfig(api_key="test"), transport=transport)


async def _complete_and_stream(body: bytes, stream_body: bytes) -> None:
    request = CompletionRequest(messages=[user("hi")])
    provider = _provider(body)
    try:
        await provider.complete(request)
    except LLMError:
        pass
    finally:
        await provider.close()

    provider = _provider(stream_body)
    try:
        async for _chunk in provider.stream(request):
            pass
    except LLMError:
        pass
    finally:
        await provider.close()


@settings(max_examples=50)
@given(body=_JSON.map(lambda value: json.dumps(value).encode()) | st.binary(), event=_EVENTS, data=_JSON)
def test_untrusted_responses_raise_only_llm_error(body: bytes, event: str, data: object) -> None:
    payload = {"type": event, "delta": data, "content_block": data, "usage": data}
    asyncio.run(_complete_and_stream(body, f"data: {json.dumps(payload)}\n\n".encode()))
