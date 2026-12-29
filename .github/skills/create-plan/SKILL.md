---
name: create-plan
description: "pykit: Write or revise a high-level implementation plan with dependencies and acceptance criteria."
user-invocable: true
---

# Plan a change

1. Read the relevant source first.
2. Write `tmp/<plan>/README.md` (goal, scope, ordered steps) and numbered `NN-topic.md` steps with status, dependencies, outcome and acceptance checks. A one-step plan can live in the README.

**Accept when** each step is reviewable as one pull request and its checks show success and failure behavior. Planning changes no code or Git state.
