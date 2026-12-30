"""Write and validate the M1 site bundle. Only arXiv-sourced abstracts are public."""

import gzip
import hashlib
import json
import math
import re
from collections import Counter, defaultdict
from datetime import date, timedelta
from urllib.parse import quote
from xml.etree import ElementTree as ET

from .embed import REVISION
from .llm import reading
from .collect.identity import alias, arxiv_month
from .place import layout, position

COLUMNS = ["id", "x", "y", "ring", "themes", "dir", "a1", "a2", "month", "flags"]
RANK_COLUMNS = ["theme1", "theme2"]
ATOM = "http://www.w3.org/2005/Atom"


def valid_review_refs(refs):
    return len(set(refs)) >= 2 and all(
        re.fullmatch(r"(?:page=[1-9][0-9]*|[a-zA-Z0-9._:-]+)", ref)
        and ref not in ("abstract", "front") for ref in refs
    )


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n",
        encoding="utf-8",
    )


def shard(key):
    return hashlib.sha256(key.encode()).hexdigest()[:2]


def feed(path, cfg, label, entries, now, zh):
    ET.register_namespace("", ATOM)
    root = ET.Element(
        f"{{{ATOM}}}feed",
        {"{http://www.w3.org/XML/1998/namespace}lang": "zh" if zh else "en"},
    )

    def tag(parent, name, text=None, **attr):
        node = ET.SubElement(parent, "{" + ATOM + "}" + name, attr)
        node.text = text
        return node

    origin = cfg["owner"]["homepage"].rstrip("/")
    page = origin + cfg["site"]["languages"]["zh" if zh else "en"]["path"]
    self_url = (
        origin
        + cfg["site"]["data_url"]
        + (("feeds/" if path.parent.name == "feeds" else "") + quote(path.name))
    )
    tag(root, "id", self_url)
    tag(root, "title", label)
    tag(root, "updated", now)
    tag(root, "link", rel="self", href=self_url)
    tag(tag(root, "author"), "name", cfg["owner"]["name"])
    for p in entries:
        item = tag(root, "entry")
        url = page + "#paper=" + quote(p["id"], safe="")
        tag(item, "id", url)
        tag(item, "title", p["title"])
        tag(item, "link", href=url)
        if p.get("judgement"):
            card = p.get("card") or {}
            summary = (card["zh" if zh else "en"]["brief"] if card.get("version") == reading.VERSION
                       else p["judgement"]["why_zh" if zh else "why_en"])
            tag(item, "summary", summary)
        tag(item, "updated", now)
        tag(item, "published", p["date"] + "T00:00:00Z")
    path.parent.mkdir(exist_ok=True, parents=True)
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)


def guide_cutoff(end):
    return (date.fromisoformat(end) - timedelta(days=6)).isoformat()


