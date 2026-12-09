import os
from collections import defaultdict

from ..resolve import CR, OA, S2, inverted, match_title, plain
from ..transport import Unavailable, batches
from .arxiv import preprints
from .identity import alias

FIELDS = "id,doi,display_name,publication_date,type,primary_location,locations,authorships,abstract_inverted_index,referenced_works"


def pages(client, filters):
    page_size = 100
    cursor = "*"
    page_number = 1
    keyed = bool(os.getenv("OPENALEX_API_KEY"))
    while True:
        # Reuse the same first-page query in both modes. OpenAlex requires a key
        # only when advancing the cursor. Basic paging covers bounded queries.
        paging = {"cursor": cursor} if keyed or page_number == 1 else {"page": page_number}
        reply = client.json(OA + "/works", filter=filters, select=FIELDS, per_page=page_size, **paging)
        results = reply["results"]
        yield from results
        if not results or page_number * page_size >= reply["meta"]["count"]:
            break
        page_number += 1
        if keyed:
            nxt = reply["meta"].get("next_cursor")
            if not nxt or nxt == cursor:
                raise Unavailable("Incomplete OpenAlex cursor pagination")
            cursor = nxt
        elif page_number * page_size > 10_000:
            raise Unavailable("OpenAlex query exceeds basic pagination; use a narrower date range or an API key")


def record(w, source):
    loc = w.get("primary_location") or {}
    venue = (loc.get("source") or {}).get("display_name") or ""
    ids = [w["id"], w.get("doi") or ""]
    for locn in w.get("locations") or []:
        for key in ("landing_page_url", "pdf_url"):
            url = locn.get(key) or ""
            if alias(url):
                ids.append(url)
    return dict(
        aliases=ids,
        title=w.get("display_name") or "",
        abstract=inverted(w.get("abstract_inverted_index")),
        date=w.get("publication_date"),
        venue=venue,
        published=(loc.get("source") or {}).get("type") in ("journal", "conference", "book series")
        and w.get("type") != "preprint",
        source=source,
        authors=[dict(name=p["author"]["display_name"], id=p["author"]["id"]) for p in w["authorships"]],
        references=w.get("referenced_works") or [],
    )


def resolve_seeds(client, anchors, examples):
    """Hydrate exemplars from their saved IDs and keep their actual abstracts for scoring."""
    seeds = {}
    for a in anchors:
        if a.get("openalex"):
            seeds[a["openalex"]] = dict(
                title=a["title"],
                key=a["key"],
                refs=a["oa_references"],
                aliases=list(a["ids"].values()) + [a["openalex"]],
            )
    lookup = defaultdict(list)
    for tid, group in examples.items():
        for ex in group:
            lookup[ex["id"]].append(tid)
    items = {}
    for kind, prefix in (("doi", "https://doi.org/"), ("openalex", "https://openalex.org/")):
        ids = [key[len(prefix) :] for key in lookup if key.startswith(prefix)]
        for batch in batches(ids):
            for work in pages(client, kind + ":" + "|".join(batch)):
                items[work["id"]] = work
                if work.get("doi"):
                    items[work["doi"].lower()] = work
    exemplars = []
    for uid, memberships in lookup.items():
        ex = next(ex for ex in examples[memberships[0]] if ex["id"] == uid)
        w = items.get(uid)
        if not w or not match_title(w["display_name"], ex["title"]):
            # Semantic Scholar-only exemplars can be added by the owner as well.
            exemplars.append(dict(title=ex["title"], abstract="", themes=memberships, uid=uid))
            continue
        exemplars.append(
            dict(
                title=ex["title"],
                abstract=inverted(w.get("abstract_inverted_index")),
                themes=memberships,
                uid=uid,
            )
        )
        seeds.setdefault(
            w["id"],
            dict(
                title=ex["title"],
                key=None,
                refs=w.get("referenced_works") or [],
                aliases=[w.get("doi") or "", w["id"]],
            ),
        )

    by_arxiv = {
        alias(e["uid"]): e
        for e in exemplars
        if not e["abstract"] and (alias(e["uid"]) or "").startswith("arxiv:")
    }
    for hit in preprints(client, [k[6:] for k in by_arxiv]):
        e = by_arxiv[hit["aliases"][0]]
        if match_title(hit["title"], e["title"]):
            e["abstract"] = hit["abstract"]
    for e in exemplars:
        if e["abstract"]:
            continue
        if e["uid"].startswith("https://doi.org/"):
            doi = e["uid"].removeprefix("https://doi.org/")
            item = client.json(CR + "/works/" + doi).get("message") or {}
            if item.get("title") and match_title(item["title"][0], e["title"]):
                e["abstract"] = plain(item.get("abstract"))
        elif e["uid"].startswith("https://www.semanticscholar.org/paper/"):
            try:
                item = client.json(S2 + "/paper/" + e["uid"].rsplit("/", 1)[-1], fields="title,abstract")
                if item.get("title") and match_title(item["title"], e["title"]):
                    e["abstract"] = item.get("abstract") or ""
            except Unavailable:
                pass  # Explicitly flagged as title-only in the window report.
    return seeds, exemplars


def graph(client, seeds, start, end):
    dates = f"from_publication_date:{start},to_publication_date:{end}"
    outgoing = defaultdict(set)
    for seed in seeds.values():
        for ref in seed["refs"]:
            outgoing[ref].add(seed.get("key"))
    for field, pool in (("cites", seeds), ("openalex", outgoing)):
        for batch in batches(x.rsplit("/", 1)[-1] for x in pool):
            for w in pages(client, dates + "," + field + ":" + "|".join(batch)):
                r = record(w, "openalex-graph")
                r["cites_anchors"] = [
                    seeds[u]["key"] for u in r["references"] if u in seeds and seeds[u].get("key")
                ]
                r["cited_by_anchors"] = [k for k in outgoing.get(w["id"], ()) if k]
                yield r


def coauthors(client, people, start, end):
    author_ids = "|".join(p["id"].rsplit("/", 1)[-1] for p in people.values())
    filters = f"author.id:{author_ids},from_publication_date:{start},to_publication_date:{end}"
    for w in pages(client, filters):
        yield record(w, "openalex-people")
