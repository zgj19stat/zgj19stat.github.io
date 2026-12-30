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


def same_authors(first, second):
    """Allow initials, but never turn different spelled-out given names into a match."""
    if not author_signature(first) or author_signature(first) != author_signature(second):
        return False
    for a, b in zip(first["authors"], second["authors"]):
        x, y = (normalized(author["name"]).split()[0] for author in (a, b))
        if len(x) > 1 and len(y) > 1 and x != y:
            return False
    return True


def preprint_pair(first, second):
    """Match an arXiv preprint with a publisher only in an unambiguous title group."""
    pre, article = sorted((first, second), key=lambda p: p["published"])
    return (not pre["published"] and article["published"]
            and any(k.startswith("arxiv:") for k in pre["aliases"])
            and not any(k.startswith("arxiv:") for k in article["aliases"])
            and not all(any(k.startswith("doi:") for k in p["aliases"]) for p in (pre, article))
            and same_authors(pre, article))


def corroborate_versions(rows):
    by_title = defaultdict(list)
    for w in merge(rows):
        by_title[normalized(w["title"])].append(w)
    bridges = []
    for group in by_title.values():
        if len(group) != 2 or not preprint_pair(*group):
            continue
        pre = next(w for w in group if not w["published"])
        ids = {key for p in group for key in p["aliases"]}
        bridges.append(dict(pre, aliases=sorted(ids), source="version-match"))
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
