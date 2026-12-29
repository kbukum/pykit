---
name: new-package
description: "pykit: Add a package with the repository's generator/layout, dependency boundaries, and validation."
user-invocable: true
---

# Add a package

See [layout and wiring](../../engineering.md#layout-and-wiring) for placement.

1. Create `pyproject.toml` (with `license`), `README.md`, `src/pykit_<name>/` with a package docstring, and `tests/`, following a neighboring package.
2. Register it in the workspace `pyproject.toml`: dev dependencies, `tool.uv.sources`, coverage, Ruff first-party and import-linter contracts.
3. Add it to `domains.toml`, regenerate the module index, and add it to [the catalog](../../../docs/PACKAGES.md). Add core packages to the `pykit` facade when consumers should reach them there.
4. `make lock`.

**Accept when** `make check P=pykit-<name>`, `make arch` and `make repo-check` pass.
