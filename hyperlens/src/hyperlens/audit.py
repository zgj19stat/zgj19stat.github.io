"""Estimate missed in-scope papers using a stratified audit of collected records."""

import hashlib
import shutil
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from .build import write_json
from .daily import read
from .enrich import enrich, load_notes, materialize, rebuild


def draw(excluded, end):
    """Four bands by best theme score, at most ten sampled within each band."""
    ordered = sorted(excluded, key=lambda p: (max(p["score"]["scores"].values()), p["id"]))
    return [
        sorted(
            ordered[i * len(ordered) // 4 : (i + 1) * len(ordered) // 4],
            key=lambda p: hashlib.sha256((end + "\0" + p["id"]).encode()).digest(),
        )
        for i in range(4)
    ]


def estimate(weeks):
    rng = np.random.default_rng(42)
    missed_lower = np.zeros(8000)
    missed_upper = np.zeros(8000)
    included, missed, audited, unknown = 0, 0.0, 0, 0
    for week in weeks:
        included += week["included"]
        for band in week["bands"]:
            population = band["population"]
            grades = [s["grade"] for s in band["sample"]]
            if not population:
                continue
            n = len(grades)
            positives = sum(g is not None and g > 0 for g in grades)
            missing = sum(g is None for g in grades)
            if n < min(population, 10) or n == missing:
                return None
            audited += n
            unknown += missing
            missed += population * positives / (n - missing)
            for bound, fraction in ((missed_lower, positives / n), (missed_upper, (positives + missing) / n)):
                bound += population * (
                    fraction if n == population else rng.binomial(n, fraction, len(bound)) / n
                )
    if included <= 0 or audited == 0:
        return None
    return dict(
        recall=included / (included + missed),
        lower=float(np.quantile(included / (included + missed_upper), 0.05)),
        upper=float(np.quantile(included / (included + missed_lower), 0.95)),
        weeks=len(weeks),
        audited=audited,
        unknown=unknown,
        included=included,
        missed=missed,
        start=weeks[0]["start"],
        end=weeks[-1]["end"],
    )


def refresh(root: Path, data: Path, cfg, *, until=None):
    meta = read(data / "site/meta.json")
    end = date.fromisoformat(meta["window"]["end"])
    end = until or (end - timedelta(days=(end.weekday() + 1) % 7))
    if end > date.fromisoformat(meta["window"]["end"]):
        raise ValueError("Audit window exceeds the collected dates")
    start = (end - timedelta(days=6)).isoformat()
    end = end.isoformat()
    if start < meta["window"]["start"]:
        raise ValueError("Collect all seven days before auditing this week")
    path = data / "state/research.json"
    research = read(path) if path.is_file() else {"enabled": True}
    weeks = research.setdefault("audit_weeks", {})
    if end in weeks:
        return
    raw = read(data / "state/records.json")
    raw = [p for p in raw if start <= p["date"] <= end]
    if not raw:
        raise ValueError("No collected records in the audit window")
    current = materialize(raw, load_notes(data), cfg, meta["collection"].get("thresholds"))
    included = sum(p["score"]["included"] for p in current)
    excluded = [p for p in current if not p["score"]["included"]]
    strata = draw(excluded, end)
    sample = [p for band in strata for p in band[:10] if not p.get("judgement")]
    evaluated = {p["id"]: p for p in excluded if p.get("judgement")}
    if sample:
        with TemporaryDirectory(prefix="hyperlens-audit-") as directory:
            scratch = Path(directory)
            (scratch / "site").mkdir()
            for name in ("lens.json", "meta.json"):
                shutil.copy2(data / "site" / name, scratch / "site" / name)
            anchor_path = data / "state/anchor-abstracts.json"
            if anchor_path.is_file():
                (scratch / "state").mkdir()
                shutil.copy2(anchor_path, scratch / "state" / anchor_path.name)
            checkpoint = data / f".audit-{end}.json"
            if checkpoint.is_file():
                (scratch / "state").mkdir(exist_ok=True)
                shutil.copy2(checkpoint, scratch / "state/enrichment.json")
            write_json(scratch / "state/records.json", sample)
            added = enrich(
                root,
                scratch,
                "codex",
                assessment_ids={p["id"] for p in sample},
                limits={"card": 0, "brief": 0},
                checkpoint=checkpoint,
            )
        evaluated.update(
            {
                key: dict(judgement=v["judge"], assessment=v["assessment"])
                for key, v in added["papers"].items()
                if v.get("judge")
            }
        )
    bands = []
    for band in strata:
        results = []
        for p in band[:10]:
            judged = evaluated.get(p["id"])
            if judged is None:
                raise ValueError(f"Audit judgement is pending for {p['id']}")
            provisional = (judged.get("assessment") or {}).get("basis") == "title"
            results.append(dict(id=p["id"], grade=None if provisional else judged["judgement"]["grade"]))
        bands.append(dict(population=len(band), sample=results))
    weeks[end] = dict(start=start, end=end, included=included, bands=bands)
    # Only pool consecutive weeks. Missing weeks are visible through the reported sample span.
    consecutive = []
    cursor = date.fromisoformat(max(weeks))
    for _ in range(8):
        latest = weeks.get(cursor.isoformat())
        if latest is None:
            break
        consecutive.insert(0, latest)
        cursor -= timedelta(days=7)
    research["audit"] = estimate(consecutive)
    write_json(path, research)
    rebuild(root, data, load_notes(data))
    print(research["audit"], flush=True)
