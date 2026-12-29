---
name: create-branch
description: "pykit: Create a change-named kbukum/ branch from an up-to-date main when starting new work."
user-invocable: true
---

# Create a branch

1. `git fetch origin`, then `git switch -c kbukum/<change> origin/main`. Use another base only when asked to stack on it.
2. Name the change, such as `kbukum/storage-s3-multipart`; never a plan, step or session.

**Accept when** the branch starts at the requested base and carries only intended edits. Do not commit or push here.
