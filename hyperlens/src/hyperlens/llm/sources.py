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
    return preprint_abstract(paper)


def preprint_abstract(paper):
    """Accept a title-search hit only when its title and an author match the paper."""
    from xml.etree import ElementTree
    from ..resolve import NS, match_title, same_name

    try:
        reply = requests.get(
            "https://export.arxiv.org/api/query",
            params={"search_query": 'ti:"' + paper["title"].replace('"', "") + '"', "max_results": 4},
            timeout=12,
        )
        reply.raise_for_status()
        for entry in ElementTree.fromstring(reply.content).findall("a:entry", NS):
            if not match_title(entry.findtext("a:title", "", NS), paper["title"]):
                continue
            authors = [a.text or "" for a in entry.findall("a:author/a:name", NS)]
            if any(same_name(a, b["name"]) for a in authors for b in paper["authors"]):
                return " ".join(entry.findtext("a:summary", "", NS).split())
    except (requests.RequestException, ElementTree.ParseError):
        pass
    return ""


def html_blocks(article):
    """Keep section and table addresses, and avoid duplicating MathML and TeX."""
    for elem in article.select("nav,script,style,.ltx_bibliography,.ltx_page_footer,.ltx_authors"):
        elem.decompose()
    for math in article.select("math[alttext]"):
        math.replace_with(" " + math["alttext"] + " ")
    tables = {}
    for figure in article.select("figure[id]"):
        rows = [
            [" ".join(cell.stripped_strings) for cell in row.find_all(["td", "th"], recursive=False)]
            for row in figure.select("tr")
        ]
        if rows:
            tables[figure["id"]] = rows
    for row in article.select("tr"):
        row.insert_before("\n")
        for cell in row.find_all(["td", "th"], recursive=False):
            cell.insert_after(" | ")
    groups = {}
    for node in article.strings:
        text = " ".join(node.split()) if node.strip() else ("\n" if node == "\n" else "")
        if not text:
            continue
        parent = node.find_parent(["figure", "section"], id=True)
        key = parent["id"] if parent else ""
        groups.setdefault(key, []).append(text)
    blocks = []
    for key, values in groups.items():
        body = " ".join(values).strip()
        if body and re.fullmatch(r"[a-zA-Z0-9._:-]*", key):
            block = {"id": key or "front", "text": body}
            if key in tables:
                block["rows"] = tables[key]
            blocks.append(block)
    return blocks


# Give each section or PDF page a share before expanding high-value evidence.
PRIORITY = re.compile(
    r"theorem|proposition|proof|assumption|condition|method|algorithm|experiment|"
    r"screening|main result|table |ablation|evaluation|limitation|discussion|conclusion", re.I
)


def passages(blocks, budget):
    if sum(len(b["text"]) for b in blocks) <= budget:
        return blocks, False
    # On unusually long papers prefer methods, main tables and limitations over appendices.
    order = sorted(range(len(blocks)), key=lambda i: (
        blocks[i]["id"].startswith("A"), not PRIORITY.search(blocks[i]["text"][:240]), i
    ))
    sizes = [0] * len(blocks)
    for target in (600, 2400, 6000, budget):
        for i in order:
            add = min(target - sizes[i], len(blocks[i]["text"]) - sizes[i], budget)
            sizes[i] += max(0, add)
            budget -= max(0, add)
        if not budget:
            break
    result = []
    for block, size in zip(blocks, sizes):
        if not size:
            continue
        body = block["text"]
        if size < len(body):
            split = 2 * size // 3
            body = body[:split] + " […] " + body[split-size:]
        result.append(dict(block, text=body))
    return result, True


def source_for(paper, full, *, budget=115000):
    from ..resolve import match_title

    abstract = paper.get("arxiv_abstract") or paper.get("abstract") or ""
    result = dict(
        title=paper["title"], abstract=abstract, source="abstract", blocks=[],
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
                title = article.select_one("h1")
                if title and not match_title(title.get_text(" ", strip=True), paper["title"]):
                    continue
                blocks = html_blocks(article)
            elif shutil.which("pdftotext") and data.startswith(b"%PDF"):
                with tempfile.TemporaryDirectory() as tmp:
                    path = Path(tmp) / "paper.pdf"
                    path.write_bytes(data)
                    body = subprocess.run(
                        ["pdftotext", "-layout", str(path), "-"],
                        capture_output=True, timeout=45, check=True,
                    ).stdout.decode(errors="replace")
                blocks = [dict(id=f"page={n}", text=page.strip())
                          for n, page in enumerate(body.split("\f"), 1) if page.strip()]
            else:
                continue
            if sum(len(b["text"]) for b in blocks) < 1800:
                continue
            selected, partial = passages(blocks, budget)
            return dict(result, source="excerpts" if partial else "fulltext", url=url, blocks=selected)
        except (requests.RequestException, ValueError, OSError, subprocess.SubprocessError):
            continue
    return result
