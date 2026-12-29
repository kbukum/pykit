"""setup_tracing and setup_metrics export to the configured endpoint."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any, ClassVar
from unittest.mock import patch

import pytest
from opentelemetry.sdk.metrics.export import MetricExporter, MetricExportResult
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult

from pykit_observability import (
    MeterConfig,
    OtlpExporterConfig,
    TracerConfig,
    create_span_exporter,
    reset_metrics,
    reset_tracing,
    setup_metrics,
    setup_tracing,
)


class _SpanRecorder(SpanExporter):
    instances: ClassVar[list[_SpanRecorder]] = []

    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = kwargs
        self.spans: list[str] = []
        self.instances.append(self)

    def export(self, spans: Any) -> SpanExportResult:
        self.spans.extend(span.name for span in spans)
        return SpanExportResult.SUCCESS

    def shutdown(self) -> None:
        pass


class _MetricRecorder(MetricExporter):
    instances: ClassVar[list[_MetricRecorder]] = []

    def __init__(self, **kwargs: Any) -> None:
        super().__init__()
        self.kwargs = kwargs
        self.exports = 0
        self.instances.append(self)

    def export(self, metrics_data: Any, timeout_millis: float = 10_000, **kwargs: Any) -> MetricExportResult:
        self.exports += 1
        return MetricExportResult.SUCCESS

    def force_flush(self, timeout_millis: float = 10_000) -> bool:
        return True

    def shutdown(self, timeout_millis: float = 30_000, **kwargs: Any) -> None:
        pass


@pytest.fixture(autouse=True)
def recorders() -> Iterator[None]:
    _SpanRecorder.instances.clear()
    _MetricRecorder.instances.clear()
    reset_tracing()
    reset_metrics()
    with (
        patch("pykit_observability.exporters.OTLPSpanExporter", _SpanRecorder),
        patch("pykit_observability.exporters.OTLPMetricExporter", _MetricRecorder),
    ):
        yield
    reset_tracing()
    reset_metrics()


def test_tracing_exports_to_the_configured_endpoint() -> None:
    provider = setup_tracing(TracerConfig(service_name="svc", endpoint="http://collector:4318"))
    provider.get_tracer("t").start_span("work").end()
    provider.shutdown()

    [exporter] = _SpanRecorder.instances
    assert exporter.kwargs["endpoint"] == "http://collector:4318/v1/traces"
    assert exporter.spans == ["work"]


def test_metrics_export_to_the_configured_endpoint() -> None:
    provider = setup_metrics(MeterConfig(service_name="svc", endpoint="http://collector:4318"))
    provider.get_meter("m").create_counter("requests").add(1)
    provider.force_flush()
    provider.shutdown()

    [exporter] = _MetricRecorder.instances
    assert exporter.kwargs["endpoint"] == "http://collector:4318/v1/metrics"
    assert exporter.exports >= 1


def test_disabled_telemetry_creates_no_exporter() -> None:
    setup_tracing(TracerConfig(service_name="svc", endpoint="http://collector:4318", enabled=False))
    setup_metrics(MeterConfig(service_name="svc", endpoint="http://collector:4318", enabled=False))

    assert _SpanRecorder.instances == []
    assert _MetricRecorder.instances == []


def test_exporter_timeout_is_in_seconds_and_explicit_paths_are_kept() -> None:
    create_span_exporter(OtlpExporterConfig(endpoint="http://collector:4318/custom", timeout=5.0))

    [exporter] = _SpanRecorder.instances
    assert exporter.kwargs == {"endpoint": "http://collector:4318/custom", "timeout": 5.0}
