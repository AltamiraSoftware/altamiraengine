#!/usr/bin/env bash
# Synthetic regression in a throwaway copy of tracked working-tree files.
# No user config, persistent data, or inherited credentials.
set -euo pipefail
cd "$(dirname "$0")/.."
tmp="$(mktemp -d)"
trap 'rm -rf -- "$tmp"' EXIT
mkdir "$tmp/repo" "$tmp/home"
git ls-files -z --cached | tar --no-recursion --null -T - -cf - | tar -xf - -C "$tmp/repo"
cd "$tmp/repo"
env -i PATH="$PATH" HOME="$tmp/home" LANG=C.UTF-8 python3 -m unittest discover -s tests -t . -q
env -i PATH="$PATH" HOME="$tmp/home" LANG=C.UTF-8 node --check static/app.js
env -i PATH="$PATH" HOME="$tmp/home" LANG=C.UTF-8 node --check static/research.js
env -i PATH="$PATH" HOME="$tmp/home" LANG=C.UTF-8 node --check static/policy.js
env -i PATH="$PATH" HOME="$tmp/home" LANG=C.UTF-8 node --test tests/web/presentation.test.js