def build(
    site, cfg, themes, anchors, papers, start, end, now, report, research=None, vectors=None
):
    from .research import assign_directions, fronts, month as month_index, people

    cutoff = guide_cutoff(end)
    selected = [
        dict(p, card=None) if p.get("card") and reading.admission(p) < cutoff else p
        for p in papers
        if p["score"]["included"]
    ]
    research = research or {}
    directions = research.get("directions", [])
    membership = assign_directions(selected, directions, vectors)
    direction_indices = {d["id"]: i for i, d in enumerate(directions)}
    locations = {}
    theme_ids = list(themes)
    geom = layout(anchors, theme_ids, cfg["geometry"])
    public_anchors = [
        {
            **{k: a[k] for k in ("key", "short", "title", "themes", "status", "links", "venue")},
            **g,
        }
        for a, g in zip(anchors, geom)
    ]
    redirects = {}
    for p in selected:
        for key in p.get("aliases", []):
            if key != p["id"] and redirects.setdefault(key, p["id"]) != p["id"]:
                raise ValueError("Conflicting paper aliases")
    write_json(
        site / "lens.json",
        dict(
            themes=list(themes.values()),
            anchors=public_anchors,
            redirects=redirects,
            directions=[{k: d[k] for k in ("id", "theme", "name", "name_zh")} for d in directions],
            ring_cuts=cfg["scoring"]["ring_cuts"],
            geometry=cfg["geometry"],
        ),
    )
    points = {c: [] for c in COLUMNS + RANK_COLUMNS + ["day"]}
    by_shard, beam, citing, new = (defaultdict(list) for _ in range(4))
    # Keep the cosine ordering in the geometry. Use the assessed match in the reading lists.
    anchor_keys = {a["key"] for a in anchors}
    comparisons = {}
    for p in selected:
        s, key = p["score"], p["id"]
        nearest = s["closest"]
        a1, a2 = [a["index"] for a in nearest[:2]]
        x, y = locations[key] = position(key, s, geom, cfg)
        date_obj = date.fromisoformat(p["date"])
        flags = (int(p["new"]) << 1) | (int(bool(p["cites_anchors"])) << 2) | (int(p["published"]) << 3)
        row = [
            key,
            x,
            y,
            s["ring"],
            sum(1 << theme_ids.index(t) for t in s["themes"]),
            direction_indices.get(membership.get(key), -1),
            a1,
            a2,
            (date_obj.year - 2023) * 12 + date_obj.month - 1,
            flags,
            theme_ids.index(s["themes"][0]),
            theme_ids.index(s["themes"][1]) if len(s["themes"]) > 1 else -1,
        ]
        row.append(date_obj.day)
        if p.get("card"):
            row[COLUMNS.index("flags")] |= 16
        if p.get("judgement"):
            row[COLUMNS.index("flags")] |= 1
        for col, value in zip(points, row):
            points[col].append(value)
        detail = {
            k: p[k]
            for k in (
                "id",
                "title",
                "authors",
                "venue",
                "date",
                "links",
                "sources",
                "cites_anchors",
                "cited_by_anchors",
                "contexts",
            )
        }
        detail.update(
            arxiv_first=p.get("arxiv_first"),
            abstract=p["arxiv_abstract"] or None,
            abstract_source="arXiv" if p["arxiv_abstract"] else None,
            judgement=p.get("judgement"),
            assessment=p.get("assessment"),
            card=p.get("card"),
            closest=nearest,
            direction=membership.get(key),
            depth=s["depth"],
            themes=s["themes"],
        )
        if p.get("reading_note"):
            detail["reading_note"] = p["reading_note"]
        by_shard[shard(key)].append(detail)
        ak = anchors[a1]["key"]
        match = (p.get("judgement") or {}).get("closest_anchor")
        if s["ring"] == 0 and match in anchor_keys:
            ak = comparisons[key] = match
        beam[ak].append(p)
        for k in p["cites_anchors"]:
            citing[k].append(key)
        if p["new"]:
            new[ak].append(key)
    write_json(site / "points.json", points)
    for bucket, entries in by_shard.items():
        write_json(site / "papers" / (bucket + ".json"), {p["id"]: p for p in entries})
    coverage = {}
    for p in papers:
        for source in p["sources"]:
            month = p["date"][:7]
            counts = coverage.setdefault(source, {})
            counts[month] = counts.get(month, 0) + 1
    recent = sorted(
        (p for p in selected if p["new"] and p["score"]["ring"] < 2),
        key=lambda p: (p["date"], p["id"]),
        reverse=True,
    )
    # Derive the digest on each rebuild so partial runs and retries never freeze an old brief.
    sentences = [
        dict(ids=[p["id"]], en=p["card"]["en"]["brief"], zh=p["card"]["zh"]["brief"])
        for p in recent if (p.get("card") or {}).get("version") == reading.VERSION
    ]
    write_json(
        site / "today.json",
        dict(
            groups=dict(new),
            comparisons=comparisons,
            reading_version=reading.VERSION,
            sentences=sentences,
            brief_en=" ".join(s["en"] for s in sentences) or None,
            brief_zh="".join(s["zh"] for s in sentences) or None,
        ),
    )
    for zh in (False, True):
        suffix = ".zh.xml" if zh else ".xml"
        feed(
            site / ("feed" + suffix),
            cfg,
            cfg["site"]["languages"]["zh" if zh else "en"]["title"],
            recent,
            now,
            zh,
        )
        for a in anchors:
            key = a["key"]
            entries = [p for p in recent if comparisons.get(p["id"], anchors[p["score"]["closest"][0]["index"]]["key"]) == key]
            feed(site / "feeds" / (key + suffix), cfg, key, entries, now, zh)
    for a in anchors:
        key = a["key"]
        ranked = sorted(beam[key], key=lambda p: (p["score"]["depth"], p["id"]))
        write_json(
            site / "works" / (key + ".json"),
            dict(
                key=key,
                beam=len(ranked),
                core=sum(p["score"]["ring"] == 0 for p in ranked),
                citing=citing[key],
                closest_new=[p["id"] for p in ranked if p["new"]],
                venues=dict(Counter(p["venue"] for p in ranked if p["venue"])),
            ),
        )
    if research.get("enabled"):
        write_json(
            site / "people.json",
            people(
                selected,
                locations,
                membership,
                cfg["owner"]["openalex_author"],
                research.get("coauthors", []),
                month_index(end),
            ),
        )
        write_json(
            site / "fronts.json",
            fronts(
                selected,
                directions,
                membership,
                theme_ids,
                anchors,
                locations,
                start,
                end,
            ),
        )
    else:
        write_json(site / "people.json", dict(available=False, people=[]))
        write_json(site / "fronts.json", dict(available=False, directions=[], white_space=None))
    write_json(
        site / "meta.json",
        dict(
            updated_at=now,
            window={"start": start, "end": end},
            counts=dict(
                candidates=len(papers),
                field=len(selected),
                judged=sum(bool(p.get("judgement")) for p in selected),
                screened=sum(bool(p.get("judgement")) for p in papers),
                screening_pool=sum(p["score"]["included"] or bool(p.get("judgement")) for p in papers),
                screened_out=sum(bool(p.get("judgement")) and not p["score"]["included"] for p in papers),
                title_only=sum((p.get("assessment") or {}).get("basis") == "title" for p in papers),
                cards=sum(bool(p.get("card")) for p in selected),
                new=sum(map(len, new.values())),
            ),
            model=cfg["embedding"]["model"],
            revision=REVISION,
            prompt_version=cfg["llm"]["prompt_version"],
            coverage=coverage,
            collection=report,
            audit=research.get("audit"),
            research=bool(research.get("enabled")),
        ),
    )


