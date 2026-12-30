"""Score a bootstrap window in the pinned SPECTER space (SPEC 5.3)."""

import numpy as np

from .batch_filter import flagged


def units(vectors):
    v = np.asarray(vectors, dtype=np.float32)
    return v / np.linalg.norm(v, axis=1, keepdims=True)


def score(papers, anchors, exemplars, theme_ids, encoder, config):
    if not papers:
        return [], {}
    members = anchors + exemplars
    v = units(encoder.encode(papers))
    similarities = v @ units(encoder.encode(members)).T
    cosines = similarities[:, : len(anchors)]
    scores = np.stack(
        [
            similarities[:, [i for i, m in enumerate(members) if t in m["themes"]]].max(axis=1)
            for t in theme_ids
        ],
        axis=1,
    )
    cfg = config["scoring"]
    cuts = cfg["ring_cuts"]
    # Keep a baseline score for every archived record, but never use a screened
    # batch to calibrate the threshold or expand other papers' similarities.
    blocked = flagged(papers, config)
    active = np.array([p["id"] not in blocked for p in papers])
    linked = np.array([bool(p["cites_anchors"] or p["cited_by_anchors"]) for p in papers])
    key_themes = {a["key"]: set(a["themes"]) for a in anchors}
    linked_themes = np.array(
        [
            [
                any(t in key_themes[k] for k in p["cites_anchors"] + p["cited_by_anchors"])
                for t in theme_ids
            ]
            for p in papers
        ]
    )
    thresholds = []
    for i in range(len(theme_ids)):
        rows = np.flatnonzero(active & linked_themes[:, i])
        thresholds.append(
            float(np.quantile(scores[rows, i], cfg["gate_quantile"]))
            if len(rows) >= 30
            else cfg["tau_default"]
        )
    lo = min(thresholds)
    if lo >= 0.92:
        raise ValueError("Calibration leaves no positive depth interval")
    depth = np.clip((0.92 - cosines.max(axis=1)) / (0.92 - lo), 0, 1)
    depth[linked] = np.minimum(depth[linked], np.nextafter(cuts[0], 0, dtype=np.float32))
    # Freeze first-pass core membership before expanding scores. A candidate must
    # never qualify by comparing to its own vector.
    passed = scores >= thresholds
    core = active & (depth < cuts[0]) & (passed.any(axis=1) | linked)
    for ti in range(len(theme_ids)):
        core_ids = np.flatnonzero(core & (passed[:, ti] | linked_themes[:, ti]))
        for i in range(0, len(core_ids), 200):
            batch = core_ids[i : i + 200]
            other = v @ v[batch].T
            other[batch, np.arange(len(batch))] = -1
            scores[:, ti] = np.maximum(scores[:, ti], cfg["lambda"] * other.max(axis=1))
    result = []
    for j, p in enumerate(papers):
        passing = [i for i in np.argsort(-scores[j], kind="stable") if scores[j, i] >= thresholds[i]]
        nearest = np.argsort(-cosines[j], kind="stable")[: cfg["top_anchors"]]
        shown = bool(passing or linked[j])
        if not passing and linked[j]:
            passing = np.flatnonzero(linked_themes[j]).tolist()
        result.append(
            dict(
                included=shown,
                themes=[theme_ids[i] for i in passing],
                depth=float(depth[j]),
                ring=int(np.searchsorted(cuts, depth[j], side="right")),
                scores={t: float(x) for t, x in zip(theme_ids, scores[j])},
                closest=[dict(index=int(i), cosine=float(cosines[j, i])) for i in nearest],
            )
        )
    return result, dict(zip(theme_ids, thresholds))
