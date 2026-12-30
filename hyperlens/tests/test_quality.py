from copy import deepcopy

import pytest

from hyperlens import quality as q

UID = "doi:10.1111/test"
REFS = [{"block": "page=2", "passage": "We hold out instruction templates"},
        {"block": "page=5", "passage": "The requested operations also differ"}]
SOURCE = dict(id=UID, title="A study of prompts", url="https://example.org/article",
              source="fulltext", blocks=[dict(id=r["block"], text=r["passage"]) for r in REFS])
ANCHORS = {"A": {"title": "Protocol tests", "abstract": "Hold tasks constant"}}
JUDGE = dict(grade=3, core_basis="evaluation", closest_anchor="A")
CARD = dict(en={"limitations": "Original"}, zh={"limitations": "原始记录"})
ENTRY = dict(version=1, judge=JUDGE, card=CARD)
PAPER = dict(id=UID, title=SOURCE["title"], embedding="abc", judgement=JUDGE,
             score=dict(included=True, ring=0, depth=0.1), card=CARD)
CFG = dict(scoring=dict(ring_cuts=[0.27, 0.57]), llm={"backends": {"codex": {
    "enabled": True, "models": {"card": "test"}, "reasoning_effort": "xhigh"}}})
NOTES = {"papers": {UID: ENTRY}}


def review(**changes):
    return dict(dict(bridge="direct", support="confounded", confidence="high",
                     alternative="", finding="Two things vary", reason="Cannot isolate wording",
                     counterpoint="The transfer test is still useful", references=REFS), **changes)


def certify(**changes):
    return q.certify(PAPER, ENTRY, ANCHORS, SOURCE, review(**changes))


@pytest.mark.parametrize("changes,expected", [
    ({}, "evidence"), ({"bridge": "topic_only", "support": "supported"}, "scope"),
    ({"support": "limited"}, "check"), ({"confidence": "uncertain"}, "check"),
    ({"support": "contradiction"}, "check"), ({"bridge": "transferable"}, "check"),
    ({"alternative": "A"}, "check"), ({"support": "supported"}, "keep"),
])
def test_quality_limits(changes, expected):
    rec = certify(**changes)
    assert q.status(PAPER, ENTRY, ANCHORS, rec) == expected
    assert REFS[0]["passage"] not in str(rec)


def test_no_review_from_excerpt_unknown_or_duplicate_evidence():
    for basis in ("abstract", "excerpts"):
        rec = q.assess(PAPER, ENTRY, ANCHORS, dict(SOURCE, source=basis),
                       lambda *_: pytest.fail("No model call on partial evidence"))
        assert rec["status"] == "pending"
    for refs in [REFS[:1], REFS[:1]*2, REFS + [dict(block="page=3", passage="Unseen evidence")],
                 [dict(REFS[0], passage="Not found in this source"), REFS[1]]]:
        with pytest.raises(ValueError):
            certify(references=refs)
    with pytest.raises(ValueError):
        q.certify(PAPER, ENTRY, ANCHORS, dict(SOURCE, id="another"), review())
    assert q.certify(PAPER, ENTRY, {}, SOURCE, review())["status"] == "check"
    assert q.status(PAPER, ENTRY, ANCHORS, dict(certify(), review={})) == "pending"


def test_replay_is_reversible_bound_to_inputs_and_preserves_original_guides():
    rec = certify(bridge="topic_only", support="supported")
    items = [PAPER, dict(PAPER, id="near", score=dict(included=True, ring=1, depth=0.4))]
    saved = deepcopy((items, NOTES))
    before, _ = q.project(items, NOTES, ANCHORS, {UID: rec}, CFG, evidence_only=True)
    after, _ = q.project(items, NOTES, ANCHORS, {UID: rec}, CFG)
    assert before == items and after[1] == items[1]
    assert after[0]["score"] == dict(included=True, ring=1, depth=0.27)
    assert after[0]["card"] is None and after[0]["judgement"]["grade"] == 2
    assert q.status(dict(PAPER, embedding="new"), ENTRY, ANCHORS, rec) == "pending"
    assert q.status(PAPER, dict(ENTRY, card={}), ANCHORS, rec) == "pending"
    assert q.status(PAPER, ENTRY, {}, rec) == "pending"
    assert q.status(PAPER, ENTRY, ANCHORS, dict(rec, refs={})) == "pending"
    fix = {UID: dict(token=rec["token"], en="Corrected", zh="更正")}
    corrected, _ = q.project(items, NOTES, ANCHORS, {UID: rec}, CFG, evidence_only=True, corrections=fix)
    assert corrected[0]["card"]["zh"]["limitations"] == "更正"
    assert (items, NOTES) == saved


