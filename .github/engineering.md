# pykit engineering reference

Read the section the task needs. The invariants are in the [entry point](copilot-instructions.md).

## Layout and wiring

- `core/packages/pykit-<name>/` holds contracts and local or in-memory defaults; `contrib/pykit-<domain>-<name>/` holds adapters that carry an SDK.
- The import-linter contracts in `core/pyproject.toml` and `contrib/pyproject.toml` are the layer map; [`domains.toml`](../domains.toml) drives `make check-<domain>` and the generated [module index](../docs/MODULE-INDEX.md) (`scripts/generate-module-index.sh`).
- The `pykit` facade exposes core packages through its dependencies and `_SUBPACKAGES` map.

## APIs

- PEP 695 generics, `Protocol` contracts, frozen dataclasses or Pydantic models. Opaque `Any` or `object` needs a reason.
- Raise `AppError` or the package's typed subclass; map to HTTP or gRPC status only at the transport boundary.
- Configuration uses `pykit_config.BaseSettings` and is validated at construction.
- Registries and factories are passed in explicitly; adapters register through a function, never on import.
- Providers take the request/response, stream, sink or duplex shape from `pykit-provider`; long-lived resources implement the `pykit-component` lifecycle.

## Runtime behavior

- Retries have one owner (`pykit-resilience`), are bounded and jittered, and only repeat idempotent work.
- Queues, histories and concurrency have a limit and a documented overflow and drain behavior.
- Subprocesses take argv lists through `pykit-process`; SQL is parameterized; credentials travel in headers.
- Libraries log through injected or module loggers, never `print`.

## Tests

- Unit tests live beside each package; shared fakes and fixtures come from `pykit-testutil`.
- Inject clocks, seed randomness and wait on events instead of sleeping. Hypothesis runs derandomized.
- Parsers of untrusted input have property tests. Mutation testing (`make mutation P=<package>`) reports on security packages weekly and does not block.
- Coverage policy is at least 80% per package and 85% overall. `fail_under` is 85 for `core/` and 70 for `contrib/`; raise floors, never lower them.

## Dependencies and releases

- Add a dependency only when no pykit package or the standard library covers it; check maintenance, license and advisories.
- `make lock` updates lockfiles; every other target fails on a stale one. Ignored advisories are listed with a reason in the `Makefile`.
- Pin actions by commit SHA and tools to exact versions.
- Releases follow [releasing](../docs/RELEASING.md).
