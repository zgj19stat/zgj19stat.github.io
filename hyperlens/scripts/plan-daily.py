"""Freeze the UTC target after checkout and skip overlapping schedule deliveries."""
from datetime import datetime, timedelta, timezone, date
import json
import os
from pathlib import Path
import sys


def plan(path, force=False):
    target = datetime.now(timezone.utc).date() - timedelta(days=1)
    latest = date.fromisoformat(json.loads(path.read_bytes())["window"]["end"])
    if latest > target:
        raise ValueError("Refusing to rewind the published window")
    print(f"Published through {latest}, target {target}, force={force}", file=sys.stderr)
    print(f"target={target}")
    print("due=" + str(force or latest < target).lower())


if __name__ == "__main__":
    plan(Path(sys.argv[1]), os.environ.get("FORCE") == "true")
