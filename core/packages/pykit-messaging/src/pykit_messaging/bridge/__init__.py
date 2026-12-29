"""Provider adapters connecting pykit-messaging to the pykit provider pattern.

Once messaging components are expressed as providers (Sink, Stream),
they compose naturally with all other kit patterns that accept providers:
DAG, Worker, Pipeline, etc.

Provider bridge dependencies come with the ``pykit-messaging[bridges]`` extra.
"""

from __future__ import annotations

__all__: list[str] = []

try:
    from pykit_messaging.bridge.provider import ConsumerStream, ProducerSink

    __all__ += ["ConsumerStream", "ProducerSink"]
except ImportError:
    # Optional bridge dependencies are not installed in the base package.
    __all__.clear()
