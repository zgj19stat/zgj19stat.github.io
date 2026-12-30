"""Publish a staged update with an explicit lease, preserving a concurrent harvest."""

import argparse
import base64
import fcntl
from datetime import date, datetime, timedelta, timezone
import json
import os
import subprocess
import sys
import tempfile
import time

import yaml
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--root", type=Path, required=True)
parser.add_argument("--backend", required=True, choices=["codex", "claude_code"])
parser.add_argument("--checkout", type=Path, help="Actions' authenticated data checkout")
parser.add_argument(
    "--scheduled", action="store_true", help="Stage locally until the full-queue reader is on master"
)
parser.add_argument("--stage-only", action="store_true", help="Save private receipts without publishing")
parser.add_argument("--assess-only", action="store_true", help="Defer reading guides and briefs")
args = parser.parse_args()
root = args.root.resolve()
sys.path.insert(0, str(root / "src"))
from hyperlens import quality
from hyperlens.batch_filter import eligible
from hyperlens.build import guide_cutoff
from hyperlens.dedup import reconcile
from hyperlens.enrich import eligible_for_guide, enrich, has_core_evidence, load_notes, rebuild
from hyperlens.transport import save
from hyperlens.llm import reading

repo = "zgj19stat/zgj19stat.github.io"
state = Path(os.environ.get("HYPERLENS_WORKER_STATE", Path.home() / ".local/state/hyperlens"))
state.mkdir(parents=True, exist_ok=True)


def git(folder, *argv):
    return subprocess.check_output(["git", "-C", str(folder), *argv], text=True).strip()


def combine(data, added, version):
    current = load_notes(data)
    records = json.loads((data / "state/records.json").read_bytes())
    reconcile(records, added, {}, version)
    active = {p["id"]: p["embedding"] for p in records}
    # A retry merges independent backend receipts into the latest canonical state.
    current["cache"].update(added.get("cache", {}))
    for key, item in added.get("papers", {}).items():
        if (
            item.get("version") != version
            or not item.get("judge")
            or item.get("embedding") != active.get(key)
        ):
            continue
        old = current["papers"].get(key)
        if not old or old.get("version") != version or old.get("embedding") != item.get("embedding"):
            current["papers"][key] = item
        elif not old.get("judge") or (
            (old.get("assessment") or {}).get("basis") == "title"
            and (item.get("assessment") or {}).get("basis") == "abstract"
        ):
            current["papers"][key] = item
        elif (
            "core_basis" not in old["judge"]
            and "core_basis" in item["judge"]
            and (item.get("assessment") or {}).get("basis") == "abstract"
        ):
            current["papers"][key] = {**old, **item}
        elif item["judge"] == old["judge"]:
            reading.merge_reading(old, item)
            quality.merge(old, item)
            if item.get("core_since") and not old.get("core_since"):
                old["core_since"] = item["core_since"]
    for day, per_backend in added.get("calls", {}).items():
        for backend, counts in per_backend.items():
            record = current["calls"].setdefault(day, {}).setdefault(backend, {})
            for task, count in counts.items():
                record[task] = max(record.get(task, 0), count)
    for day, brief in added.get("briefs", {}).items():
        current["briefs"].setdefault(day, brief)
    return current


