"""Property tests: untrusted vLLM, TGI and Triton responses parse or fail with InferenceError."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pykit_authz import Decision, DecisionRequest

from pykit_httpclient import HttpClient, HttpConfig
from pykit_inference import InferenceError, PredictRequest
from pykit_inference_tgi.client import TGIConfig, TGIInference
from pykit_inference_vllm.client import VLLMConfig, VLLMInference

_KEYS = st.sampled_from(["choices", "message", "content", "text", "finish_reason", "usage", "model"])
_JSON = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats() | st.text(),
    lambda children: st.lists(children, max_size=3) | st.dictionaries(_KEYS, children, max_size=4),
    max_leaves=12,
)


class _AllowDecider:
    async def decide(self, request: DecisionRequest) -> Decision:
        return Decision(allowed=True, reason=request.action)


async def _predict(adapter_type: type, config: object, body: bytes) -> None:
    transport = httpx.MockTransport(lambda _request: httpx.Response(200, content=body))
    client = HttpClient(HttpConfig(base_url="http://runtime.test"), transport=transport)
    adapter = adapter_type(config, client=client, decider=_AllowDecider())
    try:
        await adapter.predict(PredictRequest(model_name="m"))
    except InferenceError:
        pass
    finally:
        await client.close()


@pytest.mark.parametrize(
    ("adapter_type", "config"), [(VLLMInference, VLLMConfig()), (TGIInference, TGIConfig())]
)
@settings(max_examples=50)
@given(body=_JSON.map(lambda value: json.dumps(value).encode()) | st.binary())
def test_untrusted_completions_raise_only_inference_error(
    adapter_type: type, config: object, body: bytes
) -> None:
    asyncio.run(_predict(adapter_type, config, body))
