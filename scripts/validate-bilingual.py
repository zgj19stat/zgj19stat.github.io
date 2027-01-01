#!/usr/bin/env python3
"""Regression checks for paired routes and shared, unchanged research records."""
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit
import hashlib
import re
import sys


class Page(HTMLParser):
    def __init__(self, path):
        super().__init__(convert_charrefs=True)
        self.html = path.read_text(encoding="utf-8")
        self.tags = []
        self.feed(self.html)

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))

    def attrs(self, key):
        return [attrs for _, attrs in self.tags if key in attrs]


root = Path(sys.argv[1] if len(sys.argv) > 1 else "_site")
pairs = [("", "cn"), ("talks", "cn/talks"), ("publications", "cn/publications"),
         ("demos", "cn/demos"), ("hyperlens", "cn/hyperlens")]
for en_path, zh_path in pairs:
    en = Page(root / en_path / "index.html")
    zh = Page(root / zh_path / "index.html")
    for page, lang, other in [(en, "en", "/" + zh_path + "/"), (zh, "zh-CN", "/" + en_path + "/" if en_path else "/")]:
        assert next(a for t, a in page.tags if t == "html")["lang"] == lang
        assert len(page.attrs("data-language-switch")) == 1
        assert page.attrs("data-language-switch")[0]["href"].endswith(other)
        alternates = [a for t, a in page.tags if t == "link" and a.get("rel") == "alternate"]
        assert {a.get("hreflang") for a in alternates} >= {"en", "zh-CN", "x-default"}
        assert not re.search(r"\{[{%]", page.html), "unrendered Liquid"
        ids = [a["id"] for a in page.attrs("id")]
        assert len(ids) == len(set(ids)), "duplicate HTML IDs"
        lens_nav = [a for t,a in page.tags if t == "a" and a.get("href", "").endswith("/hyperlens/") and "data-language-switch" not in a]
        assert len(lens_nav) == 1 and (lens_nav[0].get("aria-current") == "page") == (en_path == "hyperlens")
        assert lens_nav[0]["href"].endswith("/cn/hyperlens/" if lang == "zh-CN" else "/hyperlens/")
        prefix = "/cn/" if lang == "zh-CN" else "/"
        demo_nav, = [a for t, a in page.tags if t == "a" and "data-language-switch" not in a
                     and urlsplit(a.get("href", "")).path == prefix + "demos/"]
        assert (demo_nav.get("aria-current") == "page") == (en_path == "demos")
        cv = "CV_Chinese.pdf" if lang == "zh-CN" else "CV.pdf"
        assert any(a.get("href", "").endswith("/files/" + cv) for t, a in page.tags if t == "a")

en, zh = [Page(root / p / "index.html") for p in ("", "cn")]
for key in ("data-news-id", "data-service-id", "data-award-id", "data-academic-stage"):
    assert [a[key] for a in en.attrs(key)] == [a[key] for a in zh.attrs(key)]
assert [item["data-news-id"] for item in zh.attrs("data-news-id")] == [
    "chase-iclr-2027", "ladder-presenter-2026", "biometrics-2026", "scholarship-2026",
]
assert "获 <em>ICLR 2027</em> 接收。" in zh.html
assert "我的合作者姜宇航" in re.sub(r"<[^>]+>", "", zh.html) and "获评“杰出报告人”" in zh.html
for professor in ("张三国教授", "周豆豆教授", "马双鸽教授", "梅好教授", "任明旸教授"):
    assert f">{professor}</a>" in zh.html, f"Missing Chinese homepage link for {professor}"
