"""Resolve public identifiers without treating a name-search hit as an identity."""
from collections import defaultdict
from html import unescape
import re
from xml.etree import ElementTree

from .catalog import normalized

OA = "https://api.openalex.org"
CR = "https://api.crossref.org"
S2 = "https://api.semanticscholar.org/graph/v1"
NS = {"a": "http://www.w3.org/2005/Atom"}


def plain(text):
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", text or "")).split())


def inverted(index):
    return " ".join(word for _, word in sorted((pos, word) for word, positions in
                    (index or {}).items() for pos in positions))


def arxiv_entries(client, ids):
    if not ids:
        return {}
    body = client.get("https://export.arxiv.org/api/query",
                      {"id_list": ",".join(sorted(ids)), "max_results": len(ids)})
    out = {}
    for e in ElementTree.fromstring(body).findall("a:entry", NS):
        key = re.sub(r"v\d+$", "", e.findtext("a:id", "", NS).split("/abs/")[-1])
        out[key] = (plain(e.findtext("a:title", "", NS)), plain(e.findtext("a:summary", "", NS)))
    return out


def match_title(left, right):
    return normalized(left).replace(" ", "") == normalized(right).replace(" ", "")


def openalex_work(client, a, owner):
    ids = a["ids"]
    doi = ids.get("doi") or ("10.48550/arxiv." + ids["arxiv"] if "arxiv" in ids else None)
    if doi:
        hit = client.json(f"{OA}/works/https://doi.org/{doi}")
        if hit and match_title(a["title"], hit["display_name"]):
            return hit
    results = client.json(f"{OA}/works", search=a["title"], per_page=6).get("results", [])
    exact = [w for w in results if match_title(a["title"], w["display_name"])
             and any(same_name(au["author"]["display_name"], owner) for au in w["authorships"])]
    return max(exact, key=lambda w: len(w.get("referenced_works") or []), default={})


def same_name(left, right):
    return sorted(normalized(left).split()) == sorted(normalized(right).split())


def resolve_anchors(client, root, anchors, cfg):
    entries = arxiv_entries(client, [a["ids"]["arxiv"] for a in anchors if "arxiv" in a["ids"]])
    owner = client.json(f'{OA}/authors/https://orcid.org/{cfg["owner"]["orcid"]}')
    if (not same_name(owner.get("display_name", ""), cfg["owner"]["name"]) or
        not str(owner.get("orcid")).endswith("/" + cfg["owner"]["orcid"])):
        raise ValueError("Owner ORCID does not match OpenAlex")
    people = defaultdict(list)
    for a in anchors:
        ids = a["ids"]
        # Read owner-supplied abstracts from disk; no external lookup is needed for unlinked manuscripts.
        oa = openalex_work(client, a, cfg["owner"]["name"]) if ids else {}
        a["openalex"] = oa.get("id")
        a["oa_references"] = oa.get("referenced_works") or []
        authors = [u["author"] for u in oa.get("authorships", [])]
        for name in cfg["people_always_screened"]:
            for person in authors:
                if person.get("id") and same_name(person["display_name"], name):
                    owner_linked = any(p.get("id") == owner["id"] for p in authors)
                    people[name].append({"id": person["id"], "work": a["key"],
                                         "owner_orcid_linked": owner_linked, "orcid": person.get("orcid")})
        resolve_abstract(client, root, a, entries, oa)
    return owner["id"], people


