import pytest
from hyperlens.enrich import materialize, valid_result
from hyperlens.llm import base


def test_response_rejects_duplicate_ids_and_invented_sources():
    schema = base.schemas(["mas"], ["WHOA"])
    j = dict(
        id="a",
        grade=2,
        themes=["mas"],
        closest_anchor="WHOA",
        relation="complements",
        why_en="Both study coordination.",
        why_zh="都研究协作。",
        contribution="method",
        core_basis="none",
    )
    value = dict(items=[j, j])
    base.check(value, schema["judge"])
    with pytest.raises(ValueError, match="IDs"):
        valid_result("judge", value, {"papers": [{"id": "a"}]})
    fields = dict.fromkeys([*base.FIELDS, "read_first"], "Discussion")
    card = dict(
        en=fields,
        zh=fields,
        source=dict.fromkeys(base.FIELDS, "fulltext"),
        models_used=[],
        code_url="",
        data_urls=[],
    )
    with pytest.raises(ValueError, match="abstract only"):
        valid_result("card", card, {"paper": {"source": "abstract", "abstract": "summary"}})
    with pytest.raises(ValueError, match="unsupported"):
        valid_result(
            "brief",
            {"sentences": [dict(ids=["b"], en="B", zh="乙")]},
            {"papers": [{"id": "a"}]},
        )


def test_relevance_grades_only_apply_to_matching_evidence():
    cfg = {"scoring": {"ring_cuts": [0.27, 0.57]}, "llm": {"prompt_version": 1}}
    notes = {
        "papers": {
            "a": {
                "embedding": "v",
                "version": 1,
                "judge": {"grade": 2, "themes": ["mas"]},
            }
        }
    }
    p = {
        "id": "a",
        "embedding": "v",
        "score": {
            "included": True,
            "depth": 0.05,
            "ring": 0,
            "themes": ["mas"],
            "closest": [{"index": 0, "cosine": 0.89}],
        },
        "cites_anchors": [],
        "cited_by_anchors": [],
    }
    assert materialize([p], notes, cfg)[0]["score"]["ring"] == 1
    assert p["score"]["ring"] == 0
    assert materialize([dict(p, embedding="new")], notes, cfg)[0].get("judgement") is None
    linked = dict(p, cites_anchors=["WHOA"])
    assert materialize([linked], notes, cfg)[0]["score"]["ring"] == 1
    assert materialize([linked], {"papers": {}}, cfg)[0]["score"]["ring"] == 1
    entry = notes["papers"]["a"]
    entry["judge"]["grade"] = 3
    assert materialize([linked], notes, cfg)[0]["score"]["ring"] == 1
    entry["judge"]["core_basis"] = "method"
    entry["assessment"] = {"basis": "title"}
    assert materialize([linked], notes, cfg)[0]["score"]["ring"] == 1
    entry["assessment"] = {"basis": "abstract"}
    assert materialize([linked], notes, cfg)[0]["score"]["ring"] == 0
    assert materialize([p], notes, cfg)[0]["score"]["ring"] == 0
    entry["judge"].update(grade=1, core_basis="none")
    assert materialize([linked], notes, cfg)[0]["score"]["ring"] == 2
    notes["papers"]["a"]["judge"]["grade"] = 0
    assert not materialize([p], notes, cfg)[0]["score"]["included"]


def test_worker_resumes_after_rejected_response_and_preserves_budget(tmp_path, monkeypatch):
    import json
    import shutil
    from hyperlens.build import build, write_json
    from hyperlens.enrich import enrich, load_notes
    from hyperlens.llm import sources
    from test_m1 import fixture, ROOT

    cfg, themes, anchors, papers, thresholds = fixture()
    for anchor in anchors:
        anchor["abstract"] = "Fixture anchor evidence"
    root, store = tmp_path / "hyperlens", tmp_path / "stage"
    (root / "docs/prompts").mkdir(parents=True)
    for name in ("lens.yaml", "docs/prompts/style-zh.md"):
        shutil.copyfile(ROOT / name, root / name)
    write_json(root / ".state/catalog.json", {"anchors": anchors})
    for p in papers:
        p.update(embedding="test-" + p["id"], abstract="Fixture evidence")
    write_json(store / "state/records.json", papers)
    build(
        store / "site",
        cfg,
        themes,
        anchors,
        papers,
        "2026-12-02",
        "2026-12-08",
        "2026-12-09T00:00:00Z",
        dict(thresholds=thresholds),
    )
    monkeypatch.setattr(
        sources, "source_for", lambda p, full: dict(source="abstract", url="", abstract=p["abstract"])
    )
    calls = []
    routes = []

    def worker(backend, task, prompt, schema, model, effort):
        routes.append((model, effort))
        if len(routes) == 1:
            raise RuntimeError("model unavailable")
        calls.append(task)
        payload = json.loads(prompt.split("\nINPUT\n")[-1])
        if task == "judge":
            return dict(
                items=[
                    dict(
                        id=p["id"],
                        grade=3,
                        closest_anchor=anchors[0]["key"],
                        themes=[next(iter(themes))],
                        relation="complements",
                        contribution="method",
                        core_basis="method",
                        why_en="The methods overlap.",
                        why_zh="方法相近。",
                    )
                    for p in payload["papers"]
                ]
            )
        if task == "card" and calls.count("card") == 1:
            return {}
        if task == "card":
            fields = dict.fromkeys([*base.FIELDS, "read_first"], "Reading note")
            return dict(
                en=fields,
                zh=fields,
                source=dict.fromkeys(base.FIELDS, "abstract"),
                models_used=[],
                code_url="",
                data_urls=[],
            )
        return dict(sentences=[dict(ids=[payload["papers"][0]["id"]], en="New paper.", zh="新论文。")])

    checkpoint = tmp_path / "resume.json"
    enrich(root, store, "codex", runner=worker, checkpoint=checkpoint)
    assert json.loads((store / "site/meta.json").read_bytes())["counts"]["cards"] == 1
    enrich(root, store, "codex", runner=worker, checkpoint=checkpoint)
    assert json.loads((store / "site/meta.json").read_bytes())["counts"]["cards"] == 2
    before = calls.copy()
    enrich(root, store, "codex", runner=worker, checkpoint=checkpoint)
    assert calls == before and calls.count("judge") == 1 and calls.count("brief") == 1
    notes = load_notes(store)
    assert notes == json.loads(checkpoint.read_bytes())
    assert routes[:2] == [("gpt-6.2-sol", "xhigh"), ("default", "xhigh")]
    assert {p["assessment"]["model"] for p in notes["papers"].values()} == {"default"}


