import pytest
from hyperlens.enrich import materialize, valid_result
from hyperlens.llm import base, reading


def example_card(anchor):
    fields = {k: "Evidence for " + anchor for k in base.FIELDS}
    return dict(
        en=fields, zh=fields.copy(),
        references={k: ["abstract"] for k in ("method", "results", "limitations")},
        chart=dict(unit="none", en="", zh="", rows=[]),
        models_used=[], code_url="", data_urls=[],
    )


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
    card = example_card("WHOA")
    base.check(card, schema["card"])
    payload = dict(paper=dict(source="abstract", abstract="Summary"), anchor=dict(key="WHOA"))
    valid_result("card", card, payload)
    card["references"]["results"] = ["S5.T2"]
    with pytest.raises(ValueError, match="unknown evidence"):
        valid_result("card", card, payload)
    card["references"]["results"] = ["abstract"]
    card["code_url"] = "https://example.org/invented"
    with pytest.raises(ValueError, match="Unsupported resource"):
        valid_result("card", card, payload)
    card["code_url"] = ""
    card["zh"]["brief"] = "No comparison"
    with pytest.raises(ValueError, match="Missing anchor"):
        valid_result("card", card, payload)
    card["zh"]["brief"] = "WHOA"
    payload["paper"]["source"] = "fulltext"
    with pytest.raises(ValueError, match="No body evidence"):
        valid_result("card", card, payload)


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
        sources, "source_for", lambda p, full, **kw: dict(source="abstract", url="", abstract=p["abstract"], title=p["title"])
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
            assert payload["focus"] == {"basis": "method", "reason": "The methods overlap."}
            assert payload["anchor"]["abstract"] == "Fixture anchor evidence"
            assert payload["paper"]["abstract"] == "Fixture evidence"
            return example_card(payload["anchor"]["key"])
        pytest.fail("Unexpected separate brief call")

    checkpoint = tmp_path / "resume.json"
    enrich(root, store, "codex", runner=worker, checkpoint=checkpoint)
    assert json.loads((store / "site/meta.json").read_bytes())["counts"]["cards"] == 1
    assert len(json.loads((store / "site/today.json").read_bytes())["sentences"]) == 1
    enrich(root, store, "codex", runner=worker, checkpoint=checkpoint)
    assert json.loads((store / "site/meta.json").read_bytes())["counts"]["cards"] == 2
    index = json.loads((store / "site/today.json").read_bytes())
    assert len(index["sentences"]) == 2
    assert set(index["groups"]) == {anchors[0]["key"]}
    assert all(anchors[0]["key"] in s["zh"] for s in index["sentences"])
    before = calls.copy()
    enrich(root, store, "codex", runner=worker, checkpoint=checkpoint)
    assert calls == before and calls.count("judge") == 1 and calls.count("brief") == 0
    notes = load_notes(store)
    assert notes == json.loads(checkpoint.read_bytes())
    assert all(reading.current(v) and v["core_since"] == "2026-12-08" for v in notes["papers"].values())
    from hyperlens.build import validate
    index["sentences"].pop()
    write_json(store / "site/today.json", index)
    with pytest.raises(ValueError, match="stale daily"):
        validate(store / "site", 1)
    assert routes[:2] == [("gpt-6.2-sol", "xhigh"), ("default", "xhigh")]
    assert {p["assessment"]["model"] for p in notes["papers"].values()} == {"default"}


    # Next collection discovers a much older paper today. Only the new identity needs a call.
    for record in papers:
        record["new"] = False
    admission = dict(next(p for p in papers if p["score"]["included"]),
                     id="doi:10.1/late", aliases=["doi:10.1/late"], title="A newly indexed paper", embedding="late",
                     date="2026-11-29", new=True)
    papers.append(admission)
    write_json(store / "state/records.json", papers)
    meta = json.loads((store / "site/meta.json").read_bytes())
    meta["window"].update(start="2026-11-29", end="2026-12-09")
    write_json(store / "site/meta.json", meta)
    enrich(root, store, "codex", runner=worker)
    assert calls[len(before):] == ["judge", "card"]
    index = json.loads((store / "site/today.json").read_bytes())
    assert [s["ids"] for s in index["sentences"]] == [[admission["id"]]]
    assert json.loads((store / "site/meta.json").read_bytes())["counts"]["cards"] == 3
    assert load_notes(store)["papers"][admission["id"]]["core_since"] == "2026-12-09"

    # The two earlier admissions expire on the following week's boundary.
    meta["window"]["end"] = "2026-12-15"
    admission["new"] = False
    write_json(store / "state/records.json", papers)
    write_json(store / "site/meta.json", meta)
    enrich(root, store, "codex", runner=worker)
    assert calls[len(before):] == ["judge", "card"]
    assert json.loads((store / "site/meta.json").read_bytes())["counts"]["cards"] == 1
    assert json.loads((store / "site/today.json").read_bytes())["sentences"] == []

    # A public copy appears on the last day. Failed generation keeps the earlier reading.
    uid = admission["id"]
    saved = load_notes(store)["papers"][uid]
    assert saved["fulltext_checked"] == "2026-12-15"
    assert saved["card"]["basis"] == "abstract"
    # A new extractor should recheck a same-day abstract from the older reader.
    ledger = load_notes(store)
    del ledger["papers"][uid]["fulltext_version"]
    write_json(store / "state/enrichment.json", ledger)
    fetches = []

    def fetch(p, full, **kwargs):
        fetches.append(p["title"])
        return dict(title=p["title"], source="fulltext", abstract=p["abstract"],
                    blocks=[dict(id="page=7", text="Observed result")], url="https://example.org/work.pdf")

    def upgrade(backend, task, prompt, schema, model, effort):
        assert task == "card"
        payload = json.loads(prompt.split("\nINPUT\n")[-1])
        assert payload["paper"]["title"] == admission["title"]
        result = example_card(payload["anchor"]["key"])
        result["references"] = {k: ["page=7"] for k in result["references"]}
        return result

    monkeypatch.setattr(sources, "source_for", fetch)
    enrich(root, store, "codex", runner=lambda *args: {})
    assert load_notes(store)["papers"][uid]["card"] == saved["card"]
    enrich(root, store, "codex", runner=upgrade)
    improved = load_notes(store)["papers"][uid]
    assert improved["card"]["basis"] == "fulltext" and improved["judge"] == saved["judge"]
    fetches.clear()
    enrich(root, store, "codex", runner=upgrade)
    assert not fetches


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
    late = dict(core, core_since="2026-12-08", card={"en": {"read_first": "Introduction"}})
    assert eligible_for_guide(old, late, "2026-12-08")
    assert not eligible_for_guide(old, late, "2026-12-09")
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


