"""Read verified public sources. Never persist source full text."""

import re
import shutil
import subprocess

import requests
from bs4 import BeautifulSoup

from ..catalog import normalized
from ..resolve import match_title
from .open_access import download, public_documents

ARXIV = re.compile(r"https://arxiv\.org/abs/(\d{4}\.\d{4,5}(?:v\d+)?)")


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
    return preprint(paper)[1]


def preprint(paper):
    """Accept a title-search hit only when its title and an author match the paper."""
    from xml.etree import ElementTree
    from ..resolve import NS, same_name

    if not paper.get("authors"):
        return "", ""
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
                url = entry.findtext("a:id", "", NS).replace("http://arxiv.org/", "https://arxiv.org/")
                if ARXIV.fullmatch(url):
                    return url, " ".join(entry.findtext("a:summary", "", NS).split())
    except (requests.RequestException, ElementTree.ParseError):
        pass
    return "", ""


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
            keep = size - len(" […] ")
            split = 2 * keep // 3
            body = body[:split] + " […] " + body[split-keep:] if keep > 0 else body[:size]
        result.append(dict(block, text=body))
    return result, True


def pdf_blocks(data, paper):
    """Preserve physical page numbers even with blank pages or a separate cover."""
    if not shutil.which("pdftotext") or not data.startswith(b"%PDF-"):
        return []
    title = normalized(paper["title"]).replace(" ", "")
    if not title:
        return []
    # Layout mode preserves tables but can interleave a sidebar with the title.
    # Retry the same PDF in reading order, retaining the exact identity checks.
    for options in (["-layout"], []):
        try:
            body = subprocess.run(
                ["pdftotext", *options, "-", "-"], input=data,
                capture_output=True, timeout=45, check=True,
            ).stdout.decode(errors="replace")
        except (OSError, subprocess.SubprocessError):
            return []
        pages = body.split("\f")
        front = normalized(" ".join(pages[:3])[:7000])
        if (re.search(r"\b(supplementary (material|information)|supporting information|poster)\b",
                      front[:130]) or len(" ".join(pages[1:]).strip()) < 1000):
            return []
        if title in front.replace(" ", ""):
            break
    else:
        return []
    names = [normalized(a["name"]).split() for a in paper.get("authors", []) if a.get("name")]
    tokens = set(re.sub(r"\d+", " ", front).split())
    if names and not any(parts and parts[-1] in tokens for parts in names):
        return []
    return [dict(id=f"page={n}", text=page.strip())
            for n, page in enumerate(pages, 1) if page.strip()]


def arxiv_sources(paper, identifier):
    for fmt in ("html", "pdf"):
        url = f"https://arxiv.org/{fmt}/{identifier}"
        _, data = download(url)
        if not data:
            continue
        if fmt == "html":
            article = BeautifulSoup(data, "html.parser").select_one("article.ltx_document")
            if not article:
                continue
            title = article.select_one("h1")
            if not title or not match_title(title.get_text(" ", strip=True), paper["title"]):
                continue
            yield url, html_blocks(article)
        else:
            yield url, pdf_blocks(data, paper)


def candidates(paper):
    links = paper["links"]
    match = ARXIV.fullmatch(links.get("arxiv", ""))
    if match:
        yield from arxiv_sources(paper, match[1])
    if links.get("oa") or links.get("doi", "").startswith(("https://doi.org/", "https://proceedings.mlr.press/")):
        for url, data, article in public_documents(paper):
            yield url, html_blocks(article) if article else pdf_blocks(data, paper)
    if not match and paper.get("authors"):
        url, _ = preprint(paper)
        if url:
            yield from arxiv_sources(paper, ARXIV.fullmatch(url)[1])


def source_for(paper, full, *, budget=200000):
    abstract = paper.get("arxiv_abstract") or paper.get("abstract") or ""
    result = dict(
        title=paper["title"], abstract=abstract, source="abstract", blocks=[],
        url=paper["links"].get("arxiv") or paper["links"].get("doi") or paper["links"].get("oa", ""),
    )
    if full:
        for url, blocks in candidates(paper):
            if sum(len(b["text"]) for b in blocks) >= 1800:
                selected, partial = passages(blocks, budget)
                return dict(result, source="excerpts" if partial else "fulltext", url=url, blocks=selected)
    return result
