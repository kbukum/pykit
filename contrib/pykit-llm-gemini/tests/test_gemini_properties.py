"""Property tests: untrusted Gemini responses parse or fail with LLMError."""

from __future__ import annotations

import asyncio
import json

import httpx
from hypothesis import given, settings
from hypothesis import strategies as st

from pykit_llm import CompletionRequest, user
from pykit_llm.errors import LLMError
from pykit_llm_gemini import GeminiConfig, GeminiProvider

_KEYS = st.sampled_from(
    ["candidates", "content", "parts", "text", "functionCall", "name", "args", "usageMetadata"]
)
_JSON = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(),
    lambda children: st.lists(children, max_size=3) | st.dictionaries(_KEYS, children, max_size=4),
    max_leaves=12,
)


def _provider(body: bytes) -> GeminiProvider:
    transport = httpx.MockTransport(lambda _request: httpx.Response(200, content=body))
    return GeminiProvider(GeminiConfig(api_key="test"), transport=transport)


async def _complete_and_stream(body: bytes) -> None:
    request = CompletionRequest(messages=[user("hi")])
    provider = _provider(body)
    try:
        await provider.complete(request)
    except LLMError:
        pass
    finally:
        await provider.close()

    provider = _provider(b"data: " + body + b"\n\n")
    try:
        async for _chunk in provider.stream(request):
            pass
    except LLMError:
        pass
    finally:
        await provider.close()


@settings(max_examples=50)
@given(body=_JSON.map(lambda value: json.dumps(value).encode()) | st.binary())
def test_untrusted_responses_raise_only_llm_error(body: bytes) -> None:
    asyncio.run(_complete_and_stream(body))
