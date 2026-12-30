"""Join versions through shared persistent identifiers, including transitive matches."""

import re
from urllib.parse import unquote


def alias(value):
    value = unquote(value.strip())
    lower = value.lower()
    for prefix in ("https://doi.org/", "http://doi.org/", "https://dx.doi.org/", "http://dx.doi.org/", "doi:"):
        if lower.startswith(prefix):
            value = value[len(prefix) :]
            lower = value.lower()
            break
    if lower.startswith("10.48550/arxiv."):
        return "arxiv:" + re.sub(r"v\d+$", "", lower.split("arxiv.", 1)[1])
    if lower.startswith("10."):
        return "doi:" + lower
    if lower.startswith(
        ("arxiv:", "https://arxiv.org/abs/", "http://arxiv.org/abs/", "https://arxiv.org/pdf/", "http://arxiv.org/pdf/")
    ):
        aid = re.split(r"/(?:abs|pdf)/|^arxiv:", lower)[-1]
        aid = re.split(r"[?#]", aid)[0].removesuffix(".pdf")
        return "arxiv:" + re.sub(r"v\d+$", "", aid)
    if re.fullmatch(r"(?:https?://openalex.org/|oa:)?w\d+", lower):
        return "oa:" + lower.rsplit("/", 1)[-1].removeprefix("oa:").upper()
    if lower.startswith(("s2:", "https://www.semanticscholar.org/paper/")):
        return "s2:" + lower.rsplit("/", 1)[-1].removeprefix("s2:")
    return None


def arxiv_month(uid):
    """The identifier bounds the latest possible month of a preprint's first release."""
    if not uid.startswith("arxiv:"):
        return None
    match = re.match(r"arxiv:(?:[^/]+/)?(\d{2})(0[1-9]|1[0-2])", uid)
    if not match:
        return None
    year, month = match.groups()
    return ("19" if int(year) >= 91 else "20") + year + "-" + month


def links(ids):
    out = {}
    article = None
    for a in sorted(ids):
        typ, key = a.split(":", 1)
        url = {
            "doi": "https://doi.org/",
            "arxiv": "https://arxiv.org/abs/",
            "oa": "https://openalex.org/",
            "s2": "https://www.semanticscholar.org/paper/",
        }[typ]
        out[typ] = url + key
        if a.startswith("doi:10.5281/zenodo."):
            out["zenodo"] = out[typ]
        elif typ == "doi":
            article = out[typ]
        if typ == "arxiv":
            out["pdf"] = "https://arxiv.org/pdf/" + key
    if "zenodo" in out:
        if article:
            out["doi"] = article
        else:
            del out["zenodo"]
    return out


def merge(rows):
    parent = {}

    def find(a):
        parent.setdefault(a, a)
        while a != parent[a]:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    valid = []
    for r in rows:
        ids = sorted({key for val in r["aliases"] if (key := alias(val))})
        if not ids or not r.get("title"):
            continue
        for key in ids[1:]:
            parent[find(key)] = find(ids[0])
        valid.append((r, ids))
    groups = {}
    for r, ids in valid:
        groups.setdefault(find(ids[0]), []).append((r, ids))
    papers = []
    for group in groups.values():
        ids = sorted({k for _, keys in group for k in keys})
        versions = sorted(
            (r for r, _ in group),
            key=lambda r: (
                r["published"],
                bool(r.get("venue")),
                len(r["authors"]),
                r["source"],
                r["title"],
            ),
            reverse=True,
        )
        work = dict(versions[0])
        # A repository ID survives transition to a journal version.
        uid = next((k for k in ids if k.startswith("arxiv:")), ids[0])
        releases = [r["date"] for r in versions if r["source"] in ("arxiv-version", "arxiv-submission") and r.get("date")]
        dates = [r["date"] for r in versions if r.get("date") and (not releases or r["published"])]
        dates.extend(releases)
        dates.extend(r["known_first"] for r in versions if r.get("known_first"))
        work.update(
            id=uid,
            aliases=ids,
            date=min(dates, default=None),
            arxiv_first=min(releases, default=None),
            links=links(ids),
            sources=sorted({r["source"] for r in versions}),
            abstract=max((r.get("abstract", "") for r in versions), key=len),
            arxiv_abstract=next((r["arxiv_abstract"] for r in versions if r.get("arxiv_abstract")), ""),
            references=sorted(
                {k for r in versions for val in r.get("references", []) if (k := alias(val))}
            ),
            cited_by_anchors=sorted({k for r in versions for k in r.get("cited_by_anchors", [])}),
            cites_anchors=sorted({k for r in versions for k in r.get("cites_anchors", [])}),
            contexts=[c for r in versions for c in r.get("contexts", [])],
        )
        papers.append(work)
    return sorted(papers, key=lambda p: p["id"])
