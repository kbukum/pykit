"""RabbitMQ consumer adapter."""

from __future__ import annotations

import asyncio
import importlib
import logging
from collections.abc import Awaitable, Mapping
from datetime import UTC, datetime
from typing import Protocol, cast

from pykit_messaging.types import Message, MessageHandler
from pykit_messaging_rabbitmq.config import RabbitMqConfig

logger = logging.getLogger(__name__)


class _RabbitRawMessage(Protocol):
    body: bytes
    routing_key: str
    correlation_id: str | None
    message_id: str | None
    headers: object | None

    async def ack(self) -> None:
        """Acknowledge the delivery."""

    async def nack(self, *, requeue: bool = True) -> None:
        """Negatively acknowledge the delivery."""

    async def reject(self, *, requeue: bool = False) -> None:
        """Reject the delivery, dead-lettering it when not requeued."""


class _Exchange(Protocol):
    async def publish(self, message: object, *, routing_key: str) -> object:
        """Publish a message to the exchange."""


class _Queue(Protocol):
    async def bind(self, exchange: _Exchange, *, routing_key: str) -> object:
        """Bind the queue to the exchange using the routing key."""

    async def consume(self, callback: object, *, no_ack: bool = False) -> str:
        """Start consuming messages and return the broker consumer tag."""

    async def cancel(self, consumer_tag: str) -> object:
        """Cancel the consumer identified by the given tag."""


class _Channel(Protocol):
    default_exchange: _Exchange

    async def set_qos(self, *, prefetch_count: int) -> object:
        """Configure channel quality-of-service limits."""

    async def declare_exchange(self, name: str, exchange_type: object, *, durable: bool) -> _Exchange:
        """Declare and return an exchange."""

    async def declare_queue(
        self,
        name: str,
        *,
        durable: bool,
        auto_delete: bool = False,
        exclusive: bool = False,
        arguments: dict[str, object] | None = None,
    ) -> _Queue:
        """Declare and return a queue."""

    async def close(self) -> object:
        """Close the channel."""


class _Connection(Protocol):
    async def channel(self, *, publisher_confirms: bool = True) -> _Channel:
        """Open and return a channel."""

    async def close(self) -> object:
        """Close the connection."""


class _AioPikaModule(Protocol):
    ExchangeType: object

    def connect_robust(self, url: str, **kwargs: object) -> Awaitable[_Connection]:
        """Create a robust connection to RabbitMQ."""


