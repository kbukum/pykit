"""Encryptor protocol — the contract all encryption backends implement."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

MIN_PASSPHRASE_BYTES = 15


def passphrase_bytes(key: str) -> bytes:
    """Return the passphrase bytes, rejecting passphrases too short to protect data."""
    data = key.encode()
    if len(data) < MIN_PASSPHRASE_BYTES:
        raise ValueError(f"encryption passphrase must be at least {MIN_PASSPHRASE_BYTES} bytes")
    return data


@runtime_checkable
class Encryptor(Protocol):
    """Symmetric encrypt / decrypt with string I/O."""

    def encrypt(self, plaintext: str) -> str:
        """Encrypt *plaintext* and return a base64-encoded ciphertext string."""

    def decrypt(self, ciphertext: str) -> str:
        """Decrypt a base64-encoded *ciphertext* string and return the original plaintext."""
