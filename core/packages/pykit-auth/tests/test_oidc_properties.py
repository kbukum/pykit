"""Property tests for untrusted OIDC provider documents."""

from __future__ import annotations

import json

from hypothesis import example, given
from hypothesis import strategies as st

from pykit_auth.oidc import OIDCError, _parse_token_response, parse_discovery_document

_JSON = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats(allow_nan=False) | st.text(),
    lambda children: st.lists(children) | st.dictionaries(st.text(), children),
    max_leaves=10,
)
_DISCOVERY = st.dictionaries(
    st.sampled_from(
        [
            "issuer",
            "authorization_endpoint",
            "token_endpoint",
            "jwks_uri",
            "response_types_supported",
            "code_challenge_methods_supported",
        ]
    ),
    _JSON,
)
_TOKEN = st.fixed_dictionaries(
    {"access_token": st.text(min_size=1)},
    optional={
        "expires_in": st.integers() | st.text(alphabet="0123456789²"),
        "scope": _JSON,
        "refresh_token": _JSON,
    },
)


@given(document=st.binary() | st.text() | _DISCOVERY | _JSON.map(json.dumps))
@example(document=b"\xff")
@example(document="[" * 100_000)
def test_discovery_document_raises_only_oidc_error(document: object) -> None:
    try:
        parse_discovery_document(document)  # type: ignore[arg-type]
    except OIDCError:
        return


@given(body=st.binary() | (_TOKEN | _JSON).map(lambda value: json.dumps(value).encode()))
@example(body=b"\xff")
@example(body=b"[" * 100_000)
@example(body=b'{"access_token": "a", "expires_in": 100000000000000000000}')
@example(body='{"access_token": "a", "expires_in": "²"}'.encode())
def test_token_response_raises_only_oidc_error(body: bytes) -> None:
    try:
        result = _parse_token_response(body)
    except OIDCError:
        return
    assert result.access_token
