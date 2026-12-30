from datetime import date, datetime, timezone, timedelta
from email.utils import format_datetime
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest
import requests

from hyperlens import catalog_cache, transport
from hyperlens.collect import window
from hyperlens.transport import Client, Transient, Throttled, Unavailable


def response(code, body=None, **headers):
    r = requests.Response()
    r.status_code = code
    r.headers.update(headers)
    r._content = json.dumps(body or {}).encode()
    return r


@pytest.mark.parametrize("date_format", [True, False])
def test_wait_for_server_and_never_cache_quota_or_key(tmp_path, monkeypatch, date_format):
    now = datetime(2026, 12, 30, tzinfo=timezone.utc)
    monkeypatch.setattr(transport.time, "time", now.timestamp)
    monkeypatch.setattr(transport.random, "random", lambda: 0)
    slept = []
    monkeypatch.setattr(transport.time, "sleep", slept.append)
    monkeypatch.setenv("OPENALEX_API_KEY", "dummy")
    client = Client(tmp_path, "x@example.org")
    retry = format_datetime(now + timedelta(seconds=42), usegmt=True) if date_format else "42"
    replies = iter([response(429, **{"Retry-After": retry}), response(503), response(200, {"api_key": "dummy"})])

    def request(url, **kwargs):
        assert "api_key" not in kwargs["params"]
        assert kwargs["headers"]["Authorization"] == "Bearer dummy"
        return next(replies)

    monkeypatch.setattr(client.session, "get", request)
    client.json("https://api.openalex.org/rate-limit")
    assert 42 in slept and 4 in slept
    assert not list(tmp_path.iterdir())


def test_budget_wait_survives_fresh_runner(tmp_path, monkeypatch, capsys):
    file = tmp_path / "cooldowns"
    monkeypatch.setenv("HYPERLENS_COOLDOWNS", str(file))
    client = Client(tmp_path, "x@example.org")
    reply = response(429, {"reason": "daily_budget", "api_key": "dummy"}, **{"X-RateLimit-Reset": "3600"})
    monkeypatch.setattr(client.session, "get", lambda *a, **k: reply)
    with pytest.raises(Throttled):
        client.json("https://api.openalex.org/works")
    restored = Client(tmp_path, "x@example.org")
    monkeypatch.setattr(restored.session, "get", lambda *a, **k: pytest.fail("early retry"))
    with pytest.raises(Throttled):
        restored.json("https://api.openalex.org/authors")
    assert json.loads(file.read_text())["api.openalex.org"] >= transport.time.time() + 3598
    assert "dummy" not in file.read_text() + capsys.readouterr().out


def test_catalog_is_incremental_and_stale_only_on_transient_errors(tmp_path, monkeypatch):
    client = SimpleNamespace(offline=False)
    cfg = {"owner": {"openalex_author": "A"}, "people_always_screened": {}, "sources": {"journals": {}}}
    anchors = [dict(key=k, title=k, ids={}) for k in ("A", "B")]
    calls = []

    def resolve(client, root, targets, cfg):
        calls.append([a["key"] for a in targets])
        for a in targets:
            a.update(abstract="publisher text", abstract_source="crossref", oa_references=[], openalex=None)
        return "A", {}

    def encode(items):
        for item in items:
            item["embedding"] = "vector"

    def offline(*args):
        raise Transient("offline")

    def run(day):
        return catalog_cache.resolve_daily(client, tmp_path, [dict(a) for a in anchors], cfg, {}, tmp_path,
                                           SimpleNamespace(encode=encode), today=date(2026, 12, 1) + timedelta(day))

    monkeypatch.setattr(catalog_cache, "resolve_anchors", resolve)
    monkeypatch.setattr(catalog_cache, "resolve_seeds", lambda *a: ({}, []))
    path = tmp_path / "state/catalog-cache.json"
    path.parent.mkdir()
    path.write_text(json.dumps(run(0)))
    assert "publisher text" not in path.read_text()
    run(1)
    assert calls == [["A", "B"]]
    anchors[1]["title"] = "changed"
    path.write_text(json.dumps(run(2)))
    assert calls[-1] == ["B"]
    monkeypatch.setattr(catalog_cache, "resolve_anchors", offline)
    monkeypatch.setattr(catalog_cache, "resolve_seeds", offline)
    assert run(10)["deferred"] == ["catalog", "exemplars"]
    with pytest.raises(Transient):
        run(34)
    anchors[0]["ids"] = {"doi": "10.1/new"}
    with pytest.raises(Transient):
        run(11)


def test_source_gap_replays_only_missing_feed_and_primary_failure_blocks(monkeypatch):
    def down(*args, **kwargs):
        raise Transient("request failed")
        yield

    cfg = {"sources": {"journals": {}}}
    catalog = {"people": {}, "cache": {"seeds": {"graph": {}, "exemplars": []}}}
    dates = []
    monkeypatch.setattr(window.arxiv, "records", lambda c, start, *a: dates.append(("arxiv", start)) or [])
    monkeypatch.setattr(window.crossref, "records", lambda *a, **k: [])
    monkeypatch.setattr(window.openalex, "graph", down)
    monkeypatch.setattr(window.openalex, "coauthors", lambda *a: [])
    monkeypatch.setattr(window.s2, "edges", lambda *a: [])

    def collect(start, pending):
        return window.collect(SimpleNamespace(offline=False), [], catalog, {}, cfg, {}, start,
                              "2026-12-29", pending=pending)[2]["pending_since"]

    gap = collect("2026-12-22", {})
    assert gap == {"openalex-graph": "2026-12-22"}
    monkeypatch.setattr(window.openalex, "graph", lambda c, s, start, end: dates.append(("graph", start)) or [])
    assert not collect("2026-12-27", gap)
    assert dates[-2:] == [("arxiv", "2026-12-27"), ("graph", "2026-12-22")]
    monkeypatch.setattr(window.arxiv, "records", down)
    with pytest.raises(Unavailable):
        collect("2026-12-27", {})


def test_duplicate_dispatch_skips_unless_explicitly_forced(tmp_path):
    script = Path(__file__).parents[1] / "scripts/plan-daily.py"
    meta = tmp_path / "meta.json"
    end = datetime.now(timezone.utc).date() - timedelta(days=1)
    for lag, force, due in [(1, False, True), (0, False, False), (0, True, True)]:
        meta.write_text(json.dumps({"window": {"end": str(end - timedelta(days=lag))}}))
        output = subprocess.check_output([sys.executable, script, meta], text=True,
                                         env=dict(os.environ, FORCE=str(force).lower()))
        assert output.splitlines() == [f"target={end}", f"due={str(due).lower()}"]
