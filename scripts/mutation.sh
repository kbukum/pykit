#!/usr/bin/env bash
# Mutation-test one core package with cosmic-ray. Mutants run in place; cosmic-ray restores every file.
set -euo pipefail

package="$1"
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$root/core"
[[ -d "packages/$package/src" ]] || { echo "unknown core package: $package" >&2; exit 2; }

out="$root/.cache/mutation"
mkdir -p "$out"
config="$out/$package.toml"
session="$out/$package.sqlite"
cat >"$config" <<EOF
[cosmic-ray]
module-path = "packages/$package/src"
timeout = 120.0
excluded-modules = []
test-command = "python -m pytest packages/$package/tests -x -q -p no:xdist -o addopts=--import-mode=importlib"

[cosmic-ray.distributor]
name = "local"
EOF

run=(uv run --all-packages --all-extras --group tools)
"${run[@]}" cosmic-ray baseline "$config"
"${run[@]}" cosmic-ray init --force "$config" "$session"
"${run[@]}" cosmic-ray exec "$config" "$session"
"${run[@]}" cr-report "$session" --surviving-only | tee "$out/$package.txt"
"${run[@]}" cr-rate "$session" | xargs echo "surviving mutants (%):" | tee -a "$out/$package.txt"
