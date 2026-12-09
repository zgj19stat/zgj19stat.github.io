from datetime import date

from ..resolve import CR, plain


def records(client, journals, start, end, *, historical=False):
    filters = f"from-pub-date:{start},until-pub-date:{end},type:journal-article"
    if not historical:
        filters = f"from-index-date:{start},until-index-date:{end}," + filters
    for name, issns in journals.items():
        # Crossref's current journal record covers the alternate media ISSNs.
        offset = 0
        while True:
            p = client.json(
                f"{CR}/journals/{issns[0]}/works",
                rows=200,
                offset=offset,
                filter=filters,
            )["message"]
            for w in p["items"]:
                dates = []
                for key in ("published-online", "published-print", "published"):
                    parts = (w.get(key) or {}).get("date-parts", [[]])[0]
                    if len(parts) == 3:
                        dates.append(date(*parts).isoformat())
                refs = [ref["DOI"] for ref in w.get("reference", []) if ref.get("DOI")]
                ids = [w["DOI"]]
                for relation in ("has-preprint", "is-preprint-of"):
                    ids.extend(
                        rel["id"] for rel in w.get("relation", {}).get(relation, []) if rel.get("id")
                    )
                yield dict(
                    aliases=ids,
                    title=plain((w.get("title") or [""])[0]),
                    abstract=plain(w.get("abstract")),
                    date=min(dates, default=None),
                    authors=[
                        dict(
                            name=(
                                " ".join(filter(None, [p.get("given"), p.get("family")]))
                                or p.get("name", "")
                            ),
                            id=p.get("ORCID"),
                        )
                        for p in w.get("author", [])
                    ],
                    published=True,
                    venue=(w.get("container-title") or [name])[0],
                    source="crossref",
                    references=refs,
                )
            if len(p["items"]) < 200:
                break
            offset += len(p["items"])
