"""Repeated titles are a reversible discovery filter, never a merge."""
from copy import deepcopy
import hashlib

import numpy as np
import pytest

from hyperlens.batch_filter import citation_candidates, eligible, flagged
from hyperlens.build import build, write_json
from hyperlens.collect.identity import merge
from hyperlens.daily import read
from hyperlens.embed import input_text
from hyperlens.enrich import enrich, load_notes, materialize
from hyperlens.llm import sources
from hyperlens.score import score
from test_m1 import ROOT, fixture, row

TITLE = "Testing evaluation across many environments with changes in the observation model"
POLICY = dict(enabled=True, include_variants=True)
CFG = {"scoring": {"batch_filter": POLICY}}


def batch(n=3):
    papers = merge([row(f"10.1234/{i}", TITLE, abstract=f"Different evidence {i}") for i in range(n)])
    for p in papers:
        digest = hashlib.sha256(input_text(p["title"], p["abstract"]).encode()).hexdigest()
        p.update(embedding=f"rev/{digest}.f16", new=True)
    return papers


def test_copies_title_only_and_partial_matches_cannot_trigger_a_batch():
    a, b, c = batch()
    assert not flagged([a, b, dict(c, abstract=a["abstract"])], CFG)
    assert not flagged([a, b, dict(c, abstract="")], CFG)
    empty = hashlib.sha256(input_text(TITLE, "").encode()).hexdigest()
    archived = dict(c, embedding=f"rev/{empty}.f16")
    del archived["abstract"]
    assert not flagged([a, b, archived], CFG)
    for delta in [dict(date="2026-12-04"), dict(authors=[dict(name="Other")]), dict(title=TITLE+"?")]:
        assert not flagged([a, b, dict(c, **delta)], CFG)
    for delta in [dict(title="Editorial"), dict(authors=[]), dict(authors=[dict(name="")]), dict(date=None)]:
        assert not flagged([dict(p, **delta) for p in (a, b, c)], CFG)


def test_variants_need_a_seed_batch_and_cannot_chain_or_follow_shared_repositories():
    papers = batch(9)
    for i, p in enumerate(papers):
        p["aliases"].append(f"doi:10.5281/zenodo.{i}")
    for p, words in zip(papers[3:], ["urban", "public policy", "urban public policy", "daily", "daily", "daily"]):
        p.update(title=TITLE.replace("environments", words + " environments"), authors=[dict(name="Other")])
    papers[6]["date"] = "2026-12-06"
    papers[7].update(id="doi:10.5555/x", aliases=["doi:10.5281/zenodo.7"])
    papers[8]["title"] = "Comparative " + TITLE
    expected = {p["id"]: "exact" if i < 3 else "variant" for i, p in enumerate(papers[:5])}
    assert flagged(papers[::-1], CFG) == expected
    assert not flagged(papers[1:], CFG)
    cfg = deepcopy(CFG)
    cfg["scoring"]["batch_filter"]["include_variants"] = False
    assert eligible(papers, cfg) == papers[3:]
    cfg["scoring"]["batch_filter"]["enabled"] = False
    assert eligible(papers, cfg) == papers


def test_archived_fulltext_is_hidden_without_changing_notes_and_can_be_restored():
    cfg, _, _, samples, _ = fixture()
    papers = batch()
    reference = next(p for p in samples if p["id"] == "doi:10.1/pass")
    for p in papers:
        del p["abstract"]
        p["score"] = reference["score"]
    a = papers[0]
    a["aliases"].append("doi:10.5281/zenodo.999")
    note = dict(embedding=a["embedding"], version=cfg["llm"]["prompt_version"],
                judge=dict(grade=3, themes=[], core_basis="method"), assessment=dict(basis="abstract"),
                card=dict(basis="fulltext", en=dict(brief="Guide"), zh=dict(brief="精读")))
    notes = {"papers": {a["id"]: note}}
    before = deepcopy((papers, notes))
    assert materialize(papers, notes, cfg) == []
    cfg["scoring"]["batch_filter"]["allow_ids"] = [a["aliases"][-1]]
    restored, = materialize(papers, notes, cfg)
    assert restored["id"] == a["id"] and restored["score"]["ring"] == 0
    assert restored["card"] == note["card"]
    assert (papers, notes) == before


def test_blocked_citation_links_cannot_calibrate_or_expand_scores():
    cfg, themes, anchors, _, _ = fixture()
    group = batch(30)
    for p in group:
        p["cites_anchors"] = [anchors[0]["key"]]
    extra, = merge([row("10.3333/control")])

    class Encoder:
        def encode(self, items):
            return np.array([[1, 0] if "key" in i else [0, 1] for i in items])

    scores, gates = score(group + [extra], anchors, [], list(themes), Encoder(), cfg)
    assert set(gates.values()) == {cfg["scoring"]["tau_default"]}
    assert not scores[-1]["included"]


def test_late_arrivals_and_aliases_do_not_restart_citation_expansion():
    a, b, c, variant, control = batch(5)
    a["aliases"].append("doi:10.5281/zenodo.1")
    mirror = dict(a, id=a["aliases"][-1], abstract="A different mirror summary")
    control.update(title="Unrelated results on the same date")
    variant.update(title=TITLE.replace("environments", "new environments"))
    assert citation_candidates([mirror], [a, b], CFG) == [mirror]
    assert citation_candidates([c, control, mirror, variant], [a, b], CFG) == [control]
    assert citation_candidates([c], [a, b, dict(c, abstract="")], CFG) == []


def test_worker_ignores_batch_before_source_fetch_and_rebuilds_clean_site(tmp_path, monkeypatch):
    cfg, themes, anchors, samples, thresholds = fixture()
    papers = batch()
    reference = next(p for p in samples if p["id"] == "doi:10.1/pass")
    for p in papers:
        p["score"] = reference["score"]
    # Keep an unrelated candidate in the test snapshot.
    control = dict(reference, embedding="control")
    records = papers + [control]
    write_json(tmp_path / "state/anchor-abstracts.json", {a["key"]: "Evidence" for a in anchors})
    write_json(tmp_path / "state/records.json", records)
    notes = load_notes(tmp_path)
    notes["papers"][control["id"]] = dict(version=cfg["llm"]["prompt_version"], embedding="control",
                                          judge=dict(grade=2, themes=[], why_en="Similar", why_zh="相似"),
                                          assessment=dict(basis="abstract"))
    write_json(tmp_path / "state/enrichment.json", notes)
    build(tmp_path / "site", cfg, themes, anchors, records, "2026-12-02", "2026-12-08",
          "2026-12-09T00:00:00Z", dict(thresholds=thresholds))

    def unexpected(*args, **kwargs):
        pytest.fail("No assessment, source fetch or guide expected")

    monkeypatch.setattr(sources, "source_for", unexpected)
    monkeypatch.setattr(sources, "available_abstract", unexpected)
    enrich(ROOT, tmp_path, "codex", runner=unexpected)
    assert read(tmp_path / "site/points.json")["id"] == [control["id"]]
    assert read(tmp_path / "site/meta.json")["counts"]["screening_pool"] == 1
    assert read(tmp_path / "state/records.json") == records
    assert load_notes(tmp_path) == notes
