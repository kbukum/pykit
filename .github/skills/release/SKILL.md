---
name: release
description: "pykit: Prepare or publish a release through the repository's version, validation, and supply-chain gates."
user-invocable: true
---

# Release

1. Follow [releasing](../../../docs/RELEASING.md) and walk the [security checklist](../../security-checklist.md).
2. Run `make check`; the release workflow does not repeat it.
3. Prepare versions, lockfiles and the dated changelog section.
4. Commit, tag, push and publish only with explicit authorization.

**Accept when** the published versions install, and the workflow run, provenance and SBOM match the tag. Never move a tag or replace a published version.
