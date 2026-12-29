# pykit security checklist

pykit is a library. For each item a change touches, keep the named proof passing and add to it for new behavior.

## Untrusted input

| Requirement | Proof |
| --- | --- |
| Malformed LLM responses raise typed errors | [OpenAI](../contrib/pykit-llm-openai/tests/test_openai_properties.py), [Anthropic](../contrib/pykit-llm-anthropic/tests/test_anthropic_properties.py), [Gemini](../contrib/pykit-llm-gemini/tests/test_gemini_properties.py), [error bodies](../contrib/pykit-llm-common/tests/test_error_properties.py) |
| Malformed inference responses raise typed errors | [Triton](../contrib/pykit-inference-triton/tests/test_triton_properties.py), [vLLM and TGI](../contrib/pykit-inference-vllm/tests/test_completion_properties.py) |
| Structured model output is validated | [structured output](../core/packages/pykit-llm/tests/test_structured_properties.py) |
| Query parameters are bounded and unknown columns ignored | [query properties](../core/packages/pykit-database/tests/test_query_properties.py), [query](../core/packages/pykit-database/tests/test_query.py) |
| SSE fields cannot forge events | [SSE](../core/packages/pykit-sse/tests/test_sse.py) |
| Uploads are size-limited | [upload limits](../core/packages/pykit-storage/tests/test_upload_limits.py), [S3](../contrib/pykit-storage-s3/tests/test_storage_s3.py) |
| Local storage rejects path traversal | [storage](../core/packages/pykit-storage/tests/test_storage_extended.py) |
| Subprocesses never use a shell and cap output | [no shell](../core/packages/pykit-process/tests/test_no_shell.py), [process](../core/packages/pykit-process/tests/test_process.py) |
| Git operands are never read as options | [git](../core/packages/pykit-git/tests/test_option_injection.py) |
| MCP input and result sizes are limited | [MCP](../core/packages/pykit-mcp/tests/test_mcp_more.py) |

## Authentication and authorization

| Requirement | Proof |
| --- | --- |
| JWT rejects `alg: none`, algorithm confusion and wrong audience; HS256 is opt-in; Argon2id is the default | [auth](../core/packages/pykit-auth/tests/test_auth.py) |
| API keys compare in constant time, redact their representation and end at the earlier of expiry and rotation grace | [API keys](../core/packages/pykit-auth/tests/test_apikey.py) |
| OIDC enforces PKCE, state and nonce and rejects malformed documents | [OIDC](../core/packages/pykit-auth/tests/test_oidc.py), [properties](../core/packages/pykit-auth/tests/test_oidc_properties.py) |
| Authorization denies by default; deny overrides allow and fails closed | [authz](../core/packages/pykit-authz/tests/test_authz.py) |
| Unverified skill packs are never reported as trusted | [skill](../core/packages/pykit-skill/tests/test_skill.py) |
| Sensitive tool calls are denied or need approval; input is validated first | [sensitivity](../core/packages/pykit-tool/tests/test_sensitivity.py), [input gates](../core/packages/pykit-tool/tests/test_input_gates.py) |
| MCP honors required approval, caller identity and allow-lists | [MCP gates](../core/packages/pykit-mcp/tests/test_mcp_gates.py) |

## Transport and data

| Requirement | Proof |
| --- | --- |
| TLS floor 1.2 (default 1.3), secure headers, exact-origin CORS, no query-string tokens | [security](../core/packages/pykit-security/tests/test_security.py) |
| Cross-origin redirects drop credentials | [redirects](../core/packages/pykit-httpclient/tests/test_redirects_and_resilience.py) |
| gRPC servers bind loopback and serve plaintext only on request | [server transport](../core/packages/pykit-server/tests/test_server_transport.py) |
| Logs mask secrets, including nested values and tracebacks | [masking](../core/packages/pykit-logging/tests/test_masking.py), [nested](../core/packages/pykit-logging/tests/test_nested_masking.py) |
| Dead letters drop credential headers and redact error text; payloads are kept for replay, so dead-letter topics need the source's access controls | [middleware](../core/packages/pykit-messaging/tests/test_middleware_stack.py) |
| Encryption uses a fresh salt and nonce and detects tampering | [encryption](../core/packages/pykit-encryption/tests/test_encryption_comprehensive.py), [properties](../core/packages/pykit-encryption/tests/test_encryption_properties.py) |
| In-memory histories are bounded | [memory broker](../core/packages/pykit-messaging/tests/test_memory.py) |

## Supply chain

| Requirement | Proof |
| --- | --- |
| No committed secrets | gitleaks in [hooks](../.pre-commit-config.yaml) and the CI `Repository` job |
| Locked installs; no known vulnerabilities or disallowed licenses | `make audit` ([Makefile](../Makefile)) and the CI `Security` job |
| Static analysis | Bandit in `make audit`; [CodeQL](workflows/codeql.yml) |
| Safe, pinned, least-privilege workflows | actionlint and zizmor in `make repo-check` |
| Delayed dependency updates | cooldowns in [dependabot.yml](dependabot.yml) |
| Releases use OIDC publishing with provenance and SBOM | [release.yml](workflows/release.yml), [owner setup](../docs/RELEASING.md#one-time-setup) |
| Agents cannot force-push or bypass hooks | [guard tests](hooks/test_guard.py) |
