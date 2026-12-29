.PHONY: all build test test-coverage test-affected test-unit lint typecheck arch fmt fmt-check sync lock update check check-fast \
       repo-check audit licenses hooks mutation \
       check-core check-patterns check-crosscutting check-composition check-transport check-auth check-data check-ai \
       check-media check-infra clean help ci ci-test ci-lint ensure-act

# Gates fail on a stale lockfile; only `lock` and `update` may rewrite it.
export UV_LOCKED := 1

# Git hooks export repository variables; recipes must not act on the hook's repository.
unexport $(shell git rev-parse --local-env-vars)

_W = $(or $(W),both)
_T = $(if $(T),-k $(T))

# Pinned tools from the core `tools` group, kept out of the development environment.
TOOLS = UV_PROJECT_ENVIRONMENT=$(CURDIR)/.cache/tools uv run --project $(CURDIR)/core --only-group tools

# Advisory without a fixed release: Pillow ImageMath divide crash (unused here). Remove once Pillow > 13.0.0 ships.
AUDIT_IGNORES = --ignore-vuln GHSA-rr9w-vmjp-9cg9

ALLOWED_LICENSES = MIT;BSD;Apache;PSF;Python Software Foundation;MPL-2.0;Mozilla Public License 2.0;ISC;Zlib;Unlicense;HPND;GPLv2 with linking exception

all: check

build:
	@echo "==> Building..."; \
	set -e; \
	if [ -n "$(P)" ]; then \
		if [ -d "core/packages/$(P)" ]; then \
			cd "core/packages/$(P)" && uv build; \
		elif [ -d "contrib/$(P)" ]; then \
			cd "contrib/$(P)" && uv build; \
		else \
			echo "Package $(P) not found in core/packages/ or contrib/" >&2; exit 1; \
		fi; \
	else \
		if [ "$(_W)" = "core" ] || [ "$(_W)" = "both" ]; then \
			for pkg in core/packages/*/; do \
				echo "==> Building $${pkg}..."; \
				(cd "$${pkg}" && uv build) || exit 1; \
			done; \
		fi; \
		if [ "$(_W)" = "contrib" ] || [ "$(_W)" = "both" ]; then \
			for pkg in contrib/pykit-*/; do \
				echo "==> Building $${pkg}..."; \
				(cd "$${pkg}" && uv build) || exit 1; \
			done; \
		fi; \
	fi; \
	echo "✓ Build succeeded"

test: sync
	@echo "==> Testing..."; \
	set -e; \
	if [ -n "$(P)" ]; then \
		if [ -d "core/packages/$(P)" ]; then \
			cd core && uv run python -m pytest "packages/$(P)/tests/" $(_T); \
		elif [ -d "contrib/$(P)" ]; then \
			cd contrib && uv run python -m pytest "$(P)/tests/" $(_T); \
		else \
			echo "Package $(P) not found in core/packages/ or contrib/" >&2; exit 1; \
		fi; \
	else \
		if [ "$(_W)" = "core" ] || [ "$(_W)" = "both" ]; then (cd core && uv run python -m pytest $(_T)); fi; \
		if [ "$(_W)" = "contrib" ] || [ "$(_W)" = "both" ]; then (cd contrib && uv run python -m pytest $(_T)); fi; \
	fi; \
	echo "✓ Tests passed"

test-coverage: sync
	@echo "==> Testing with coverage..."; \
	set -e; \
	if [ -n "$(P)" ]; then \
		if [ -d "core/packages/$(P)" ]; then \
			cd core && uv run python -m pytest --cov --cov-report=term-missing "packages/$(P)/tests/" $(_T); \
		elif [ -d "contrib/$(P)" ]; then \
			cd contrib && uv run python -m pytest --cov --cov-report=term-missing "$(P)/tests/" $(_T); \
		else \
			echo "Package $(P) not found in core/packages/ or contrib/" >&2; exit 1; \
		fi; \
	else \
		if [ "$(_W)" = "core" ] || [ "$(_W)" = "both" ]; then (cd core && uv run python -m pytest --cov --cov-report=term-missing $(COV_ARGS) $(_T)); fi; \
		if [ "$(_W)" = "contrib" ] || [ "$(_W)" = "both" ]; then (cd contrib && uv run python -m pytest --cov --cov-report=term-missing $(COV_ARGS) $(_T)); fi; \
	fi; \
	echo "✓ Coverage report generated"

