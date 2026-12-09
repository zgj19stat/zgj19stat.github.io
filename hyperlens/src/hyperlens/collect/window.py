from ..catalog import normalized
from ..resolve import match_title
from ..transport import Unavailable, batches
from . import arxiv, crossref, openalex, s2
from .identity import alias, arxiv_month, merge
from .versions import enrich_versions


def work_ids(a):
    ids = set()
    for kind, value in a["ids"].items():
        if kind in ("arxiv", "doi"):
            ids.add(alias(kind + ":" + value))
    if a.get("openalex"):
        ids.add(alias(a["openalex"]))
    return ids


def graph_id(ids):
    for prefix, label in (("doi:", "DOI:"), ("arxiv:", "ARXIV:"), ("s2:", "")):
        for uid in sorted(ids):
            if uid.startswith(prefix):
                return label + uid[len(prefix) :]
    return None


def collect(client, anchors, catalog, examples, cfg, themes, start, end, *, historical=False):
    rows, warnings, counts = [], set(), {}
    seeds, exemplars = openalex.resolve_seeds(client, anchors, examples)

    def ingest(name, records):
        before = len(rows)
        try:
            rows.extend(records)
        except Unavailable as exc:
            warnings.add(f"{name}: {exc}")
            if client.offline and "cache miss" in str(exc).lower():
                raise
        counts[name] = len(rows) - before

    arxiv_records = arxiv.submissions if historical else arxiv.records
    ingest("arxiv", arxiv_records(client, start, end, cfg, themes))
    ingest("crossref", crossref.records(client, cfg["sources"]["journals"], start, end, historical=historical))
    ingest("openalex-people", openalex.coauthors(client, catalog["people"], start, end))
    ingest("openalex-graph", openalex.graph(client, seeds, start, end))
    s2_seeds = []
    for a in anchors:
        pid = graph_id(work_ids(a))
        if not pid and a["ids"].get("pmlr"):
            from ..resolve import S2

            try:
                hit = client.json(S2 + "/paper/search/match", query=a["title"], fields="title")
                matches = [
                    w["paperId"] for w in hit.get("data") or [] if match_title(w["title"], a["title"])
                ]
                pid = matches[0] if len(matches) == 1 else None
            except Unavailable as exc:
                warnings.add(f"Semantic Scholar title lookup: {exc}")
        if pid:
            s2_seeds.append((pid, a["key"]))
    # OpenAlex serves both graph directions for indexed exemplars. Use S2 for
    # uncovered exemplar seeds and for citation contexts around the owner's work.
    oa_aliases = {alias(v) for s in seeds.values() for v in s["aliases"]}
    for ex in exemplars:
        uid = alias(ex["uid"])
        pid = graph_id([uid]) if uid else None
        if uid not in oa_aliases and pid:
            s2_seeds.append((pid, None))
    ingest("s2-graph", s2.edges(client, s2_seeds, start, end, warnings))
    # Capture version evidence before filtering historical first appearances.
    versions = enrich_versions(client, rows, start, end, known_submissions=historical)
    rows.extend(versions)
    counts["version_records"] = len(versions)
    return rows, exemplars, dict(rows=counts, warnings=sorted(warnings))


def candidates(rows, anchors, start, end):
    owners = {i for a in anchors for i in work_ids(a)}
    titles = {normalized(a["title"]) for a in anchors}
    refs = {a["key"]: {alias(r) for r in a["oa_references"]} for a in anchors}
    selected = []
    for w in merge(rows):
        ids = set(w["aliases"])
        if (
            ids & owners
            or normalized(w["title"]) in titles
            or any(arxiv_month(i) and arxiv_month(i) < start[:7] for i in ids)
            or (any(i.startswith("arxiv:") for i in ids) and not w["arxiv_first"])
            or not w["date"]
            or not start <= w["date"] <= end
        ):
            continue
        outgoing = set(w["references"])
        w["cites_anchors"] = sorted(
            set(w["cites_anchors"]) | {a["key"] for a in anchors if outgoing & work_ids(a)}
        )
        w["cited_by_anchors"] = sorted(
            set(w["cited_by_anchors"]) | {k for k, ref in refs.items() if ids & ref}
        )
        selected.append(w)
    return selected


def one_hop(client, papers, start, end):
    """Fetch neighbours of first-pass core papers; admit at most 200 additional identities."""
    lookup = {"openalex": set(), "doi": set()}
    for p in papers:
        ids = p["aliases"]
        oa = next((i[3:] for i in ids if i.startswith("oa:")), None)
        if oa:
            lookup["openalex"].add(oa)
        else:
            for i in ids:
                if i.startswith("doi:"):
                    lookup["doi"].add(i[4:])
                elif i.startswith("arxiv:"):
                    lookup["doi"].add("10.48550/arxiv." + i[6:])
    seeds = {}
    for field, keys in lookup.items():
        for batch in batches(keys):
            for w in openalex.pages(client, field + ":" + "|".join(batch)):
                seeds[w["id"]] = dict(key=None, refs=w.get("referenced_works") or [])
    return list(openalex.graph(client, seeds, start, end)), len(seeds)
