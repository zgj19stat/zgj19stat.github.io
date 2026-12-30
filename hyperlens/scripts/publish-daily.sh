#!/bin/sh
# Called inside the Actions data checkout; keep any guides published during collection.
set -eu
next=$1
root=$2
base=$(git rev-parse HEAD)
harvest=$(git rev-parse "$base:state/records.json")
git config user.name 'github-actions[bot]'
git config user.email '41898282+github-actions[bot]@users.noreply.github.com'
for attempt in 1 2 3; do
  if [ "$attempt" != 1 ]; then
    git fetch --depth=1 origin refs/heads/hyperlens-data
    base=$(git rev-parse FETCH_HEAD)
    test "$harvest" = "$(git rev-parse "$base:state/records.json")" || {
      echo 'A newer collection was published; leaving it intact.' >&2
      exit 1
    }
    git show "$base:state/enrichment.json" > "$next/state/enrichment.json"
    if git cat-file -e "$base:state/research.json" 2>/dev/null; then
      git show "$base:state/research.json" > "$next/state/research.json"
    fi
    PYTHONPATH="$root/src" python - "$root" "$next" <<'PY'
from pathlib import Path
import sys
from hyperlens.daily import read
from hyperlens.build import write_json
from hyperlens.dedup import reconcile
from hyperlens.enrich import load_notes, rebuild
root, data = map(Path, sys.argv[1:])
notes = load_notes(data)
state = data / "state"
research = read(state / "research.json") if (state / "research.json").is_file() else {}
reconcile(read(state / "records.json"), notes, research, read(data / "site/meta.json")["prompt_version"])
write_json(state / "enrichment.json", notes)
if research:
    write_json(state / "research.json", research)
rebuild(root, data, notes)
PY
  fi
  rsync -a --delete "$next/site/" site/
  rsync -a --delete "$next/state/" state/
  git add -A -- site state
  snapshot=$(git commit-tree "$(git write-tree)" -m "Hyperlens snapshot $(date -u +%F)")
  if git push --force-with-lease="refs/heads/hyperlens-data:$base" origin "$snapshot:refs/heads/hyperlens-data"; then
    echo "sha=$snapshot" >> "$GITHUB_OUTPUT"
    exit 0
  fi
done
exit 1
