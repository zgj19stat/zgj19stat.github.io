import json
import socket
from types import SimpleNamespace

import pytest

from hyperlens.enrich import eligible_for_guide
from hyperlens.llm import open_access as oa, reading, sources


DOI = "https://doi.org/10.1234/example"
PAGE = "https://research.example.edu/item/10"
PDF = "https://research.example.edu/file/work.pdf"
WORK = "https://api.openalex.org/works/W123"
PAPER = dict(title="Online mapping beyond shortcuts", authors=[{"name": "Anne Lee"}],
             links={"doi": DOI, "oa": "https://openalex.org/W123"}, abstract="Summary")
BODY = b"Online mapping\nbeyond shortcuts\nAnne Lee1\n" + b"Methods " * 200 + b"\f\f" + b"Results " * 400


@pytest.fixture
def archive(monkeypatch):
    calls = []
    record = dict(title=PAPER["title"], doi=DOI, best_oa_location=dict(is_oa=True, pdf_url=PDF))
    pages = {
        WORK: (WORK, json.dumps(record).encode()),
        PDF: (PDF, b"%PDF-1.6"),
        DOI: (PAGE, b'<meta name="citation_title" content="Online mapping beyond shortcuts">'
                    b'<meta name="citation_pdf_url" content="/file/work.pdf">'),
    }

    def get(url, *args):
        calls.append(url)
        return pages.get(url, ("", b""))

    monkeypatch.setattr(oa, "download", get)
    monkeypatch.setattr(sources, "download", get)
    monkeypatch.setattr(sources.shutil, "which", lambda _: "pdftotext")
    monkeypatch.setattr(sources.subprocess, "run", lambda *a, **kw: SimpleNamespace(stdout=BODY))
    monkeypatch.setattr(sources, "preprint", lambda _: ("", ""))
    return calls, pages


def test_direct_oa_pdf_and_no_lookup_for_scoring(archive):
    calls, pages = archive
    assert sources.source_for(PAPER, False)["source"] == "abstract" and not calls
    result = sources.source_for(PAPER, True)
    assert calls == [WORK, PDF] and result["source"] == "fulltext" and result["url"] == PDF
    assert [b["id"] for b in result["blocks"]] == ["page=1", "page=3"]
    assert result["blocks"][1]["text"].startswith("Results")
    short = sources.source_for(PAPER, True, budget=1000)
    assert short["source"] == "excerpts" and sum(len(b["text"]) for b in short["blocks"]) <= 1000


@pytest.mark.parametrize("reflowed, expected", [
    (BODY, "fulltext"),
    (BODY.replace(b"Anne Lee", b"Anne Smith"), "abstract"),
    (BODY.replace(b"shortcuts", b"rewards"), "abstract"),
    (b"Supplementary material\n" + BODY, "abstract"),
])
def test_sidebar_interrupts_pdf_title(archive, monkeypatch, reflowed, expected):
    calls, _ = archive
    layout = BODY.replace(b"beyond", b"Received: December 2026      beyond")
    commands = []

    def extract(command, **kwargs):
        commands.append(command)
        return SimpleNamespace(stdout=layout if "-layout" in command else reflowed)

    monkeypatch.setattr(sources.subprocess, "run", extract)
    result = sources.source_for(PAPER, True)
    assert result["source"] == expected and calls.count(PDF) == 1
    assert len(commands) == 2 and "-layout" in commands[0] and "-layout" not in commands[1]
    if expected == "fulltext":
        assert [b["id"] for b in result["blocks"]] == ["page=1", "page=3"]
        assert "Received" not in result["blocks"][0]["text"]


@pytest.mark.parametrize("metadata", [b"", b"not JSON", b'{"title":"Wrong paper"}'])
def test_resolve_doi_despite_missing_or_different_work(archive, metadata):
    calls, pages = archive
    pages[WORK] = (WORK, metadata)
    assert sources.source_for(PAPER, True)["url"] == PDF
    assert calls == [WORK, DOI, PDF]


@pytest.mark.parametrize("body", [
    BODY.replace(b"shortcuts", b"rewards"), BODY.replace(b"Lee", b"Smith"),
    b"Supplementary material\n" + BODY, BODY.split(b"\f")[0] * 2, b"",
])
def test_unrelated_or_incomplete_copies_cannot_upgrade(archive, monkeypatch, body):
    calls, pages = archive
    monkeypatch.setattr(sources.subprocess, "run", lambda *a, **kw: SimpleNamespace(stdout=body))
    result = sources.source_for(PAPER, True)
    assert result["source"] == "abstract" and result["url"] == DOI and not result["blocks"]
    assert calls.count(PDF) == 1


def test_closed_page_or_wrong_file_does_not_block_another_repository(archive):
    calls, pages = archive
    bad = "https://example.edu/withdrawn.pdf"
    pages[bad] = (bad, b"<html>Please sign in</html>")
    pages[WORK] = (WORK, json.dumps(dict(title=PAPER["title"], locations=[
        dict(is_oa=False, pdf_url="https://example.edu/closed.pdf"),
        dict(is_oa=True, pdf_url=bad), dict(is_oa=True, pdf_url=PDF),
    ])).encode())
    assert sources.source_for(PAPER, True)["url"] == PDF
    assert calls == [WORK, bad, PDF]


