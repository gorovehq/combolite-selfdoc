#!/usr/bin/env bash
# Build the browsable API documentation from docstrings (master §1 docs mandate).
# pdoc renders the (ruff-D-enforced) docstrings to HTML. The output (docs/api/) is a BUILD
# ARTIFACT — git-ignored, built locally / in CI / on release, not committed (§1 proportionality).
# Needs the docs extra:  pip install -e '.[docs]'
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$here"
PY="${PY:-.venv/bin/python}"
out="${1:-docs/api}"
"$PY" -m pdoc combolite_selfdoc -o "$out"
echo "API docs built -> $out/index.html" >&2
