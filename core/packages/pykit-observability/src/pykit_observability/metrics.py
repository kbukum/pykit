"""OpenTelemetry metrics setup and operation metrics."""

from __future__ import annotations

import threading
from dataclasses import dataclass

from opentelemetry import metrics
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource

from pykit_observability.config import MeterConfig
from pykit_observability.exporters import OtlpExporterConfig, create_metric_exporter

_setup_lock = threading.Lock()


@dataclass(slots=True)
class _MetricsState:
    meter_provider: MeterProvider | None = None


_metrics_state = _MetricsState()


def setup_metrics(config: MeterConfig) -> MeterProvider:
    """Configure and set the global OTel meter provider. Idempotent — safe to call multiple times.

    Metrics are exported over OTLP/HTTP every ``export_interval`` seconds when
    ``endpoint`` is set; without one, or when disabled, nothing is exported.
    """
    with _setup_lock:
        if _metrics_state.meter_provider is not None:
            return _metrics_state.meter_provider
        resource = Resource.create({"service.name": config.service_name})
        readers = []
        if config.enabled and config.endpoint:
            exporter = create_metric_exporter(OtlpExporterConfig(endpoint=config.endpoint))
            readers.append(
                PeriodicExportingMetricReader(exporter, export_interval_millis=config.export_interval * 1000)
            )
        provider = MeterProvider(resource=resource, metric_readers=readers)
        metrics.set_meter_provider(provider)
        _metrics_state.meter_provider = provider
        return provider


def reset_metrics() -> None:
    """Shut down the configured provider so setup can run again. For test teardown only."""
    with _setup_lock:
        provider, _metrics_state.meter_provider = _metrics_state.meter_provider, None
    if provider is not None:
        provider.shutdown()


def get_meter(name: str) -> metrics.Meter:
    """Return a named meter from the global provider."""
    return metrics.get_meter(name)


class OperationMetrics:
    """Pre-built counter and histogram instruments for request/operation tracking."""

    def __init__(self, meter: metrics.Meter, prefix: str) -> None:
        self.request_counter = meter.create_counter(
            f"{prefix}.request.total",
            description="Total requests",
        )
        self.request_duration = meter.create_histogram(
            f"{prefix}.request.duration",
            description="Request duration in seconds",
            unit="s",
        )
        self.error_counter = meter.create_counter(
            f"{prefix}.error.total",
            description="Total errors",
        )

    def record_request(self, method: str, status: str, duration: float) -> None:
        """Record a completed request with method, status, and duration."""
        self.request_counter.add(1, {"method": method, "status": status})
        self.request_duration.record(duration, {"method": method, "status": status})
        if status == "error":
            self.error_counter.add(1, {"method": method})
