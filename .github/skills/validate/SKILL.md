---
name: validate
description: "pykit: Run the repository's build, test, lint, and documentation gates scoped to the change."
user-invocable: true
---

# Validate a change

| Change | Command |
| --- | --- |
| One package | `make check P=<package>` |
| Several packages | `make test-affected`, `make check-<domain>` |
| Imports or package layout | `make arch` |
| Docs, workflows or repository files | `make repo-check` |
| Dependencies | `make lock`, `make audit` |
| Acceptance of a step or release | `make check` |

Add `T=<pattern>` to filter tests. `make help` lists every target.

**Accept when** the commands for the change pass. Report skipped checks, and never weaken a gate.
