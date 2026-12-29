"""Git hooks export repository variables; tooling and tests must not act on that repository."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from pykit_git.cli import clone as cli_clone
from pykit_git.cli import init as cli_init
from pykit_git.cli import init_bare as cli_init_bare
from pykit_git.cli import open as cli_open
from pykit_git.testutil import RepoBuilder

ROOT = Path(__file__).parents[4]


@pytest.fixture
def sentinel(tmp_path: Path) -> Path:
    """A repository standing in for the one a hook would expose."""
    repo = tmp_path / "sentinel"
    git(tmp_path, "init", "-q", "-b", "main", str(repo))
    # Background maintenance would add lock files between snapshots.
    git(repo, "config", "maintenance.auto", "false")
    git(repo, "-c", "user.name=s", "-c", "user.email=s@s", "commit", "-q", "--allow-empty", "-m", "sentinel")
    return repo


def git(cwd: Path, *args: str) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout


def hook_env(sentinel: Path) -> dict[str, str]:
    git_dir = sentinel / ".git"
    return {"GIT_DIR": str(git_dir), "GIT_WORK_TREE": str(sentinel), "GIT_INDEX_FILE": str(git_dir / "index")}


def snapshot(repo: Path) -> dict[str, bytes]:
    git_dir = repo / ".git"
    return {str(p.relative_to(git_dir)): p.read_bytes() for p in git_dir.rglob("*") if p.is_file()}


@pytest.mark.parametrize(
    "command",
    [
        ["sh", str(ROOT / "scripts" / "without-git-env.sh"), "git", "-C", "{target}", "config", "a.b", "c"],
        ["make", "--no-print-directory", "-f", str(ROOT / "Makefile"), "-f", "-", "probe", "TARGET={target}"],
    ],
    ids=["hook-wrapper", "make"],
)
def test_tooling_clears_repository_variables(sentinel: Path, tmp_path: Path, command: list[str]) -> None:
    target = tmp_path / "target"
    git(tmp_path, "init", "-q", str(target))
    before = snapshot(sentinel)

    subprocess.run(
        [arg.format(target=target) for arg in command],
        input="probe:\n\t@git -C $(TARGET) config a.b c\n",
        cwd=ROOT,
        env=os.environ | hook_env(sentinel),
        check=True,
        capture_output=True,
        text=True,
    )

    assert snapshot(sentinel) == before
    assert git(target, "config", "a.b") == "c\n"


def test_git_backends_and_helpers_ignore_repository_variables(
    sentinel: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    commit_file: Callable[[Path, str, str, str], None],
) -> None:
    before = snapshot(sentinel)
    for name, value in hook_env(sentinel).items():
        monkeypatch.setenv(name, value)
    target = tmp_path / "target"

    repo = cli_init(target)
    repo.config_set("user.name", "Test User")
    repo.config_set("user.email", "test@test.com")
    commit_file(target, "helper.txt", "x", "from helper")
    (target / "f.txt").write_text("y")
    repo.stage("f.txt")
    repo.commit("from backend")
    cli_clone(str(target), tmp_path / "clone")
    cli_init_bare(tmp_path / "bare.git")
    with RepoBuilder(tmp_path / "built") as builder:
        builder.with_file("a", "a").with_commit("first").with_branch("dev").with_checkout("dev")

    assert snapshot(sentinel) == before
    assert git(target, "log", "--format=%s") == "from backend\nfrom helper\n"
    assert cli_open(target).root == target.resolve()


def test_test_suite_leaves_the_hook_repository_unchanged(sentinel: Path) -> None:
    before = snapshot(sentinel)
    tests = Path("packages") / "pykit-git" / "tests"

    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-n", "0", "-p", "no:cacheprovider", "--no-cov"]
        + [str(tests / name) for name in ("test_write.py", "test_manage.py")],
        cwd=ROOT / "core",
        env=os.environ | hook_env(sentinel),
        capture_output=True,
        text=True,
    )

    assert snapshot(sentinel) == before
    assert result.returncode == 0, result.stdout
