"""Skill signature verification policies."""

from __future__ import annotations

from pathlib import Path

from pykit_security.verifier import VerificationResult, Verifier

__all__ = ["DenyVerifier", "VerificationResult", "Verifier", "WarnOnlyVerifier"]


class WarnOnlyVerifier:
    """Default warn-only policy: never trust, warn instead of denying.

    It performs no cryptographic check, so every pack, signed or not, is
    ``trusted=False, warning=True``. Suitable for development. Operators SHOULD
    use ``DenyVerifier`` or a real signature verifier in production.
    """

    def verify(self, path: Path, signature: str | None) -> VerificationResult:
        if signature:
            return VerificationResult(trusted=False, reason=f"signature not verified: {path}", warning=True)
        return VerificationResult(trusted=False, reason=f"unsigned skill pack: {path}", warning=True)


class DenyVerifier:
    """Canonical operator-deny verifier: rejects every skill pack.

    Use as a safe default until a real signature verifier (e.g., Sigstore /
    cosign) adapter is wired in.
    """

    def verify(self, path: Path, signature: str | None) -> VerificationResult:
        return VerificationResult(trusted=False, reason="deny verifier: signatures rejected")
