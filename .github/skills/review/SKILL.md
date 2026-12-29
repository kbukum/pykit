---
name: review
description: "pykit: Review a diff, package, or tree for architecture, correctness, security, tests, and documentation."
user-invocable: true
---

# Review

1. Set the scope: a diff with its callers and contracts, or a named package or domain.
2. Check, in order: placement and reuse of the owning package ([rules](../../copilot-instructions.md), [engineering](../../engineering.md)); correctness, errors, concurrency and lifecycle; the [security checklist](../../security-checklist.md); behavior tests and failure paths; docs and docstrings that match the code.
3. Run [validate](../validate/SKILL.md). Green gates do not prove lifecycle or security correctness.

Report `severity | file:line | defect and impact | evidence | fix` (blocker, should-fix, nit) and anything left unchecked.

**Accept when** every finding is substantiated against current source. Reviews are read-only unless fixes are requested.
