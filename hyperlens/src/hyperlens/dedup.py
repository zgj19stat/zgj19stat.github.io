"""Consolidate exact copies across harvests, before screening or publication."""

from collections import defaultdict
import hashlib
from pathlib import Path
import shutil

from . import quality
from .build import write_json
from .catalog import normalized
from .collect.versions import author_signature, preprint_pair
from .daily import accumulate, read
from .embed import input_text
from .llm import reading


def fingerprint(paper):
    """Recover the exact title+abstract digest without retaining publisher text."""
    def digest(abstract):
        return hashlib.sha256(input_text(paper["title"], abstract).encode()).hexdigest()

    if "abstract" in paper:
        key = digest(paper["abstract"])
    else:
        key = Path(paper.get("embedding", "")).stem
    if key and key != digest(""):
        return key
    return None


def _groups(papers):
    # Authors and title alone can match dozens of different papers in one day.
    titles = defaultdict(list)
    for p in papers:
        signature = author_signature(p)
        if signature:
            titles[normalized(p["title"]), signature].append(p)
    for (title, _), group in titles.items():
        if len(group) < 2:
            continue
        buckets = defaultdict(list)
        for p in group:
            key = fingerprint(p)
            names = tuple(normalized(a["name"]) for a in p["authors"])
            buckets[(key, names) if key else p["id"]].append(p)
        for copies in buckets.values():
            if len(copies) > 1:
                yield copies
        # Same unambiguous arXiv-to-journal rule as the collector, across days.
        # Never bridge two distinct DOIs or different arXiv submissions by title.
        if len(group) == len(buckets) == 2 and len(title.split()) >= 5 and preprint_pair(*group):
            yield group


def _priority(p):
    article = any(a.startswith("doi:") and not a.startswith("doi:10.5281/zenodo.")
                  for a in p["aliases"])
    return (not p["published"], not article, p["id"])


def _quality(entry, version):
    if not entry or not entry.get("judge") or entry.get("version") != version:
        return (0, 0)
    grade = entry["judge"].get("grade")
    evidence = (entry.get("assessment") or {}).get("basis") == "abstract"
    rank = 0
    card = entry.get("card") or {}
    if evidence and grade == 3 and (reading.current(entry) or
                                   (not card.get("version") and card.get("en") and card.get("zh"))):
        rank = reading.source_rank(entry)
    return rank, 2 if evidence else 1


def preserve_reading_input(merged, originals, notes, version):
    """Retain the exact evidence vector for a valid reading when versions join."""
    def quality(p):
        note = notes["papers"].get(p["id"])
        if note and p.get("embedding") and note.get("embedding") == p["embedding"]:
            return _quality(note, version)
        return (0, 0)

    source = max(originals, key=quality)
    if quality(source)[0]:
        merged.pop("abstract", None)
        merged["embedding"] = source["embedding"]
        if "score" in source:
            merged["score"] = source["score"]


def join_history(archive, fresh, versions, end, notes, version):
    """An explicit DOI relationship can also join two already assessed works."""
    originals = defaultdict(list)
    for p in archive:
        originals[versions[p["id"]][1]].append(p)
    records = accumulate(archive, fresh, versions, end)
    for p in records:
        prior = originals[p["id"]]
        if len(prior) > 1:
            preserve_reading_input(p, prior, notes, version)
    return records


def reconcile(papers, notes, research, version):
    """Move a reading and its own judgement together, including after a concurrent push."""
    ledger = notes["papers"]
    redirects = {}
    live = {p["id"] for p in papers}
    for p in papers:
        uid = p["id"]
        others = sorted(set(p["aliases"]) - {uid})
        for k in others:
            if k in live or redirects.setdefault(k, uid) != uid:
                raise ValueError("A saved identity belongs to more than one work")
        if not any(k in ledger for k in others):
            continue
        entries = [ledger[k] for k in [uid, *others]
                   if k in ledger and ledger[k].get("embedding") == p["embedding"]]
        if entries:
            best = max(entries, key=lambda item: _quality(item, version))
            item = dict(best)
            if best.get("judge"):
                item["judge"] = dict(best["judge"], id=uid)
                for entry in entries:
                    quality.merge(item, entry)
            dates = [e["core_since"] for e in entries if e.get("core_since")
                     and (e.get("judge") or {}).get("grade") == 3]
            if dates and (item.get("judge") or {}).get("grade") == 3:
                item["core_since"] = min(dates)
            ledger[uid] = item
        for other in others:
            ledger.pop(other, None)
    for d in research.get("directions", []):
        d["members"] = list(dict.fromkeys(redirects.get(k, k) for k in d["members"]))


def consolidate(papers, versions, notes, end, version):
    """Update the identity index in place. Output order and saved IDs are stable."""
    retired = {}
    kept = []
    for group in _groups(papers):
        group = sorted(group, key=_priority)
        # Ties keep the preferred publication metadata since group is priority-sorted.
        uid = min(group, key=lambda p: versions[p["id"]][0])["id"]
        first = versions[uid][0]
        entry = [first, uid, min(p["date"] for p in group)]
        for p in group:
            if p["id"] != uid:
                retired[p["id"]] = uid
            for key in p["aliases"]:
                versions[key] = entry
        # Prefer the journal record even if it was discovered after a repository copy.
        merged, = accumulate([], list(reversed(group)), versions, end)
        preserve_reading_input(merged, group, notes, version)
        kept.append(merged)
    if not kept:
        return papers, retired
    touched = set(retired) | set(retired.values())
    kept.extend(p for p in papers if p["id"] not in touched)
    return sorted(kept, key=lambda p: p["id"]), retired


def migrate(root, previous, output):
    """Prepare a new snapshot with no collection, inference or change of window."""
    import yaml
    from .enrich import load_notes, rebuild

    cfg = yaml.safe_load((root / "lens.yaml").read_text())
    version = cfg["llm"]["prompt_version"]
    old = previous / "state"
    papers = read(old / "records.json")
    versions = read(old / "versions.json")
    notes = load_notes(previous)
    research = read(old / "research.json") if (old / "research.json").is_file() else {}
    end = read(previous / "site/meta.json")["window"]["end"]
    records, redirects = consolidate(papers, versions, notes, end, version)
    reconcile(records, notes, research, version)
    if len(records) != len(papers) - len(redirects):
        raise ValueError("Inconsistent consolidation count")
    output.mkdir(parents=True, exist_ok=False)
    state = output / "state"
    shutil.copytree(old, state)
    shutil.copytree(previous / "site", output / "site")
    write_json(state / "records.json", records)
    write_json(state / "versions.json", versions)
    write_json(state / "enrichment.json", notes)
    if research:
        write_json(state / "research.json", research)
    rebuild(root, output, notes)
    return redirects


if __name__ == "__main__":
    import argparse
    import json

    parser = argparse.ArgumentParser(description=migrate.__doc__)
    parser.add_argument("--previous", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(migrate(Path(__file__).resolve().parents[2], args.previous, args.output), indent=2))
