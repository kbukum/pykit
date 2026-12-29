"""Property tests: untrusted Triton responses parse or fail with InferenceError."""

from __future__ import annotations

import asyncio
import json

import httpx
from hypothesis import example, given, settings
from hypothesis import strategies as st
from pykit_authz import Decision, DecisionRequest

from pykit_httpclient import HttpClient, HttpConfig
from pykit_inference import InferenceError, PredictRequest
from pykit_inference_triton.client import TritonConfig, TritonInference

_KEYS = st.sampled_from(["name", "datatype", "shape", "data", "parameters", "content_encoding"])
_JSON = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats() | st.sampled_from(["FP32", "INT64", "BYTES"]),
    lambda children: st.lists(children, max_size=3) | st.dictionaries(_KEYS, children, max_size=5),
    max_leaves=12,
)
_OUTPUTS = st.fixed_dictionaries(
    {"name": st.just("o"), "datatype": st.sampled_from(["FP32", "INT64", "BYTES"])},
    optional={"shape": _JSON, "data": _JSON, "parameters": _JSON},
)


class _AllowDecider:
    async def decide(self, request: DecisionRequest) -> Decision:
        return Decision(allowed=True, reason=request.action)


async def _predict(body: bytes) -> None:
    transport = httpx.MockTransport(lambda _request: httpx.Response(200, content=body))
    client = HttpClient(HttpConfig(base_url="http://triton.test"), transport=transport)
    adapter = TritonInference(TritonConfig(), client=client, decider=_AllowDecider())
    try:
        await adapter.predict(PredictRequest(model_name="m"))
    except InferenceError:
        pass
    finally:
        await client.close()


@settings(max_examples=75)
@given(body=_OUTPUTS.map(lambda output: json.dumps({"outputs": [output]}).encode()) | st.binary())
@example(body=b'{"outputs": [{"name": "o", "datatype": "INT64", "data": [Infinity]}]}')
def test_untrusted_predictions_raise_only_inference_error(body: bytes) -> None:
    asyncio.run(_predict(body))
