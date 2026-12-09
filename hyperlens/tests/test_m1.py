import json
import math
from pathlib import Path

import numpy as np
import pytest

from hyperlens.build import build, shard, validate
from hyperlens.catalog import load_catalog
from hyperlens.collect import arxiv, crossref, s2
from hyperlens.collect.identity import alias, merge
from hyperlens.collect.window import candidates
from hyperlens.place import layout, position
from hyperlens.score import score
from hyperlens.window import captured

ROOT = Path(__file__).resolve().parents[1]


def row(uid, title="Work", when="2026-12-05", **kwargs):
    return dict(
        dict(
            aliases=[uid],
            title=title,
            date=when,
            source="crossref",
            published=True,
            venue="Journal",
            authors=[dict(name="Author", id=None)],
            abstract="Publisher abstract",
        ),
        **kwargs,
    )


def test_identity_transitive_bridge_and_first_appearance():
    early = row(
        "arxiv:2601.00001v2",
        when="2026-01-01",
        source="arxiv",
        published=False,
        arxiv_abstract="Public preprint",
    )
    bridge = row(
        "W123",
        aliases=["W123", "https://doi.org/10.48550/arXiv.2601.00001", "https://doi.org/10.1234/ABC"],
    )
    final = row("10.1234/abc")
    papers = merge([early, final, bridge])
    assert len(papers) == 1
    p = papers[0]
    assert p["date"] == "2026-01-01" and p["published"] and p["id"] == "arxiv:2601.00001"
    assert set(p["links"]) == {"arxiv", "doi", "oa", "pdf"}
    assert p["arxiv_abstract"] == "Public preprint"
    assert candidates([early, bridge, final], [], "2026-12-02", "2026-12-08") == []
    assert len(merge([row("10.1/a"), row("10.1/b")])) == 2


def test_citation_direction_and_exclusion():
    a = dict(
        key="A",
        title="My article",
        ids={"doi": "10.1/a"},
        openalex="https://openalex.org/W1",
        oa_references=["https://openalex.org/W2"],
    )
    work = candidates(
        [row("W2"), row("W3", references=["10.1/a"]), row("W1", "My article")],
        [a],
        "2026-12-02",
        "2026-12-08",
    )
    assert [(w["cites_anchors"], w["cited_by_anchors"]) for w in work] == [([], ["A"]), (["A"], [])]


def test_arxiv_oai_pagination_categories_and_dates():
    cfg, themes, _ = load_catalog(ROOT)
    header = '<OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/">'

    def item(idx, cat, title):
        return f'<record><metadata><arXiv xmlns="http://arxiv.org/OAI/arXiv/"><id>{idx}</id><title>{title}</title><created>2026-01-01</created><categories>{cat}</categories></arXiv></metadata></record>'

    class API:
        def get(self, url, params):
            assert url == arxiv.OAI
            if params.get("set") == "stat":
                return (header + '<error code="noRecordsMatch"/> </OAI-PMH>').encode()
            if "resumptionToken" in params:
                assert set(params) == {"verb", "resumptionToken"}
                chunk = item("3", "cs.AI", "Multi-agent systems")
            else:
                chunk = (
                    item("1", "cs.LG", "Other field")
                    + item("2", "cs.SI", "Networks")
                    + "<resumptionToken>next</resumptionToken>"
                )
            return (header + "<ListRecords>" + chunk + "</ListRecords></OAI-PMH>").encode()

    result = list(arxiv.records(API(), "2026-12-02", "2026-12-08", cfg, themes))
    assert [p["aliases"][0] for p in result] == ["arxiv:2", "arxiv:3"]
    assert result[0]["date"] == "2026-01-01"


