"""Reversible screening for batches of distinct papers sharing a title template."""

from collections import defaultdict

from .catalog import normalized
from .dedup import fingerprint


def _ids(paper):
    return {paper["id"], *paper.get("aliases", [])}


def _registrants(paper):
    # Shared deposits are not evidence of a common publisher.
    return {
        key.split("/", 1)[0] for key in _ids(paper)
        if key.startswith("doi:10.") and "/" in key
    } - {"doi:10.5281", "doi:10.48550"}


def _insertion(base, words):
    extra = len(words) - len(base)
    if extra not in (1, 2):
        return False
    # Require four unchanged words on each side, with no substitutions.
    return any(words[:i] == base[:i] and words[i + extra:] == base[i:]
               for i in range(4, len(base) - 3))


def flagged(papers, cfg):
    policy = cfg["scoring"].get("batch_filter", {})
    if not policy.get("enabled"):
        return {}
    groups = defaultdict(list)
    for p in papers:
        title = p.get("title", "")
        if not p.get("date") or len(normalized(title).split()) < 10:
            continue
        authors = tuple(normalized(a.get("name") or "") for a in p.get("authors", []))
        if authors and all(authors):
            # The archived digest includes the original title, so require exact
            # title equality before using it to distinguish abstract texts.
            groups[p["date"], title, authors].append(p)

    hits = {}
    templates = defaultdict(set)
    for (day, title, _), group in groups.items():
        if len(group) < 3:
            continue
        evidence = defaultdict(set)
        for p in group:
            digest = fingerprint(p)
            if digest:
                evidence[None].add(digest)
                for prefix in _registrants(p):
                    evidence[prefix].add(digest)
        if len(evidence[None]) < 3:
            continue
        hits.update((p["id"], "exact") for p in group)
        for prefix, digests in evidence.items():
            if prefix and len(digests) >= 3:
                templates[day, prefix].add(tuple(normalized(title).split()))

    # Only the original batch can seed a template. Never chain through variants.
    if policy.get("include_variants") and templates:
        for p in papers:
            if p["id"] in hits:
                continue
            words = tuple(normalized(p.get("title", "")).split())
            if any(_insertion(base, words) for prefix in _registrants(p)
                   for base in templates.get((p.get("date"), prefix), ())):
                hits[p["id"]] = "variant"

    allowed = set(policy.get("allow_ids", []))
    if allowed:
        for p in papers:
            if allowed.intersection(_ids(p)):
                hits.pop(p["id"], None)
    return hits


def eligible(papers, cfg):
    blocked = flagged(papers, cfg)
    return [p for p in papers if p["id"] not in blocked]


def citation_candidates(initial, archived, cfg):
    """Check late arrivals against earlier harvests before expanding citations."""
    prior = {key: p for p in archived for key in _ids(p)}
    history = {p["id"]: p for p in archived}
    for p in initial:
        old = prior.get(p["id"]) or next((prior[k] for k in p.get("aliases", []) if k in prior), None)
        if not old:
            history[p["id"]] = p
            continue
        record = p if not fingerprint(old) and fingerprint(p) else old
        history[old["id"]] = dict(record, id=old["id"], aliases=sorted(_ids(old) | _ids(p)))
    blocked = flagged(history.values(), cfg)
    aliases = {key for p in history.values() if p["id"] in blocked for key in _ids(p)}
    return [p for p in initial if aliases.isdisjoint(_ids(p))]
