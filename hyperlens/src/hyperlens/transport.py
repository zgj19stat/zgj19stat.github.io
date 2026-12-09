"""Small restartable HTTP cache. Auth values are never included in cache keys or errors."""
import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
import time
from urllib.parse import urlsplit

import requests


def save(path, data, exclusive=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(data)
    try:
        if exclusive:
            os.link(tmp.name, path)
        else:
            os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


class Unavailable(RuntimeError):
    pass


class Client:
    def __init__(self, cache, email, offline=False):
        self.cache = cache
        self.email = email
        self.offline = offline
        self.session = requests.Session()
        self.session.headers["User-Agent"] = f"Hyperlens/0.1 (+https://zgj19stat.github.io/hyperlens/; mailto:{email})"
        self.last = {}
        self.limited = set()

    def get(self, url, params=None):
        params = dict(params or {})
        host = urlsplit(url).hostname
        key = hashlib.sha256(json.dumps([url, params], sort_keys=True).encode()).hexdigest()
        path = self.cache / key
        if path.exists() and (self.offline or time.time() - path.stat().st_mtime < (86400 if not path.stat().st_size else 7*86400)):
            return path.read_bytes() or None
        if self.offline:
            raise Unavailable(f"Offline cache miss: {host}")
        if host in self.limited:
            raise Unavailable(f"Rate limited: {host}")
        headers = {}
        if host in ("api.openalex.org", "api.crossref.org"):
            params["mailto"] = self.email
        if host == "api.openalex.org" and os.getenv("OPENALEX_API_KEY"):
            params["api_key"] = os.environ["OPENALEX_API_KEY"]
        if host == "api.semanticscholar.org" and os.getenv("S2_API_KEY"):
            headers["x-api-key"] = os.environ["S2_API_KEY"]
        for attempt in range(3):
            delay = {"oaipmh.arxiv.org": 3.1, "export.arxiv.org": 3.1, "api.semanticscholar.org": 1.1}.get(host, 0.12)
            time.sleep(max(0, self.last.get(host, 0) + delay - time.monotonic()))
            self.last[host] = time.monotonic()
            try:
                r = self.session.get(url, params=params, headers=headers, timeout=(10, 45))
            except requests.RequestException:
                if attempt == 2:
                    raise Unavailable(f"Request failed: {host}") from None
                time.sleep(2**attempt)
                continue
            if r.status_code in (404, 410):
                save(path, b"")
                return None
            if r.ok:
                save(path, r.content)
                return r.content
            if r.status_code == 429 or r.status_code >= 500:
                wait = r.headers.get("Retry-After", "")
                seconds = int(wait) if wait.isdecimal() else 2**(attempt+1)
                if attempt < 2 and seconds <= 10:
                    time.sleep(seconds)
                    continue
                if r.status_code == 429:
                    self.limited.add(host)
            raise Unavailable(f"HTTP {r.status_code}: {host}")

    def json(self, url, **params):
        body = self.get(url, params)
        return json.loads(body) if body else {}


def batches(values, size=35):
    values = sorted(set(values))
    for i in range(0, len(values), size):
        yield values[i : i + size]
