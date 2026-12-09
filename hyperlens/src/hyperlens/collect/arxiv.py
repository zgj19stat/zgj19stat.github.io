"""Retrieve OAI metadata updates; the record's creation date is its first appearance."""

from xml.etree import ElementTree as ET

from ..catalog import normalized
from ..transport import Unavailable, batches
from ..resolve import NS as ATOM_NS, plain
from .identity import alias

OAI = "https://oaipmh.arxiv.org/oai"
NS = {"o": "http://www.openarchives.org/OAI/2.0/", "a": "http://arxiv.org/OAI/arXiv/"}


def records(client, start, end, config, themes):
    categories = config["sources"]["arxiv"]
    full = set(categories["full_categories"])
    gated = set(categories["keyword_gated_categories"])
    terms = {normalized(k) for t in themes.values() for k in t["keywords"]}
    for group in ("stat", "cs"):
        params = {
            "verb": "ListRecords",
            "set": group,
            "metadataPrefix": "arXiv",
            "from": start,
            "until": end,
        }
        seen = set()
        while True:
            page = ET.fromstring(client.get(OAI, params))
            error = page.find("o:error", NS)
            if error is not None:
                if error.get("code") == "noRecordsMatch":
                    break
                raise Unavailable(f"arXiv OAI: {error.get('code')}")
            for item in page.findall("o:ListRecords/o:record/o:metadata/a:arXiv", NS):

                def field(name):
                    return " ".join(item.findtext("a:" + name, "", NS).split())

                cats = set(field("categories").split())
                title, abstract = field("title"), field("abstract")
                if not full & cats:
                    if not gated & cats:
                        continue
                    text = normalized(title + " " + abstract)
                    if not any(k in text for k in terms):
                        continue
                aid = field("id")
                aliases = ["arxiv:" + aid]
                doi = field("doi")
                if doi.startswith("10.") and len(doi.split()) == 1:
                    aliases.append("doi:" + doi.lower())
                authors = []
                for au in item.findall("a:authors/a:author", NS):
                    name = " ".join(
                        au.findtext("a:" + k, "", NS) for k in ("forenames", "keyname", "suffix")
                    ).strip()
                    authors.append({"name": name, "id": None})
                yield dict(
                    aliases=aliases,
                    title=title,
                    abstract=abstract,
                    arxiv_abstract=abstract,
                    date=field("created"),
                    authors=authors,
                    venue="arXiv",
                    published=False,
                    source="arxiv",
                )
            token = page.findtext("o:ListRecords/o:resumptionToken", "", NS)
            if not token:
                break
            if token in seen:
                raise Unavailable("Repeated arXiv resumption token")
            seen.add(token)
            params = {"verb": "ListRecords", "resumptionToken": token}


def preprints(client, ids):
    for group in batches(ids):
        xml = client.get(
            "https://export.arxiv.org/api/query", {"id_list": ",".join(group), "max_results": len(group)}
        )
        for e in ET.fromstring(xml).findall("a:entry", ATOM_NS):
            uid = alias(e.findtext("a:id", "", ATOM_NS))
            if not uid or uid[6:] not in group:
                continue
            doi = e.findtext("{http://arxiv.org/schemas/atom}doi", "")
            abstract = plain(e.findtext("a:summary", "", ATOM_NS))
            yield dict(
                aliases=[uid, doi],
                title=plain(e.findtext("a:title", "", ATOM_NS)),
                date=e.findtext("a:published", "", ATOM_NS)[:10],
                abstract=abstract,
                arxiv_abstract=abstract,
                source="arxiv-version",
                published=False,
                venue="arXiv",
                authors=[dict(name=p.text, id=None) for p in e.findall("a:author/a:name", ATOM_NS)],
            )
