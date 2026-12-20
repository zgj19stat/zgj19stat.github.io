"""Bounded, anonymous access to public copies. No source bytes enter the ledger."""

import ipaddress
import json
import re
import socket
import time
from urllib.parse import urljoin, urlsplit, urldefrag

import urllib3
from bs4 import BeautifulSoup

from ..resolve import match_title

MAX_BYTES = 48_000_000


def _get(url, limit, deadline):
    """Pin the validated public IP for each hop, retaining the hostname for TLS."""
    u = urlsplit(url)
    host = u.hostname
    if (u.scheme != "https" or not host or u.username is not None or u.port not in (None, 443)
            or not re.fullmatch(r"[A-Za-z0-9.-]+", host) or "." not in host):
        raise ValueError("Not a public HTTPS URL")
    addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    ips = [ipaddress.ip_address(item[4][0]) for item in addresses]
    if not ips or any(not ip.is_global or ip.is_multicast for ip in ips):
        raise ValueError("Non-public address")
    ip = min(ips, key=lambda addr: addr.version)
    with urllib3.HTTPSConnectionPool(
        str(ip), port=443, server_hostname=host, assert_hostname=host, cert_reqs="CERT_REQUIRED",
        timeout=urllib3.Timeout(connect=5, read=15),
    ) as pool:
        path = u.path or "/"
        if u.query:
            path += "?" + u.query
        with pool.urlopen(
            "GET", path, headers={"Host": host, "User-Agent": "Hyperlens/1.0 (academic reader)",
                                  "Accept-Encoding": "identity"},
            redirect=False, retries=False, preload_content=False,
        ) as response:
            if response.get_redirect_location():
                return urljoin(url, response.get_redirect_location()), None
            if (response.status != 200 or int(response.headers.get("Content-Length") or 0) > limit
                    or response.headers.get("Content-Encoding", "identity").lower() != "identity"):
                raise ValueError("Unavailable or oversized source")
            body = bytearray()
            for chunk in response.stream(65536, decode_content=False):
                if len(body) + len(chunk) > limit or time.monotonic() > deadline:
                    raise ValueError("Source exceeds reading budget")
                body.extend(chunk)
            return url, bytes(body)


def download(url, limit=MAX_BYTES):
    deadline = time.monotonic() + 40
    try:
        for _ in range(5):
            if time.monotonic() >= deadline:
                break
            url, data = _get(url, limit, deadline)
            if data is not None:
                return url, data
    except (urllib3.exceptions.HTTPError, ValueError, OSError):
        pass
    return "", b""


def locations(paper):
    """Check the exact work before following OA locations, including repository copies."""
    links = paper["links"]
    doi = links.get("doi", "")
    match = re.fullmatch(r"https://openalex.org/(W[0-9]+)", links.get("oa", ""), re.I)
    key = match[1] if match else doi if doi.startswith("https://doi.org/10.") else ""
    if not key:
        return []
    _, raw = download("https://api.openalex.org/works/" + key, 3_000_000)
    try:
        work = json.loads(raw)
        if not match_title(work.get("title") or "", paper["title"]):
            return []
        if doi and work.get("doi") and work["doi"].lower() != doi.lower():
            return []
        items = [work.get("best_oa_location")] + (work.get("locations") or [])
        access = work.get("open_access") or {}
        if access.get("is_oa") and access.get("oa_url"):
            items.append({"is_oa": True, "landing_page_url": access["oa_url"]})
        return [item for item in items if item and item.get("is_oa")]
    except (ValueError, AttributeError, TypeError):
        return []


def pdf_links(page, soup):
    """Do not follow arbitrary links to references, supplements or related papers."""
    for tag in soup.select('meta[name="citation_pdf_url"], link[type="application/pdf"], a[href]'):
        link = tag.get("content") or tag.get("href") or ""
        label = tag.get_text(" ", strip=True)
        if tag.name == "a" and not re.fullmatch(
                r"(?:download )?(?:full[ -]?text(?: \(?pdf\)?)?|pdf|view pdf)", label, re.I):
            continue
        if link and not re.search(r"supplement|appendix|supporting[-_]information", link, re.I):
            yield urljoin(page, link)


def article_body(soup, paper):
    """Accept structured articles, not abstract pages with a long list of references."""
    article = soup.select_one("article")
    if not article:
        return None
    title = article.select_one("h1")
    if not title or not match_title(title.get_text(" ", strip=True), paper["title"]):
        return None
    doi = soup.select_one('meta[name="citation_doi"]')
    expected = paper["links"].get("doi", "").lower().removeprefix("https://doi.org/")
    if doi and expected and doi.get("content", "").lower() != expected:
        return None
    for node in article.select("aside,footer,[hidden],.references,[role=doc-bibliography]"):
        node.decompose()
    headings = []
    for section in article.select("section[id]"):
        heading = section.find(["h2", "h3"], recursive=False)
        if heading and len(section.get_text(strip=True)) >= 600:
            headings.append(heading.get_text(" ", strip=True).lower())
    if (len(headings) >= 2 and any(re.search(r"\b(introduction|methods?|background)\b", h) for h in headings)
            and any(re.search(r"\b(results?|discussion|conclusions?)\b", h) for h in headings)):
        return article
    return None


def public_documents(paper):
    """Prefer PDFs, then structured article text from DOI and OA landing pages."""
    items = locations(paper)
    direct = [item.get("pdf_url") for item in items]
    pages = [paper["links"].get("doi")] + [item.get("landing_page_url") for item in items]
    seen = set()
    articles = []
    queue = list(dict.fromkeys(url for url in direct + pages if isinstance(url, str) and url))
    while queue and len(seen) < 7:
        url = queue.pop(0)
        try:
            url = urldefrag(url).url
        except ValueError:
            continue
        if url in seen or re.search(r"[?&](token|signature|x-amz-[^=]+|key|access_token)=", url, re.I):
            continue
        seen.add(url)
        final, data = download(url)
        if data.startswith(b"%PDF-"):
            # Keep the original public address, never a redirected session URL.
            yield url, data, None
        elif data and len(data) <= 4_000_000 and b"<" in data[:1024]:
            try:
                soup = BeautifulSoup(data, "html.parser")
                title = soup.select_one('meta[name="citation_title"]')
                if title and not match_title(title.get("content", ""), paper["title"]):
                    continue
                queue[:0] = list(pdf_links(final, soup))[:3]
                article = article_body(soup, paper)
                if article:
                    articles.append((url, None, article))
            except ValueError:
                continue
    yield from articles
