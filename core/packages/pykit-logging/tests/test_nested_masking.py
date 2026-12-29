"""Secrets are masked at any depth and inside formatted tracebacks."""

from __future__ import annotations

import io
import json
from dataclasses import dataclass
from typing import Any

import structlog

from pykit_logging.masking import masking_processor
from pykit_logging.setup import setup_logging


def _capture_json(buf: io.StringIO) -> None:
    setup_logging(level="DEBUG", log_format="json", service_name="test-nested")
    config = structlog.get_config()
    structlog.configure(
        processors=list(config["processors"]),
        wrapper_class=config["wrapper_class"],
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(file=buf),
        cache_logger_on_first_use=False,
    )


def test_masks_nested_containers_and_keeps_their_shape() -> None:
    event: dict[str, Any] = {
        "event": "request",
        "body": {"user": {"password": "hunter2", "id": 7}, "tokens": [{"api_key": 123456}]},
        "secret": {"nested": "value"},
        "tags": ("ok", "alice@example.com"),
        "alice@example.com": "key",
    }

    result = masking_processor()(None, "info", event)

    assert result["body"]["user"] == {"password": "***REDACTED***", "id": 7}
    assert result["body"]["tokens"] == [{"api_key": "***REDACTED***"}]
    assert result["secret"] == "***REDACTED***"
    assert result["tags"] == ("ok", "***@***.***")


def test_self_referencing_container_is_bounded() -> None:
    loop: list[Any] = []
    loop.append(loop)

    result = masking_processor()(None, "info", {"event": "x", "loop": loop})

    assert "[TRUNCATED]" in str(result["loop"])


@dataclass
class _Credentials:
    password: str


def test_masks_secrets_in_object_reprs_and_assignments() -> None:
    event: dict[str, Any] = {
        "event": "connect postgres://u@h/db?password=hunter2",
        "creds": _Credentials("s3cr3t"),
        "payload": '{"token": "abc123"}',
    }

    result = masking_processor()(None, "info", event)

    rendered = str(result)
    assert not any(secret in rendered for secret in ("hunter2", "s3cr3t", "abc123"))


def test_traceback_is_formatted_before_masking() -> None:
    buf = io.StringIO()
    _capture_json(buf)

    try:
        raise ValueError("login failed for alice@example.com with password='hunter2'")
    except ValueError:
        structlog.get_logger("t").error("failed", context={"authorization": "raw-value"}, exc_info=True)

    output = json.loads(buf.getvalue())
    assert "ValueError" in output["exception"]
    assert "hunter2" not in buf.getvalue()
    assert "alice@example.com" not in buf.getvalue()
    assert output["context"] == {"authorization": "***REDACTED***"}
