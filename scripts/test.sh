#!/usr/bin/env bash
# Runs the Python tests: each folder under tests/ is one suite, discovered with
# the standard library's unittest. Folder names may hold hyphens (tests/step-reader),
# so each is its own top-level directory rather than a package.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export PYTHONDONTWRITEBYTECODE=1
shopt -s nullglob

for suite in "$REPO_ROOT"/tests/*/; do
  echo "Testing: $(basename "$suite")"
  python3 -m unittest discover -s "$suite" -t "$suite"
done