def test_publisher_html_requires_a_matching_article_and_substantial_body(archive):
    _, pages = archive
    del pages[WORK]
    html = (b'<meta name="citation_doi" content="10.1234/example">'
            b'<article><h1>Online mapping beyond shortcuts</h1>'
            b'<section id="intro"><h2>Introduction</h2>' + b'Context ' * 200 +
            b'</section><section id="s2"><h2>Results</h2>' + b'Analysis ' * 200 +
            b'</section><aside>More stories</aside></article>')
    pages[DOI] = (PAGE, html)
    result = sources.source_for(PAPER, True)
    assert result["source"] == "fulltext" and result["url"] == DOI
    assert [b["id"] for b in result["blocks"]] == ["front", "intro", "s2"]
    assert not any("More stories" in b["text"] for b in result["blocks"])
    for invalid in (html.replace(b"Results", b"References"), html.replace(b"shortcuts", b"maps"),
                    html.replace(b"10.1234/example", b"10.1234/other")):
        pages[DOI] = (PAGE, invalid)
        assert sources.source_for(PAPER, True)["source"] == "abstract"


def test_arxiv_search_requires_title_and_author(monkeypatch):
    entries = "".join(
        f"<entry><title>{title}</title><author><name>{name}</name></author>"
        f"<id>http://arxiv.org/abs/{uid}</id><summary>{uid}</summary></entry>"
        for title, name, uid in [
            ("Wrong title", "Anne Lee", "2612.00001"),
            (PAPER["title"], "John Smith", "2612.00002"),
            (PAPER["title"], "Anne Lee", "2612.00003v1"),
        ])
    xml = f'<feed xmlns="http://www.w3.org/2005/Atom">{entries}</feed>'
    monkeypatch.setattr(sources.requests, "get", lambda *a, **kw: SimpleNamespace(
        content=xml.encode(), raise_for_status=lambda: None))
    assert sources.preprint(PAPER) == ("https://arxiv.org/abs/2612.00003v1", "2612.00003v1")
    monkeypatch.setattr(sources, "public_documents", lambda _: [])
    html = b'<article class="ltx_document"><h1>Online mapping beyond shortcuts</h1><section id="S1">'
    monkeypatch.setattr(sources, "download", lambda url: (url, html + b"Method " * 500 + b"</section></article>"))
    assert sources.source_for(PAPER, True)["url"] == "https://arxiv.org/html/2612.00003v1"


def test_download_revalidates_redirects_and_caps_bytes(monkeypatch):
    contacted = []

    class Response:
        status = 200
        headers = {}
        redirect = "https://internal.example.edu/file"

        def __init__(self, ip, **kw):
            contacted.append(ip)
            assert kw["server_hostname"] == kw["assert_hostname"] == "research.example.edu"

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def urlopen(self, method, path, **kw):
            assert not kw["redirect"]
            return self

        def get_redirect_location(self):
            return self.redirect

        def stream(self, *a, **kw):
            yield b"012"
            yield b"34"

    monkeypatch.setattr(socket, "getaddrinfo", lambda host, *args, **kw: [
        (0, 0, 0, "", ("127.0.0.1" if host.startswith("internal") else "1.1.1.1", 443))])
    monkeypatch.setattr(oa.urllib3, "HTTPSConnectionPool", Response)
    assert oa.download(PDF) == ("", b"") and contacted == ["1.1.1.1"]
    Response.redirect = None
    assert oa.download(PDF, 4) == ("", b"")
    assert oa.download(PDF, 5) == (PDF, b"01234")
    for bad in ["http://example.org", "https://user:pw@example.org", "https://example.org:8000/"]:
        assert oa.download(bad) == ("", b"")
    assert len(contacted) == 3


def test_daily_upgrade_preserves_best_card_and_expires():
    p = {"date": "2026-12-17"}
    card = dict(version=reading.VERSION, anchor="A", en={"takeaway": "yes"}, zh={"takeaway": "是"})
    entry = dict(judge=dict(grade=3, core_basis="method", closest_anchor="A"),
                 assessment=dict(basis="abstract"), card=dict(card, basis="abstract"))
    assert eligible_for_guide(p, entry, "2026-12-13", "2026-12-19")
    entry["fulltext_checked"] = "2026-12-19"
    assert eligible_for_guide(p, entry, "2026-12-13", "2026-12-19")
    reading.merge_reading(entry, dict(entry, fulltext_version=reading.SOURCE_VERSION))
    assert not eligible_for_guide(p, entry, "2026-12-13", "2026-12-19")
    assert eligible_for_guide(p, entry, "2026-12-14", "2026-12-20")
    assert not eligible_for_guide(p, entry, "2026-12-18", "2026-12-24")
    older = entry.copy()
    reading.merge_reading(entry, dict(entry, card=dict(card, basis="fulltext"), fulltext_checked="2026-12-20"))
    reading.merge_reading(entry, older)
    assert entry["card"]["basis"] == "fulltext" and entry["fulltext_checked"] == "2026-12-20"
    assert not eligible_for_guide(p, entry, "2026-12-15", "2026-12-21")
