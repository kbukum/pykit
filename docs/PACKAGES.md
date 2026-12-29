# pykit packages

Each package has its own `README.md` with API details. Core packages live in `core/packages/`, adapters for external systems in `contrib/`. See the [module index](MODULE-INDEX.md) for the domain grouping and [architecture](architecture.md) for the layers.

## Foundation and utilities

| Package | Description |
| --- | --- |
| `pykit` | Lazy-loading facade over the core packages |
| `pykit-errors` | Typed errors with codes, gRPC status mapping and RFC 9457 responses |
| `pykit-config` | Pydantic Settings configuration with environment overrides |
| `pykit-logging` | Structured logging with structlog |
| `pykit-validation` | Input validation |
| `pykit-encryption` | Encryption utilities |
| `pykit-util` | Pure-Python helpers |
| `pykit-version` | Version information |
| `pykit-media` | Media type detection |
| `pykit-schema` | JSON Schema generation from Python types and Pydantic models |

## Patterns and composition

| Package | Description |
| --- | --- |
| `pykit-provider` | Request/response, stream, sink and duplex provider protocols |
| `pykit-component` | Component lifecycle protocol: start, stop, health |
| `pykit-resilience` | Retry, circuit breaker, bulkhead, rate limiter, timeout |
| `pykit-hook` | Event hooks |
| `pykit-di` | Dependency injection container |
| `pykit-bootstrap` | Application bootstrap and wiring with lifecycle |
| `pykit-observability` | OpenTelemetry tracing, metrics and context propagation |
| `pykit-chain` | Sequential chains with progress, cancellation and cleanup |

## Data flow and execution

| Package | Description |
| --- | --- |
| `pykit-pipeline` | Pull-based async data pipelines |
| `pykit-dag` | DAG execution with parallel tasks |
| `pykit-worker` | Background workers and task processing |
| `pykit-sse` | Server-Sent Events with bounded client queues |
| `pykit-stateful` | Stateful processing |
| `pykit-process` | Subprocess execution |
| `pykit-workload` | Workload scheduling and management |
| `pykit-git` | Git repository interfaces backed by pygit2 |

## Security, transport and infrastructure

| Package | Description |
| --- | --- |
| `pykit-auth` | JWT, API key, OIDC and password authentication |
| `pykit-authz` | Default-deny RBAC and ABAC authorization |
| `pykit-security` | TLS, secure headers, CORS and token extraction policies |
| `pykit-server` | gRPC server bootstrap, HTTP middleware and interceptor ordering |
| `pykit-grpc` | gRPC client utilities |
| `pykit-httpclient` | Async HTTP client with bounded redirects and resilience |
| `pykit-discovery` | Service discovery and self-registration |
| `pykit-database` | Async database access with SQLAlchemy |
| `pykit-cache` | Cache abstraction with an in-memory default |
| `pykit-storage` | Object and file storage with a local backend |
| `pykit-messaging` | Messaging abstractions with an in-memory broker |

## AI

| Package | Description |
| --- | --- |
| `pykit-ai` | Shared AI vocabulary, content blocks, prompts, streams and budgets |
| `pykit-llm` | LLM request, response and streaming contracts |
| `pykit-inference` | Model-serving inference contracts |
| `pykit-embedding` | Embedding provider contracts and vector utilities |
| `pykit-vectorstore` | Vector similarity search abstraction |
| `pykit-agent` | Agent loop with tools, hooks and context management |
| `pykit-tool` | Tool definitions, registry and middleware |
| `pykit-skill` | Skill manifests, loaders, registries and verification |
| `pykit-mcp` | Model Context Protocol bridge for tool registries |
| `pykit-transcription` | Chunked audio transcription |
| `pykit-bench` | Accuracy benchmarking |
| `pykit-dataset` | Dataset collection, transformation and publishing |

## Testing

| Package | Description |
| --- | --- |
| `pykit-testutil` | Test fixtures, fakes and gRPC test servers |
| `pykit-integration` | Cross-layer integration tests |

## Contrib adapters

| Package | Description |
| --- | --- |
| `pykit-cache-redis` | Redis adapter for `pykit-cache` |
| `pykit-storage-s3` | S3 adapter for `pykit-storage` |
| `pykit-messaging-kafka` | Kafka adapter for `pykit-messaging` |
| `pykit-messaging-nats` | NATS adapter for `pykit-messaging` |
| `pykit-messaging-rabbitmq` | RabbitMQ adapter for `pykit-messaging` |
| `pykit-vectorstore-qdrant` | Qdrant adapter for `pykit-vectorstore` |
| `pykit-llm-common` | Shared code for the LLM adapters |
| `pykit-llm-openai` | OpenAI adapter for `pykit-llm` |
| `pykit-llm-anthropic` | Anthropic adapter for `pykit-llm` |
| `pykit-llm-gemini` | Gemini adapter for `pykit-llm` |
| `pykit-inference-vllm` | vLLM adapter for `pykit-inference` |
| `pykit-inference-tgi` | Text Generation Inference adapter for `pykit-inference` |
| `pykit-inference-triton` | Triton adapter for `pykit-inference` |
