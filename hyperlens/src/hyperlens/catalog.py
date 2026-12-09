"""Read research facts from Jekyll; the lens supplies scopes and presentation."""
from pathlib import Path
from urllib.parse import urlsplit
import re
import unicodedata

import yaml

THEMES = {
    "transfer-learning": "transfer", "multi-source-data": "multisource",
    "generalization": "generalization", "agent": "mas",
    "latent-space-model": "lsm", "hub-community-detection": "hub",
}
STAGE = {"manuscript": "manuscript", "publication": "published"}


def normalized(s):
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", s).casefold()))


def identifiers(links):
    ids = {}
    for link in links:
        u = urlsplit(link["url"])
        if u.hostname in ("arxiv.org", "www.arxiv.org") and u.path.startswith("/abs/"):
            ids["arxiv"] = u.path[5:]
        elif u.hostname == "doi.org":
            ids["doi"] = u.path[1:].lower()
        elif u.hostname == "proceedings.mlr.press":
            ids["pmlr"] = u.path.strip("/").removesuffix(".html")
    return ids


def load_catalog(root):
    cfg = yaml.safe_load((root / "lens.yaml").read_text())
    site = yaml.safe_load((root.parent / "_data/publications.yml").read_text())
    works = site["works"]
    if len({w["id"] for w in works}) != len(works):
        raise ValueError("Duplicate publication ID")
    labels = cfg.get("anchor_short_labels", {})
    if labels.keys() - {w["id"] for w in works}:
        raise ValueError("Unknown homepage work in anchor_short_labels")
    themes = {t["id"]: dict(t) for t in cfg["themes"]}
    if set(THEMES.values()) != set(themes) or {e["id"] for e in site["hyperedges"]} != set(THEMES):
        raise ValueError("Update the explicit theme ID mapping")
    members = {w["id"]: [] for w in works}
    for edge in site["hyperedges"]:
        tid = THEMES[edge["id"]]
        themes[tid]["name"] = edge["title"]
        for member in edge["members"]:
            members[member].append(tid)
    anchors = []
    for w in works:
        key = w["map_label"]
        if not members[w["id"]] or Path(key).name != key or key in ("", ".", ".."):
            raise ValueError(f"Invalid anchor: {key}")
        links = w.get("links") or []
        anchors.append(dict(key=key, homepage_id=w["id"], short=labels.get(w["id"], key),
                            title=w["title"], venue=(w["map_meta"].split(" · ")[1] if w["stage"] == "publication"
                                                     and " · " in w["map_meta"] else None), themes=members[w["id"]], status=STAGE[w["stage"]],
                            links=links, ids=identifiers(links)))
    if len({a["key"] for a in anchors}) != len(anchors):
        raise ValueError("Duplicate map label")
    return cfg, themes, anchors
