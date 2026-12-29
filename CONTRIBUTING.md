# Contributing to pykit

## Setup

Requires [uv](https://docs.astral.sh/uv/), GNU Make and Git.

```sh
git clone https://github.com/<your-username>/pykit.git
cd pykit
make sync hooks   # install locked dependencies and git hooks
make check        # every CI gate
```

## Layout

`core/` and `contrib/` are separate uv workspaces with their own lockfiles; the repository root is not a Python project. Core packages live in `core/packages/pykit-<name>/`, adapters for external systems in `contrib/pykit-<domain>-<name>/`. Each has `pyproject.toml`, `src/` and `tests/`.

## Commands

Run `make help` for the full list. `P=<package>` scopes to one package, `W=core|contrib|both` to a workspace and `T=<pattern>` filters tests.

| Task | Command |
| --- | --- |
| One package: format, lint, types, tests | `make check P=pykit-auth` |
| Matching tests only | `make test P=pykit-auth T=jwt` |
| Changed packages | `make test-affected` |
| Apply formatting and fixes | `make fmt` |
| Import layering | `make arch` |
| Hygiene, secrets, Markdown, links, workflows | `make repo-check` |
| Vulnerabilities, licenses, SAST | `make audit` |
| Update a lockfile after a dependency change | `make lock` |
| Everything CI runs | `make check` |

Git hooks run fast checks and a secret scan on commit, and types, import contracts and tests on push.

## Changes

- Follow the [engineering reference](.github/engineering.md) and the [security checklist](.github/security-checklist.md).
- Add behavior tests, including failure paths. Coverage floors are `fail_under` in each workspace `pyproject.toml`; the policy is at least 80% per package.
- Mark tests that need an external service `@pytest.mark.integration`.
- To add a package or adapter, follow the [new-package](.github/skills/new-package/SKILL.md) or [new-backend](.github/skills/new-backend/SKILL.md) procedure.
- Note user-facing changes under `[Unreleased]` in [CHANGELOG.md](CHANGELOG.md).

## Pull requests

1. Branch from `main`.
2. Use [Conventional Commits](https://www.conventionalcommits.org/) such as `fix(auth): reject expired tokens`.
3. Run `make check`, then open a pull request against `main` and fill in the template. `CI Status` must pass.

Discuss changes that add or remove packages, layers or public contracts in an issue first. Report vulnerabilities as described in [SECURITY.md](SECURITY.md), never in a public issue.
