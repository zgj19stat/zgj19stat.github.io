"""Small restartable HTTP cache. Auth values are never included in cache keys or errors."""
import hashlib
import json
import os
import random
from email.utils import parsedate_to_datetime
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
    """A source is unavailable. Data validation errors must not be silently ignored."""


class Transient(Unavailable):
    """A transport failure that can be retried without changing input."""


class Throttled(Transient):
    def __init__(self, host, wait):
        super().__init__(f"HTTP 429: {host}")
        self.retry_at = int(time.time() + wait + 1)


def retry_delay(response, attempt):
    # Retry-After can be either a relative duration or an HTTP date.
    raw = response.headers.get("Retry-After", "").strip()
    try:
        delay = int(raw) if raw.isdecimal() else parsedate_to_datetime(raw).timestamp() - time.time()
    except (ValueError, TypeError, OverflowError):
        delay = 0
    reason = ""
    if response.status_code == 429:
        try:
            body = response.json()
        except ValueError:
            body = {}
        if isinstance(body, dict):
            reason = body.get("reason")
        if reason == "daily_budget":
            reset = response.headers.get("X-RateLimit-Reset", "")
            if reset.isdecimal():
                delay = max(delay, int(reset))
        if reason not in ("daily_budget", "requests_per_second", "broad_boolean_query",
                          "wide_or_filter", "semantic_search"):
            reason = "unspecified"
    return max(delay, 2 ** (attempt + 1)) + random.random(), reason


class Client:
    def __init__(self, cache, email, offline=False):
        self.cache = cache
        self.email = email
        self.offline = offline
        self.session = requests.Session()
        self.session.headers["User-Agent"] = f"Hyperlens/0.1 (+https://zgj19stat.github.io/hyperlens/; mailto:{email})"
        self.last = {}
        self.limited = {}
        self.cooldown = os.getenv("HYPERLENS_COOLDOWNS")
        if self.cooldown and Path(self.cooldown).is_file():
            for host, until in json.loads(Path(self.cooldown).read_bytes()).items():
                remaining = until - time.time()
                if remaining > 0:
                    self.limited[host] = Throttled(host, remaining)

    def get(self, url, params=None):
        params = dict(params or {})
        host = urlsplit(url).hostname
        key = hashlib.sha256(json.dumps([url, params], sort_keys=True).encode()).hexdigest()
        path = self.cache / key
        live_probe = host == "api.openalex.org" and urlsplit(url).path == "/rate-limit"
        if not live_probe and path.exists() and (self.offline or time.time() - path.stat().st_mtime < (86400 if not path.stat().st_size else 7*86400)):
            return path.read_bytes() or None
        if self.offline:
            raise Unavailable(f"Offline cache miss: {host}")
        if host in self.limited:
            raise self.limited[host]
        headers = {}
        if host in ("api.openalex.org", "api.crossref.org"):
            params["mailto"] = self.email
        if host == "api.openalex.org" and os.getenv("OPENALEX_API_KEY"):
            headers["Authorization"] = "Bearer " + os.environ["OPENALEX_API_KEY"]
        if host == "api.semanticscholar.org" and os.getenv("S2_API_KEY"):
            headers["x-api-key"] = os.environ["S2_API_KEY"]
        attempts = 3 if host == "api.semanticscholar.org" else 5
        budget = 30 if host == "api.semanticscholar.org" else 180
        for attempt in range(attempts):
            delay = {"oaipmh.arxiv.org": 3.1, "export.arxiv.org": 3.1,
                     "api.openalex.org": 0.25, "api.semanticscholar.org": 1.1}.get(host, 0.12)
            time.sleep(max(0, self.last.get(host, 0) + delay - time.monotonic()))
            self.last[host] = time.monotonic()
            try:
                r = self.session.get(url, params=params, headers=headers, timeout=(10, 45))
            except requests.RequestException:
                if attempt + 1 == attempts:
                    raise Transient(f"Request failed: {host}") from None
                time.sleep(2**(attempt+1) + random.random())
                continue
            if r.status_code in (404, 410) and not live_probe:
                save(path, b"")
                return None
            if r.ok:
                if not live_probe:
                    save(path, r.content)
                return r.content
            if r.status_code in (408, 429) or r.status_code >= 500:
                seconds, reason = retry_delay(r, attempt)
                retry = attempt + 1 < attempts and seconds <= budget
                print(f"{host}: HTTP {r.status_code} {reason}, attempt {attempt+1}/{attempts}, "
                      f"{'retry' if retry else 'defer'} after {seconds:.1f}s", flush=True)
                if retry:
                    budget -= seconds
                    time.sleep(seconds)
                    continue
                if r.status_code == 429:
                    self.limited[host] = Throttled(host, seconds)
                    if self.cooldown:
                        # Only host names and reset times go into the Actions cache.
                        times = {h: err.retry_at for h, err in self.limited.items()}
                        save(Path(self.cooldown), json.dumps(times).encode())
                    raise self.limited[host]
                raise Transient(f"HTTP {r.status_code}: {host}")
            raise Unavailable(f"HTTP {r.status_code}: {host}")

    def json(self, url, **params):
        body = self.get(url, params)
        return json.loads(body) if body else {}


def batches(values, size=35):
    values = sorted(set(values))
    for i in range(0, len(values), size):
        yield values[i : i + size]
