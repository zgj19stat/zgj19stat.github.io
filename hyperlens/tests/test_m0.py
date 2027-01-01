from collections import Counter
import hashlib
from pathlib import Path

import numpy as np
import pytest
import yaml

from hyperlens.catalog import load_catalog
from hyperlens.embed import Encoder, MODEL, REVISION
from hyperlens.exemplars import merge_references, proposals, s2_references
from hyperlens.resolve import coauthor_ids, inverted, journal_ids, resolve_anchors
from hyperlens.transport import Client, Unavailable, save

ROOT = Path(__file__).resolve().parents[1]


def test_catalog_uses_the_homepage():
    cfg, themes, anchors = load_catalog(ROOT)
    site = yaml.safe_load((ROOT.parent / "_data/publications.yml").read_text())
    assert [a["homepage_id"] for a in anchors] == [work["id"] for work in site["works"]]
    stages = {"publication": "published", "manuscript": "manuscript"}
    assert Counter(a["status"] for a in anchors) == Counter(stages[w["stage"]] for w in site["works"])
    for anchor, work in zip(anchors, site["works"]):
        assert (anchor["title"], anchor["links"]) == (work["title"], work.get("links", []))
        edges = {e["title"] for e in site["hyperedges"] if work["id"] in e["members"]}
        assert edges == {themes[t]["name"] for t in anchor["themes"]}
    assert len(cfg["sources"]["journals"]) == 11


def test_twins_is_the_first_tabular_anchor():
    _, themes, anchors = load_catalog(ROOT)
    assert themes["tabular"]["name"] == "Tabular Foundation Model"
    twins, = [a for a in anchors if "tabular" in a["themes"]]
    assert twins["key"] == "TWINS" and twins["ids"] == {"arxiv": "2612.50175"}
    assert set(twins["themes"]) == {"generalization", "tabular"}


def test_unlinked_manuscripts_use_supplied_text_or_flag_the_title(tmp_path):
    cfg, _, anchors = load_catalog(ROOT)
    supplied_keys = {p.stem for p in (ROOT / "abstracts").glob("*.txt")}
    unlinked = [a for a in anchors if a["key"] in supplied_keys and not a["ids"]]

    class OwnerOnly:
        def json(self, url):
            owner = cfg["owner"]
            assert url.endswith("/authors/https://orcid.org/" + owner["orcid"])
            return dict(display_name=owner["name"], id=owner["openalex_author"],
                        orcid="https://orcid.org/" + owner["orcid"])

    resolve_anchors(OwnerOnly(), ROOT, unlinked, cfg)
    for a in unlinked:
        assert a["abstract_source"] == "owner"
        assert a["abstract"] == (ROOT / "abstracts" / (a["key"] + ".txt")).read_text().strip()
    resolve_anchors(OwnerOnly(), tmp_path, unlinked, cfg)
    assert all(a["abstract_source"] == "title-only" and not a["abstract"] for a in unlinked)


def test_checked_in_exemplars_refer_to_theme_members():
    cfg, themes, anchors = load_catalog(ROOT)
    examples = yaml.safe_load((ROOT / "exemplars.yaml").read_text())
    assert examples.keys() == themes.keys()
    for theme, works in examples.items():
        eligible = {a["key"] for a in anchors if theme in a["themes"]}
        assert len({w["id"] for w in works}) == len(works)
        for w in works:
            assert w["id"].startswith("https://") and w["title"]
            assert w["source"] in ("owner", "auto")
            if w["source"] == "auto":
                assert w["cited_by"] and set(w["cited_by"]) <= eligible


def test_zenodo_concept_doi_resolves_to_a_matching_version(tmp_path):
    cfg, _, anchors = load_catalog(ROOT)
    works = {a["key"]: a for a in anchors}
    assert set(works["CHASE"]["themes"]) == {"generalization", "evaluation"}
    paper = works["TESSERA"]
    assert set(paper["themes"]) == {"mas", "evaluation"}
    record = dict(doi="10.5281/zenodo.25756305", conceptdoi="10.5281/zenodo.25756304",
                  metadata=dict(title=paper["title"], description="<p>Agent responses.</p>"))

    class Catalog:
        def json(self, url, **params):
            if "/authors/" in url:
                return dict(display_name=cfg["owner"]["name"], id="A1",
                            orcid="https://orcid.org/" + cfg["owner"]["orcid"])
            if url.startswith("https://api.openalex.org/works"):
                return {}
            assert url == "https://zenodo.org/api/records/25756304"
            return record

    resolve_anchors(Catalog(), tmp_path, [paper], cfg)
    assert paper["abstract"] == "Agent responses."
    assert paper["abstract_source"] == "https://zenodo.org/api/records/25756304"
    record["metadata"]["title"] = "Different paper"
    with pytest.raises(ValueError, match="Zenodo record mismatch"):
        resolve_anchors(Catalog(), tmp_path, [paper], cfg)
    record["metadata"]["title"] = paper["title"]
    record.pop("conceptdoi")
    with pytest.raises(ValueError, match="Zenodo record mismatch"):
        resolve_anchors(Catalog(), tmp_path, [paper], cfg)