def resolve_abstract(client, root, a, entries, oa=None):
    """Verify one work independently. A reader needs text, not a fresh coauthor search."""
    ids = a["ids"]
    supplied = root / "abstracts" / (a["key"] + ".txt")
    if supplied.exists():
        abstract, source = supplied.read_text().strip(), "owner"
    elif "arxiv" in ids:
        title, abstract = entries.get(ids["arxiv"], ("", ""))
        if not match_title(title, a["title"]):
            raise ValueError(f'arXiv title mismatch or missing: {a["key"]} ({title})')
        source = f'https://arxiv.org/abs/{ids["arxiv"]}'
    elif "pmlr" in ids:
        url = f'https://proceedings.mlr.press/{ids["pmlr"]}.html'
        body = (client.get(url) or b"").decode()
        tag = re.search(r'<div\s+id=["\x27]abstract["\x27][^>]*>(.*?)</div>', body, re.S | re.I)
        title = re.search(r'<h1[^>]*>(.*?)</h1>', body, re.S | re.I)
        if not tag or not title or not match_title(plain(title[1]), a["title"]):
            raise ValueError(f"PMLR record mismatch: {url}")
        abstract, source = plain(tag[1]), url
    elif "doi" in ids and re.fullmatch(r"10\.5281/zenodo\.\d+", ids["doi"]):
        # A Zenodo concept DOI redirects to the latest version, which has its own DOI.
        doi = ids["doi"]
        source = "https://zenodo.org/api/records/" + doi.rsplit(".", 1)[1]
        record = client.json(source)
        metadata = record.get("metadata", {})
        if doi not in (record.get("doi"), record.get("conceptdoi")) or not match_title(
            metadata.get("title", ""), a["title"]
        ):
            raise ValueError(f"Zenodo record mismatch: {doi}")
        abstract = plain(metadata.get("description"))
    elif "doi" in ids:
        doi = ids["doi"]
        cr = client.json(f"{CR}/works/{doi}").get("message", {})
        if not cr or not match_title(cr["title"][0], a["title"]):
            raise ValueError(f"Crossref title mismatch or missing: {doi}")
        abstract, source = plain(cr.get("abstract")), f"{CR}/works/{doi}"
    else:
        abstract, source = "", "title-only"
    if not abstract and oa is None and a.get("openalex"):
        hit = client.json(f"{OA}/works/{a['openalex'].rsplit('/', 1)[-1]}")
        if hit and match_title(a["title"], hit.get("display_name", "")):
            oa = hit
    if not abstract and oa and oa.get("abstract_inverted_index"):
        abstract, source = inverted(oa["abstract_inverted_index"]), oa["id"]
    if not abstract and ids:
        raise ValueError(f'No verified abstract for linked paper: {a["key"]}')
    a["abstract"], a["abstract_source"] = abstract, source


def coauthor_ids(client, people, names):
    result = {}
    for name in names:
        evidence = people[name]
        if not evidence:
            raise ValueError(f"No coauthored work links {name} to an OpenAlex author")
        # Splits occur even on the owner's papers. Prefer a record from the owner's
        # ORCID-linked profile; retain competing IDs and supporting works for review.
        orcids = {e["orcid"] for e in evidence if e["orcid"]}
        if len(orcids) == 1:
            orcid = next(iter(orcids))
            author = client.json(f"{OA}/authors/{orcid}")
            if (author.get("orcid") == orcid and same_name(author.get("display_name", ""), name)
                    and author.get("id")):
                result[name] = {"id": author["id"], "orcid": orcid, "evidence": evidence}
                continue
        if len(orcids) > 1:
            result[name] = {"id": None, "evidence": evidence}
            continue
        ids = sorted({e["id"] for e in evidence})
        def rank(uid):
            rows = [e for e in evidence if e["id"] == uid]
            return (sum(e["owner_orcid_linked"] for e in rows), len(rows))
        best = max(rank(uid) for uid in ids)
        winners = [uid for uid in ids if rank(uid) == best]
        result[name] = {"id": winners[0] if len(winners) == 1 else None,
                        "evidence": evidence}
    return result


def journal_ids(client, names):
    result = {}
    for name in names:
        target = {"Journal of the Royal Statistical Society Series B":
                  "Journal of the Royal Statistical Society Series B Statistical Methodology"}.get(name, name)
        canonical = lambda s: normalized(s).removeprefix("the ")
        hits = client.json(f"{CR}/journals", query=name, rows=8)["message"]["items"]
        match = [j for j in hits if canonical(j["title"]) == canonical(target)]
        if not match:
            raise ValueError(f"No exact Crossref journal match: {name}")
        # Crossref can include former journal titles' ISSNs without a media type.
        issns = sorted({item["value"] for j in match for item in j.get("issn-type", [])
                        if item.get("type") in ("print", "electronic")})
        if not issns:
            issns = sorted({issn for j in match for issn in j.get("ISSN", [])})
        if not issns:
            raise ValueError(f"No ISSN: {name}")
        result[name] = {"issns": issns, "source": f"{CR}/journals/{issns[0]}"}
    return result


def verify_profiles(cfg, owner, people, journals):
    if owner != cfg["owner"]["openalex_author"]:
        raise ValueError("OpenAlex owner ID changed; review the ORCID match")
    for name, pinned in cfg["people_always_screened"].items():
        if any(people[name].get(field) != value for field, value in pinned.items()):
            raise ValueError(f"Review OpenAlex identity for {name}")
    for name, pinned in cfg["sources"]["journals"].items():
        if set(journals[name]["issns"]) != set(pinned):
            raise ValueError(f"Review Crossref ISSNs for {name}")
