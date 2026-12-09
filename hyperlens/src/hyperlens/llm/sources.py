"""Read a paper from its canonical arXiv identifier. Never persist source full text."""

import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import requests
from bs4 import BeautifulSoup


def available_abstract(paper):
    """Publisher abstracts may be read temporarily for scoring; never export their text."""
    if paper.get("arxiv_abstract") or paper.get("abstract"):
        return paper.get("arxiv_abstract") or paper["abstract"]
    from ..resolve import inverted, plain
    from urllib.parse import quote

    for kind, uid in (value.split(":", 1) for value in paper["aliases"]):
        try:
            if kind == "oa" and re.fullmatch("W[0-9]+", uid, re.I):
                reply = requests.get("https://api.openalex.org/works/" + uid, timeout=10)
                reply.raise_for_status()
                abstract = inverted(reply.json().get("abstract_inverted_index") or {})
            elif kind == "doi":
                reply = requests.get("https://api.crossref.org/works/" + quote(uid, safe=""), timeout=10)
                reply.raise_for_status()
                abstract = plain(reply.json()["message"].get("abstract", ""))
            else:
                continue
            if abstract:
                return abstract
        except (requests.RequestException, ValueError, KeyError):
            continue
    return ""


def source_for(paper, full):
    abstract = paper.get("arxiv_abstract") or paper.get("abstract") or ""
    result = dict(
        title=paper["title"],
        abstract=abstract,
        source="abstract",
        url=paper["links"].get("arxiv") or paper["links"].get("doi") or paper["links"].get("oa", ""),
    )
    match = re.fullmatch(r"https://arxiv\.org/abs/(\d{4}\.\d{4,5}(?:v\d+)?)", result["url"])
    if not full or not match:
        return result
    for fmt in ("html", "pdf"):
        url = f"https://arxiv.org/{fmt}/{match[1]}"
        try:
            with requests.get(url, stream=True, timeout=(6, 30)) as response:
                response.raise_for_status()
                data = bytearray()
                for block in response.iter_content(65536):
                    data.extend(block)
                    if len(data) > 24_000_000:
                        raise ValueError("Source exceeds extraction budget")
            if fmt == "html":
                article = BeautifulSoup(bytes(data), "html.parser").select_one("article.ltx_document")
                if not article:
                    continue
                for elem in article.select("nav,script,style,.ltx_bibliography,.ltx_page_footer"):
                    elem.decompose()
                body = article.get_text(" ", strip=True)
            elif shutil.which("pdftotext") and data.startswith(b"%PDF"):
                with tempfile.TemporaryDirectory() as tmp:
                    path = Path(tmp) / "paper.pdf"
                    path.write_bytes(data)
                    body = subprocess.run(
                        ["pdftotext", str(path), "-"],
                        capture_output=True,
                        timeout=45,
                        check=True,
                    ).stdout.decode(errors="replace")
            else:
                continue
            body = " ".join(body.split())
            if len(body) < 1800:
                continue
            if len(body) > 55000:
                body = body[:36000] + "\n[excerpt omitted]\n" + body[-19000:]
            return dict(result, source="fulltext", url=url, excerpts=body)
        except (
            requests.RequestException,
            ValueError,
            OSError,
            subprocess.SubprocessError,
        ):
            continue
    return result
