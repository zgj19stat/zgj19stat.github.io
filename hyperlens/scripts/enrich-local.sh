#!/bin/sh
# The source must be a reviewed checkout. All data edits happen in a separate clone.
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
exec "${HYPERLENS_PYTHON:-python3}" "$root/scripts/publish-enrichment.py" --root "$root" --backend codex "$@"