def test_crossref_online_date_and_preprint_relation():
    class API:
        def json(self, url, **params):
            assert "from-index-date:2026-12-02" in params["filter"]
            w = {
                "DOI": "10.1/test",
                "title": ["An article"],
                "published-print": {"date-parts": [[2027, 1, 1]]},
                "published-online": {"date-parts": [[2026, 12, 6]]},
                "relation": {"has-preprint": [{"id": "10.48550/arxiv.2612.1"}]},
            }
            return {"message": {"items": [w]}}

    (r,) = crossref.records(API(), {"Journal": ["abcd"]}, "2026-12-02", "2026-12-08")
    assert r["date"] == "2026-12-06" and alias(r["aliases"][1]) == "arxiv:2612.1"


def test_semantic_scholar_context_and_intent():
    class API:
        def json(self, url, **params):
            if url.endswith("references"):
                return {"data": []}
            return {
                "data": [
                    {
                        "citingPaper": {
                            "paperId": "abc",
                            "title": "Paper",
                            "publicationDate": "2026-12-08",
                            "externalIds": {},
                        },
                        "contexts": ["Citation context"],
                        "intents": ["methodology"],
                    }
                ]
            }

    (r,) = s2.edges(API(), [("DOI:10.1234/test", "A")], "2026-12-02", "2026-12-08", set())
    assert r["cites_anchors"] == ["A"] and r["contexts"][0]["intents"] == ["methodology"]


def fixture():
    cfg, themes, anchors = load_catalog(ROOT)
    for a in anchors:
        a["abstract"] = ""

    class Encoder:
        def encode(self, rs):
            return np.array(
                [
                    [0, 0, 1]
                    if r["title"] == "Linked"
                    else [0, 1, 0]
                    if r["title"] == "Orthogonal"
                    else [1, 0, 0]
                    for r in rs
                ],
                dtype=float,
            )

    rows = [
        row("10.1/pass"),
        row("10.1/fail", "Orthogonal"),
        row("10.1/linked", "Linked", cites_anchors=[anchors[0]["key"]]),
    ]
    papers = merge(rows)
    scoring, thresholds = score(papers, anchors, [], list(themes), Encoder(), cfg)
    for p, s in zip(papers, scoring):
        p.update(score=s, new=True)
    return cfg, themes, anchors, papers, thresholds


def test_gate_bypass_and_position_stability():
    cfg, themes, anchors, papers, thresholds = fixture()
    byid = {p["id"]: p["score"] for p in papers}
    assert set(thresholds.values()) == {0.8}
    assert byid["doi:10.1/pass"]["included"] and not byid["doi:10.1/fail"]["included"]
    assert byid["doi:10.1/linked"]["ring"] == 0
    geom = layout(anchors, list(themes), cfg["geometry"])
    before = position("doi:10.1/pass", byid["doi:10.1/pass"], geom, cfg)
    assert before == position(
        "doi:10.1/pass", byid["doi:10.1/pass"], layout(anchors, list(themes), cfg["geometry"]), cfg
    )
    assert math.hypot(*before) > cfg["geometry"]["lens_radius"]


def test_site_schema_privacy_and_detects_corrupt_shard(tmp_path, monkeypatch):
    cfg, themes, anchors, papers, _ = fixture()
    build(tmp_path, cfg, themes, anchors, papers, "2026-12-02", "2026-12-08", "2026-12-09T04:00:00Z", {})
    assert validate(tmp_path, 2)["points"] == 2
    monkeypatch.chdir(tmp_path.parent)
    assert validate(Path(tmp_path.name), 2)["points"] == 2
    points_path = tmp_path / "points.json"
    points = json.loads(points_path.read_text())
    first, second = points.pop("theme1"), points.pop("theme2")
    points_path.write_text(json.dumps(points))
    assert validate(tmp_path, 2)["points"] == 2  # An original M1 bundle.
    points.update(theme1=[-1] * len(first), theme2=second)
    points_path.write_text(json.dumps(points))
    with pytest.raises(ValueError, match="ranked themes"):
        validate(tmp_path)
    points["theme1"] = first
    points_path.write_text(json.dumps(points))
    key = "doi:10.1/linked"
    path = tmp_path / "papers" / (shard(key) + ".json")
    detail = json.loads(path.read_text())
    assert detail[key]["abstract"] is None
    detail[key]["abstract"] = "Unexpected publisher text"
    path.write_text(json.dumps(detail))
    with pytest.raises(ValueError, match="abstract provenance"):
        validate(tmp_path)


