"""Dead-letter queue middleware for message handlers."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime

from pykit_errors import AppError
from pykit_messaging.protocols import MessageProducer
from pykit_messaging.types import Message

_SENSITIVE_PARTS = (
    "authorization",
    "cookie",
    "token",
    "secret",
    "password",
    "credential",
    "api-key",
    "apikey",
)
_MAX_ERROR_CHARS = 4096
_REDACTED = "<redacted>"
_PREFIX = "x-dead-letter-"
_ORIGINAL_TOPIC = f"{_PREFIX}original-topic"
_ERROR = f"{_PREFIX}error"
_RETRY_COUNT = f"{_PREFIX}retry-count"
_TIMESTAMP = f"{_PREFIX}timestamp"


@dataclass(frozen=True)
class DeadLetterConfig:
    """Configuration for dead-letter routing."""

    suffix: str = ".dlq"


@dataclass(frozen=True)
class DeadLetterEnvelope:
    """A dead-letter message decoded for inspection or replay."""

    original_topic: str
    error: str
    retry_count: int
    timestamp: str
    key: str | None = None
    headers: dict[str, str] = field(default_factory=dict)
    payload: bytes = b""

    @classmethod
    def from_message(cls, msg: Message) -> DeadLetterEnvelope:
        """Decode a message consumed from a dead-letter topic."""
        topic = msg.headers.get(_ORIGINAL_TOPIC)
        if not topic:
            raise AppError.invalid_input("headers", "message is not a dead letter")
        retry_count = msg.headers.get(_RETRY_COUNT, "")
        return cls(
            original_topic=topic,
            error=msg.headers.get(_ERROR, ""),
            retry_count=int(retry_count) if retry_count.isdigit() else 0,
            timestamp=msg.headers.get(_TIMESTAMP, ""),
            key=msg.key,
            headers={k: v for k, v in msg.headers.items() if not k.startswith(_PREFIX)},
            payload=msg.value,
        )


class DeadLetterProducer:
    """Routes terminally failed messages to a dead-letter topic.

    The payload and key are kept verbatim so the message can be replayed; give
    dead-letter topics the same access controls as their source. Credential headers
    are dropped and error text is redacted.
    """

    def __init__(
        self,
        producer: MessageProducer,
        config: DeadLetterConfig | None = None,
    ) -> None:
        self._producer = producer
        self._config = config or DeadLetterConfig()

    async def send(self, msg: Message, error: Exception) -> None:
        """Send a failed message to the dead-letter topic."""
        retry_count = msg.headers.get("x-retry-count", "")
        headers = {
            name: value
            for name, value in msg.headers.items()
            if not (_is_sensitive(name) or _is_sensitive(value))
        }
        headers.update(
            {
                _ORIGINAL_TOPIC: msg.topic,
                _ERROR: _summarize_error(str(error)),
                _RETRY_COUNT: retry_count if retry_count.isdigit() else "0",
                _TIMESTAMP: datetime.now(UTC).isoformat(),
            }
        )
        await self._producer.send(msg.topic + self._config.suffix, msg.value, key=msg.key, headers=headers)

    async def replay(self, msg: Message) -> None:
        """Republish a dead-letter message to its original topic."""
        envelope = DeadLetterEnvelope.from_message(msg)
        await self._producer.send(
            envelope.original_topic,
            envelope.payload,
            key=envelope.key,
            headers=envelope.headers or None,
        )


def _summarize_error(value: str) -> str:
    if _is_sensitive(value):
        return _REDACTED
    if len(value) <= _MAX_ERROR_CHARS:
        return value
    return value[:_MAX_ERROR_CHARS] + "…"


def _is_sensitive(value: str) -> bool:
    lowered = value.lower()
    return any(part in lowered for part in _SENSITIVE_PARTS)
