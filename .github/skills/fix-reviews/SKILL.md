---
name: fix-reviews
description: "pykit: Evaluate PR review comments and fix valid patterns across the affected change; only when asked."
user-invocable: true
---

# Fix review comments

1. Collect reviews, inline comments and unresolved threads (`gh pr view`, `gh api repos/{owner}/{repo}/pulls/<n>/comments --paginate`, GraphQL `reviewThreads`).
2. Judge each against the current source and the [project rules](../../copilot-instructions.md). Reject invalid ones with a reason.
3. Fix every instance of a valid pattern in the change and its close callers, test-first for behavior.
4. [Validate](../validate/SKILL.md). Commit and push only when authorized, then resolve the addressed threads.

**Accept when** each comment is fixed or has a stated reason. Do not reply in the maintainer's name.
