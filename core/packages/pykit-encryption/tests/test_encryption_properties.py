"""Property tests for untrusted ciphertext."""

from __future__ import annotations

import base64

import pytest
from cryptography.exceptions import InvalidTag
from hypothesis import given, settings
from hypothesis import strategies as st

from pykit_encryption import AESGCMEncryptor, ChaCha20Encryptor, Encryptor

# Each attempt runs the full key derivation, so keep the example count small.
_EXAMPLES = settings(max_examples=15)
_KEY = "property-passphrase"


@pytest.mark.parametrize("encryptor_type", [AESGCMEncryptor, ChaCha20Encryptor])
@_EXAMPLES
@given(ciphertext=st.text(max_size=80) | st.binary(max_size=80).map(lambda b: base64.b64encode(b).decode()))
def test_arbitrary_ciphertext_is_rejected(encryptor_type: type, ciphertext: str) -> None:
    encryptor: Encryptor = encryptor_type(_KEY)
    with pytest.raises((ValueError, InvalidTag)):
        encryptor.decrypt(ciphertext)


@pytest.mark.parametrize("encryptor_type", [AESGCMEncryptor, ChaCha20Encryptor])
@_EXAMPLES
@given(plaintext=st.text(max_size=40), position=st.integers(min_value=0), flip=st.integers(1, 255))
def test_any_tampered_byte_is_rejected(
    encryptor_type: type, plaintext: str, position: int, flip: int
) -> None:
    encryptor: Encryptor = encryptor_type(_KEY)
    data = bytearray(base64.b64decode(encryptor.encrypt(plaintext)))
    data[position % len(data)] ^= flip
    with pytest.raises(InvalidTag):
        encryptor.decrypt(base64.b64encode(bytes(data)).decode())
