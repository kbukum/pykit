"""OpenTelemetry tracing setup and helpers."""

from __future__ import annotations

import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter, SimpleSpanProcessor
from opentelemetry.sdk.trace.sampling import (
    ALWAYS_OFF,
    ALWAYS_ON,
    Sampler,
    TraceIdRatioBased,
)

from pykit_observability.config import TracerConfig
from pykit_observability.exporters import OtlpExporterConfig, create_span_exporter

_setup_lock = threading.Lock()


@dataclass(slots=True)
class _TracingState:
    tracer_provider: TracerProvider | None = None


_tracing_state = _TracingState()


def _build_provider(config: TracerConfig) -> TracerProvider:
    resource = Resource.create({"service.name": config.service_name})

    sampler: Sampler
    if not config.enabled or config.sample_rate <= 0:
        sampler = ALWAYS_OFF
    elif config.sample_rate >= 1.0:
        sampler = ALWAYS_ON
    else:
        sampler = TraceIdRatioBased(config.sample_rate)

    provider = TracerProvider(resource=resource, sampler=sampler)
    if not config.enabled:
        return provider

    if config.endpoint:
        exporter = create_span_exporter(OtlpExporterConfig(endpoint=config.endpoint))
        provider.add_span_processor(BatchSpanProcessor(exporter))
    else:
        provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))

    return provider


def setup_tracing(config: TracerConfig) -> TracerProvider:
    """Configure and set the global OTel tracer provider. Idempotent — safe to call multiple times.

    Spans are exported over OTLP/HTTP to ``endpoint``, or printed to the console
    when it is empty.
    """
    with _setup_lock:
        if _tracing_state.tracer_provider is not None:
            return _tracing_state.tracer_provider
        provider = _build_provider(config)
        trace.set_tracer_provider(provider)

        try:
            from opentelemetry.propagate import set_global_textmap
            from opentelemetry.propagators.b3 import B3MultiFormat
            from opentelemetry.propagators.composite import CompositePropagator
            from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

            set_global_textmap(
                CompositePropagator(
                    [
                        TraceContextTextMapPropagator(),
                        B3MultiFormat(),
                    ]
                )
            )
        except ImportError:
            from opentelemetry.propagate import set_global_textmap
            from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

            set_global_textmap(TraceContextTextMapPropagator())

        _tracing_state.tracer_provider = provider
        return provider


def reset_tracing() -> None:
    """Reset to NoOp provider. Intended for test teardown only."""
    with _setup_lock:
        trace.set_tracer_provider(trace.ProxyTracerProvider())
        _tracing_state.tracer_provider = None


def get_tracer(name: str) -> trace.Tracer:
    """Return a named tracer from the global provider."""
    return trace.get_tracer(name)


@asynccontextmanager
async def trace_operation(
    name: str,
    attributes: dict[str, Any] | None = None,
) -> AsyncIterator[trace.Span]:
    """Async context manager that creates and manages a span."""
    tracer = trace.get_tracer(name)
    with tracer.start_as_current_span(name, attributes=attributes) as span:
        yield span
