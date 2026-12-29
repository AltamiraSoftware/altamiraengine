#!/usr/bin/env bash
# Synthetic E2E in a clean repo copy. Requires Playwright + Chromium.
set -euo pipefail
cd "$(dirname "$0")/.."
tmp="$(mktemp -d)"
trap 'rm -rf -- "$tmp"' EXIT
mkdir "$tmp/repo" "$tmp/home"
git ls-files -z --cached | tar --no-recursion --null -T - -cf - | tar -xf - -C "$tmp/repo"
# Preserve only the browser installation path, not credentials.
browsers="${PLAYWRIGHT_BROWSERS_PATH:-$HOME/.cache/ms-playwright}"
cd "$tmp/repo"
for smoke in tests/browser/browser_measurement_contract_smoke.py tests/browser/browser_measurement_runtime_smoke.py tests/browser/browser_workspace_smoke.py tests/browser/browser_proposals_smoke.py tests/browser/browser_evidence_smoke.py; do
  env -i PATH="$PATH" HOME="$tmp/home" LANG=C.UTF-8 PLAYWRIGHT_BROWSERS_PATH="$browsers" CHROMIUM_PATH="${CHROMIUM_PATH:-}" python3 "$smoke"
done
printf 'QA Chromium: OK\n'
