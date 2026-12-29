# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Security

- Updated vulnerable optional dependencies (Pillow, datasets, aiohttp, filelock, fsspec); `pykit-dataset` now requires `datasets>=5.0.1` and `Pillow>=13.0.0`.
- Removed the orphan root `uv.lock`; `core/uv.lock` and `contrib/uv.lock` are the only lockfiles.
- CI and `make check` audit every locked dependency (all extras) for vulnerabilities and licenses, scan the full history for secrets, and lint workflows.
- Git hooks and tests drop git's repository variables (`GIT_DIR`, `GIT_INDEX_FILE`, ...), and `pykit-git`'s CLI backend and test utilities no longer inherit them, so they cannot act on another repository. Git config injected through `GIT_CONFIG_*` no longer applies to the CLI backend.
- `pykit-git` no longer lets revisions, ref names, remotes, refspecs, config keys or clone URLs be read as git options; values starting with `-` raise `AppError` (invalid input).
- `pykit-server`'s `BaseServer` binds loopback by default and serves TLS from its constructor credentials; plaintext needs `insecure=True`.
- Rotated API keys stop working at the earlier of the grace deadline and expiry; rotation never extends an existing deadline.
- Authorization deny rules fail closed on missing attributes, and malformed rules are rejected at construction.
- `WarnOnlyVerifier` no longer reports skill packs as trusted.
- Tool calls validate input before sensitivity predicates, and type mismatches deny.
- MCP servers and inference adapters no longer drop required human approval; MCP deciders receive the authenticated principal, empty allow-lists expose nothing, and unannotated remote tools are destructive.
- Log masking covers nested values, sensitive assignments inside text and formatted tracebacks.
- SSE event fields reject CR/LF injection, storage uploads enforce `max_file_size`, and an empty sort allow-list no longer allows any attribute.

### Fixed

- OpenAI and Anthropic providers send tool definitions and `tool_choice`, Gemini honors `tool_choice`, and empty API keys send no credential header. The `new_adapter` factories, which dropped credentials, are removed.
- LLM `stream()` yields canonical `pykit_ai` stream events instead of `StreamChunk`; a stream that ends before completion raises.
- The Kafka producer and consumer start with their default configuration.
- Messaging no longer loses data on failure: batches are kept until sent, dedup records only successful handling, dead letters are replayable, RabbitMQ failures are dead-lettered, and the provider bridge raises consumer failures with bounded buffering. Consumers stop gracefully and producers connect once under concurrent sends.
- Chunked transcription passes each chunk's time range to the backend instead of transcribing the whole file per chunk, and reports failed ranges.
- Cancellation no longer wedges circuit breakers, orphans subprocess groups or leaks worker-pool capacity; `WorkerPool.wait` timeouts leave the task running and finished tasks are evicted.
- Failed component starts stop every component, including the failing one; shutdown runs every stop hook and component with bounded stops and reports all errors. Closing SSE clients wakes receivers.
- Removed `pykit-di` and the `pykit-integration` package; its cross-layer tests live with `pykit-bootstrap`.
- `None` is an ordinary pipeline value: iterators signal exhaustion with `StopAsyncIteration` and share `pykit_provider.BoxIterator`. Cancelled debounce reads keep their value and `partition` is bounded.
- Accumulators flush instead of discarding on idle expiry and close and keep items when a flush fails; failed dataset sources are refetched without duplicates; benchmark regressions are detected; the Qdrant store uses the async client and can be closed.
- The HTTP client retries only idempotent methods (or `idempotent=True`), surfaces transport errors as `HttpError`, and 4xx responses no longer open the circuit breaker. gRPC discovery keeps a healthy target and drains replaced channels; gRPC interceptors cover every RPC shape without breaking synchronous health checks, and status mapping keeps auth, quota and conflict semantics. HTTP metrics use route templates with bounded labels and count failures as 500. Discovery components report provider failures and optional registration as degraded.
- Agent tool timeouts and wall-clock expiry no longer abort the run with an exception, budget stops answer every pending tool call, failed batch calls cancel their siblings, sync `@tool` functions run off the event loop, memory windows keep concurrent appends and never start with an orphaned tool result, and cancelled chains clean up completed steps. The unused `AgentConfig.budget` is removed.
- Tracing and metrics export to the configured OTLP endpoint (with `/v1/...` paths and timeouts in seconds), `reset_metrics` no longer crashes, the HTTP log bridge starts, and `OtlpExporterConfig.protocol`, which was ignored, is removed.
- `load_config` validates dataclass fields (env `"false"` is `False`), database errors no longer put SQL or driver text in messages or treat failed statements as outages, and the unusable `pykit_git.cli.auth` helper is removed.
- DAG edges added with `add_edge` now feed inputs and drive `SKIP_DEPENDENTS`, and engine timeouts fail running nodes. `ServiceHealth` uses `pykit_component.Health` (`ComponentHealth` is removed), and workload managers come from an injected `ManagerRegistry` instead of a module-global factory table.
- Rate limiting keys on the peer address; `X-Forwarded-For` is honored only through the new `trusted_proxy_key`. MCP clients receive generic messages instead of exception text. Encryption passphrases must be at least 15 bytes.

