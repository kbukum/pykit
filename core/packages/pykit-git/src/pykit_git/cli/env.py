"""Process environment for git subprocesses."""

from __future__ import annotations

import functools
import os
import subprocess
from collections.abc import Mapping


@functools.cache
def _repository_variables() -> frozenset[str]:
    result = subprocess.run(
        ["git", "rev-parse", "--local-env-vars"], capture_output=True, check=True, text=True
    )
    return frozenset(result.stdout.split())


def git_env(overrides: Mapping[str, str] | None = None) -> dict[str, str]:
    """Return the process environment for git run against an explicit directory.

    Variables that point git at a repository (``GIT_DIR``, ``GIT_INDEX_FILE`` and
    the rest of ``git rev-parse --local-env-vars``) are removed, so a caller such
    as a git hook cannot redirect the operation. ``overrides`` are applied last.
    """
    blocked = _repository_variables()
    env = {name: value for name, value in os.environ.items() if name not in blocked}
    env.update(overrides or {})
    return env
