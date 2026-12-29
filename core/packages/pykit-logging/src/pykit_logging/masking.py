"""Sensitive data masking for structured logging."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

import structlog


class Masker(Protocol):
    """Protocol for masking sensitive values in log output."""

    def mask_value(self, key: str, value: str) -> str:
        """Mask a value based on its field key and content.

        Args:
            key: The field name/key.
            value: The string value to potentially mask.

        Returns:
            The original value if no masking needed, or a masked version. A
            masker that redacts a whole field by key must also do so for an
            empty value; that is how container values under the key are redacted.
        """


_DEFAULT_FIELD_NAMES: frozenset[str] = frozenset(
    {
        "password",
        "secret",
        "token",
        "api_key",
        "apikey",
        "api-key",
        "authorization",
        "auth_token",
        "access_token",
        "refresh_token",
        "private_key",
        "ssn",
        "credit_card",
        "card_number",
        "cvv",
        "pin",
    }
)


def _mask_credit_card(match: re.Match[str]) -> str:
    """Replace credit card digits keeping only last 4."""
    digits = re.sub(r"[\s-]", "", match.group(0))
    return f"****-****-****-{digits[-4:]}"


_DEFAULT_VALUE_PATTERNS: tuple[tuple[re.Pattern[str], str | Any], ...] = (
    # JWT — must come before generic hex to avoid partial matches
    (
        re.compile(r"eyJ[a-zA-Z0-9_-]{10,}\.eyJ[a-zA-Z0-9_-]{10,}\.[a-zA-Z0-9_-]+"),
        "[JWT_REDACTED]",
    ),
    # Bearer token
    (
        re.compile(r"(?i)Bearer\s+[a-zA-Z0-9._~+/=-]+"),
        "Bearer [REDACTED]",
    ),
    # AWS access key
    (
        re.compile(r"AKIA[0-9A-Z]{16}"),
        "[AWS_KEY_REDACTED]",
    ),
    # Credit card (callable replacement to preserve last 4)
    (
        re.compile(r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}[\s-]?\d{4}\b"),
        _mask_credit_card,
    ),
    # SSN
    (
        re.compile(r"\b\d{3}-?\d{2}-?\d{4}\b"),
        "***-**-****",
    ),
    # Email
    (
        re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}"),
        "***@***.***",
    ),
    # Generic hex secret (32+ chars)
    (
        re.compile(r"\b[0-9a-fA-F]{32,}\b"),
        "[HEX_REDACTED]",
    ),
)


@dataclass(frozen=True)
class MaskingConfig:
    """Configuration for sensitive data masking.

    Attributes:
        enabled: Whether masking is active.
        field_names: Additional field names to mask (merged with defaults).
        value_patterns: Additional regex patterns to match against values.
        replacement: The string used when a field name matches a sensitive key.
    """

    enabled: bool = True
    field_names: tuple[str, ...] = ()
    value_patterns: tuple[str, ...] = ()
    replacement: str = "***REDACTED***"


class DefaultMasker:
    """Production-ready masker with common patterns for PII and secrets.

    Thread-safe: all mutable state is set during ``__init__`` and never
    modified afterwards.
    """

    def __init__(self, config: MaskingConfig | None = None) -> None:
        self._config = config or MaskingConfig()
        self._field_names: frozenset[str] = _DEFAULT_FIELD_NAMES | frozenset(
            n.lower() for n in self._config.field_names
        )
        # Build the pattern list: defaults + user-supplied patterns
        extra: list[tuple[re.Pattern[str], str]] = [
            (re.compile(p), self._config.replacement) for p in self._config.value_patterns
        ]
        self._value_patterns: tuple[tuple[re.Pattern[str], str | Any], ...] = (
            *_DEFAULT_VALUE_PATTERNS,
            *extra,
        )
        # Sensitive names assigned inside free text, e.g. reprs, URLs and tracebacks:
        # name=value, or name: "value" (the closing quote of a quoted name is allowed).
        names = "|".join(re.escape(n) for n in sorted(self._field_names, key=len, reverse=True))
        self._assignment = re.compile(
            rf"(?i)(?<![\w-])((?:{names})[\"']?\s*(?:=|:(?=\s*[\"']))\s*)"
            r"(?:(?:basic|bearer|token)\s+)?"
            r"(\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*'|[^\s,;&)}\]'\"]+)"
        )

    def mask_value(self, key: str, value: str) -> str:
        """Mask a value based on its field key and content.

        If the *key* (case-insensitive) matches a known sensitive field name the
        entire value is replaced with the configured replacement string.
        Otherwise sensitive ``name=value`` assignments are redacted and each
        registered regex pattern is applied in order.

        Args:
            key: The field name/key.
            value: The string value to potentially mask.

        Returns:
            The original value if no masking needed, or a masked version.
        """
        if not self._config.enabled:
            return value

        if key.lower() in self._field_names:
            return self._config.replacement

        result = self._assignment.sub(lambda m: m[1] + self._config.replacement, value)
        for pattern, replacement in self._value_patterns:
            result = pattern.sub(replacement, result)
        return result


_MAX_DEPTH = 16
_TRUNCATED = "[TRUNCATED]"


def _mask(masker: Masker, key: str, value: Any, depth: int) -> Any:
    """Mask *value* recursively, preserving container shape."""
    if isinstance(value, str):
        return masker.mask_value(key, value)
    if redacted := masker.mask_value(key, ""):
        return redacted
    if depth >= _MAX_DEPTH:
        return _TRUNCATED
    if isinstance(value, Mapping):
        masked: dict[Any, Any] = {}
        for raw_key, item in value.items():
            name = str(raw_key)
            safe_name = masker.mask_value("", name)
            out_key = raw_key if safe_name == name else safe_name
            while out_key in masked:
                out_key = f"{out_key}#"
            masked[out_key] = _mask(masker, name, item, depth + 1)
        return masked
    if isinstance(value, (list, tuple, set, frozenset)):
        items = [_mask(masker, key, item, depth + 1) for item in value]
        return tuple(items) if isinstance(value, tuple) else items
    hook = getattr(value, "__structlog__", None)
    if callable(hook) and not isinstance(value, type):
        return _mask(masker, key, hook(), depth + 1)
    # Renderers print other objects with repr(), so that is what must be clean.
    rendered = repr(value)
    safe = masker.mask_value(key, rendered)
    return value if safe == rendered else safe


def masking_processor(
    masker: Masker | None = None,
) -> structlog.types.Processor:
    """Create a structlog processor that masks sensitive data in all fields.

    Nested mappings and sequences are masked recursively, and ``exc_info`` is
    formatted first so tracebacks are masked too.

    Args:
        masker: Masker instance to use. Defaults to ``DefaultMasker()``.

    Returns:
        A structlog processor function.
    """
    _masker: Masker = masker or DefaultMasker()

    def _processor(
        logger: Any,
        method_name: str,
        event_dict: dict[str, Any],
    ) -> dict[str, Any]:
        if event_dict.get("exc_info"):
            structlog.processors.format_exc_info(logger, method_name, event_dict)
        for key in list(event_dict.keys()):
            event_dict[key] = _mask(_masker, key, event_dict[key], 0)
        return event_dict

    return _processor  # type: ignore[return-value]
