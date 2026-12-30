"""Persist public metadata and vectors across Actions runners. HTTP responses stay local."""

import json
import re
import shutil
from datetime import date, timedelta
from pathlib import Path

from .build import validate, write_json
from .collect.identity import links
from .embed import REVISION

# Raw source responses and publisher abstracts are intentionally outside this format.
FIELDS = ("id", "aliases", "title", "authors", "venue", "date", "published", "arxiv_first",
          "arxiv_abstract", "links", "sources", "references", "cites_anchors",
          "cited_by_anchors", "contexts", "score", "embedding", "new")


def read(path):
    return json.loads(path.read_bytes())


def harvest_start(window, end):
    last = date.fromisoformat(window["end"])
    if end < last:
        raise ValueError(f"Refusing to rewind the data branch from {last} to {end}")
    return max(date.fromisoformat(window["start"]), last - timedelta(days=1))


def restore_vectors(previous, destination):
    # The caller works in a fresh checkout. The encoder verifies the shape and norm on use.
    shutil.copytree(previous / "state/embeddings", destination, dirs_exist_ok=True)


def accumulate(previous, fresh, versions, end):
    """Keep historical candidates and join IDs bridged by the latest collection."""
    def priority(record):
        return record["published"], not (record.get("venue") or "").lower().startswith("zenodo")

    result = {}
    for paper in [*previous, *fresh]:
        first, uid, _ = versions[paper["id"]]
        p = dict(paper, id=uid, new=first == end)
        old = result.get(uid)
        if old is not None:
            # Prefer journal metadata, then the current observation on a tie.
            preferred = old if priority(old) > priority(p) else p
            merged = dict(preferred)
            for k in ("aliases", "sources", "references", "cites_anchors", "cited_by_anchors"):
                merged[k] = sorted(set(old[k]) | set(p[k]))
            contexts = {json.dumps(c, sort_keys=True): c for c in old["contexts"] + p["contexts"]}
            merged["contexts"] = list(contexts.values())
            merged["links"] = links(merged["aliases"])
            if preferred.get("links", {}).get("oa"):
                merged["links"]["oa"] = preferred["links"]["oa"]
            merged["date"] = min(old["date"], p["date"])
            merged["arxiv_first"] = min(filter(None, (old["arxiv_first"], p["arxiv_first"])), default=None)
            merged["arxiv_abstract"] = p["arxiv_abstract"] or old["arxiv_abstract"]
            p = merged
        result[uid] = p
    return [result[k] for k in sorted(result)]


def export(snapshot, vectors, output):
    """Stage an entirely new, validated branch tree before any Git write."""
    validate(snapshot / "site", minimum=1)
    records = [{k: p[k] for k in FIELDS} for p in read(snapshot / "candidates.json")]
    output.mkdir(parents=True, exist_ok=False)
    shutil.copytree(snapshot / "site", output / "site")
    state = output / "state"
    write_json(state / "records.json", records)
    shutil.copyfile(snapshot / "versions.json", state / "versions.json")
    for name in ("enrichment.json", "anchor-abstracts.json", "research.json", "catalog-cache.json"):
        if (snapshot / name).is_file():
            shutil.copyfile(snapshot / name, state / name)
    refs = {p["embedding"] for p in records}
    if (state / "catalog-cache.json").exists():
        catalog = read(state / "catalog-cache.json")
        refs.update(a["embedding"] for a in catalog["works"].values())
        refs.update(e["embedding"] for e in catalog["seeds"]["exemplars"])
    for ref in sorted(refs):
        if not re.fullmatch(REVISION + r"/[0-9a-f]{64}\.f16", ref):
            raise ValueError("Invalid vector reference")
        src = vectors / ref
        if not src.is_file() or src.stat().st_size != 768 * 2:
            raise ValueError(f"Missing 768-dimensional embedding {ref}")
        dst = state / "embeddings" / ref
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Prepare the initial orphan data branch from M1")
    for key in ("snapshot", "vectors", "output"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    export(args.snapshot, args.vectors, args.output)