def test_extraction_preserves_middle_evidence_and_math():
    from bs4 import BeautifulSoup
    from hyperlens.llm.sources import html_blocks, passages

    html = """<article><h1>Paper</h1>
    <section id="S1">Introduction {}
    <section id="S1.SS1">Method <math alttext="n^2">nsquared</math></section></section>
    <section id="S2">Results<figure id="S2.T1"><table><tr><td>Group A</td><td>45</td></tr>
    <tr><td>Group B</td><td>80</td></tr></table></figure></section>
    <section id="S3">Limitations {}</section>
    <section id="Bib" class="ltx_bibliography">References</section></article>""".format("a" * 5000, "b" * 5000)
    blocks = html_blocks(BeautifulSoup(html, "html.parser").article)
    short, partial = passages(blocks, 2400)
    assert partial and [b["id"] for b in short] == ["front", "S1", "S1.SS1", "S2", "S2.T1", "S3"]
    assert "n^2" in short[2]["text"] and "nsquared" not in short[2]["text"]
    assert "Group A" in short[4]["text"] and "80" in short[4]["text"]
    assert passages(blocks, 30000) == (blocks, False)


def test_chart_requires_comparable_values_in_one_cited_block():
    data = dict(blocks=[dict(id="S2.T1", rows=[["Group A", "45"], ["Group B", "80"]], text="Group A | 45 | \n Group B | 80 |"),
                        dict(id="S3", text="Group C | 20")])
    chart = dict(zh="分组", en="Groups", unit="percent", rows=[
        dict(label="Group A", value="45"), dict(label="Group B", value="80")])
    assert reading.supported_chart(chart, ["S2.T1"], data)
    assert not reading.supported_chart(chart, ["S3"], data)
    assert not reading.table_matches(chart["rows"], [["Group A", "80"], ["Group B", "45"]])
    assert not reading.table_matches(chart["rows"], [["Group A (DF)", "45"], ["Group B", "80"]])
    assert not reading.table_matches(chart["rows"], [["Group A", "12 ± 45"], ["Group B", "80"]])
    assert reading.table_matches(chart["rows"], [["Group A", "Group B"], ["45", "80"]])
    chart["rows"][1] = dict(label="Group C", value="20")
    assert not reading.supported_chart(chart, ["S2.T1", "S3"], data)
    for value in ("8", "-5", "180", "80.9", "4x"):
        chart["rows"][1] = dict(label="Group B", value=value)
        assert not reading.supported_chart(chart, ["S2.T1"], data)


def test_pdf_fallback_keeps_page_anchors(monkeypatch):
    from types import SimpleNamespace
    from hyperlens.llm import sources

    monkeypatch.setattr(sources, "download", lambda url: (url, b"%PDF-1.5" if "/pdf/" in url else b"Missing"))
    monkeypatch.setattr(sources.shutil, "which", lambda cmd: cmd)
    monkeypatch.setattr(sources.subprocess, "run", lambda *a, **kw: SimpleNamespace(
        stdout=b"Test\n" + b"Methods " * 300 + b"\f\fResults " + b"Conclusions " * 200))
    p = dict(title="Test", links={"arxiv": "https://arxiv.org/abs/2612.12345"})
    src = sources.source_for(p, True)
    assert src["source"] == "fulltext" and "/pdf/" in src["url"]
    assert [b["id"] for b in src["blocks"]] == ["page=1", "page=3"]
    assert sources.source_for(p, True, budget=1000)["source"] == "excerpts"