- Malformed LLM, embedding, inference and OIDC responses raise the package's typed error instead of leaking `KeyError`, `TypeError` or `RecursionError`.
- `parse_size` returns the default on overflow; `parse_cpu` rejects negative and non-finite values.
- The release workflow writes distributions to the path it uploads.
- `Container.register` no longer deadlocks when an eager factory resolves another dependency.
- Install instructions use Git sources; pykit is not published to PyPI.

### Added — Documentation & Project Hygiene

- `CODE_OF_CONDUCT.md` — Contributor Covenant v2.1.
- `SECURITY.md` — vulnerability disclosure policy, supply-chain section
  (Sigstore Trusted Publishing, CycloneDX SBOM, `pip-audit`).
- `GOVERNANCE.md` — roles and decision making.
- `MAINTAINERS.md` — current maintainers, areas, succession.
- `docs/RELEASING.md` — mechanical release process for the uv workspace.
- `docs/VERSIONING.md` — workspace versioning guide.
- `docs/policy/SEMVER.md` — semantic-versioning policy (PEP 440 aware).
- `docs/policy/DEPRECATION.md` — deprecation lifecycle (PEP 702 `@deprecated`).
- `docs/adr/0000-template.md` and `docs/adr/0001-layered-package-architecture.md` —
  Architecture Decision Records.
- `.github/CODEOWNERS` — review ownership across all packages.
- `.github/dependabot.yml` — dependency automation.
- `.github/PULL_REQUEST_TEMPLATE.md` — PR checklist.
- `.github/ISSUE_TEMPLATE/{bug_report,feature_request,config}.yml` — modern
  YAML form templates.
- README: `Project Documentation` index.

### Added — APIs

- **pykit-errors**: `ErrorCode` enum with 17 standardized codes, fluent error builders, RFC 7807 `ErrorResponse` support
- **pykit-config**: `AppConfig` Protocol, `ServiceConfig`, `LoggingConfig`, `Environment` enum
- **pykit-bootstrap**: `on_configure` hooks, `Component` integration for lifecycle management
- **pykit-discovery**: `ServiceInstance` enrichment, `LeastConnectionsStrategy` for load balancing
- **pykit-observability**: `ServiceHealth`, `ComponentHealth`, `HealthStatus` types
- **pykit-server**: `BaseServer` `Component` protocol implementation

### Added — Project Infrastructure

- **LICENSE**: MIT license file
- **CONTRIBUTING.md**: Development setup, code style, testing, PR process guidelines
- **All packages**: Added `description` field to all 44 `pyproject.toml` files
- **README.md**: Added badges, contributing section, code of conduct, updated package descriptions

### Breaking Changes