def test_archived_collection_replays_without_requests(tmp_path):
    path = tmp_path / "capture" / "data.json"
    with pytest.raises(ValueError, match="No recorded collection"):
        captured(path, True, lambda: pytest.fail("network"))
    original = captured(path, False, lambda: {"rows": [1, 2]})
    assert captured(path, True, lambda: pytest.fail("network")) == original


def test_version_bridge_requires_authorship_and_preserves_preprint_date():
    from hyperlens.collect.versions import corroborate_versions

    old = row(
        "arxiv:2607.12345",
        when="2026-07-01",
        published=False,
        source="arxiv",
        authors=[dict(name="Nikos Vlassis", id=None)],
    )
    journal = row("10.1234/abc", authors=[dict(name="N Vlassis", id=None)])
    rows = [old, journal]
    assert len(merge(rows + corroborate_versions(rows))) == 1
    assert candidates(rows + corroborate_versions(rows), [], "2026-12-02", "2026-12-08") == []
    journal["authors"][0]["name"] = "P Smith"
    assert not corroborate_versions(rows)


def test_failed_snapshot_preserves_last_successful_site(tmp_path, monkeypatch):
    from hyperlens import window

    cfg, themes, anchors, _, _ = fixture()
    for a in anchors:
        a.update(embedding=a["key"], oa_references=[])

    class Client:
        offline = False

    class Encoder:
        def encode(self, rs):
            return np.ones((len(rs), 2), dtype=np.float32)

    monkeypatch.setattr(
        window, "collect", lambda *args, **kwargs: ([row("10.1234/visible")], [], {"warnings": [], "rows": {}})
    )
    monkeypatch.setattr(window, "one_hop", lambda *args: ([], 0))
    args = (
        tmp_path,
        ROOT,
        cfg,
        themes,
        {"anchors": anchors},
        Client(),
        Encoder(),
        "2026-12-02",
        "2026-12-08",
    )
    window.snapshot(*args, 1)
    target = (tmp_path / "current").resolve()
    with pytest.raises(ValueError, match="Expected at least"):
        window.snapshot(*args, 2)
    assert (tmp_path / "current").resolve() == target
    assert validate(target / "site", 1)["points"] == 1


def test_late_preprint_link_preserves_id_date_and_discovery():
    from hyperlens.window import remember_identities, restore_versions

    original = {"id": "doi:10.1/test", "aliases": ["doi:10.1/test"], "date": "2026-12-04"}
    known = remember_identities({}, [original], "2026-12-07")
    joined = {"id": "arxiv:2612.1", "aliases": ["arxiv:2612.1", "doi:10.1/test"], "date": "2026-12-01"}
    known = remember_identities(known, [joined], "2026-12-08")
    assert joined["id"] == original["id"] and not joined["new"]
    separated = [row("arxiv:2612.1"), row("doi:10.1/test")]
    reconciled = merge(restore_versions(separated, known))
    assert len(reconciled) == 1 and reconciled[0]["date"] == "2026-12-01"


def test_oai_update_and_graph_dates_cannot_make_old_preprints_new():
    old = row("arxiv:0903.1314", when="2026-12-04", published=False, source="arxiv")
    updated = row("arxiv:2612.00001", when="2026-12-05", published=False, source="arxiv")
    v1 = row("arxiv:2612.00001", when="2026-12-01", published=False, source="arxiv-version")
    assert not candidates([old, updated, v1], [], "2026-12-02", "2026-12-08")
    assert not candidates([updated], [], "2026-12-02", "2026-12-08")
    v1["date"] = "2026-12-03"
    (selected,) = candidates([updated, v1], [], "2026-12-02", "2026-12-08")
    assert selected["date"] == "2026-12-03"