def test_optional_claude_requires_structured_output(monkeypatch):
    from types import SimpleNamespace

    def respond(stdout, code=0):
        def stub(cmd, **kwargs):
            assert "--json-schema" in cmd and "--tools" in cmd and "--bare" not in cmd
            return SimpleNamespace(stdout=stdout, stderr="", returncode=code)

        monkeypatch.setattr(base.subprocess, "run", stub)

    respond('{"structured_output":{"items":[]}}')
    assert base.run("claude_code", "judge", "Test paper", {}, "haiku") == {"items": []}
    respond('{"result":"unstructured"}')
    with pytest.raises(KeyError):
        base.run("claude_code", "judge", "Test paper", {}, "haiku")
    respond("rate limit", 1)
    with pytest.raises(RuntimeError, match="usage limit"):
        base.run("claude_code", "judge", "Test paper", {}, "haiku")


def test_title_only_keeps_candidate_on_map():
    cfg = {"scoring": {"ring_cuts": [0.27, 0.57]}, "llm": {"prompt_version": 1}}
    p = dict(
        id="p",
        embedding="e",
        score=dict(included=True, depth=0.5, ring=1, themes=["mas"]),
        cites_anchors=[],
        cited_by_anchors=[],
    )
    entry = dict(embedding="e", version=1, judge=dict(grade=0, themes=[]), assessment=dict(basis="title"))
    notes = {"papers": {"p": entry}}
    assert materialize([p], notes, cfg)[0]["score"] == p["score"]
    entry["assessment"]["basis"] = "abstract"
    assert not materialize([p], notes, cfg)[0]["score"]["included"]


def test_codex_records_effective_model_and_checks_effort(monkeypatch):
    from pathlib import Path
    from types import SimpleNamespace

    def reply(cmd, **kwargs):
        assert 'model_reasoning_effort="xhigh"' in cmd and "--model" not in cmd
        Path(cmd[cmd.index("-o") + 1]).write_text('{"items":[]}')
        return SimpleNamespace(
            returncode=0, stdout="", stderr="model: example-default\nreasoning effort: xhigh\nuser\n"
        )

    monkeypatch.setattr(base.subprocess, "run", reply)
    assert base.run_with_model("codex", "judge", "x", {}, "default", "xhigh") == (
        {"items": []},
        "example-default",
    )


def test_reading_guides_expire_after_seven_days(tmp_path):
    from hyperlens.build import build, guide_cutoff, shard, validate
    from hyperlens.daily import read
    from hyperlens.enrich import eligible_for_guide
    from test_m1 import fixture

    cfg, themes, anchors, papers, thresholds = fixture()
    old, recent = [p for p in papers if p["score"]["included"]]
    old["date"] = "2026-12-01"
    recent["date"] = "2026-12-02"
    cutoff = guide_cutoff("2026-12-08")
    assert cutoff == recent["date"]
    core = {"judge": {"grade": 3, "core_basis": "method"}, "assessment": {"basis": "abstract"}}
    assert eligible_for_guide(recent, core, cutoff)
    assert not eligible_for_guide(old, core, cutoff)
    assert not eligible_for_guide(recent, {"judge": {"grade": 3}}, cutoff)
    assert not eligible_for_guide(recent, {"judge": {"grade": 2}}, cutoff)
    assert not eligible_for_guide(recent, {**core, "assessment": {"basis": "title"}}, cutoff)
    for p in (old, recent):
        p["judgement"] = {"grade": 3, "why_en": "Related work.", "why_zh": "相关工作。"}
        p["card"] = {"en": {"read_first": "Introduction"}}
    site = tmp_path / "site"
    build(
        site,
        cfg,
        themes,
        anchors,
        papers,
        "2026-12-01",
        "2026-12-08",
        "2026-12-09T00:00:00Z",
        dict(thresholds=thresholds),
    )
    assert validate(site)["points"] == 2
    assert read(site / "meta.json")["counts"]["cards"] == 1
    for paper, expected in ((old, None), (recent, recent["card"])):
        record = read(site / "papers" / (shard(paper["id"]) + ".json"))[paper["id"]]
        assert record["card"] == expected
