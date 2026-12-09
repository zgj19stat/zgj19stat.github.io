"""Research directions, author neighbourhoods and theme overlap for M5."""

import math
import re
from collections import Counter, defaultdict, deque
from itertools import combinations
from pathlib import Path

import numpy as np

from .embed import REVISION


def assign_directions(papers, directions, vectors):
    if not directions:
        return {}
    groups = {d["id"]: d for d in directions}
    known = {uid: d["id"] for d in directions for uid in d["members"]}
    matrix = np.asarray([d["centre"] for d in directions], dtype=np.float32)
    valid = defaultdict(list)
    for i, d in enumerate(directions):
        valid[d["theme"]].append(i)
    assignments = {}
    for p in papers:
        theme = p["score"]["themes"][0]
        prior = known.get(p["id"])
        if prior and groups[prior]["theme"] == theme:
            assignments[p["id"]] = prior
        elif theme in valid and vectors is not None:
            ref = p["embedding"]
            if not re.fullmatch(REVISION + r"/[0-9a-f]{64}\.f16", ref):
                raise ValueError("Invalid direction vector reference")
            vector = np.fromfile(vectors / ref, dtype="<f2").astype(np.float32)
            if vector.shape != (768,) or abs(np.linalg.norm(vector) - 1) > 0.002:
                raise ValueError("Invalid direction vector")
            scores = matrix[valid[theme]] @ vector
            best = int(scores.argmax())
            if scores[best] >= 0.80:
                assignments[p["id"]] = directions[valid[theme][best]]["id"]
    return assignments


def people(papers, locations, assignments, owner, coauthors, end_month):
    authors = defaultdict(list)
    neighbours = defaultdict(set)
    pairs = Counter()
    names = {}
    for p in papers:
        keys = set()
        includes_owner = any(a.get("id") == owner for a in p["authors"])
        for a in p["authors"]:
            uid = a.get("id") or ""
            if uid != owner and re.fullmatch(r"https://openalex\.org/A\d+", uid):
                names[uid] = a["name"]
                keys.add(uid)
        for uid in keys:
            authors[uid].append(p)
            neighbours[uid].update(keys - {uid})
        if includes_owner:
            neighbours[owner].update(keys)
        for a, b in combinations(sorted(keys), 2):
            pairs[a, b] += 1
    neighbours[owner].update(coauthors)
    queue = deque([owner])
    hops = {owner: 0}
    while queue:
        key = queue.popleft()
        for nxt in neighbours[key] - hops.keys():
            hops[nxt] = hops[key] + 1
            queue.append(nxt)
    ordered = sorted(authors, key=lambda uid: (min(p["score"]["depth"] for p in authors[uid]), uid))[:300]
    result = []
    for uid in ordered:
        works = authors[uid]
        xy = np.array([locations[p["id"]] for p in works])
        r = np.linalg.norm(xy, axis=1)
        x, y = (xy / np.maximum(r, 1e-8)[:, None]).mean(axis=0)
        angle = math.atan2(y, x)
        main = Counter(assignments[p["id"]] for p in works if p["id"] in assignments)
        result.append(
            dict(
                id=uid,
                name=names[uid],
                x=round(float(r.mean()) * math.cos(angle)),
                y=round(float(r.mean()) * math.sin(angle)),
                depth=min(p["score"]["depth"] for p in works),
                recent=sum(end_month - 35 <= month(p["date"]) <= end_month for p in works),
                papers=sorted(p["id"] for p in works),
                citations=sum(bool(p["cites_anchors"]) for p in works),
                hops=hops.get(uid),
                direction=min(main, key=lambda k: (-main[k], k)) if main else None,
            )
        )
    keep = set(ordered)
    edges = [
        [a, b, pairs[a, b]] for a, b in sorted(pairs, key=lambda k: (-pairs[k], k)) if a in keep and b in keep
    ][:600]
    return dict(available=bool(result), people=result, edges=edges, indexed_authors=len(authors))


def month(value):
    year, m = value[:7].split("-")
    return int(year) * 12 + int(m) - 1


def fronts(papers, directions, membership, theme_ids, anchors, locations, start, end):
    # Work with two adjacent blocks of complete UTC months.
    latest = month(end) - 1
    boundary = latest - 11
    earliest = latest - 23
    by_period = [Counter(), Counter()]
    total = [0, 0]
    themes = Counter()
    joint = Counter()
    positions = defaultdict(list)
    for p in papers:
        ids = sorted(p["score"]["themes"])
        themes.update(ids)
        joint.update(combinations(ids, 2))
        d = membership.get(p["id"])
        if d:
            positions[d].append(locations[p["id"]])
        t = month(p["date"])
        if earliest <= t <= latest:
            period = int(t >= boundary)
            total[period] += 1
            if d:
                by_period[period][d] += 1
    observed = (month(start) < earliest or (month(start) == earliest and start.endswith("-01"))) and all(
        total
    )
    overlap = []
    if papers:
        for a, b in combinations(theme_ids, 2):
            both = joint[tuple(sorted((a, b)))]
            overlap.append(
                dict(
                    themes=[a, b],
                    count=both,
                    ratio=(both + 0.5) / (themes[a] * themes[b] / len(papers) + 0.5),
                    anchored=any({a, b}.issubset(work["themes"]) for work in anchors),
                )
            )
    results = []
    for d in directions:
        key = d["id"]
        if key not in positions:
            continue
        x, y = np.median(positions[key], axis=0)
        b, a = [counts[key] for counts in by_period]
        rate = lo = hi = None
        if observed and a + b:
            rate = ((a + 0.5) / (total[1] + 0.5)) / ((b + 0.5) / (total[0] + 0.5))
            spread = 1.96 * math.sqrt(sum(1 / (n + 0.5) for n in [a, b, *total]))
            lo, hi = rate * math.exp(-spread), rate * math.exp(spread)
        results.append(
            dict(
                id=key,
                theme=d["theme"],
                name=d["name"],
                name_zh=d["name_zh"],
                description=d["description"],
                description_zh=d["description_zh"],
                count=len(positions[key]),
                x=round(float(x)),
                y=round(float(y)),
                recent=a,
                previous=b,
                momentum=rate,
                lower=lo,
                upper=hi,
                rising=lo is not None and lo > 1,
            )
        )
    return dict(
        available=bool(papers),
        directions=results,
        white_space=overlap,
        momentum_available=bool(observed),
        denominator=total,
    )