def validate(site, minimum=0):
    def read(path):
        return json.loads((site / path).read_text())

    meta, lens, pts = (read(p + ".json") for p in ("meta", "lens", "points"))
    ids = pts["id"]
    live = set(ids)
    if any(old in live or uid not in live for old, uid in lens.get("redirects", {}).items()):
        raise ValueError("Ambiguous or dangling paper redirect")
    if (
        set(pts) - {"day"} not in (set(COLUMNS), set(COLUMNS + RANK_COLUMNS))
        or len(set(ids)) != len(ids)
        or any(len(v) != len(ids) for v in pts.values())
    ):
        raise ValueError("Unequal columns or duplicate point IDs")
    if len(ids) < minimum or meta["counts"]["field"] != len(ids):
        raise ValueError(f"Expected at least {minimum} points and consistent counts, found {len(ids)}")
    anchors, themes = lens["anchors"], lens["themes"]
    articles = {}
    theme_order = [t["id"] for t in themes]
    for path in (site / "papers").glob("*.json"):
        for k, p in read(path.relative_to(site)).items():
            if shard(k) != path.stem or p["id"] != k or not p["title"] or not p["links"]:
                raise ValueError(f"Invalid paper shard or missing identity: {k}")
            if p["abstract"] and (p["abstract_source"] != "arXiv" or not p["links"].get("arxiv")):
                raise ValueError("Unexpected public abstract provenance")
            if p["links"].get("arxiv"):
                month = arxiv_month(alias(p["links"]["arxiv"]))
                if (
                    not p.get("arxiv_first")
                    or p["arxiv_first"] < p["date"]
                    or (month and month < meta["window"]["start"][:7])
                ):
                    raise ValueError("Unverified arXiv first appearance or historical preprint")
            articles[k] = p
    if set(articles) != set(ids):
        raise ValueError("Paper shards and point IDs differ")
    for i, k in enumerate(ids):
        p = articles[k]
        if "reading_note" in p:
            note = p["reading_note"]
            refs = note.get("refs", [])
            if (pts["ring"][i] != 0 or note.get("kind") not in ("note", "correction")
                    or not all(note.get(lang, "").strip() for lang in ("zh", "en"))
                    or not note.get("url", "").startswith("https://")
                    or not valid_review_refs(refs)):
                raise ValueError("Invalid reading note")
        issued = date.fromisoformat(p["date"])
        if not all(type(pts[c][i]) is int for c in pts if c != "id"):
            raise ValueError("Non-integer point coordinate or category")
        if "day" in pts and pts["day"][i] != issued.day:
            raise ValueError("Inconsistent publication day")
        if bool(pts["flags"][i] & 16) != bool(p["card"]) or (p["card"] and not p["judgement"]):
            raise ValueError("Inconsistent reading guide flag")
        if bool(pts["flags"][i] & 1) != bool(p["judgement"]):
            raise ValueError("Inconsistent judgement flag")
        if pts["month"][i] != 12 * (issued.year - 2023) + issued.month - 1:
            raise ValueError("Inconsistent publication month")
        if pts["themes"][i] != sum(1 << theme_order.index(t) for t in set(p["themes"])):
            raise ValueError("Inconsistent theme mask")
        if "theme1" in pts:
            ranks = [theme_order.index(t) for t in p["themes"][:2]]
            if [pts["theme1"][i], pts["theme2"][i]] != (ranks + [-1])[:2]:
                raise ValueError("Inconsistent ranked themes")
        if [pts["a1"][i], pts["a2"][i]] != [c["index"] for c in p["closest"][:2]]:
            raise ValueError("Inconsistent closest anchors")
        if (
            not 0 <= p["depth"] <= 1
            or pts["ring"][i] != sum(p["depth"] >= cut for cut in lens["ring_cuts"])
            or bool(pts["flags"][i] & 4) != bool(p["cites_anchors"])
        ):
            raise ValueError("Inconsistent ring or citation flag")
        r = math.hypot(pts["x"][i], pts["y"][i])
        if not lens["geometry"]["lens_radius"] < r <= lens["geometry"]["field_radius"] + 1:
            raise ValueError("Point outside field")
        if (
            not 0 < pts["themes"][i] < 2 ** len(themes)
            or not 0 <= pts["a1"][i] < len(anchors)
            or not 0 <= pts["a2"][i] < len(anchors)
        ):
            raise ValueError("Invalid theme mask or anchor")
        if (
            pts["ring"][i] not in (0, 1, 2)
            or not meta["window"]["start"] <= p["date"] <= meta["window"]["end"]
        ):
            raise ValueError("Invalid ring or date")
    if meta["counts"]["judged"] != sum(bool(p["judgement"]) for p in articles.values()) or meta["counts"].get(
        "cards", 0
    ) != sum(bool(p["card"]) for p in articles.values()):
        raise ValueError("Inconsistent AI coverage")
    counts = meta["counts"]
    if "screened" in counts and not (
        counts["screened"] == counts["judged"] + counts["screened_out"]
        and counts["screening_pool"] == len(ids) + counts["screened_out"]
        and 0 <= counts["title_only"] <= counts["screened"] <= counts["screening_pool"]
    ):
        raise ValueError("Inconsistent screening coverage")
    today = read("today.json")
    groups = today["groups"]
    new_ids = {k for i, k in enumerate(ids) if pts["flags"][i] & 2}
    if {k for v in groups.values() for k in v} != new_ids or meta["counts"]["new"] != len(new_ids):
        raise ValueError("Inconsistent discovery counts")
    if today.get("reading_version") == reading.VERSION:
        expected = []
        for uid in sorted(ids, key=lambda k: (articles[k]["date"], k), reverse=True):
            p = articles[uid]
            card = p.get("card") or {}
            if card.get("version") != reading.VERSION:
                continue
            if not reading.current(dict(card=card, judge=p["judgement"])) or today["comparisons"].get(uid) != card["anchor"]:
                raise ValueError("Reading comparison mismatch")
            if uid in new_ids:
                expected.append(dict(ids=[uid], en=card["en"]["brief"], zh=card["zh"]["brief"]))
        if today["sentences"] != expected:
            raise ValueError("Incomplete or stale daily reading brief")
    for a in anchors:
        key = a["key"]
        if read("works/" + key + ".json")["key"] != key:
            raise ValueError("Missing work dossier")
        for suffix in (".xml", ".zh.xml"):
            if ET.parse(site / "feeds" / (key + suffix)).getroot().tag != f"{{{ATOM}}}feed":
                raise ValueError("Invalid work feed")
    for name in ("people", "fronts"):
        read(name + ".json")
    for name in ("feed.xml", "feed.zh.xml"):
        ET.parse(site / name)
    transfer = sum(
        len(gzip.compress((site / (name + ".json")).read_bytes()))
        for name in ("meta", "lens", "today", "points")
    )
    if transfer > 2_000_000:
        raise ValueError("First render exceeds 2 MB")
    return dict(
        points=len(ids),
        shards=len({shard(k) for k in ids}),
        first_render_gzip_bytes=transfer,
    )