- **pykit-sse**: `SSEEvent` is frozen and raises `InvalidInputError` for CR, LF or NUL in `event` or `id`.
- **pykit-storage**: `StorageConfig.allowed_types` is removed (it was never enforced); uploads over `max_file_size` now fail and it must be positive.
- **pykit-database**: with an empty `allowed_sort_fields`, only `default_sort_field` is used; `apply_to_query` ignores names that are not mapped columns or hybrid properties.
- **pykit-logging**: `masking_processor` formats `exc_info` into `exception`, recurses into containers (sets become lists) and calls the `Masker` with an empty value to detect key-based redaction.
- **pykit-tool**: `Registry.call` raises `ToolInputError` for input that does not match the tool's schema; sensitivity predicates deny values of the wrong type. `@tool` functions with one model or dataclass parameter now advertise that type's fields as their input schema.
- **pykit-mcp**: `allowed_tools=[]` exposes no tools; `ToolAuthorizationRequest` requires `principal`; deciders receive the token identity or `anonymous` instead of `mcp`; calls requiring human approval are denied without `human_approval`; unannotated or unhinted remote tools convert to `destructive`.
- **pykit-inference**: deciders that require human approval now deny predictions.
- **pykit-authz**: deny rules apply when a request lacks an attribute they read, so callers must supply those attributes. The `context` attribute source (never populated) is removed; unknown effects, operators or operand counts and empty `actions`/`resources` raise `AppError`.
- **pykit-skill**: `WarnOnlyVerifier` returns `trusted=False, warning=True` for signed and unsigned packs; check `warning` to keep warn-only behavior.
- **pykit-auth**: `APIKeyRecord.is_usable` treats `grace_ends_at` as a hard deadline; a grace period no longer outlives `expires_at`.
- **pykit-server**: `BaseServer` requires `credentials=` or `insecure=True` and defaults to `host="127.0.0.1"`; `add_secure_port` is removed (ports added after start never served). Pass `credentials` to the constructor and set `host="0.0.0.0"` to expose it.
- **pykit-git**: the `extra_args` fields and the `ExtraArgs` alias are removed; they passed unchecked options to git (the pygit2 backend ignored them). Use the CLI backend's `exec()` for raw commands.
- **pykit-git**: operands starting with `-`, empty or containing NUL are rejected. CLI `rev_parse` now verifies exactly one object, and CLI `checkout` without `create` only takes revisions (use `checkout_files` for paths).
- **pykit-mcp requires `mcp>=2.2.0`** to pick up MCP security fixes. `create_server` returns an mcp 2.x `Server` that reports the configured version; tool failures and sensitivity/approval denials still come back as `is_error` tool results.
- **pykit-kafka → pykit-messaging**: The `pykit-kafka` package has been replaced by `pykit-messaging`
  - Abstract protocols (`MessageProducer`, `MessageConsumer`, `Message`, `Event`) in `pykit_messaging`
  - Kafka implementation in `pykit_messaging.kafka` sub-package
  - New `InMemoryBroker` in `pykit_messaging.memory` for testing
  - Install with `pykit-messaging[kafka]` for Kafka support
  - Old `pykit-kafka` package has been removed

### Migration

- `from pykit_kafka import ...` → `from pykit_messaging import ...` (for types)
- `from pykit_kafka import KafkaProducer` → `from pykit_messaging.kafka import KafkaProducer`
- Dependency: `pykit-kafka` → `pykit-messaging[kafka]`

### Added — Messaging Enhancement

- **pykit-messaging**: `ManagedProducer` — wraps any `MessageProducer` with lifecycle (start/stop), metrics collection, and running state
- **pykit-messaging**: `ManagedConsumer` — wraps any `MessageConsumer` with lifecycle, handler dispatch, and graceful shutdown
- **pykit-messaging**: `ConsumerRunner` — asyncio task management for consumption loops
- **pykit-messaging**: `MetricsCollector` protocol with `record_publish()`/`record_consume()` and `NoopMetrics` impl
- **pykit-messaging**: `MessageTranslator` protocol with `JsonTranslator` implementation
- **pykit-messaging**: `MessageHandlerProtocol` + `FuncHandler` adapter + `HandlerMiddleware` type + `chain_handlers()`
- **pykit-messaging**: `MessageRouter` — topic routing with wildcard pattern support (fnmatch) and default handler
- **pykit-messaging**: `BatchProducer` — buffered producer with size, time (periodic flush), and byte flush triggers
- **pykit-messaging**: Provider bridge:
  - `ProducerSink` — wraps `MessageProducer` as `Sink[Message]`
  - `ConsumerStream` — wraps `MessageConsumer` as `Stream[None, Message]`
- **pykit-messaging**: Middleware:
  - `DedupMiddleware` — deduplication with sliding window (size + TTL) using OrderedDict
  - `CircuitBreakerMiddleware` — fail-fast with CLOSED/OPEN/HALF_OPEN states
- **pykit-messaging**: Enhanced `InMemoryBroker` with message history, topic tracking, and reset
- **pykit-messaging**: Test assertions — `assert_published()`, `assert_published_n()`, `assert_no_messages()`, `wait_for_message()`

## 0.1.0 — Initial Release

- Extracted from sentinel/py-services/pykit/
- Set up uv workspace with per-package structure