def test_profiles_use_orcid_and_leave_ties_unresolved():
    class Profiles:
        def json(self, url):
            assert url.endswith("0000-test")
            return dict(id="canonical", display_name="Zhang Sanguo", orcid="https://orcid.org/0000-test")

    rows = [dict(id=i, owner_orcid_linked=True, orcid=None, work=i) for i in ("A1", "A2")]
    def resolve(rows):
        return coauthor_ids(Profiles(), {"Sanguo Zhang": rows}, ["Sanguo Zhang"])["Sanguo Zhang"]["id"]
    assert resolve(rows) is None
    rows[0]["orcid"] = "https://orcid.org/0000-test"
    assert resolve(rows) == "canonical"
    rows[1]["orcid"] = "conflicting"
    assert resolve(rows) is None


def test_journal_drops_former_series_and_chooses_exact_title():
    class Journals:
        def json(self, url, **kwargs):
            return {"message": {"items": [
                {"title": "Old Series", "ISSN": ["old"]},
                {"title": "Current Journal", "ISSN": ["new", "old"],
                 "issn-type": [{"value": "new", "type": "print"}, {"value": "old", "type": None}]}
            ]}}
    assert journal_ids(Journals(), ["Current Journal"])["Current Journal"]["issns"] == ["new"]
    with pytest.raises(ValueError, match="No exact"):
        journal_ids(Journals(), ["Unknown Journal"])


def test_embedding_cache_and_abstract_fingerprint(tmp_path):
    encoder = Encoder(tmp_path, MODEL, offline=True)
    records = [dict(title="Title", abstract=text) for text in ("first", "second")]
    for i, r in enumerate(records):
        digest = hashlib.sha256(("Title [SEP] " + r["abstract"]).encode()).hexdigest()
        save(tmp_path / REVISION / (digest + ".f16"), np.eye(1, 768, i, dtype="<f2").tobytes())
    vectors = encoder.encode(records)
    assert vectors.shape == (2, 768)
    assert vectors[0, 0] == vectors[1, 1] == 1
    assert records[0]["embedding"] != records[1]["embedding"]


def test_reference_deduplication_and_ranking():
    anchors = [dict(key=k, title=k, abstract="", themes=["lsm"], links=[]) for k in ("A", "B")]
    def ref(id, title, *sources):
        return dict(id=id, title=title, abstract="", cited_by=set(sources))
    refs = merge_references([
        ref("self", "A", "B"), ref("https://openalex.org/W1", "Hypergraph study", "A"),
        ref("https://doi.org/1", "Hypergraph study", "B"), ref("paper2", "Hypergraph analysis", "B"),
        ref("irrelevant", "Unrelated", "A", "B")], anchors)
    class Vectors:
        def encode(self, works):
            return np.array([[0., 1.] if w["title"] == "Hypergraph study" else [1., 0.] for w in works])
    result = proposals(anchors, {"lsm": {"keywords": ["hypergraph"]}}, refs, Vectors(), 2)["lsm"]
    assert [w["id"] for w in result] == ["https://doi.org/1", "paper2"]
    assert result[0]["cited_by"] == ["A", "B"]
    assert result[0]["cosine"] < result[1]["cosine"]


def test_cache_misses_and_proposals_cannot_overwrite(tmp_path):
    client = Client(tmp_path / "http", "test@example.org", offline=True)
    with pytest.raises(Unavailable, match="Offline cache miss"):
        client.json("https://example.org")
    path = tmp_path / "curated.yaml"
    save(path, b"owner's selection", exclusive=True)
    with pytest.raises(FileExistsError):
        save(path, b"a new proposal", exclusive=True)
    assert path.read_bytes() == b"owner's selection"


def test_s2_follows_pages_and_handles_missing_references():
    class Graph:
        limited = set()
        def json(self, url, **params):
            if url.endswith("/match"):
                return {"data": [{"title": "Named Work", "paperId": "verified"}]}
            assert url.endswith("/verified/references")
            if params["offset"] == 0:
                return {"data": [{"citedPaper": {"paperId": "123", "title": "Reference"}}], "next": 1}
            return {"data": None, "next": None}
    work = dict(ids={"pmlr": "v123/key"}, title="Named Work", key="key")
    hits = list(s2_references(Graph(), [work], []))
    assert len(hits) == 1 and hits[0]["cited_by"] == {"key"}
    assert inverted({"b": [1], "a": [0, 2]}) == "a b a"
