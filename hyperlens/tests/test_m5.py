import pytest

from hyperlens.audit import draw, estimate
from hyperlens.collect import openalex
from hyperlens.collect.identity import merge


def test_keyless_openalex_uses_basic_paging_after_the_first_page(monkeypatch):
    monkeypatch.delenv("OPENALEX_API_KEY", raising=False)
    calls = []

    class Client:
        def json(self, url, **params):
            calls.append(params)
            if "cursor" in params:
                assert params["cursor"] == "*"
                return {"results": list(range(100)), "meta": {"count": 102, "next_cursor": "token"}}
            assert params["page"] == 2
            return {"results": [100, 101], "meta": {"count": 102}}

    assert list(openalex.pages(Client(), "cites:W1")) == list(range(102))
    assert len(calls) == 2


def test_historical_arxiv_row_supplies_first_submission_before_publication():
    common = dict(title="A paper", authors=[dict(name="A Author", id=None)], references=[])
    preprint = dict(
        common,
        aliases=["arxiv:2301.00001"],
        source="arxiv-submission",
        date="2023-01-01",
        venue="arXiv",
        published=False,
        abstract="arXiv abstract",
    )
    published = dict(
        common,
        aliases=["arxiv:2301.00001", "10.1234/example"],
        source="crossref",
        date="2023-06-03",
        venue="A journal",
        published=True,
    )
    (paper,) = merge([published, preprint])
    assert paper["arxiv_first"] == "2023-01-01"
    assert paper["date"] == paper["arxiv_first"]
    assert paper["venue"] == "A journal"


def test_audit_is_reproducible_and_counts_uncertain_samples():
    rejected = [dict(id=str(i), score={"scores": {"mas": i / 100}}) for i in range(40)]
    bands = draw(rejected, "2026-12-08")
    assert bands == draw(list(reversed(rejected)), "2026-12-08")
    assert len({p["id"] for band in bands for p in band[:10]}) == 40
    inputs = [dict(population=10, sample=[dict(grade=g) for g in [1, 0] * 5]) for _ in bands]
    week = dict(start="2026-12-02", end="2026-12-08", included=80, bands=inputs)
    result = estimate([week])
    assert result["recall"] == pytest.approx(0.8)
    assert result["lower"] == result["upper"] == result["recall"]
    inputs[0]["sample"][0]["grade"] = None
    result = estimate([week])
    assert result["unknown"] == 1
    assert result["lower"] <= result["recall"] <= result["upper"]
    assert result["upper"] > result["lower"]
