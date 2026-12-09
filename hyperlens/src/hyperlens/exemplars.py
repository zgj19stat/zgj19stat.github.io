"""Propose exemplars from works cited by the anchors within each theme."""
from collections import defaultdict
import numpy as np

from .catalog import normalized
from .resolve import OA, S2, inverted, match_title
from .transport import Unavailable


def oa_references(client, anchors):
    citing = defaultdict(set)
    for a in anchors:
        for ref in a["oa_references"]:
            citing[ref.rsplit("/", 1)[-1]].add(a["key"])
    keys = sorted(citing)
    for i in range(0, len(keys), 40):
        batch = keys[i:i+40]
        page = client.json(f"{OA}/works", filter="openalex:" + "|".join(batch), per_page=40,
                           select="id,doi,display_name,abstract_inverted_index")
        for item in page["results"]:
            if item.get("display_name"):
                yield dict(id=item["doi"].lower() if item.get("doi") else item["id"], title=item["display_name"],
                           abstract=inverted(item.get("abstract_inverted_index")),
                           cited_by=citing[item["id"].split("/")[-1]])


def s2_references(client, anchors, warnings):
    for a in anchors:
        ids = a["ids"]
        if not ids or "api.semanticscholar.org" in client.limited:
            continue
        start = 0
        try:
            if "doi" in ids:
                paper = "DOI:" + ids["doi"]
            elif "arxiv" in ids:
                paper = "ARXIV:" + ids["arxiv"]
            else:
                hits = client.json(f"{S2}/paper/search/match", query=a["title"], fields="title")
                matches = [w["paperId"] for w in hits.get("data") or []
                           if w.get("paperId") and match_title(w.get("title") or "", a["title"])]
                if len(matches) != 1:
                    continue
                paper = matches[0]
            while True:
                page = client.json(f"{S2}/paper/{paper}/references", fields="title,abstract,externalIds",
                                   offset=start, limit=100)
                for ref in page.get("data") or []:
                    w = ref.get("citedPaper") or {}
                    if not w.get("paperId") or not w.get("title"):
                        continue
                    doi = (w.get("externalIds") or {}).get("DOI")
                    url = "https://doi.org/" + doi.lower() if doi else "https://www.semanticscholar.org/paper/" + w["paperId"]
                    yield dict(id=url, title=w["title"], abstract=w.get("abstract") or "", cited_by={a["key"]})
                if page.get("next") is None:
                    break
                if page["next"] <= start:
                    raise ValueError("Non-advancing Semantic Scholar references cursor")
                start = page["next"]
        except Unavailable as exc:
            warnings.append(f'{a["key"]}: partial Semantic Scholar reference coverage ({exc})')


def merge_references(records, anchors):
    anchor_titles = {normalized(a["title"]) for a in anchors}
    anchor_ids = {link["url"].lower() for a in anchors for link in a["links"]}
    anchor_ids.update(a["openalex"].lower() for a in anchors if a.get("openalex"))
    by_id, by_title = {}, defaultdict(list)
    for record in records:
        title, uid = normalized(record["title"]), record["id"]
        if title in anchor_titles or uid.lower() in anchor_ids:
            continue
        current = by_id.get(uid)
        if current is None:
            matches = [r for r in by_title[title] if not (r["id"].startswith("https://doi.org/")
                       and uid.startswith("https://doi.org/") and r["id"] != uid)]
            current = matches[0] if len(matches) == 1 else None
        if current is None:
            current = dict(record, cited_by=set(record["cited_by"]))
            by_title[title].append(current)
        else:
            current["cited_by"].update(record["cited_by"])
            if len(record["abstract"]) > len(current["abstract"]):
                current["abstract"] = record["abstract"]
            if uid.startswith("https://doi.org/"):
                current["id"] = uid
        by_id[uid] = current
    return list({r["id"]: r for r in by_id.values()}.values())


def proposals(anchors, themes, candidates, encoder, limit):
    result = {}
    for tid, theme in themes.items():
        members = [a for a in anchors if tid in a["themes"]]
        keys = {a["key"] for a in members}
        terms = [normalized(k) for k in theme["keywords"]]
        eligible = []
        for paper in candidates:
            sources = sorted(keys & paper["cited_by"])
            text = " " + normalized(paper["title"] + " " + paper["abstract"]) + " "
            if sources and any(" " + term + " " in text for term in terms):
                eligible.append((paper, sources))
        if not eligible:
            result[tid] = []
            continue
        centre = encoder.encode(members).mean(axis=0)
        centre /= np.linalg.norm(centre)
        vectors = encoder.encode([p for p, _ in eligible])
        similarities = (vectors @ centre) / np.linalg.norm(vectors, axis=1)
        ranked = sorted(zip(eligible, similarities), key=lambda v: (-len(v[0][1]), -v[1], v[0][0]["id"]))
        result[tid] = [dict(id=p["id"], title=p["title"], source="auto", cited_by=sources,
                            cosine=round(float(sim), 5)) for (p, sources), sim in ranked[:limit]]
    return result