def test_isolated_model_adapter_and_resume(tmp_path, monkeypatch):
    attempts = []
    def inference(backend, task, prompt, schema, model, effort):
        attempts.append(model)
        assert (backend, task, effort) == ("codex", "quality", "xhigh")
        assert REFS[0]["passage"] in prompt and "Protocol tests" in prompt
        if model != "default":
            raise RuntimeError("model unavailable")
        return review(), "available"

    monkeypatch.setattr(q, "inputs", lambda *_: (CFG, {}, {}, [PAPER], NOTES, ANCHORS))
    monkeypatch.setattr(q.base, "run_with_model", inference)
    monkeypatch.setattr(q.sources, "source_for", lambda *_: SOURCE)
    data = tmp_path / "snapshot"
    dest = tmp_path / "private/receipts.json"
    with pytest.raises(ValueError):
        q.collect(tmp_path, data, data / "state/unsafe.json", 1)
    for _ in range(2):
        rec = q.collect(tmp_path, data, dest, 1)[UID]
        assert rec["status"] == "evidence" and rec["model"] == "available"
    assert attempts == ["test", "default"]
    assert not data.exists()


def test_release_binding_and_reconciliation():
    entry = dict(ENTRY, embedding="source-a")
    entry["quality"] = q.release(entry, certify())
    assert not q.due(entry, "2026-12-30")
    assert q.current(dict(entry, card=None))
    assert not q.current(dict(entry, judge=dict(JUDGE, closest_anchor="B")))
    assert not q.current(dict(entry, embedding="source-b"))
    recovered = dict(ENTRY, embedding="source-a", quality_checked="2026-12-29")
    q.merge(recovered, entry)
    assert q.current(recovered)["status"] == "evidence"
    assert "quality_checked" not in recovered
    changed = dict(ENTRY, embedding="other")
    q.merge(changed, entry)
    assert q.due(changed, "2026-12-30")
    assert not q.due(dict(changed, quality_checked="2026-12-30"), "2026-12-30")
    assert q.due(dict(changed, quality_checked="2026-12-30"), "2026-12-31")
    assert "reason" not in str(recovered["quality"])


def test_production_note_requires_positive_evidence():
    note = dict(en="A small test.", zh="测试样本较少。")

    def run(**changes):
        return q.daily(PAPER, ENTRY, ANCHORS, SOURCE,
                       lambda *_: (dict(review(**changes), note=note), "model"))

    result = run(support="limited")
    item = q.apply(PAPER, dict(ENTRY, quality=result), [0.27])
    assert item["reading_note"]["zh"] == note["zh"]
    assert item["reading_note"]["refs"] == ["page=2", "page=5"]
    assert "note" not in run(support="contradiction")
    assert "note" not in run(support="limited", confidence="uncertain")
    assert "note" not in run(support="limited", alternative="A")
    with pytest.raises(ValueError):
        run(references=REFS[:1])
    with pytest.raises(ValueError):
        q.release(ENTRY, certify(support="limited"), dict(note, zh="<p>"))
    assert not q.daily(PAPER, ENTRY, ANCHORS, dict(SOURCE, source="excerpts"),
                       lambda *_: pytest.fail("No downgrade on excerpts"))


