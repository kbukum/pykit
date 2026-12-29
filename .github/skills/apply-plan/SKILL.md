---
name: apply-plan
description: "pykit: Implement an existing plan in dependency order, completing and validating each step."
user-invocable: true
---

# Apply a plan

1. Read the plan README and pick the first unfinished step whose dependencies are done.
2. Complete it with [apply-step](../apply-step/SKILL.md), then continue in dependency order.

**Accept when** every requested step is done with recorded evidence, or the blocker and remaining work are written in the plan. Never continue past a failed dependency.
