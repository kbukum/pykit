---
name: commit
description: "pykit: Commit the authorized staged change with a concise Conventional Commit message; only when asked."
user-invocable: true
---

# Commit

1. Check `git status --short` and `git diff --cached`; stage only one coherent change.
2. Write `type(scope): imperative subject` (`feat`, `fix`, `docs`, `refactor`, `test`, `ci`, `build`, `chore`). Scope is the package without `pykit-`. Add a body only when the reason is not obvious.
3. Add trailers only when the requester asks for them. No plan, step or session references.
4. Commit. Let the hooks run; never use `--no-verify`, and never amend or rewrite pushed history.

**Accept when** the commit holds exactly the intended change and the hooks passed. Push only when asked.