assert len(zh.attrs("data-award-id")) == 9
for page, heading, role in ((en, "Academic Service", "Reviewer"), (zh, "学术服务", "审稿工作")):
    assert [a["data-service-id"] for a in page.attrs("data-service-id")] == ["aoas", "iclr-2027"]
    assert page.html.count('<h2 id="academic-service">' + heading + '</h2>') == 1
    service = re.search(r'<h2 id="academic-service">.*?</ul>', page.html, re.S).group()
    assert '<strong>' + role + '</strong>' in service
    assert '<em>The Annals of Applied Statistics (AOAS)</em>' in service
    assert '<em>International Conference on Learning Representations (ICLR)</em>, 2027' in service
    sections = ['id="recent-news"', 'id="academic-service"', 'id="teaching-experiences"', 'id="awards"']
    positions = [page.html.index(section) for section in sections]
    assert positions == sorted(positions)
for page, presenter in ((en, "Yuhang Jiang"), (zh, "姜宇航")):
    assert "Merit Student" not in page.html and "Graduate Student Research Forum" not in page.html
    news = re.search(r'<ul class="recent-news".*?</ul>', page.html, re.S).group()
    assert "AAAI 2027 Workshop" not in news
    assert re.findall(r'<a\b[^>]*>.*?</a>', news, re.S) == [f'<a href="https://rainstat26.github.io/en/">{presenter}</a>']
assert "教育经历" in zh.html and "教学经历" in zh.html
assert "中国科协青年人才培育工程博士生专项计划" in zh.html
assert "中国科协青年人才托举工程博士生专项计划" not in zh.html

en, zh = [Page(root / p / "index.html") for p in ("talks", "cn/talks")]
assert [a["data-talk-id"] for a in en.attrs("data-talk-id")] == [a["data-talk-id"] for a in zh.attrs("data-talk-id")]
assert len(en.attrs("data-talk-id")) == 5
english_talks = re.findall(r'<li[^>]*data-talk-id[^>]*>(.*?)</li>', en.html, re.S)
assert not re.search(r"[\u4e00-\u9fff]", "".join(english_talks)), "Chinese remains in English talk entries"

en, zh = [Page(root / p / "index.html") for p in ("publications", "cn/publications")]
research_areas = ["agent-research", "network-and-graphical-models", "statistical-machine-learning"]
for page in (en, zh):
    areas = [attrs["aria-labelledby"] for tag, attrs in page.tags
             if tag == "section" and attrs.get("class") == "publication-area"]
    assert areas == research_areas, f"unexpected research section order: {areas}"
for key in ("data-work-id", "data-hyperedge-shape", "data-timeline-stem"):
    assert en.attrs(key) == zh.attrs(key), f"map geometry/metadata differs: {key}"
entries = lambda p: re.findall(r'<li id="[^"]+" class="publication-item".*?</li>', p.html, re.S)
project_note = re.compile(r'<br\s*/?><small class="publication-item__project">(.*?)</small>', re.S)


assert len(entries(en)) == 17
assert [project_note.sub('', item) for item in entries(en)] == [project_note.sub('', item) for item in entries(zh)]
atlas = '<a href="https://cscn-atlas.github.io/#map">CSCN Atlas</a>'
for page, wording in ((en, "CSCN dataset"), (zh, "CSCN 数据集")):
    fold, = [entry for entry in entries(page) if 'id="directed-hypergraphs"' in entry]
    note, = project_note.findall(fold)
    assert wording in note and atlas in note and page.html.count(atlas) == 1
    assert fold.index(">arXiv</a>") < fold.index(atlas)
    assert all('/hyperlens/#anchor=' not in item for item in entries(page))
for page, label in ((en, "Play against WHOA"), (zh, "和 WHOA 比一比")):
    whoa, = [entry for entry in entries(page) if 'id="whoa"' in entry]
    note, = project_note.findall(whoa)
    demo = f'<a href="https://whoa-mas.github.io/">{label}</a>'
    assert demo in note and page.html.count('href="https://whoa-mas.github.io/"') == 1
    assert whoa.index(">arXiv</a>") < whoa.index(demo)
