"""Compare six live HTML responses with the Pages tar from the same master revision."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tarfile
from urllib.request import Request, urlopen

ROUTES = ("", "cn/", "publications/", "cn/publications/", "talks/", "cn/talks/")
REPO = "zgj19stat/zgj19stat.github.io"


def check_revision(commit):
    raw = subprocess.check_output(["gh", "api", f"repos/{REPO}/pages/builds/latest"])
    live = json.loads(raw)
    if live["commit"] != commit or live["status"] != "built":
        raise RuntimeError(f"Latest branch build is {live['commit']} ({live['status']})")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact", type=Path, help="artifact.tar from github-pages")
    parser.add_argument("commit", help="master SHA used in the custom workflow run")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-f0-9]{40}", args.commit):
        parser.error("Expected a full Git commit hash")
    check_revision(args.commit)
    results = []
    with tarfile.open(args.artifact) as tar:
        paths = {m.name.removeprefix("./"): m for m in tar.getmembers() if m.isfile()}
        for route in ROUTES:
            expected = tar.extractfile(paths[route + "index.html"]).read()
            url = f"https://zgj19stat.github.io/{route}?hyperlens-compare={args.commit}"
            with urlopen(Request(url, headers={"Cache-Control": "no-cache"}), timeout=30) as response:
                if response.status != 200:
                    raise RuntimeError(f"{url} returned {response.status}")
                actual = response.read()
            results.append((route, expected, actual))
    check_revision(args.commit)
    print("| 页面 | 构建 SHA-256 | 生产站 SHA-256 | 字节数 |")
    print("|---|---|---|---:|")
    for route, expected, actual in results:
        a, b = (hashlib.sha256(value).hexdigest() for value in [expected, actual])
        print(f"| `/{route}` | `{a}` | `{b}` | {len(actual):,} |")
    if any(a != b for _, a, b in results):
        raise SystemExit("HTML mismatch")


if __name__ == "__main__":
    main()
