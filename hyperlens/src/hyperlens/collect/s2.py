"""Supplement the citation graph with directed edges and reported citation contexts."""

from ..resolve import S2
from .identity import alias

FIELDS = "title,authors,publicationDate,externalIds,abstract,venue,publicationVenue,publicationTypes"


def edges(client, seeds, start, end, warnings):
    for paper_id, anchor_key in seeds:
        for direction, key in (("citations", "citingPaper"), ("references", "citedPaper")):
            offset = 0
            while True:
                url = f"{S2}/paper/{paper_id}/{direction}"
                p = client.json(url, fields="contexts,intents," + FIELDS, offset=offset, limit=1000)
                if not p:
                    warnings.add("Semantic Scholar has no graph record for " + paper_id)
                    break
                for edge in p.get("data") or ():
                    w = edge.get(key) or {}
                    if not w.get("publicationDate") or not start <= w["publicationDate"] <= end:
                        continue
                    ext = w.get("externalIds") or {}
                    ids = ["s2:" + w["paperId"]] if w.get("paperId") else []
                    if ext.get("DOI"):
                        ids.append(ext["DOI"])
                    if ext.get("ArXiv"):
                        ids.append("arxiv:" + ext["ArXiv"])
                    yield dict(
                        aliases=ids,
                        title=w.get("title"),
                        date=w["publicationDate"],
                        abstract=w.get("abstract") or "",
                        venue=w.get("venue") or "",
                        published=bool(w.get("publicationVenue"))
                        and any(alias(i) and alias(i).startswith("doi:") for i in ids),
                        source="s2-graph",
                        authors=[dict(name=p["name"], id=None) for p in w.get("authors") or []],
                        cites_anchors=[anchor_key] if anchor_key and direction == "citations" else [],
                        cited_by_anchors=[anchor_key] if anchor_key and direction == "references" else [],
                        contexts=[
                            dict(anchor=anchor_key, text=s, intents=edge.get("intents") or [])
                            for s in edge.get("contexts") or []
                            if direction == "citations" and anchor_key
                        ],
                    )
                nxt = p.get("next")
                if nxt is None:
                    break
                if nxt <= offset:
                    raise ValueError("Non-advancing Semantic Scholar graph cursor")
                offset = nxt
