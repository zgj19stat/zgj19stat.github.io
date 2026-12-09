"""Build one seven-day snapshot. Expose it only after all joins and checks pass."""

import fcntl
import hashlib
import json
import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import yaml

from .build import build, validate, write_json
from .collect.versions import enrich_versions
from .collect.identity import alias
from .collect.window import candidates, collect, one_hop
from .score import score
from .transport import Unavailable, save


def captured(path, offline, fn):
    if offline:
        if not path.is_file():
            raise ValueError(f"No recorded collection at {path}; run online first")
        return json.loads(path.read_bytes())
    result = fn()
    save(path, json.dumps(result, ensure_ascii=False, allow_nan=False).encode())
    return result


def attach_scores(papers, anchors, exemplars, themes, encoder, cfg):
    scores, thresholds = score(papers, anchors, exemplars, list(themes), encoder, cfg)
    for p, s in zip(papers, scores):
        p["score"] = s
    return thresholds


def restore_versions(rows, known):
    """Carry a prior identity bridge and first appearance into a new harvest."""
    for row in rows:
        prior = [known[key] for value in row["aliases"] if (key := alias(value)) in known]
        if not prior:
            yield row
            continue
        ids = set(row["aliases"]) | {entry[1] for entry in prior}
        dates = [entry[2] for entry in prior if len(entry) > 2]
        if row.get("date"):
            dates.append(row["date"])
        yield dict(row, aliases=sorted(ids), date=min(dates, default=None))


def remember_identities(known, papers, end):
    # A published version keeps the link a visitor saved for its preprint (and vice versa).
    redirects = {}
    for work in papers:
        prior = [known[k][:2] for k in work["aliases"] if k in known]
        first, uid = min(prior, default=(end, work["id"]))
        work["id"] = uid
        work["new"] = first == end
        entry = [first, uid, work["date"]]
        for _, previous_id in prior:
            redirects[previous_id] = entry
        for key in work["aliases"]:
            known[key] = entry
    return {key: redirects.get(entry[1], entry) for key, entry in known.items()}


def bootstrap(args, root, state, cfg, themes, catalog, client, encoder):
    end = args.until or (datetime.now(timezone.utc).date() - timedelta(days=1))
    start = end - timedelta(days=6)
    if start < cfg["sources"]["since"] or end >= datetime.now(timezone.utc).date():
        raise ValueError("Choose seven complete UTC days within the configured coverage")
    work = state / "m1"
    work.mkdir(parents=True, exist_ok=True)
    with (work / "build.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return snapshot(
            work,
            root,
            cfg,
            themes,
            catalog,
            client,
            encoder,
            start.isoformat(),
            end.isoformat(),
            args.min_points,
        )


def snapshot(work, root, cfg, themes, catalog, client, encoder, start, end, minimum):
    anchors = catalog["anchors"]
    examples = yaml.safe_load((root / cfg["exemplars"]["file"]).read_bytes())
    digest = hashlib.sha256()
    for path in (root / "lens.yaml", root / "exemplars.yaml", root.parent / "_data/publications.yml"):
        digest.update(path.read_bytes())
    for a in anchors:
        digest.update(a["embedding"].encode())
    record = work / "observations" / (end + "-" + digest.hexdigest()[:16])

    def fetch():
        rows, exemplars, coverage = collect(client, anchors, catalog, examples, cfg, themes, start, end)
        # Only secondary citation-context coverage may be partial in a successful build.
        errors = [
            msg for msg in coverage["warnings"] if not msg.startswith(("s2-graph:", "Semantic Scholar"))
        ]
        if errors:
            raise Unavailable(", ".join(errors))
        return dict(
            rows=rows,
            exemplars=exemplars,
            coverage=coverage,
            observed_at=datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        )

    primary = captured(record / "primary.json", client.offline, fetch)
    rows, exemplars, coverage = primary["rows"], primary["exemplars"], primary["coverage"]
    current = work / "current"
    index = current / "identities.json"
    known = json.loads(index.read_bytes()) if index.is_file() else {}
    known = {key: entry for key, entry in known.items() if entry[0] <= end}
    rows = list(restore_versions(rows, known))
    initial = candidates(rows, anchors, start, end)
    print(f"{len(initial)} distinct candidates before the core hop", flush=True)
    attach_scores(initial, anchors, exemplars, themes, encoder, cfg)
    core = [p for p in initial if p["score"]["included"] and p["score"]["ring"] == 0]

    def expand():
        neighbours, count = one_hop(client, core, start, end)
        if neighbours:
            neighbours += enrich_versions(client, neighbours, start, end)
        return dict(rows=neighbours, seeds=count)

    core_hash = hashlib.sha256(json.dumps([p["aliases"] for p in core]).encode()).hexdigest()[:16]
    hop = captured(record / ("hop-" + core_hash + ".json"), client.offline, expand)
    all_aliases = {k for w in initial for k in w["aliases"]}
    pool = candidates(rows + list(restore_versions(hop["rows"], known)), anchors, start, end)
    fresh = [w for w in pool if not all_aliases.intersection(w["aliases"])]
    # Cap new identities, never trim an identity bridge back to a primary record.
    keep = {w["id"] for w in fresh[:200]}
    papers = [w for w in pool if w["id"] in keep or all_aliases.intersection(w["aliases"])]
    for w in papers:
        if w["id"] in keep:
            w["sources"] = sorted(set(w["sources"]) | {"openalex-core-hop"})
    thresholds = attach_scores(papers, anchors, exemplars, themes, encoder, cfg)
    report = dict(
        **coverage,
        initial_candidates=len(initial),
        core_seeds=len(core),
        core_seeds_indexed=hop["seeds"],
        hop_found=len(fresh),
        hop_added=len(keep),
        exemplar_title_only=[e["uid"] for e in exemplars if not e["abstract"]],
        thresholds=thresholds,
    )
    identities = remember_identities(known, papers, end)
    snapshots = work / "snapshots"
    snapshots.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work) as staging:
        tmp = Path(staging) / "snapshot"
        tmp.mkdir()
        write_json(tmp / "identities.json", identities)
        write_json(tmp / "candidates.json", papers)
        build(tmp / "site", cfg, themes, anchors, papers, start, end, primary["observed_at"], report)
        check = validate(tmp / "site", minimum)
        path = snapshots / (end + "-" + uuid4().hex[:12])
        os.rename(tmp, path)
        link = Path(staging) / "current"
        link.symlink_to(path.relative_to(work), target_is_directory=True)
        os.replace(link, current)
    return dict(
        window=[start, end], candidates=len(papers), **check, site=str(path / "site"), coverage=report
    )
