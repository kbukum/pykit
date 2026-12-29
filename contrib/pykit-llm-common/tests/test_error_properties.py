"""Property tests for untrusted provider error bodies."""

from __future__ import annotations

import json

from hypothesis import example, given
from hypothesis import strategies as st

from pykit_llm_common import parse_error_response

_JSON = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats(allow_nan=False) | st.text(),
    lambda children: (
        st.lists(children)
        | st.dictionaries(st.sampled_from(["error", "type", "message", "code"]) | st.text(), children)
    ),
    max_leaves=10,
)


@given(body=st.binary() | st.text() | _JSON.map(json.dumps))
@example(body="[1]")
@example(body="5")
@example(body='{"type": "error", "error": "boom"}')
@example(body="[" * 100_000)
def test_parse_error_response_always_returns_strings(body: str | bytes) -> None:
    error = parse_error_response(body, status_code=500)
    assert error.status_code == 500
    assert isinstance(error.message, str)
    assert isinstance(error.type, str)
    assert isinstance(error.code, str)