@pytest.mark.parametrize("mode", ["evidence", "scope", "check", "retry"])
def test_daily_review_on_new_admission(tmp_path, monkeypatch, mode):
    import json
    import shutil
    from hyperlens.build import build, shard, write_json, validate
    from hyperlens.enrich import enrich, load_notes
    from test_m1 import fixture, ROOT
    from test_m4 import example_card

    cfg, themes, anchors, papers, thresholds = fixture()
    root, store = tmp_path / "hyperlens", tmp_path / "data"
    (root / "docs/prompts").mkdir(parents=True)
    for name in ("lens.yaml", "docs/prompts/style-zh.md"):
        shutil.copyfile(ROOT / name, root / name)
    for a in anchors:
        a["abstract"] = "Fixture anchor evidence"
    write_json(root / ".state/catalog.json", {"anchors": anchors})
    paper = next(p for p in papers if p["id"] == "doi:10.1/pass")
    paper.update(embedding="abc", abstract="Fixture evidence")
    uid = paper["id"]
    write_json(store / "state/records.json", [paper])
    build(store / "site", cfg, themes, anchors, [paper], "2026-12-02", "2026-12-08",
          "2026-12-09T00:00:00Z", dict(thresholds=thresholds))
    calls, fetches = [], []

    def fetch(p, full, **kwargs):
        fetches.append(p["id"])
        return dict(SOURCE, id=p["id"], title=p["title"], abstract=p["abstract"])

    def infer(backend, task, prompt, schema, model, effort):
        calls.append(task)
        data = json.loads(prompt.split("\nINPUT\n")[-1])
        key = anchors[0]["key"]
        if task == "judge":
            return dict(items=[dict(id=uid, grade=3, closest_anchor=key, themes=[next(iter(themes))],
                                    relation="complements", contribution="method", core_basis="method",
                                    why_en="Shared mechanism.", why_zh="方法相近。")])
        if task == "card":
            card = example_card(key)
            card["references"] = dict(method=["page=2"], results=["page=5"], limitations=["page=5"])
            return card
        assert task == "quality" and effort == "xhigh"
        assert data["works"][key]["abstract"] and data["prior_reading"]
        options = {"scope": dict(bridge="topic_only"), "check": dict(support="limited")}
        if mode == "retry" and calls.count(task) == 1:
            return dict(review(references=REFS[:1]), note=dict(en="", zh=""))
        return dict(review(**options.get(mode, {})), note=dict(en="A small test.", zh="样本较少。"))

    monkeypatch.setattr(q.sources, "source_for", fetch)
    monkeypatch.setattr(q.reading, "anchor_source", lambda a, text, *_: dict(
        key=a["key"], title=a["title"], source="abstract", url="", abstract=text, blocks=[]))
    enrich(root, store, "codex", runner=infer)
    path = store / "site/papers" / (shard(uid) + ".json")
    if mode == "retry":
        assert json.loads(path.read_bytes())[uid]["judgement"]["grade"] == 3
        assert "quality" not in load_notes(store)["papers"][uid]
        enrich(root, store, "codex", runner=infer)
    enrich(root, store, "codex", runner=infer)
    assert calls == ["judge", "card", "quality"] + (["quality"] if mode == "retry" else [])
    assert fetches == [uid] * (2 if mode == "retry" else 1)
    entry = load_notes(store)["papers"][uid]
    assert entry["judge"]["grade"] == 3 and entry["card"]["basis"] == "fulltext"
    assert q.current(entry)["status"] == ("evidence" if mode == "retry" else mode)
    assert REFS[0]["passage"] not in (store / "state/enrichment.json").read_text()
    public = json.loads(path.read_bytes())[uid]
    if mode == "check":
        assert public["card"] and public["reading_note"]["zh"] == "样本较少。"
        public["reading_note"]["refs"] = ["abstract", "page=5"]
        write_json(path, {uid: public})
        with pytest.raises(ValueError, match="Invalid reading note"):
            validate(store / "site", 1)
    else:
        assert public["judgement"]["grade"] == 2 and not public["card"]
        assert json.loads((store / "site/points.json").read_bytes())["ring"] == [1]
