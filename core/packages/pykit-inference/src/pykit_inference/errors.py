"""Typed inference errors."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager


class InferenceError(RuntimeError):
    """Base class for inference adapter failures."""


@contextmanager
def malformed_response(provider: str) -> Iterator[None]:
    """Report any failure while decoding an untrusted runtime response as :class:`InferenceError`.

    Wrap only decoding code, so programming errors elsewhere keep their own type.
    """
    try:
        yield
    except (
        ArithmeticError,
        AttributeError,
        LookupError,
        RecursionError,
        TypeError,
        ValueError,
    ) as exc:
        raise InferenceError(f"{provider} returned a malformed response") from exc


class InferenceHTTPError(InferenceError):
    """Model-serving runtime returned an unsuccessful HTTP response."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(f"inference runtime returned HTTP {status_code}: {message}")
        self.status_code = status_code
        self.message = message


class InferenceAuthorizationError(InferenceError):
    """Prediction was denied by an injected authorization decider."""