for page, prefix in [(en, "/hyperlens/"), (zh, "/cn/hyperlens/")]:
    twins, = [entry for entry in entries(page) if 'id="twins"' in entry]
    note, = project_note.findall(twins)
    demo = 'href="https://twins-test.github.io/"'
    assert demo in note and page.html.count(demo) == 1
    assert ("Play against TWINS" if page is en else "和 TWINS 比一比") in note
    assert twins.index('href="https://arxiv.org/abs/2612.50175"') < twins.index(demo)
    tessera, = [entry for entry in entries(page) if 'id="tessera"' in entry]
    note, = project_note.findall(tessera)
    demo = 'href="https://kejian-zhang.github.io/tessera.html"'
    assert demo in note and page.html.count(demo) == 1
    assert ("TESSERA demo" if page is en else "TESSERA 互动演示") in note
    preprint = '<a href="https://doi.org/10.5281/zenodo.25756304">Preprint</a>'
    assert tessera.index(preprint) < tessera.index(demo)
    themes = {a["data-lens-theme"]:a["href"] for a in page.attrs("data-lens-theme")}
    assert len(themes) == 8 and all(u.startswith(prefix + "#theme=") for u in themes.values())
    assert themes["tabular-foundation-model"] == prefix + "#theme=tabular"
    assert {u.split("=")[-1] for u in themes.values()} == {"mas","evaluation","lsm","hub","generalization","transfer","multisource","tabular"}
for path, lang in (("hyperlens", "en"), ("cn/hyperlens", "zh")):
    page = Page(root / path / "index.html")
    widget, = page.attrs("data-src")
    assert widget["id"] == "hyperlens" and widget["data-lang"] == lang
    assert widget["data-src"] == "/hyperlens/data/"
    assert (root / "assets/hyperlens/hyperlens.js").is_file()

for prefix in ("", "cn/"):
    demos = Page(root / prefix / "demos/index.html")
    research = Page(root / prefix / "publications/index.html")
    projects = ["twins", "whoa", "tessera", "cscn"]
    assert [a["id"] for t, a in demos.tags if t == "article"] == projects
    assert [a["href"] for a in demos.attrs("href") if a["href"].startswith("#") and a["href"] != "#top"] == [
        "#" + project for project in projects]
    assert sum(t == "details" for t, a in demos.tags) == len(projects)
    assert ("互动演示由张克俭制作" if prefix else "Interactive demo by Kejian Zhang") in demos.html
    links = [a["href"] for a in demos.attrs("href") if a.get("class") == "demo-launch"]
    assert links == [a["href"] for a in demos.attrs("href") if a.get("class") == "demo-media"]
    assert links == [
        f"https://twins-test.github.io/{prefix}#play",
        f"https://whoa-mas.github.io/{prefix}#swap",
        "https://kejian-zhang.github.io/tessera.html",
        "https://cscn-atlas.github.io/" + ("cn/index.html" if prefix else "") + "#map",
    ]
    papers = [a["href"] for a in demos.attrs("href") if a.get("class") == "demo-paper"]
    assert papers == [f"/{prefix}publications/#{key}" for key in projects[:3] + ["directed-hypergraphs"]]
    assert all(urlsplit(link).fragment in {a["id"] for a in research.attrs("id")} for link in papers)
    previews = [a for a in demos.attrs("src") if "/images/demos/" in a["src"]]
    assert len(previews) == len(projects)
    assert all(a["alt"] and (root / a["src"].lstrip("/")).is_file() for a in previews)

for name in ("CV.pdf", "CV_Chinese.pdf"):
    assert (root / "files" / name).read_bytes().startswith(b"%PDF-")
assert hashlib.sha256((root / "files/CV.pdf").read_bytes()).hexdigest() == "d9d117c1d02deea962bf1bebe354edf9f906580c0c648df0feccb7c49235768a", "English CV changed"
assert hashlib.sha256((root / "files/CV_Chinese.pdf").read_bytes()).hexdigest() == "64a41023601195ebb6d67325c727fc0530b8e816ab73b97c60980e62fae46a0a", "Chinese CV changed"
print("PASS: ten bilingual pages, navigation, demos, shared records, map geometry, and PDF links")
