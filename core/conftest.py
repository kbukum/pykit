"""Deterministic Hypothesis settings and a git-hook-free environment for every test."""

from __future__ import annotations

import os
import subprocess

from hypothesis import settings

# Under a git hook, inherited repository variables would point test git calls at the real repository.
for _name in subprocess.run(
    ["git", "rev-parse", "--local-env-vars"], capture_output=True, check=True, text=True
).stdout.split():
    os.environ.pop(_name, None)

settings.register_profile("pykit", deadline=None, derandomize=True)
settings.load_profile("pykit")
