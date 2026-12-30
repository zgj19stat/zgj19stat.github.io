"""Build one seven-day snapshot. Expose it only after all joins and checks pass."""

import fcntl
import hashlib
import json
import os
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import yaml

from .batch_filter import citation_candidates
from .daily import harvest_start, read
from .dedup import consolidate, join_history, reconcile
from .build import build, validate, write_json
from .collect.versions import enrich_versions
from .catalog import normalized
from .collect.identity import alias
from .collect.window import candidates, collect, one_hop, work_ids
from .score import score
from .transport import Transient, Unavailable, save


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
        yield dict(row, aliases=sorted(ids), known_first=min(dates, default=None))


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
    previous = getattr(args, "previous", None)
    history = read(previous / "site/meta.json")["window"] if previous else None
    historical = getattr(args, "command", None) == "backfill"
    if historical:
        end = date.fromisoformat(history["start"]) - timedelta(days=1)
        start = args.since or max(cfg["sources"]["since"], end - timedelta(days=6))
        if start > end:
            raise ValueError("The historical slice must precede the existing snapshot")
    else:
        start = harvest_start(history, end) if history else end - timedelta(days=6)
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
            previous=previous,
            historical=historical,
        )


def snapshot(work, root, cfg, themes, catalog, client, encoder, start, end, minimum, previous=None, historical=False):
    anchors = catalog["anchors"]
    prior = read(previous / "site/meta.json") if previous else {}
    daily = previous is not None and not historical
    pending = prior.get("collection", {}).get("pending_since", {}) if daily else None
    if pending:
        # Reconstruct the original candidate set for version matching and the core hop.
        for key in ("openalex-version", "openalex-core-hop"):
            start = min(start, pending.get(key, start))
    examples = yaml.safe_load((root / cfg["exemplars"]["file"]).read_bytes())
    digest = hashlib.sha256(b"verified-arxiv-v1")
    if previous:
        digest.update((start + ("-historical-v2" if historical else "")).encode())
    for path in (root / "lens.yaml", root / "exemplars.yaml", root.parent / "_data/publications.yml"):
        digest.update(path.read_bytes())
    for a in anchors:
        digest.update(a["embedding"].encode())
    record = work / "observations" / (end + "-" + digest.hexdigest()[:16])

    def fetch():
        rows, exemplars, coverage = collect(client, anchors, catalog, examples, cfg, themes, start, end,
                                            historical=historical, pending=pending)
        return dict(
            rows=rows,
            exemplars=exemplars,
            coverage=coverage,
            observed_at=datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        )

    primary = captured(record / "primary.json", client.offline, fetch)
    rows, exemplars, coverage = primary["rows"], primary["exemplars"], primary["coverage"]
    current = work / "current"
    index = previous / "state/versions.json" if previous else current / "versions.json"
    previous_window = prior["window"] if previous else {"start": start, "end": end}
    field_start = min(start, previous_window["start"])
    field_end = max(end, previous_window["end"])
    known = json.loads(index.read_bytes()) if index.is_file() else {}
    known = {key: entry for key, entry in known.items() if entry[0] <= field_end}
    rows = list(restore_versions(rows, known))
    initial = candidates(rows, anchors, field_start, end)
    print(f"{len(initial)} distinct candidates before the core hop", flush=True)
    archived = read(previous / "state/records.json") if previous else []
    seeds = citation_candidates(initial, archived, cfg)
    attach_scores(seeds, anchors, exemplars, themes, encoder, cfg)
    core = [p for p in seeds if p["score"]["included"] and p["score"]["ring"] == 0]

    def expand():
        try:
            neighbours, count = one_hop(client, core, start, end)
            if neighbours:
                neighbours += enrich_versions(client, neighbours, start, end)
        except Unavailable as exc:
            if daily and isinstance(exc, Transient):
                return dict(rows=[], seeds=0, warning=f"openalex-core-hop: {exc}")
            if not historical or not str(exc).startswith(("HTTP 401: api.openalex.org", "HTTP 429: api.openalex.org")):
                raise
            return dict(rows=[], seeds=0, warning=f"openalex-core-hop: {exc}")
        return dict(rows=neighbours, seeds=count)

    core_hash = hashlib.sha256(json.dumps([p["aliases"] for p in core]).encode()).hexdigest()[:16]
    hop = captured(record / ("hop-" + core_hash + ".json"), client.offline, expand)
    all_aliases = {k for w in initial for k in w["aliases"]}
    pool = candidates(rows + list(restore_versions(hop["rows"], known)), anchors, field_start, end)
    fresh = [w for w in pool if not all_aliases.intersection(w["aliases"])]
    # Cap new identities, never trim an identity bridge back to a primary record.
    keep = {w["id"] for w in fresh[:200]}
    papers = [w for w in pool if w["id"] in keep or all_aliases.intersection(w["aliases"])]
    for w in papers:
        if w["id"] in keep:
            w["sources"] = sorted(set(w["sources"]) | {"openalex-core-hop"})
    from .enrich import load_notes, materialize
    notes = load_notes(previous) if previous else {"papers": {}, "briefs": {}}
    version = cfg["llm"]["prompt_version"]
    identities = remember_identities(known, papers, end)
    if previous:
        papers = join_history(archived, papers, identities, field_end, notes, version)
        own_ids = {key for a in anchors for key in work_ids(a)}
        own_titles = {normalized(a["title"]) for a in anchors}
        papers = [p for p in papers if not own_ids.intersection(p["aliases"]) and normalized(p["title"]) not in own_titles]
        current_keys = {a["key"] for a in anchors}
        for p in papers:
            for role in ("cites_anchors", "cited_by_anchors"):
                p[role] = sorted(current_keys.intersection(p[role]))
    papers, retired = consolidate(papers, identities, notes, field_end, version)
    thresholds = attach_scores(papers, anchors, exemplars, themes, encoder, cfg)
    research_path = previous / "state/research.json" if previous else None
    research = read(research_path) if research_path and research_path.is_file() else {}
    reconcile(papers, notes, research, version)
    report = dict(
        **coverage,
        duplicates_merged=len(retired),
        initial_candidates=len(initial),
        harvest_window={"start": start, "end": end},
        core_seeds=len(core),
        core_seeds_indexed=hop["seeds"],
        hop_found=len(fresh),
        hop_added=len(keep),
        exemplar_title_only=[e["uid"] for e in exemplars if e.get("title_only", not e.get("abstract"))],
        thresholds=thresholds,
    )
    report["warnings"] = coverage["warnings"] + ([hop["warning"]] if hop.get("warning") else [])
    if daily and hop.get("warning"):
        report["pending_since"]["openalex-core-hop"] = start
    if historical:
        report["pending_since"] = prior["collection"].get("pending_since", {})
    if "cache" in catalog:
        report["deferred_refresh"] = catalog["cache"]["deferred"]
    snapshots = work / "snapshots"
    snapshots.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work) as staging:
        tmp = Path(staging) / "snapshot"
        tmp.mkdir()
        write_json(tmp / "versions.json", identities)
        write_json(tmp / "candidates.json", papers)
        if "cache" in catalog:
            write_json(tmp / "catalog-cache.json", catalog["cache"])
        if previous and (previous / "state/enrichment.json").exists():
            write_json(tmp / "enrichment.json", notes)
        write_json(tmp / "anchor-abstracts.json", {
            a["key"]: a["abstract"] for a in anchors
            if a.get("abstract_source", "").startswith("https://arxiv.org/abs/")
               or a.get("abstract_source") == "owner"
        })
        if historical or research.get("enabled"):
            research.update(enabled=True, coauthors=sorted(p["id"] for p in catalog["people"].values() if p["id"]))
            if historical:
                research.setdefault("history", {})[start] = dict(end=end, rows=coverage["rows"], warnings=report["warnings"])
            write_json(tmp / "research.json", research)
        build(tmp / "site", cfg, themes, anchors, materialize(papers, notes, cfg, thresholds),
              field_start, field_end, primary["observed_at"], report, research, encoder.directory.parent if research.get("directions") else None)
        check = validate(tmp / "site", minimum)
        path = snapshots / (end + "-" + uuid4().hex[:12])
        os.rename(tmp, path)
        link = Path(staging) / "current"
        link.symlink_to(path.relative_to(work), target_is_directory=True)
        os.replace(link, current)
    return dict(
        window=[field_start, field_end], candidates=len(papers), **check, site=str(path / "site"), coverage=report
    )
