"""Validation for caller-supplied values that become git operands."""

from __future__ import annotations

from pykit_git.errors import invalid_operand


def require_operand(field: str, value: str) -> str:
    """Return ``value`` if git cannot mistake it for an option.

    Args:
        field: Name of the argument, used in the error.
        value: Revision, ref name, remote, refspec, config key or URL.

    Raises:
        AppError: If ``value`` is empty, contains NUL or starts with ``-``.
    """
    if not value or value.startswith("-") or "\0" in value:
        raise invalid_operand(field)
    return value
