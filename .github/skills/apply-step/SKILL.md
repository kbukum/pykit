---
name: apply-step
description: "pykit: Implement one plan step test-first, validate its acceptance criteria, and record progress."
user-invocable: true
---

# Apply one step

1. Read the plan README, the step and its dependencies; check the source and Git state and keep existing edits.
2. Implement test-first under the [project rules](../../copilot-instructions.md), updating callers and docs and removing replaced paths.
3. Run [validate](../validate/SKILL.md) and [review](../review/SKILL.md) on the result.

**Accept when** every acceptance check of the step passes and the step records the result. Do not start the next step or commit without authorization.