lint:
	@echo "==> Linting..."; \
	set -e; \
	if [ -n "$(P)" ]; then \
		if [ -d "core/packages/$(P)" ]; then \
			cd core && uv run ruff check "packages/$(P)/"; \
		elif [ -d "contrib/$(P)" ]; then \
			cd contrib && uv run ruff check "$(P)/"; \
		else \
			echo "Package $(P) not found in core/packages/ or contrib/" >&2; exit 1; \
		fi; \
	else \
		if [ "$(_W)" = "core" ] || [ "$(_W)" = "both" ]; then (cd core && uv run ruff check .); fi; \
		if [ "$(_W)" = "contrib" ] || [ "$(_W)" = "both" ]; then (cd contrib && uv run ruff check .); fi; \
	fi; \
	echo "✓ Lint passed"

typecheck: sync
	@echo "==> Type checking..."; \
	set -e; \
	if [ -n "$(P)" ]; then \
		if [ -d "core/packages/$(P)" ]; then \
			cd core && uv run mypy "packages/$(P)/src/"; \
		elif [ -d "contrib/$(P)" ]; then \
			cd contrib && uv run mypy "$(P)/src/"; \
		else \
			echo "Package $(P) not found in core/packages/ or contrib/" >&2; exit 1; \
		fi; \
	else \
		if [ "$(_W)" = "core" ] || [ "$(_W)" = "both" ]; then (cd core && uv run mypy); fi; \
		if [ "$(_W)" = "contrib" ] || [ "$(_W)" = "both" ]; then (cd contrib && uv run mypy); fi; \
	fi; \
	echo "✓ Type check passed"

fmt:
	@echo "==> Formatting..."; \
	set -e; \
	if [ -n "$(P)" ]; then \
		if [ -d "core/packages/$(P)" ]; then \
			cd core && uv run ruff format "packages/$(P)/" && uv run ruff check --fix "packages/$(P)/"; \
		elif [ -d "contrib/$(P)" ]; then \
			cd contrib && uv run ruff format "$(P)/" && uv run ruff check --fix "$(P)/"; \
		else \
			echo "Package $(P) not found in core/packages/ or contrib/" >&2; exit 1; \
		fi; \
	else \
		if [ "$(_W)" = "core" ] || [ "$(_W)" = "both" ]; then (cd core && uv run ruff format . && uv run ruff check --fix .); fi; \
		if [ "$(_W)" = "contrib" ] || [ "$(_W)" = "both" ]; then (cd contrib && uv run ruff format . && uv run ruff check --fix .); fi; \
	fi; \
	echo "✓ Formatted"

fmt-check:
	@echo "==> Checking format..."; \
	set -e; \
	if [ -n "$(P)" ]; then \
		if [ -d "core/packages/$(P)" ]; then \
			cd core && uv run ruff format --check "packages/$(P)/"; \
		elif [ -d "contrib/$(P)" ]; then \
			cd contrib && uv run ruff format --check "$(P)/"; \
		else \
			echo "Package $(P) not found in core/packages/ or contrib/" >&2; exit 1; \
		fi; \
	else \
		if [ "$(_W)" = "core" ] || [ "$(_W)" = "both" ]; then (cd core && uv run ruff format --check .); fi; \
		if [ "$(_W)" = "contrib" ] || [ "$(_W)" = "both" ]; then (cd contrib && uv run ruff format --check .); fi; \
	fi; \
	echo "✓ Format OK"

sync:
	@echo "==> Syncing dependencies..."; \
	set -e; \
	if [ "$(_W)" = "core" ] || [ "$(_W)" = "both" ]; then (cd core && uv sync --all-packages --all-extras); fi; \
	if [ "$(_W)" = "contrib" ] || [ "$(_W)" = "both" ]; then (cd contrib && uv sync --all-packages --all-extras); fi; \
	echo "✓ Dependencies synced"

lock:
	@set -e; \
	if [ "$(_W)" = "core" ] || [ "$(_W)" = "both" ]; then (cd core && env -u UV_LOCKED uv lock); fi; \
	if [ "$(_W)" = "contrib" ] || [ "$(_W)" = "both" ]; then (cd contrib && env -u UV_LOCKED uv lock); fi

update:
	@echo "==> Updating lockfile..."; \
	set -e; \
	if [ "$(_W)" = "core" ] || [ "$(_W)" = "both" ]; then (cd core && env -u UV_LOCKED uv lock --upgrade); fi; \
	if [ "$(_W)" = "contrib" ] || [ "$(_W)" = "both" ]; then (cd contrib && env -u UV_LOCKED uv lock --upgrade); fi; \
	echo "✓ Lockfile updated"

