"""Look up linked versions before deciding whether first appearance falls in the window."""

from collections import defaultdict

from ..catalog import normalized
from ..transport import Transient, batches
from .arxiv import preprints
from . import openalex
from .identity import alias, arxiv_month, merge


def author_signature(work):
    """Disambiguate identical titles using the entire ordered authorship."""
    signatures = []
    for a in work["authors"]:
        words = normalized(a["name"]).split()
        if len(words) < 2:
            return None
        signatures.append((words[-1], words[0][0]))
    return tuple(signatures) if signatures else None


def corroborate_versions(rows):
    by_title = defaultdict(list)
    for w in merge(rows):
        by_title[normalized(w["title"])].append(w)
    bridges = []
    for group in by_title.values():
        if len(group) != 2:
            continue
        first, second = group
        if first["published"] == second["published"]:
            continue
        if not author_signature(first) or author_signature(first) != author_signature(second):
            continue
        uid_sets = [set(w["aliases"]) for w in group]
        if any(
            all(any(i.startswith(prefix) for i in ids) for ids in uid_sets)
            for prefix in ("doi:", "arxiv:")
        ):
            continue
        pre = next(w for w in group if not w["published"])
        if not any(a.startswith("arxiv:") for a in pre["aliases"]):
            continue
        bridges.append(dict(pre, aliases=sorted(set.union(*uid_sets)), source="version-match"))
    return bridges


def enrich_versions(client, rows, start, end, *, known_submissions=False, defer=None):
    in_window = [r for r in rows if r.get("date") and start <= r["date"] <= end]
    dois = {a[4:] for r in in_window for v in r["aliases"] if (a := alias(v)) and a.startswith("doi:")}
    added = []
    try:
        for group in batches(dois):
            for w in openalex.pages(client, "doi:" + "|".join(group)):
                added.append(openalex.record(w, "openalex-version"))
    except Transient as exc:
        if defer is None:
            raise
        defer("openalex-version", exc)
    arxids = {
        a[6:]
        for r in rows + added
        for v in r["aliases"]
        if (a := alias(v)) and arxiv_month(a) and arxiv_month(a) >= start[:7]
    }
    if known_submissions:
        # The historical Atom harvest already supplied these IDs and first-submission dates.
        arxids -= {uid[6:] for r in rows if r.get("arxiv_abstract") and r.get("date")
                   for v in r["aliases"] if (uid := alias(v)) and uid.startswith("arxiv:")}
    added.extend(preprints(client, arxids))
    added.extend(corroborate_versions(rows + added))
    return added
