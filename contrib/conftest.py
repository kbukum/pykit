"""Deterministic Hypothesis settings for every test in this workspace."""

from __future__ import annotations

from hypothesis import settings

settings.register_profile("pykit", deadline=None, derandomize=True)
settings.load_profile("pykit")
