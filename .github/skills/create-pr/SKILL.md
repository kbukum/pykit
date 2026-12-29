---
name: create-pr
description: "pykit: Open a draft pull request using the repository template; only when explicitly asked."
user-invocable: true
---

# Open a pull request

1. Confirm the branch is pushed and `git log --oneline origin/<base>..HEAD` holds only this change.
2. Fill every section of the [template](../../PULL_REQUEST_TEMPLATE.md): what and why at capability level, gates actually run, breaking changes. Tick only what is true.
3. `gh pr create --draft --base <base> --title "<conventional title>" --body-file <file>`.

**Accept when** a reviewer can judge the change from the description and the URL is reported. Request no reviewers unless asked.
