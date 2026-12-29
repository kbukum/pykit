# pykit

[![CI](https://github.com/kbukum/pykit/actions/workflows/ci.yml/badge.svg)](https://github.com/kbukum/pykit/actions/workflows/ci.yml)
[![Python 3.13+](https://img.shields.io/badge/python-3.13+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Async Python infrastructure for services: configuration, structured logging, errors, resilience, observability, dependency injection, data access, messaging, auth and AI tooling, as independently installable packages.

> **Pre-1.0.** APIs may change in any minor release; breaking changes are listed in the [changelog](CHANGELOG.md).

## Install

pykit is **not published to PyPI**. The `pykit` name there belongs to an unrelated project, so do not `pip install pykit`. Install the packages you need from Git with [uv](https://docs.astral.sh/uv/), pinned to a commit:

```bash
uv add "pykit-config @ git+https://github.com/kbukum/pykit@<commit>#subdirectory=core/packages/pykit-config"
uv add "pykit-cache-redis @ git+https://github.com/kbukum/pykit@<commit>#subdirectory=contrib/pykit-cache-redis"
```

Foundation packages live in `core/packages/`, adapters for external systems in `contrib/`. Append extras to the name, for example `pykit-logging[otlp]`. The `pykit` package is a lazy-loading [facade](core/packages/pykit/README.md) over the core packages.

## Quickstart

```python
from pykit_config import BaseSettings, load_config
from pykit_logging import get_logger, setup_logging
from pykit_resilience import CircuitBreaker, CircuitBreakerConfig, RetryConfig, retry

settings = load_config(BaseSettings, "config.toml")  # the file is optional
setup_logging(level=settings.log_level, service_name=settings.service_name)
log = get_logger("inventory")
breaker = CircuitBreaker(CircuitBreakerConfig(name="inventory", max_failures=5, timeout=30.0))


async def fetch_stock() -> int:
    return 42  # replace with a remote call that sets a timeout


stock = await breaker.execute(lambda: retry(fetch_stock, RetryConfig(max_attempts=3)))
log.info("stock.fetched", stock=stock)
```

The snippet uses top-level `await`; run it with `python -m asyncio` or inside an `async def`. More runnable scripts are in [`examples/`](examples/README.md).

## Documentation

| Topic | Link |
| --- | --- |
| Packages | [Catalog](docs/PACKAGES.md) · [by domain](docs/MODULE-INDEX.md) |
| Combining packages | [Integration patterns](INTEGRATION.md) |
| Design | [Architecture](docs/architecture.md) · [decisions](docs/adr/README.md) |
| Security | [Security model](docs/security-model.md) · [reporting](SECURITY.md) |
| Releases | [Releasing](docs/RELEASING.md) · [versioning](docs/VERSIONING.md) |
| Compatibility | [SemVer](docs/policy/SEMVER.md) · [deprecation](docs/policy/DEPRECATION.md) |

## Development

```bash
git clone https://github.com/kbukum/pykit.git && cd pykit
make sync hooks   # install locked dependencies and git hooks
make check        # every CI gate
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for the workflow, the [code of conduct](CODE_OF_CONDUCT.md), [governance](GOVERNANCE.md) and [maintainers](MAINTAINERS.md).

## License

[MIT](LICENSE)
