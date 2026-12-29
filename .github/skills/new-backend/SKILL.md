---
name: new-backend
description: "pykit: Add an opt-in, config-selected backend implementing the owning module's typed contract."
user-invocable: true
---

# Add a backend adapter

Follow an existing adapter such as `contrib/pykit-cache-redis` or `contrib/pykit-storage-s3`.

1. Create `contrib/pykit-<domain>-<name>/` with the SDK dependency and wire it as in [new-package](../new-package/SKILL.md).
2. Implement the core package's `Protocol`; add a typed, validated config and an explicit registration function.
3. Bound remote calls with timeouts, retry only idempotent operations and raise typed errors.
4. Test behavior and failures without a live service; mark live tests `integration`.

**Accept when** the core default still works without the adapter, importing it has no side effects, and `make check P=pykit-<domain>-<name>` and `make arch` pass.
