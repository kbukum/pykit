# pykit

Async Python infrastructure library: two uv workspaces (`core/packages/`, `contrib/`), no root Python project.

## Rules that tooling does not enforce

- Pre-stable: fix root causes and redesign flawed APIs; no compatibility shims.
- Put behavior in its owning package. Higher layers are injected through lower-layer `Protocol`s; heavy SDKs belong in `contrib/`.
- Errors are typed and keep their cause. No swallowed failures or success-shaped fallbacks.
- No import-time I/O or mutable global registries. Every remote call, queue and task is bounded and can be cancelled.
- Treat network, file and model output as untrusted and decode it into the package's typed error.
- Tests prove behavior and failure paths without sleeps or real networks. Never lower a gate.
- Document current behavior; Markdown prose has no hard wraps.

Detail: [engineering reference](engineering.md) and [security checklist](security-checklist.md). Procedures: [skills](skills/README.md).

## Commands

| Purpose | Command |
| --- | --- |
| Install locked dependencies and git hooks | `make sync hooks` |
| One package (format, lint, types, tests) | `make check P=<package>` |
| Changed packages | `make test-affected` |
| Import layering | `make arch` |
| Every CI gate | `make check` |
| After a dependency change | `make lock` |

Commit, push, publish or open pull requests only when authorized.