class RabbitMqConsumer:
    """RabbitMQ-backed consumer requiring the ``rabbitmq`` extra.

    Unless ``auto_ack`` is set, a failed handler moves the message to the queue's
    ``<queue><dead_letter_suffix>`` dead-letter queue, or requeues it when the suffix
    is empty. Failed messages are never dropped.
    """

    def __init__(self, config: RabbitMqConfig) -> None:
        config.validate()
        self._config = config
        self._topics = list(config.topics or config.subscriptions)
        self._aio_pika: _AioPikaModule | None = None
        self._connection: _Connection | None = None
        self._channel: _Channel | None = None
        self._exchange: _Exchange | None = None
        self._consumer_tags: list[tuple[_Queue, str]] = []
        self._closed = asyncio.Event()
        self._lock = asyncio.Lock()

    async def start(self) -> None:
        """Connect to RabbitMQ and open a consuming channel."""
        async with self._lock:
            if self._connection is not None:
                return
            aio_pika = _import_aio_pika()
            connect_kwargs: dict[str, object] = {"timeout": self._config.request_timeout_ms / 1000}
            if self._config.username:
                connect_kwargs["login"] = self._config.username
                connect_kwargs["password"] = self._config.password
            if self._config.connection_name:
                connect_kwargs["client_properties"] = {"connection_name": self._config.connection_name}
            connection = await aio_pika.connect_robust(self._config.url, **connect_kwargs)
            try:
                channel = await connection.channel(publisher_confirms=False)
                await channel.set_qos(prefetch_count=self._config.max_in_flight)
                exchange = await _resolve_exchange(aio_pika, channel, self._config)
            except BaseException:
                await connection.close()
                raise
            self._aio_pika = aio_pika
            self._connection, self._channel, self._exchange = connection, channel, exchange
            self._closed.clear()

    async def subscribe(self, topics: list[str]) -> None:
        """Set queue names/routing keys consumed by this consumer."""
        self._topics = list(topics)

    async def consume(self, handler: MessageHandler) -> None:
        """Consume configured queues until closed."""
        await self.start()
        channel = _require_channel(self._channel)
        exchange = _require_exchange(self._exchange)
        dead_letters = bool(self._config.dead_letter_suffix) and not self._config.auto_ack

        async def _handle(raw_message: object, logical_topic: str) -> None:
            message = cast("_RabbitRawMessage", raw_message)
            if self._config.auto_ack:
                await handler(_to_message(message, logical_topic))
                return
            try:
                await handler(_to_message(message, logical_topic))
            except asyncio.CancelledError:
                await message.nack(requeue=True)
                raise
            except Exception:
                logger.exception("RabbitMQ handler failed for %s", logical_topic)
                await message.reject(requeue=not dead_letters)
            else:
                await message.ack()

        for topic in self._topics:
            queue_name = self._config.queue_for(topic)
            arguments: dict[str, object] | None = None
            if dead_letters:
                dead_letter_queue = f"{queue_name}{self._config.dead_letter_suffix}"
                await channel.declare_queue(dead_letter_queue, durable=self._config.durable)
                arguments = {
                    "x-dead-letter-exchange": "",
                    "x-dead-letter-routing-key": dead_letter_queue,
                }
            queue = await channel.declare_queue(
                queue_name,
                durable=self._config.durable,
                auto_delete=self._config.auto_delete,
                exclusive=self._config.exclusive,
                arguments=arguments,
            )
            if self._config.exchange_name:
                await queue.bind(exchange, routing_key=self._config.routing_key(topic))

            async def _callback(raw_message: object, logical_topic: str = topic) -> None:
                await _handle(raw_message, logical_topic)

            self._consumer_tags.append((queue, await queue.consume(_callback, no_ack=self._config.auto_ack)))
        await self._closed.wait()

    async def close(self) -> None:
        """Cancel consumers and close the RabbitMQ connection."""
        self._closed.set()
        for queue, consumer_tag in self._consumer_tags:
            await queue.cancel(consumer_tag)
        self._consumer_tags.clear()
        if self._channel is not None:
            await self._channel.close()
            self._channel = None
        if self._connection is not None:
            await self._connection.close()
            self._connection = None
        self._exchange = None


def _import_aio_pika() -> _AioPikaModule:
    try:
        return cast("_AioPikaModule", importlib.import_module("aio_pika"))
    except ImportError as exc:
        msg = "aio-pika is required for RabbitMQ messaging; install pykit-messaging-rabbitmq"
        raise ImportError(msg) from exc


async def _resolve_exchange(aio_pika: _AioPikaModule, channel: _Channel, config: RabbitMqConfig) -> _Exchange:
    if not config.exchange_name:
        return channel.default_exchange
    exchange_type = getattr(aio_pika.ExchangeType, config.exchange_type.upper())
    return await channel.declare_exchange(config.exchange_name, exchange_type, durable=config.durable)


def _require_channel(channel: _Channel | None) -> _Channel:
    if channel is None:
        raise RuntimeError("RabbitMQ channel is not started")
    return channel


def _require_exchange(exchange: _Exchange | None) -> _Exchange:
    if exchange is None:
        raise RuntimeError("RabbitMQ exchange is not started")
    return exchange


def _to_message(raw_message: _RabbitRawMessage, logical_topic: str) -> Message:
    headers = _headers_to_dict(raw_message.headers)
    if raw_message.message_id:
        headers.setdefault("message-id", raw_message.message_id)
    return Message(
        key=raw_message.correlation_id,
        value=raw_message.body,
        topic=logical_topic,
        partition=None,
        offset=None,
        timestamp=datetime.now(UTC),
        headers=headers,
    )


def _headers_to_dict(raw_headers: object | None) -> dict[str, str]:
    if raw_headers is None or not isinstance(raw_headers, Mapping):
        return {}
    headers_map = cast("Mapping[object, object]", raw_headers)
    return {str(key): str(value) for key, value in headers_map.items()}
