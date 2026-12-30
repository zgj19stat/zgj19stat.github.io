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
