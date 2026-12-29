"""Extended tests for Kafka metrics and tracing middleware."""

from __future__ import annotations

import asyncio

import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from prometheus_client import REGISTRY

from pykit_messaging.types import Message
from pykit_messaging_kafka.middleware.metrics import InstrumentHandler
from pykit_messaging_kafka.middleware.tracing import (
    TracingHandler,
    extract_trace_context,
    inject_trace_context,
)


def _make_msg(topic: str = "test-topic", key: str | None = "k1", partition: int = 0) -> Message:
    return Message(key=key, value=b"hello", topic=topic, partition=partition, offset=0)


def _get_sample_value(name: str, labels: dict[str, str]) -> float | None:
    for metric in REGISTRY.collect():
        for sample in metric.samples:
            if sample.name == name and all(sample.labels.get(k) == v for k, v in labels.items()):
                return sample.value
    return None


class TestInstrumentHandlerExtended:
    async def test_messages_total_increments_on_each_call(self) -> None:
        async def handler(msg: Message) -> None:
            return None

        topic, group = "incr-test-topic", "incr-test-group"
        wrapped = InstrumentHandler(topic, group, handler)
        before = _get_sample_value("kafka_consumer_messages_total", {"topic": topic, "group": group})

        await wrapped(_make_msg())
        await wrapped(_make_msg())

        after = _get_sample_value("kafka_consumer_messages_total", {"topic": topic, "group": group})
        assert after is not None
        assert after - (before or 0.0) >= 2.0

    async def test_error_still_records_message_count(self) -> None:
        async def handler(msg: Message) -> None:
            raise RuntimeError("fail")

        topic, group = "err-msg-test-topic", "err-msg-test-group"
        wrapped = InstrumentHandler(topic, group, handler)

        with pytest.raises(RuntimeError):
            await wrapped(_make_msg())

        msg_val = _get_sample_value("kafka_consumer_messages_total", {"topic": topic, "group": group})
        err_val = _get_sample_value("kafka_consumer_errors_total", {"topic": topic, "group": group})
        assert msg_val is not None and msg_val >= 1.0
        assert err_val is not None and err_val >= 1.0

    async def test_custom_metric_prefix(self) -> None:
        async def handler(msg: Message) -> None:
            return None

        topic, group = "custom-pfx-topic", "custom-pfx-group"
        wrapped = InstrumentHandler(topic, group, handler, metric_prefix="my_broker")
        await wrapped(_make_msg())

        val = _get_sample_value("my_broker_messages_total", {"topic": topic, "group": group})
        assert val is not None and val >= 1.0
        dur = _get_sample_value(
            "my_broker_processing_duration_seconds_count", {"topic": topic, "group": group}
        )
        assert dur is not None and dur >= 1.0

    async def test_duration_recorded(self) -> None:
        async def slow_handler(msg: Message) -> None:
            await asyncio.sleep(0.05)

        topic, group = "slow-test-topic", "slow-test-group"
        await InstrumentHandler(topic, group, slow_handler)(_make_msg())

        val = _get_sample_value(
            "kafka_consumer_processing_duration_seconds_sum", {"topic": topic, "group": group}
        )
        assert val is not None and val >= 0.04

    async def test_error_re_raised(self) -> None:
        async def handler(msg: Message) -> None:
            raise ValueError("test")

        with pytest.raises(ValueError, match="test"):
            await InstrumentHandler("t", "g", handler)(_make_msg())


@pytest.fixture()
def tracer_exporter():
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    trace._TRACER_PROVIDER = None
    trace._TRACER_PROVIDER_SET_ONCE._done = False
    trace.set_tracer_provider(provider)
    yield exporter
    provider.shutdown()


class TestTracingHandlerExtended:
    async def test_kafka_partition_and_key_attributes(self, tracer_exporter) -> None:
        async def handler(msg: Message) -> None:
            return None

        await TracingHandler(handler)(_make_msg(topic="events", key="evt-1", partition=3))

        (span,) = tracer_exporter.get_finished_spans()
        attrs = dict(span.attributes or {})
        assert attrs["messaging.kafka.partition"] == 3
        assert attrs["messaging.kafka.message.key"] == "evt-1"

    async def test_non_kafka_messaging_system(self, tracer_exporter) -> None:
        async def handler(msg: Message) -> None:
            return None

        await TracingHandler(handler, messaging_system="rabbitmq")(_make_msg())

        attrs = dict(tracer_exporter.get_finished_spans()[0].attributes or {})
        assert attrs["messaging.system"] == "rabbitmq"
        assert "messaging.kafka.partition" not in attrs

    async def test_null_key_becomes_empty_string(self, tracer_exporter) -> None:
        async def handler(msg: Message) -> None:
            return None

        await TracingHandler(handler)(_make_msg(key=None))

        attrs = dict(tracer_exporter.get_finished_spans()[0].attributes or {})
        assert attrs["messaging.kafka.message.key"] == ""

    async def test_custom_tracer_name(self, tracer_exporter) -> None:
        async def handler(msg: Message) -> None:
            return None

        await TracingHandler(handler, tracer_name="my.consumer")(_make_msg())

        spans = tracer_exporter.get_finished_spans()
        assert spans[0].instrumentation_scope.name == "my.consumer"

    async def test_exception_recorded_in_span(self, tracer_exporter) -> None:
        async def handler(msg: Message) -> None:
            raise RuntimeError("process error")

        with pytest.raises(RuntimeError):
            await TracingHandler(handler)(_make_msg())

        events = tracer_exporter.get_finished_spans()[0].events
        assert any(e.name == "exception" for e in events)


class TestTraceContextExtended:
    def test_extract_returns_context(self, tracer_exporter) -> None:
        assert extract_trace_context({}) is not None
        assert extract_trace_context({"unrelated": "header"}) is not None

    def test_inject_without_active_span_adds_no_traceparent(self, tracer_exporter) -> None:
        headers: dict[str, str] = {}
        inject_trace_context(headers)
        assert "traceparent" not in headers