arch: sync
	@set -e; \
	if [ "$(_W)" = "core" ] || [ "$(_W)" = "both" ]; then (cd core && uv run lint-imports); fi; \
	if [ "$(_W)" = "contrib" ] || [ "$(_W)" = "both" ]; then (cd contrib && uv run lint-imports); fi

# Every repository-wide gate. With P= it checks only that package's code.
ifdef P
check: fmt-check lint typecheck test
else
check: fmt-check lint typecheck arch test-coverage repo-check audit
endif

# Hygiene, secrets, Markdown, links, workflows and agent guard. Python style runs in fmt-check and lint.
repo-check:
	@SKIP=python-style $(TOOLS) pre-commit run --all-files --show-diff-on-failure
	@$(TOOLS) pre-commit run gitleaks-history --all-files --hook-stage manual

# Vulnerabilities (every locked dependency), licenses and SAST.
audit: licenses
	@set -e; mkdir -p .cache/audit; \
	for ws in core contrib; do \
		(cd $$ws && uv export --all-packages --all-extras --all-groups --no-emit-workspace --no-emit-local \
			--format requirements-txt --quiet --output-file ../.cache/audit/$$ws.txt); \
		echo "==> Auditing $$ws"; \
		$(TOOLS) pip-audit --disable-pip --strict --vulnerability-service osv $(AUDIT_IGNORES) -r .cache/audit/$$ws.txt; \
	done
	@cd core && $(TOOLS) bandit -c pyproject.toml -lll -iii -q -r packages/
	@cd contrib && $(TOOLS) bandit -c pyproject.toml -lll -iii -q -r . -x '**/.venv/**'

licenses:
	@set -e; \
	for ws in core contrib; do \
		echo "==> Checking $$ws licenses"; \
		UV_PROJECT_ENVIRONMENT=$(CURDIR)/.cache/license-$$ws uv sync --project $$ws --all-packages --all-extras --no-default-groups --quiet; \
		$(TOOLS) pip-licenses --python=$(CURDIR)/.cache/license-$$ws/bin/python --from=mixed --partial-match \
			--allow-only="$(ALLOWED_LICENSES)" > /dev/null; \
	done

hooks:
	@$(TOOLS) pre-commit install --install-hooks

# Scheduled in CI; not a required gate.
mutation: sync
	@test -n "$(P)" || { echo "usage: make mutation P=<core package>" >&2; exit 2; }
	@./scripts/mutation.sh "$(P)"

check-core:
	@./scripts/check-domain.sh core
check-patterns:
	@./scripts/check-domain.sh patterns
check-crosscutting:
	@./scripts/check-domain.sh crosscutting
check-composition:
	@./scripts/check-domain.sh composition
check-transport:
	@./scripts/check-domain.sh transport
check-auth:
	@./scripts/check-domain.sh auth
check-data:
	@./scripts/check-domain.sh data
check-ai:
	@./scripts/check-domain.sh ai
check-media:
	@./scripts/check-domain.sh media
check-infra:
	@./scripts/check-domain.sh infra
check-fast: fmt-check lint typecheck

test-affected:
	@echo "==> Detecting affected packages..."; \
	set -e; \
	CHANGED=$$(git diff --name-only origin/main...HEAD 2>/dev/null || git diff --name-only HEAD~1); \
	if [ -z "$$CHANGED" ]; then \
		echo "No changes detected, running all tests"; \
		(cd core && uv run pytest); \
		(cd contrib && uv run pytest); \
	elif echo "$$CHANGED" | grep -qvE '^(core/packages/|contrib/)'; then \
		echo "Workspace/config files changed, running all tests"; \
		(cd core && uv run pytest); \
		(cd contrib && uv run pytest); \
	else \
		CORE_PKGS=$$(echo "$$CHANGED" | grep -E '^core/packages/' | cut -d/ -f3 | sort -u); \
		CONTRIB_PKGS=$$(echo "$$CHANGED" | grep -E '^contrib/' | cut -d/ -f2 | sort -u); \
		if [ -n "$$CORE_PKGS" ]; then \
			echo "Affected core packages: $$CORE_PKGS"; \
			PATHS=$$(echo "$$CORE_PKGS" | sed 's|^|packages/|' | tr '\n' ' '); \
			(cd core && uv run pytest $$PATHS); \
		fi; \
		if [ -n "$$CONTRIB_PKGS" ]; then \
			echo "Affected contrib packages: $$CONTRIB_PKGS"; \
			(cd contrib && uv run pytest $$CONTRIB_PKGS); \
		fi; \
		if [ -z "$$CORE_PKGS" ] && [ -z "$$CONTRIB_PKGS" ]; then \
			echo "No package changes detected"; \
		fi; \
	fi

