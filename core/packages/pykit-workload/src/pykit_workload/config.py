"""pykit_workload.config — Configuration and manager registry."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pykit_workload.manager import Manager


@dataclass
class WorkloadConfig:
    provider: str = "docker"
    enabled: bool = False
    default_labels: dict[str, str] = field(default_factory=dict)

    def validate(self) -> None:
        if not self.provider:
            raise ValueError("workload: provider is required")


class ManagerRegistry:
    """Injected registry of workload manager factories."""

    def __init__(self) -> None:
        self._factories: dict[str, Callable[..., Manager]] = {}

    def register(self, name: str, factory: Callable[..., Manager]) -> None:
        """Register a manager factory for a named provider."""
        self._factories[name] = factory

    def create(self, cfg: WorkloadConfig, provider_cfg: Any = None) -> Manager:
        """Create a manager using the factory for the configured provider."""
        cfg.validate()
        factory = self._factories.get(cfg.provider)
        if factory is None:
            raise ValueError(f"workload: unsupported provider {cfg.provider!r}")
        return factory(cfg, provider_cfg)
