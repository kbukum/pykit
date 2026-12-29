# Architecture

pykit is two uv workspaces, `core/` and `contrib/`, of independently installable packages.

## Layers

A package imports only its own layer or lower ones. The enforced contract is `[tool.importlinter]` in [`core/pyproject.toml`](../core/pyproject.toml); `make arch` checks it. From top to bottom:

| Layer | Packages |
| --- | --- |
| Applications | `agent`, `workload`, `process`, `git`, `testutil`, `integration` |
| Skills | `skill` |
| AI runtimes | `inference`, `bench`, `dataset`, `transcription` |
| LLM adapters (contrib) | `llm-common`, `llm-openai`, `llm-anthropic`, `llm-gemini` |
| AI contracts | `llm`, `embedding`, `vectorstore`, `mcp` |
| AI vocabulary | `ai` |
| Servers | `server`, `grpc` |
| Infrastructure | `discovery`, `database`, `cache`, `storage`, `messaging`, `httpclient` |
| Security | `auth`, `authz`, `security` |
| Data flow | `pipeline`, `dag`, `worker`, `sse`, `stateful` |
| Composition | `di`, `bootstrap`, `observability`, `chain` |
| Contracts | `hook`, `provider`, `component`, `resilience`, `schema` |
| Utilities | `validation`, `encryption`, `util`, `version`, `media` |
| Foundation | `errors`, `config`, `logging` |

Contrib adapters depend on core packages and stay independent of each other. [`domains.toml`](../domains.toml) groups packages into the `make check-<domain>` targets.

## Design rules

The invariants every change follows are in the [engineering reference](../.github/engineering.md); significant decisions are recorded as [ADRs](adr/README.md).
