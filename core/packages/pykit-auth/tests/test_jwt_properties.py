"""Property-based JWT safety tests."""

from __future__ import annotations

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from hypothesis import given, settings
from hypothesis import strategies as st

from pykit_auth import JWTConfig, JWTService
from pykit_errors import InvalidInputError

private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
private_pem = private_key.private_bytes(
    encoding=serialization.Encoding.PEM,
    format=serialization.PrivateFormat.PKCS8,
    encryption_algorithm=serialization.NoEncryption(),
).decode("utf-8")
public_pem = (
    private_key.public_key()
    .public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    .decode("utf-8")
)
service = JWTService(
    JWTConfig(
        issuer="pykit-tests",
        audience="pykit-clients",
        private_key=private_pem,
        public_key=public_pem,
    )
)


@given(
    sub=st.text(
        min_size=1,
        max_size=50,
        alphabet=st.characters(whitelist_categories=("Lu", "Ll", "Nd"), whitelist_characters="-_@."),
    ),
    role=st.sampled_from(["admin", "user", "viewer"]),
)
@settings(max_examples=25)
def test_jwt_roundtrip(sub: str, role: str) -> None:
    token = service.generate({"sub": sub, "role": role})
    claims = service.validate(token)
    assert claims["sub"] == sub
    assert claims["role"] == role


_SEGMENT = st.text(alphabet="eyJhbGciOiJSUzI1NiJ9-_=. ", max_size=40) | st.text(max_size=10)


@given(token=st.text(max_size=100) | st.builds("{}.{}.{}".format, _SEGMENT, _SEGMENT, _SEGMENT))
@settings(max_examples=100)
def test_untrusted_tokens_raise_only_invalid_input(token: str) -> None:
    for decode in (service.decode_unverified, service.validate):
        try:
            decode(token)
        except InvalidInputError:
            pass