test-unit:
	@cd core && uv run pytest -m "not integration and not e2e and not benchmark" -n auto --dist worksteal

clean:
	@echo "==> Cleaning..."
	@find . -type d -name ".pytest_cache" -exec rm -rf {} + 2>/dev/null || true
	@find . -type d -name ".mypy_cache" -exec rm -rf {} + 2>/dev/null || true
	@find . -type d -name ".ruff_cache" -exec rm -rf {} + 2>/dev/null || true
	@find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
	@find . -type d -name "*.egg-info" -exec rm -rf {} + 2>/dev/null || true
	@find . -type d -name "dist" -exec rm -rf {} + 2>/dev/null || true
	@rm -f .coverage
	@echo "✓ Cleaned"

ensure-act:
	@command -v act >/dev/null 2>&1 || { echo "==> act not found. Install from https://github.com/nektos/act"; exit 1; }
	@command -v docker >/dev/null 2>&1 || { echo "Error: Docker is required but not installed." && exit 1; }

ci: ensure-act
	@act --secret GITHUB_TOKEN=$$(gh auth token 2>/dev/null) $(ACT_ARGS)
ci-test: ensure-act
	@act -j test --secret GITHUB_TOKEN=$$(gh auth token 2>/dev/null) $(ACT_ARGS)
ci-lint: ensure-act
	@act -j lint --secret GITHUB_TOKEN=$$(gh auth token 2>/dev/null) $(ACT_ARGS)

help:
	@echo "Usage: make <target> [P=<package>] [T=<test>] [W=core|contrib|both]"
	@echo ""
	@echo "Development:"
	@echo "  make help                             Show this help"
	@echo "  make build                [P=] [W=]  Build packages"
	@echo "  make test                 [P=] [T=]  Run tests"
	@echo "  make test-coverage        [P=] [T=]  Run tests with coverage"
	@echo "  make test-affected                    Run tests for changed packages"
	@echo "  make test-unit                        Run fast tests (core workspace)"
	@echo "  make lint                 [P=] [W=]  Run ruff check"
	@echo "  make typecheck            [P=] [W=]  Run mypy"
	@echo "  make arch                      [W=]  Check import contracts"
	@echo "  make fmt                  [P=] [W=]  Format code"
	@echo "  make fmt-check            [P=] [W=]  Check formatting"
	@echo "  make sync                      [W=]  Install locked dependencies with all extras"
	@echo "  make lock                      [W=]  Update the lockfile after a dependency change"
	@echo "  make update                    [W=]  Upgrade locked versions"
	@echo "  make hooks                            Install the git hooks"
	@echo "  make check-fast                       fmt-check + lint + typecheck"
	@echo "  make check                            Every CI gate"
	@echo "  make check P=<package>                fmt-check + lint + typecheck + test for one package"
	@echo "  make repo-check                       Hooks, secrets, Markdown, links, workflows"
	@echo "  make audit                            Vulnerabilities, licenses, bandit"
	@echo "  make mutation P=<package>             Mutation-test one core package"
	@echo "  make clean                           Remove build artifacts"
	@echo ""
	@echo "Workspace targeting (W=):"
	@echo "  W=core                               Target only core workspace"
	@echo "  W=contrib                            Target only contrib workspace"
	@echo "  W=both                               Target both workspaces (default)"
	@echo ""
	@echo "Package targeting (P=):"
	@echo "  P=pykit                              Target core facade package"
	@echo "  P=pykit-auth                         Target core auth package"
	@echo "  P=pykit-database                     Target core database package"
	@echo "  P=pykit-messaging-kafka              Target contrib Kafka adapter"
	@echo "  P=pykit-storage-s3                   Target contrib S3 adapter"
	@echo ""
	@echo "Examples:"
	@echo "  make test                             Test both workspaces"
	@echo "  make test W=core                      Test core workspace only"
	@echo "  make test P=pykit-auth T=test_jwt     Test matching tests in core auth"
	@echo "  make lint P=pykit-storage-s3          Lint contrib storage adapter"
	@echo "  make check P=pykit-messaging-kafka    Full check on contrib Kafka adapter"
	@echo "  make sync W=contrib                   Sync contrib dependencies"
	@echo "  make typecheck P=pykit                Type check core facade package"
