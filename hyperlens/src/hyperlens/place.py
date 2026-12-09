import hashlib
import math

import numpy as np


def fraction(text):
    return int.from_bytes(hashlib.sha256(text.encode()).digest()[:8], "big") / 2**64


def layout(anchors, theme_ids, geometry):
    angles = np.arange(len(theme_ids)) * math.tau / len(theme_ids) - math.pi / 2
    centres = geometry["theme_centre_radius"] * np.column_stack((np.cos(angles), np.sin(angles)))
    targets = np.array([centres[[theme_ids.index(t) for t in a["themes"]]].mean(axis=0) for a in anchors])
    phase = np.array([math.tau * fraction(a["key"]) for a in anchors])
    xy = targets + 4 * np.column_stack((np.cos(phase), np.sin(phase)))
    separation = 2 * geometry["anchor_spacing"]
    for step in range(300):
        xy += (targets - xy) * 0.04 * (1 - step / 299)
        for i in range(len(xy)):
            for j in range(i):
                d = xy[i] - xy[j]
                length = np.linalg.norm(d)
                if 0 < length < separation:
                    shift = d * ((separation - length) / (2 * length))
                    xy[i] += shift
                    xy[j] -= shift
        xy *= np.minimum(
            1.0, (geometry["lens_radius"] - 34) / np.maximum(np.linalg.norm(xy, axis=1), 1e-8)
        )[:, None]
    return [dict(x=float(x), y=float(y), phi=math.atan2(y, x)) for x, y in xy]


def position(work_id, scores, layout, config):
    top = scores["closest"]
    weights = np.array([a["cosine"] for a in top])
    weights = np.exp((weights - weights.max()) / config["scoring"]["softmax_temperature"])
    angles = np.array([layout[a["index"]]["phi"] for a in top])
    theta = math.atan2(weights @ np.sin(angles), weights @ np.cos(angles)) + 0.08 * (
        fraction(work_id) - 0.5
    )
    geo = config["geometry"]
    inner = geo["lens_radius"] + 16
    r = inner + (geo["field_radius"] - inner) * scores["depth"]
    return round(r * math.cos(theta)), round(r * math.sin(theta))
