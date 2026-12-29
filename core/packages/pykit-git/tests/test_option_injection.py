"""Caller-supplied revisions, names, remotes and URLs must never be read as git options."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from pykit_errors import AppError, ErrorCode
from pykit_git import FetchOptions, PushOptions, Repo, ResetMode
from pykit_git.cli import Backend as CliBackend
from pykit_git.cli import clone as cli_clone
from pykit_git.cli import open as cli_open
from pykit_git.embedded import repo as embedded_repo

INJECTED = "--upload-pack=touch pwned"

CALLS: list[tuple[str, Callable[[CliBackend], object]]] = [
    ("rev_parse", lambda r: r.rev_parse(INJECTED)),
    ("resolve_ref", lambda r: r.resolve_ref(INJECTED)),
    ("show", lambda r: r.show("--output=pwned")),
    ("grep", lambda r: r.grep("test", "--open-files-in-pager=touch pwned")),
    ("merge", lambda r: r.merge(INJECTED)),
    ("rebase", lambda r: r.rebase("--exec=touch pwned")),
    ("cherry_pick", lambda r: r.cherry_pick(INJECTED)),
    ("reset", lambda r: r.reset("--pathspec-from-file=x", ResetMode.HARD)),
    ("checkout", lambda r: r.checkout("--orphan=x")),
    ("create_branch_name", lambda r: r.create_branch("--force", "HEAD")),
    ("create_branch_target", lambda r: r.create_branch("b", "--force")),
    ("delete_branch", lambda r: r.delete_branch("--all")),
    ("create_tag_name", lambda r: r.create_tag("--force", "HEAD", "")),
    ("create_tag_target", lambda r: r.create_tag("t", "--force", "m")),
    ("delete_tag", lambda r: r.delete_tag("--all")),
    ("fetch_remote", lambda r: r.fetch(INJECTED)),
    ("fetch_refspec", lambda r: r.fetch("origin", FetchOptions(refspecs=(INJECTED,)))),
    ("push_remote", lambda r: r.push("--receive-pack=touch pwned")),
    ("push_refspec", lambda r: r.push("origin", PushOptions(refspecs=("--delete",)))),
    ("config_get", lambda r: r.config_get("--file=/etc/hosts")),
    ("config_get_all", lambda r: r.config_get_all("--list")),
    ("config_set", lambda r: r.config_set("--global", "x")),
]


@pytest.mark.parametrize("call", [c for _, c in CALLS], ids=[n for n, _ in CALLS])
def test_cli_rejects_option_like_operands(tmp_repo: Path, call: Callable[[CliBackend], object]) -> None:
    repo = cli_open(tmp_repo)
    repo.exec("remote", "add", "origin", str(tmp_repo))

    with pytest.raises(AppError) as exc_info:
        call(repo)

    assert exc_info.value.code is ErrorCode.INVALID_INPUT
    assert not (tmp_repo / "pwned").exists()


@pytest.mark.parametrize("operand", ["", "-x", "a\0b"])
def test_cli_rejects_empty_and_nul_operands(tmp_repo: Path, operand: str) -> None:
    repo = cli_open(tmp_repo)

    with pytest.raises(AppError) as exc_info:
        repo.rev_parse(operand)

    assert exc_info.value.code is ErrorCode.INVALID_INPUT


def test_cli_config_set_accepts_dash_values(tmp_repo: Path) -> None:
    repo = cli_open(tmp_repo)

    repo.config_set("demo.offset", "-1")

    assert repo.config_get("demo.offset") == "-1"


@pytest.mark.parametrize("clone", [cli_clone, embedded_repo.clone, Repo.clone])
def test_clone_rejects_option_like_url(tmp_path: Path, clone: Callable[[str, Path], object]) -> None:
    with pytest.raises(AppError) as exc_info:
        clone("--upload-pack=touch pwned", tmp_path / "dest")

    assert exc_info.value.code is ErrorCode.INVALID_INPUT
    assert not (tmp_path / "dest").exists()


@pytest.mark.parametrize(
    "call",
    [
        lambda r: r.create_branch("-evil", "HEAD"),
        lambda r: r.create_tag("-evil", "HEAD", ""),
    ],
    ids=["branch", "tag"],
)
def test_embedded_rejects_option_like_ref_names(tmp_repo: Path, call: Callable[[Repo], object]) -> None:
    with pytest.raises(AppError) as exc_info:
        call(Repo.open(tmp_repo))

    assert exc_info.value.code is ErrorCode.INVALID_INPUT