with (state / "worker.lock").open("a") as lock, tempfile.TemporaryDirectory() as tmp:
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit(0)
    cfg = yaml.safe_load((root / "lens.yaml").read_text())
    watch = args.scheduled and not args.stage_only and not args.assess_only
    cursor = state / ("last-collection-" + args.backend + ".json")
    if watch and cursor.is_file() and not (state / "pending-deploy").exists():
        prior = json.loads(cursor.read_bytes())
        remote = subprocess.check_output(
            ["gh", "api", f"repos/{repo}/git/ref/heads/hyperlens-data", "--jq", ".object.sha"],
            text=True,
        ).strip()
        if (remote == prior["revision"] and prior.get("reading_version") == reading.VERSION
                and prior.get("source_version") == reading.SOURCE_VERSION
                and prior.get("quality_version") == quality.VERSION
                and time.time() < prior["check_after"]):
            print("No new collection and no assessment retry due.", flush=True)
            sys.exit(0)
    data = args.checkout or Path(tmp) / "data"
    if not args.checkout:
        subprocess.run(
            [
                "gh",
                "repo",
                "clone",
                repo,
                str(data),
                "--",
                "--branch",
                "hyperlens-data",
                "--single-branch",
                "--depth",
                "1",
            ],
            check=True,
        )
    stage_only = args.stage_only
    if args.scheduled and not stage_only:
        raw = subprocess.check_output(
            ["gh", "api", f"repos/{repo}/contents/hyperlens/lens.yaml?ref=master", "--jq", ".content"]
        )
        released = yaml.safe_load(base64.b64decode(raw))["llm"]["backends"]["codex"]
        stage_only = not (
            released.get("reasoning_effort") == "xhigh"
            and "judge" in released["daily_calls"]
            and released["daily_calls"]["judge"] is None
            and "quality" in released["daily_calls"]
            and released["daily_calls"]["quality"] is None
            and released["models"].get("quality") == cfg["llm"]["backends"]["codex"]["models"]["quality"]
            and released.get("poll_minutes") == cfg["llm"]["backends"]["codex"].get("poll_minutes")
        )
    base = git(data, "rev-parse", "HEAD")
    version = cfg["llm"]["prompt_version"]
    cache = state / ("pending-" + args.backend + ".json")
    ledger = data / "state/enrichment.json"
    if cache.is_file():
        notes = combine(data, json.loads(cache.read_bytes()), version)
        save(ledger, json.dumps(notes, ensure_ascii=False).encode())
    try:
        limits = {"card": 0, "quality": 0} if args.assess_only else None
        enrich(root, data, args.backend, checkpoint=cache, limits=limits)
    finally:
        if ledger.exists():
            save(cache, ledger.read_bytes())
    if not cache.exists():
        sys.exit(0)
    if stage_only:
        print(f"Local assessment results saved to {cache}.", flush=True)
        sys.exit(0)
    added = json.loads(cache.read_bytes())
    research_file = data / "state/research.json"
    research_blob = None
    original_records = git(data, "rev-parse", base + ":state/records.json")
    original_research = research_file.read_bytes() if research_file.exists() else None
    if args.backend == "codex" and not args.assess_only and research_file.exists():
        from hyperlens import audit, directions

        meta = json.loads((data / "site/meta.json").read_bytes())
        end = date.fromisoformat(meta["window"]["end"])
        monday = end - timedelta(days=(end.weekday() + 1) % 7 + 6)
        jobs = [directions]
        if monday >= date.fromisoformat(meta["window"]["start"]):
            jobs.append(audit)
        for job in jobs:
            try:
                job.refresh(root, data, cfg)
            except (OSError, RuntimeError, ValueError, ImportError, subprocess.SubprocessError) as exc:
                print(f"Research update deferred ({job.__name__}): {exc}", flush=True)
        research_blob = research_file.read_bytes()
    for attempt in range(3):
        if attempt:
            git(data, "fetch", "--depth=1", "origin", "refs/heads/hyperlens-data")
            base = git(data, "rev-parse", "FETCH_HEAD")
            # data is an isolated, disposable staging checkout.
            git(data, "checkout", "--detach", "--force", base)
            notes = combine(data, added, version)
            save(ledger, json.dumps(notes, ensure_ascii=False).encode())
            if (
                research_blob is not None
                and git(data, "rev-parse", base + ":state/records.json") == original_records
            ):
                if research_file.exists() and research_file.read_bytes() == original_research:
                    save(research_file, research_blob)
            rebuild(root, data, notes)
        git(data, "add", "--", "site", "state")
        tree = git(data, "write-tree")
        if tree == git(data, "rev-parse", base + "^{tree}"):
            break
        sha = git(
            data,
            "-c",
            "user.name=Hyperlens",
            "-c",
            "user.email=41898282+github-actions[bot]@users.noreply.github.com",
            "commit-tree",
            tree,
            "-m",
            "Hyperlens bilingual reading guides",
        )
        result = subprocess.run(
            [
                "git",
                "-C",
                str(data),
                "push",
                "--force-with-lease=refs/heads/hyperlens-data:" + base,
                "origin",
                sha + ":refs/heads/hyperlens-data",
            ]
        )
        if not result.returncode:
            break
        time.sleep(2)
    else:
        sys.exit("Could not publish with lease. Pending results retained.")
    if args.backend == "codex" and tree != git(data, "rev-parse", base + "^{tree}"):
        save(state / "pending-deploy", sha.encode())
    if args.backend == "codex" and (state / "pending-deploy").exists():
        subprocess.run(
            [
                "gh",
                "api",
                "--method",
                "POST",
                f"repos/{repo}/dispatches",
                "-f",
                "event_type=hyperlens-updated",
            ],
            check=True,
        )
        (state / "pending-deploy").unlink()
    cache.unlink(missing_ok=True)
    if watch:
        meta = json.loads((data / "site/meta.json").read_bytes())
        records = eligible(json.loads((data / "state/records.json").read_bytes()), cfg)
        notes = load_notes(data)
        cutoff = guide_cutoff(meta["window"]["end"])
        review_day = max(meta["window"]["end"], datetime.now(timezone.utc).date().isoformat())
        pending = meta["counts"]["screened"] < meta["counts"]["screening_pool"] or any(
            eligible_for_guide(p, entry, cutoff, meta["window"]["end"])
            or (has_core_evidence(entry.get("judge") or {}, entry.get("assessment"))
                and quality.due(entry, review_day))
            for p in records
            if p["score"]["included"]
            for entry in (notes["papers"].get(p["id"], {}),)
        )
        delay = 3600 if pending else 86400
        revision = sha if tree != git(data, "rev-parse", base + "^{tree}") else base
        save(cursor, json.dumps(dict(revision=revision, reading_version=reading.VERSION,
                                     source_version=reading.SOURCE_VERSION, quality_version=quality.VERSION,
                                     check_after=time.time() + delay)).encode())
