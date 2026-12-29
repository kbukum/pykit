"""Common hypothesis strategies for pykit test suites.

Each strategy needs the ``hypothesis`` extra and raises ``ImportError`` without it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from hypothesis.strategies import SearchStrategy


def error_codes() -> SearchStrategy[str]:
    """Generate valid error code strings."""
    from hypothesis import strategies as st

    return st.sampled_from(
        [
            "NOT_FOUND",
            "INVALID_INPUT",
            "UNAUTHORIZED",
            "FORBIDDEN",
            "INTERNAL",
            "SERVICE_UNAVAILABLE",
            "TIMEOUT",
            "CONFLICT",
        ]
    )


def non_empty_text(max_size: int = 200) -> SearchStrategy[str]:
    """Generate non-empty printable text."""
    from hypothesis import strategies as st

    return st.text(
        alphabet=st.characters(whitelist_categories=("Lu", "Ll", "Nd", "Zs", "Po")),
        min_size=1,
        max_size=max_size,
    )


def url_safe_text(max_size: int = 100) -> SearchStrategy[str]:
    """Generate URL-safe text (no spaces, no special chars)."""
    from hypothesis import strategies as st

    return st.text(
        alphabet="abcdefghijklmnopqrstuvwxyz0123456789-_",
        min_size=1,
        max_size=max_size,
    )


__all__ = ["error_codes", "non_empty_text", "url_safe_text"]
