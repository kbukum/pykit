"""Property tests: untrusted OpenAI responses parse or fail with a typed error."""

from __future__ import annotations

import asyncio
import json

import httpx
from hypothesis import given, settings
from hypothesis import strategies as st

from pykit_ai import Model, Provider
from pykit_embedding import EmbeddingError, EmbedRequest, Text
from pykit_httpclient import HttpClient, HttpConfig
from pykit_llm import CompletionRequest, user
from pykit_llm.errors import LLMError
from pykit_llm_openai import OpenAIConfig, OpenAIEmbeddingProvider, OpenAIProvider

_KEYS = st.sampled_from(
    [
        "choices",
        "message",
        "delta",
        "content",
        "tool_calls",
        "function",
        "arguments",
        "usage",
        "data",
        "index",
    ]
)
_JSON = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(),
    lambda children: (
        st.lists(children, max_size=3) | st.dictionaries(_KEYS | st.just("embedding"), children, max_size=4)
    ),
    max_leaves=12,
)


async def _exercise(body: bytes) -> None:
    def transport(payload: bytes) -> httpx.MockTransport:
        return httpx.MockTransport(lambda _request: httpx.Response(200, content=payload))

    request = CompletionRequest(messages=[user("hi")])
    config = OpenAIConfig(api_key="test")

    provider = OpenAIProvider(config, transport=transport(body))
    try:
        await provider.complete(request)
    except LLMError:
        pass
    finally:
        await provider.close()

    provider = OpenAIProvider(config, transport=transport(b"data: " + body + b"\n\n"))
    try:
        async for _chunk in provider.stream(request):
            pass
    except LLMError:
        pass
    finally:
        await provider.close()

    client = HttpClient(HttpConfig(base_url="http://openai.test"), transport=transport(body))
    embeddings = OpenAIEmbeddingProvider(config, client=client)
    try:
        await embeddings.embed(
            EmbedRequest(model=Model(name="m", provider=Provider.OPENAI), inputs=[Text(text="x")])
        )
    except EmbeddingError:
        pass
    finally:
        await client.close()


@settings(max_examples=50)
@given(body=_JSON.map(lambda value: json.dumps(value).encode()) | st.binary())
def test_untrusted_responses_raise_only_typed_errors(body: bytes) -> None:
    asyncio.run(_exercise(body))
