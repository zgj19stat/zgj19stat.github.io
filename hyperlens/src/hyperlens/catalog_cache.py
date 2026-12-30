"""Reuse verified metadata and SPECTER vectors without retaining publisher text."""

from collections import defaultdict
from datetime import date, datetime, timezone
import hashlib
import json

from .collect.openalex import resolve_seeds
from .daily import read
from .embed import REVISION
from .resolve import coauthor_ids, journal_ids, resolve_anchors, verify_profiles
from .transport import Transient


def fingerprint(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def resolve_daily(client, root, anchors, cfg, examples, previous, encoder, today=None):
    today = today or datetime.now(timezone.utc).date()
    state = previous / "state"
    path = state / "catalog-cache.json"
    cache = read(path) if path.is_file() else {}
    profile = fingerprint([1, REVISION, cfg["owner"], cfg["people_always_screened"], cfg["sources"]["journals"]])
    if cache.get("profile") != profile:
        cache = {}
    old = cache.get("works", {})
    texts = read(state / "anchor-abstracts.json") if (state / "anchor-abstracts.json").is_file() else {}
    signatures = {}
    for a in anchors:
        key = a["key"]
        supplied = root / "abstracts" / (key + ".txt")
        signatures[key] = fingerprint([a["title"], a["ids"], supplied.read_text() if supplied.exists() else None])

    def age(record):
        return (today - date.fromisoformat(record["verified"])).days

    def usable(a):
        saved = old.get(a["key"])
        if not saved or saved["signature"] != signatures[a["key"]] or not 0 <= age(saved) <= 30:
            return False
        if saved["abstract_source"] == "owner" or saved["abstract_source"].startswith("https://arxiv.org/abs/"):
            if not texts.get(a["key"]):
                return False
        try:
            encoder.encode([{"embedding": saved["embedding"]}])
        except (OSError, ValueError):
            return False
        return True

    reuse = {a["key"] for a in anchors if usable(a)}
    changed = set(signatures) - reuse
    refresh = changed | {k for k in reuse if age(old[k]) >= 7}
    stale = []
    resolved = {}
    verified = cache.get("verified")
    try:
        if refresh or old.keys() != signatures.keys():
            targets = [dict(a) for a in anchors if a["key"] in refresh]
            owner, new_evidence = resolve_anchors(client, root, targets, cfg)
            evidence = defaultdict(list, new_evidence)
            for name, person in cache.get("people", {}).items():
                evidence[name].extend(row for row in person["evidence"] if row["work"] in reuse - refresh)
            people = coauthor_ids(client, evidence, cfg["people_always_screened"])
            if not cache or age(cache) >= 7:
                journals = journal_ids(client, cfg["sources"]["journals"])
                verified = today.isoformat()
            else:
                journals = cache["journals"]
            verify_profiles(cfg, owner, people, journals)
            resolved = {a["key"]: a for a in targets}
        else:
            owner, people, journals = cache["owner"], cache["people"], cache["journals"]
    except Transient:
        if client.offline or changed or old.keys() != signatures.keys():
            raise
        stale.append("catalog")
        owner, people, journals = cache["owner"], cache["people"], cache["journals"]
    verify_profiles(cfg, owner, people, journals)
    for a in anchors:
        key = a["key"]
        if key in resolved:
            a.update(resolved[key])
        else:
            saved = old[key]
            a.update({k: saved[k] for k in ("openalex", "oa_references", "embedding", "abstract_source")})
            if key in texts and (a["abstract_source"] == "owner" or a["abstract_source"].startswith("https://arxiv.org/abs/")):
                a["abstract"] = texts[key]
    encoder.encode(anchors)
    works = {
        a["key"]: dict(signature=signatures[a["key"]], openalex=a["openalex"], oa_references=a["oa_references"],
                       abstract_source=a["abstract_source"], embedding=a["embedding"],
                       verified=today.isoformat() if a["key"] in resolved else old[a["key"]]["verified"])
        for a in anchors
    }
    # Seed sets include the owner's reference lists. Invalidate them whenever those lists change.
    signature = fingerprint([examples, signatures, [(a["key"], a["openalex"], a["oa_references"]) for a in anchors]])
    seeds = cache.get("seeds", {})
    valid = seeds.get("signature") == signature and 0 <= age(seeds) <= 30
    if valid:
        try:
            encoder.encode(seeds["exemplars"])
        except (OSError, ValueError):
            valid = False
    if not valid or age(seeds) >= 7:
        try:
            graph, exemplars = resolve_seeds(client, anchors, examples)
            encoder.encode(exemplars)
            seeds = dict(signature=signature, verified=today.isoformat(), graph=graph, exemplars=[
                dict(uid=e["uid"], themes=e["themes"], title=e["title"],
                     embedding=e["embedding"], title_only=not e["abstract"]) for e in exemplars
            ])
        except Transient:
            if client.offline or not valid:
                raise
            stale.append("exemplars")
    print(f"Verified catalog: {len(anchors)-len(resolved)} anchors reused, {len(resolved)} refreshed, "
          f"deferred refreshes: {stale}", flush=True)
    return dict(profile=profile, works=works, seeds=seeds, owner=owner, people=people, journals=journals,
                verified=verified, deferred=stale)
