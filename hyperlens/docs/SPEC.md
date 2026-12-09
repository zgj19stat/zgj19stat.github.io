# Hyperlens — implementation spec

Version 0.4, 9 December 2026. Owner: Guojun Zhu. Audience: the coding agent that implements Hyperlens in the homepage repository `zgj19stat/zgj19stat.github.io`.

Hyperlens is a new section of the homepage, in English at `/hyperlens/` and in Chinese at `/cn/hyperlens/` under the name 超透镜. It shows the research community as seen through the owner's research hypergraph: the owner's fifteen works and six themes sit in a lens at the centre, and every other point is a paper, placed along the work it is closest to and further out the less relevant it is. A daily pipeline collects new papers, places them, and, when an LLM budget is available, judges and summarizes them.

Files in this bundle:

| Path | What it is |
|---|---|
| `START-HERE.md` | The brief for the coding agent: reading order, rules, how to deliver. Read it first. |
| `SPEC.md` | This document. Follow it; where it says *decide*, the owner decides. |
| `lens.yaml` | The configuration, including the six themes and fifteen works. Copy it to `hyperlens/lens.yaml` in the homepage repository. |
| `prototype/hyperlens.html` | A working front-end prototype with generated papers. It is the visual and interaction reference. `hyperlens.src.html` is the same file without the inlined d3. |
| `prototype/*.png` | Screenshots of the prototype, English and Chinese. |
| `prompts/style-zh.md` | The Chinese writing guide for interface text and LLM output (Section 2.4). |
| `figures/architecture.svg` | The architecture diagram (TikZ source alongside). |
| `archive/` | The superseded first plan ("academic radar"). Do not implement it. |

## 1. Terms

Each term has one meaning in code, data and interface text. The last column gives the interface word in each language; the Chinese page uses exactly that word.

| Term | Meaning | Interface (en / zh) |
|---|---|---|
| anchor | One of the owner's works. The fifteen anchors are listed in `lens.yaml`. | work / 我的论文 |
| theme | A hyperedge of the homepage research map. A paper may belong to several themes. | theme / 研究主题 |
| lens | The inner disc of the view, which shows the anchors and the theme contours as on the homepage research map. | lens / 透镜 |
| field | All papers the pipeline has collected and kept. | field / 视野 |
| exemplar | An external paper typical of a theme, listed in `hyperlens/exemplars.yaml` (Section 5.3). | exemplar / 范例论文 |
| candidate | A collected paper that has not been judged. | candidate / 候选论文 |
| depth | A number $d \in [0,1]$: 0 is as close to an anchor as any paper gets, 1 is the edge of the field. | depth / 深度 |
| ring | A band of depth: core $[0, 0.27)$, near $[0.27, 0.57)$, outer $[0.57, 1]$. | core, near, outer / 核心圈, 邻近圈, 外围圈 |
| beam | The angular sector of the field whose papers are closest to one anchor. | beam / 光束 |
| judgement | The LLM output for one paper: grade, themes, relation, reason, contribution type. | judgement / 评估 |
| grade | 0 out of scope; 1 in a theme's scope but not close to an anchor; 2 close to an anchor's method or application; 3 the same problem or method as an anchor. | grade / 等级 |
| relation | How a paper relates to its closest anchor: `extends`, `competes`, `complements`, `applies`, `none`. Whether it cites the anchor is a separate fact from citation data. | extends, competes, complements, applies, none / 延伸, 竞争, 互补, 应用, 无 |
| contribution | The type of a paper's contribution: `theory`, `method`, `application`, `benchmark`, `empirical`, `survey`, `position`. | same words / 理论, 方法, 应用研究, 基准, 实证, 综述, 观点 |
| card | The structured summary of a paper: problem, setting, method, evaluation, results, limitations. | card / 卡片 |
| direction | A cluster of papers inside one theme, found by the pipeline. | direction / 方向 |
| person | An author with at least one paper in the field. | person (tab *People*) / 同行 |
| momentum | The growth of a direction relative to the whole field (Section 5.8). | momentum / 势头 |
| front | A direction together with its momentum statistic. | front / 前沿 |
| white space | A pair of themes with fewer papers in both than expected. | white space / 空白区 |

Anchor statuses follow the homepage's `stage` field: published / manuscript, in Chinese 已发表 / 手稿. Hyperlens shows no other status (for example, not *under review*).

Voice: the owner speaks in the first person (*my works*, *cites my work*; 我的论文, 引用了我). The visitor is addressed as *you* only in features that belong to the visitor (*since your last visit*, *your reading list*). LLM texts refer to anchors by their labels and never say *you*.

## 2. What the page must do

The page answers three questions every day: what is new near my work, who works around me, and where the field is moving. `prototype/hyperlens.html` implements every item below with generated data; match its look and behaviour, then replace the generated data with the site data of Section 7.

### 2.1 The lens view

- Dark viewport, rounded, about 680 px high on desktop. Background: night-sky radial gradient with faint stars.
- Lens at the centre: glass disc, theme contours drawn as soft hulls around their anchors (same colours as `lens.yaml`), anchors as white diamonds with short labels. Labels are placed in screen space with collision avoidance.
- Field around the lens: one point per paper, coloured by first theme; a second-theme ring for papers in two themes (core and near rings only); radius by ring; brightness by recency; hollow if not yet judged.
- Beams: a faint wedge from each anchor outward, brightened when the anchor or its theme is selected.
- Ring guides at depth 0.27 and 0.57 and at the field edge, labelled core, near, outer. Fog beyond the field edge.
- Direction labels at the median position of each direction's papers, in screen space, hidden when they would overlap.
- Pulses on papers announced since the last update.

### 2.2 Interactions

- Pan and zoom (d3-zoom, scale 0.4–8).
- Theme chips: none selected shows everything; one selected is lens mode (other papers fade); two selected is intersection mode (only papers in both). The status text shows the mode and the count.
- Hover a point: title, closest anchor and cosine, ring, date, relation, "new" flag. Hover an anchor: full title, status, themes, number of papers in its beam.
- Click an anchor: highlight its beam and open its dossier (Section 2.3). Click a paper: open its card in a modal (title, authors, venue, date, links, card fields, closest anchors, relation and reason, "cites my work" with citation context if any, buttons: copy BibTeX, add to reading list).
- Time scrubber by month from January 2023 to the current month, with play.
- Layer toggles: Directions, People, Fog.
- Search box: titles and author names; selecting a result flies to the point.
- Since your last visit: the page stores the last visit time in `localStorage` and marks papers added since then.
- Reading list in `localStorage`, exportable as BibTeX.
- Deep links: `#anchor=CHASE`, `#theme=mas`, `#theme=mas+lsm`, `#paper=<id>`, `#tab=fronts`.
- `prefers-reduced-motion` turns pulses and fly-to animation off. Anchors and chips are focusable and work with the keyboard.
- Below 900 px width the canvas is replaced by the list views of the panel.

### 2.3 The side panel

| Tab | Content |
|---|---|
| Today | Counts (new since last update, this month, citing my work); the day's brief (Section 5.10); new papers grouped by closest anchor, each with relation tag, direction and ring. |
| Work | With no anchor selected, the list of anchors. With an anchor selected: title, status, themes; counts in its beam (core, last 3 months, citing it); *How they cite it* — citing papers with the citation sentence and intent; *Closest new work*; *May need to cite* — core papers that appeared before the anchor and are not in its references; *Where its neighbours publish* — venue counts of its beam; export BibTeX and RSS for this anchor. |
| People | People near the selected themes, sorted by their smallest depth: papers in the field, direction, "cites my work ×n", co-author hops from the owner. The People layer draws them at the centre of their papers, with co-author edges. |
| Fronts | Momentum of each direction with its interval (Section 5.8) and an arrow when rising; the white-space matrix of theme pairs, with a mark where the owner already has an anchor. |

A footer line states the update time, the number of papers, the share judged, and the audit estimate of recall (Section 5.11), and links to a short *About the data* section on the same page.

### 2.4 The Chinese page

`/cn/hyperlens/` is the same page with the same data and behaviour; only the interface language differs. `prototype/hyperlens.html?lang=zh` shows it.

- The container carries `data-lang="en"` or `data-lang="zh"`. All interface strings live in `assets/hyperlens/i18n.js` as two dictionaries with the same keys; no other module contains interface text. A test fails if the key sets differ.
- In English on both pages, as on the homepage's Chinese research page: theme names, anchor labels and titles, paper titles and abstracts, author names, venue names, BibTeX.
- In Chinese on the Chinese page: interface text and the words of Section 1; anchor statuses; theme scopes (`scope_zh`); the LLM texts written in Chinese (`why_zh`, the card's `zh` fields, direction `name_zh` and `description_zh`, `brief_zh`); dates in the homepage's format (`2026年12月`, via `Intl.DateTimeFormat("zh-CN")`).
- The Chinese strings of the prototype's `I18N.zh` dictionary are the reference wording: copy them rather than translating the English strings again. All new Chinese text, written by hand or by an LLM, follows `prompts/style-zh.md`: Chinese written for a Chinese reader rather than translated, short sentences, no translationese, fixed words, full-width punctuation, a space between Chinese and Latin letters or digits.
- If a Chinese LLM text is missing, show the English text with a small `EN` tag.
- Fonts: add `"PingFang SC", "Noto Sans SC", "Microsoft YaHei"` to the font stack, and on the Chinese page take quotes, dashes and ellipses from a CJK font with a `unicode-range` face, as in the prototype. Label collision on the canvas uses measured widths, so Chinese direction names need no special case.
- `localStorage` keys are shared, so the reading list and the last visit are the same in both languages.
- Deep links are the same in both languages. Update the hash with `history.replaceState`; the homepage's `bilingual.js` appends `location.hash` to the language switch when it is clicked, so switching language keeps the view.
- The intro and *About the data* exist in both languages.

### 2.5 Typography

Both pages follow the same rules.

- **No short last lines.** In any text block that wraps to two or more lines, the last line fills at least one third of the block's width. Lines ended by a forced break (`<br>`) are exempt, so tooltips put their title in its own block.
- CSS first: `text-wrap: pretty` for paragraphs and list text; `text-wrap: balance` for headings, tooltip titles and narrow table cells.
- CSS alone is not enough. In the prototype's Today, People and Fronts tabs, plain wrapping left short last lines in both languages at all three test widths (8 English blocks at each width; 1, 1 and 4 Chinese blocks). Chromium's `text-wrap: pretty` and `balance` removed a few of the English ones and none of the Chinese ones, and Firefox does not support `pretty`. `assets/hyperlens/typeset.js` therefore implements the prototype's `typeset()`: it measures line boxes with `Range.getClientRects()` and, while the last line is short, narrows the block's `max-width` in 2% steps down to 74%. It runs after every render, when a tooltip's content changes, on resize and after `document.fonts.ready`.
- Texts in the data, including LLM output, never contain manual line breaks or spacing meant to control wrapping.
- Chinese: `line-break: strict`; line height 1.75 for paragraphs, 1.6 elsewhere; headings without uppercase transformation. Spacing between Chinese and Latin text is part of the text (`prompts/style-zh.md`), not added by CSS.
- Test: a Playwright audit loads both pages at widths 1360, 1024 and 390, visits every tab with no theme, one theme and two themes selected, opens every anchor's dossier, hovers every anchor and a sample of papers, and fails if `window.__hyperlensRunts()` reports any block. The prototype passes this audit with no short last lines.

## 3. Architecture

![architecture](figures/architecture.svg)

Principles:

1. **The LLM enriches; it never blocks.** Collection, scoring, placement and the site build run every day without any LLM. Judgements and cards are added when a worker has budget. Unjudged papers are shown hollow, ranked by score alone.
2. **One embedding space.** Every paper and anchor is embedded with the single model in `lens.yaml`. Changing the model means re-embedding everything.
3. **Stable positions.** A paper keeps its position unless its depth or its closest anchors change.
4. **No history bloat in `master`.** Daily data live in an orphan branch that is force-pushed as one snapshot; weekly snapshots go to GitHub releases.
5. **Only public material.** The configuration lists only works that are on the homepage.

### 3.1 Repository layout (homepage repository)

```
_pages/hyperlens.md              page, permalink /hyperlens/
_pages/hyperlens-cn.md           page, permalink /cn/hyperlens/ (like _pages/publications-cn.md)
assets/hyperlens/hyperlens.js    front end (ES modules, no build step)
assets/hyperlens/i18n.js         interface strings, en and zh
assets/hyperlens/typeset.js      no short last lines (Section 2.5)
assets/hyperlens/hyperlens.css
assets/hyperlens/vendor/d3.min.js
hyperlens/                       pipeline source; excluded from the Jekyll build
  lens.yaml
  exemplars.yaml                 exemplars per theme (Section 5.3)
  abstracts/<anchor key>.txt     abstracts of anchors without identifiers (owner supplies)
  pyproject.toml
  src/hyperlens/
    collect/  arxiv.py openalex.py s2.py crossref.py identity.py
    embed.py  score.py  place.py  directions.py  people.py  fronts.py  audit.py
    llm/      base.py claude_code.py codex.py router.py schemas/ prompts/ (incl. style-zh.md)
    enrich.py build.py cli.py
  tests/
  scripts/enrich-local.sh        Codex worker for the owner's computer
.github/workflows/hyperlens-daily.yml
.github/workflows/hyperlens-enrich.yml
.github/workflows/pages.yml
```

The repository's default branch is `master`. Add `hyperlens/` to `exclude` in `_config.yml`; leave the existing `scripts/` folder (the site validators) as it is. The site data path `assets/hyperlens/data/` is not committed to `master`; the Pages workflow fills it from the data branch.

### 3.2 Branches and deployment

- `master`: code, the pages, the front end.
- `hyperlens-data` (orphan): `state/` (works, embeddings, scores, judgements, cards, queue, people, audit) and `site/` (the files of Section 7). Each run commits one snapshot and force-pushes. Each Monday, a release `hyperlens-YYYY-WW` stores a tarball of the branch.

**Deployment (decided).** The homepage is now published by GitHub Pages' "Deploy from a branch" build, and `.github/workflows/validate-site.yml` already builds the same site with `actions/jekyll-build-pages@v1`, the action that build uses. Hyperlens moves deployment to GitHub Actions with that same action, so the homepage is built exactly as before; the only addition is the data directory. This keeps everything in the homepage repository, keeps daily data out of `master`'s history, and is undone by one setting.

`pages.yml`: on push to `master`, on completion of `hyperlens-daily.yml` and `hyperlens-enrich.yml`, on a dispatch from the owner's Codex worker, and on `workflow_dispatch`. Permissions `contents: read`, `pages: write`, `id-token: write`; concurrency group `pages`, cancel-in-progress false. Job `build`: check out `master`; check out `hyperlens-data` and copy its `site/` to `assets/hyperlens/data/`; `actions/configure-pages@v5`; `actions/jekyll-build-pages@v1`; run the three existing validators and the Hyperlens checks on `_site`; `actions/upload-pages-artifact@v3`. Job `deploy`: `actions/deploy-pages@v4`, in environment `github-pages`.

Switch-over, in this order:

1. Merge `pages.yml` with the `deploy` job disabled. Pages keeps deploying from the branch.
2. Compare the `build` artifact with the live site built from the same commit: the HTML of `/`, `/cn/`, `/publications/`, `/cn/publications/`, `/talks/` and `/cn/talks/` must be identical.
3. The owner sets *Settings → Pages → Source* to *GitHub Actions*; enable the `deploy` job and run `pages.yml` once.
4. Roll back, if ever needed, by setting the source back to *Deploy from a branch*.

## 4. Configuration

`lens.yaml` holds the themes, anchors, sources, scoring constants, geometry, LLM backends and schedule. Entries marked `TODO(owner)` need the owner; entries marked `TODO(pipeline)` are filled by the M0 resolver. If the homepage research map keeps its data in `_data/` or in publication front matter, make that the single source and generate the `themes` and `anchors` sections of `lens.yaml` from it; otherwise `lens.yaml` is the source and the research map may later read it.

## 5. Pipeline

Run order each day: collect → identity → embed → score → place → (enrich, if budget) → directions (monthly) → people → fronts → audit (weekly) → build.

### 5.1 Collect

| Channel | Source | Notes |
|---|---|---|
| Snowball | Semantic Scholar Graph API (references, citations with `contexts` and `intents`), OpenAlex (`cites:`, `cited_by:`) | From anchors and exemplars; then one hop from core papers, capped at 200 new candidates per run. |
| People | OpenAlex works by author ID | The co-authors in `lens.yaml`; resolve names to IDs at M0. |
| Stream | arXiv OAI-PMH (`export.arxiv.org/oai2`, `metadataPrefix=arXiv`, sets `stat` and `cs`, `from=` last run) | Keep records whose categories meet `lens.yaml`; in keyword-gated categories, keep only records whose title or abstract matches a theme keyword. |
| Journals | Crossref `/journals/{issn}/works?filter=from-index-date:` | ISSNs resolved at M0. Abstracts from publishers are not shown on the site; link out. |

Respect rate limits with backoff and caching. `sources.contact_email` goes in the User-Agent of every request (`Hyperlens/<version> (+https://zgj19stat.github.io/hyperlens/; mailto:<email>)`) and as the `mailto` parameter of OpenAlex and Crossref, which puts the requests in their polite pools. Semantic Scholar takes no email; if the secret `S2_API_KEY` exists, send it as `x-api-key`.

**Identity.** Merge records by arXiv ID, DOI and OpenAlex work ID. The published version is shown; the earliest date is kept as first appearance.

### 5.2 Embed

Text is `title [SEP] abstract`. Embeddings are L2-normalized, stored as float16 in `state/embeddings/`. Anchors without identifiers use `hyperlens/abstracts/<key>.txt`.

### 5.3 Score and gate

For paper $p$ and anchor $a_k$, let $c_{pk} = \cos(e_p, e_{a_k})$. For theme $t$ with anchors and exemplars $A_t$ and included core papers $I_t$:

$$s_t(p) = \max\Big\{\max_{a \in A_t} \cos(e_p, e_a),\ \lambda \max_{q \in I_t} \cos(e_p, e_q)\Big\}$$

A candidate passes the gate if $s_t(p) \ge \tau_t$ for some $t$. $\tau_t$ is the `gate_quantile` quantile of $s_t$ over citation-linked included papers of theme $t$ (recomputed weekly), or `tau_default` until that set has 30 papers. Candidates that cite an anchor or are cited by one skip the gate. Candidates below the gate are kept in `state/` for the audit and are not shown.

**Exemplars.** Without exemplars a theme is defined by its anchors alone, and the gate admits only papers near the owner's own works. That is enough for themes with several anchors spread over the theme, but not for Generalization (LADDER, CHASE) and Multi-Agent System (WHOA, AgentCue, CHASE): their anchors sit in a few corners of large fields, so most domain-generalization or multi-agent papers elsewhere in those fields would stay below the gate. Exemplars are optional for every theme and are proposed by the pipeline, not typed by the owner. At M0, `python -m hyperlens exemplars --propose` writes `hyperlens/exemplars.yaml`: for each theme, the papers referenced by the theme's anchors (OpenAlex `referenced_works` and Semantic Scholar references) whose title or abstract matches a theme keyword, ranked by the number of the theme's anchors that cite them, then by cosine to the mean embedding of those anchors; at most `auto_per_theme`, anchors excluded. Each entry records the identifier, the title and `source: auto`. The proposal runs once; afterwards the owner edits the file by hand, deleting entries or adding entries with `source: owner`.

**Depth.** With $c_p = \max_k c_{pk}$, $c_{\mathrm{hi}}$ the 95th percentile of $c_p$ over grade-3 papers (0.92 before 30 exist) and $c_{\mathrm{lo}} = \min_t \tau_t$:

$$d_p = \min\{1, \max\{0, (c_{\mathrm{hi}} - c_p)/(c_{\mathrm{hi}} - c_{\mathrm{lo}})\}\}$$

Once judged, $d_p$ is clamped into the band of its grade: grade 3 → core, grade 2 → near, grade 1 → field. Citation-linked papers are clamped into core. Grade-0 papers leave the site data.

### 5.4 Place

Anchor positions are computed once and stored in `site/lens.json`: theme centres on a circle of radius `theme_centre_radius` in the order of `lens.yaml`, each anchor at the mean of its themes' centres, then a collision relaxation (`anchor_spacing`) inside the lens, as in the prototype. Let $\varphi_k$ be the polar angle of anchor $k$. For paper $p$, take the `top_anchors` anchors with the largest $c_{pk}$ and weights $w_{pk} \propto \exp(c_{pk}/T)$. Then

$$\theta_p = \operatorname{atan2}\Big(\sum_k w_{pk}\sin\varphi_k,\ \sum_k w_{pk}\cos\varphi_k\Big) + \delta_{\mathrm{dir}(p)} + \epsilon_p, \qquad r_p = R_0 + 16 + (R - R_0 - 16)\, d_p$$

where $\delta$ is a small per-direction offset that keeps directions apart, $\epsilon_p$ a jitter in $[-0.04, 0.04]$ derived from a hash of the paper ID, $R_0$ the lens radius and $R$ the field radius. Papers between anchors of different themes land between their beams; this is how intersections become visible.

### 5.5 Judge (LLM)

Batches of `judge_batch_size` abstracts, most promising first: bypass candidates, then by $\max_t s_t$, then newest. Output schema `schemas/judge.json`:

```json
{"type":"object","additionalProperties":false,"required":["items"],
 "properties":{"items":{"type":"array","items":{"type":"object","additionalProperties":false,
  "required":["id","grade","themes","closest_anchor","relation","why","why_zh","contribution"],
  "properties":{
   "id":{"type":"string"},
   "grade":{"type":"integer","enum":[0,1,2,3]},
   "themes":{"type":"array","items":{"type":"string","enum":["transfer","multisource","generalization","mas","lsm","hub"]}},
   "closest_anchor":{"type":"string"},
   "relation":{"type":"string","enum":["extends","competes","complements","applies","none"]},
   "why":{"type":"string"},
   "why_zh":{"type":"string"},
   "contribution":{"type":"string","enum":["theory","method","application","benchmark","empirical","survey","position"]}}}}}}
```

The prompt gives the six theme scopes, the anchors' titles and abstracts, the grade definitions of Section 1, and the instruction that `why` is one sentence of at most 30 words addressed to the owner ("Uses the same reweighting idea as LADDER for …") and `why_zh` the same sentence in Chinese, at most 60 characters, using the Chinese words of Section 1 and keeping theme names, anchor labels and method names in English. Keep the schema free of keywords that strict structured-output modes reject (`maxLength`, `minimum`); state limits in the prompt and check them in code.

### 5.6 Card (LLM)

For grade ≥ 2, read the full text (`https://arxiv.org/html/<id>` when it exists, otherwise the PDF); for grade 1, the abstract only. Schema `schemas/card.json`: `problem`, `setting`, `method`, `evaluation`, `results`, `limitations` (each at most 60 words), `source` per field (`abstract` or `fulltext`), `code_url`, `data_urls`, `models_used`. The six fields are written twice in the same call, in an `en` object (each at most 60 words) and a `zh` object (each at most 120 characters). Cards are marked machine-generated on the page and never quote more than one sentence of the paper.

### 5.7 Directions (monthly)

Per theme: UMAP to 10 dimensions, HDBSCAN (minimum cluster size 15), LLM names each cluster from its 10 most central titles (schema: `name` at most 6 words, `name_zh` at most 12 characters, `description` at most 30 words, `description_zh` at most 60 characters). Directions are frozen until the next monthly run; new papers join the direction with the nearest centroid if the cosine is at least 0.80, otherwise stay unassigned. Match old and new directions by largest member overlap, keep IDs where matched, and log renames, splits and merges in `state/directions-log.jsonl`.

### 5.8 People and fronts

**People.** Authors are OpenAlex author IDs. A person's position is the circular mean angle and mean radius of their papers in the field. Fields: number of papers in the last 36 months, smallest depth, papers citing an anchor, co-author hops from the owner (breadth-first search on the co-author graph of the field plus the owner's own co-authors), main direction. Publish the 300 people with the smallest depth.

**Momentum.** For direction $j$, let $a_j$ and $b_j$ be its papers in the last 12 months and in the 12 months before, and $A$, $B$ the same counts for the whole field. The momentum is the rate ratio relative to the field, with a 95% interval:

$$M_j = \frac{(a_j + 0.5)/(A + 0.5)}{(b_j + 0.5)/(B + 0.5)}, \qquad M_j \exp\Big(\pm 1.96\sqrt{\tfrac{1}{a_j+0.5} + \tfrac{1}{b_j+0.5} + \tfrac{1}{A+0.5} + \tfrac{1}{B+0.5}}\Big)$$

A direction is rising if the lower end exceeds 1. (The prototype omits the field normalization; the implementation must include it, since the whole field grows.)

**White space.** For themes $s \ne t$ with $n_s$, $n_t$ papers, $n_{st}$ papers in both and $n$ papers in total, $O_{st} = (n_{st} + 0.5)/(n_s n_t / n + 0.5)$. Show $O_{st}$ as the matrix and mark pairs where the owner has an anchor in both themes.

### 5.9 Citations of the anchors

For each anchor with an identifier, fetch citing papers with citation contexts and intents from Semantic Scholar. Citing papers are citation-linked (Section 5.3) and appear in the Work tab under *How they cite it*.

### 5.10 Today and feed

`site/today.json` lists papers first seen in this run, grouped by closest anchor. When budget allows, one LLM call writes a brief of 3–5 sentences in English and in Chinese (`brief_en`, `brief_zh`), each sentence naming the papers it refers to by ID. `site/feed.xml` is an Atom feed of new core and near papers and `site/feeds/<anchor>.xml` one per anchor; `feed.zh.xml` and `feeds/<anchor>.zh.xml` are the same with `why_zh` and links to `/cn/hyperlens/`.

### 5.11 Audit (weekly)

Excluded candidates of the last week are divided into $H = 4$ bands of $\max_t s_t$. In band $h$, of $N_h$ excluded candidates, $n_h = 10$ are judged and $x_h$ get grade ≥ 1. With $I$ papers included that week:

$$\hat M = \sum_{h=1}^{H} N_h \frac{x_h}{n_h}, \qquad \hat R = \frac{I}{I + \hat M}$$

The footer shows $\hat R$ over the last 8 weeks with a bootstrap 90% interval. Bands with high $x_h/n_h$ trigger a lower $\tau_t$ at the next calibration.

## 6. LLM enrichment

### 6.1 Interface

`llm/base.py` defines one call: `run(task, prompt, schema, model) -> dict`, with tasks `judge`, `card`, `name`, `brief`. Every task returns its English and Chinese text in the same call; there is no separate translation call. Most tokens are input (abstracts, full text), so the Chinese text adds only output. Every result is cached under the hash of `(task, prompt_version, model, input)` in `state/llm/`, with model, prompt version and date recorded. A result is recomputed only when the prompt version changes.

### 6.2 Backends

| Backend | Where | Call | Auth |
|---|---|---|---|
| `claude_code` | GitHub Actions (`hyperlens-enrich.yml`) | `claude -p "<prompt>" --output-format json --json-schema '<schema>' --model <alias>`; read `structured_output` and treat its absence as a failure | `CLAUDE_CODE_OAUTH_TOKEN`, created by the owner with `claude setup-token` and stored as a repository secret. Do not pass `--bare`: bare mode does not read this token. |
| `codex` | The owner's computer, `hyperlens/scripts/enrich-local.sh`, once a day | `codex exec --sandbox read-only --output-schema <schema file> -o <output file> "<prompt>"`, run inside the repository checkout; read the JSON from the output file | The owner's ChatGPT sign-in (`codex login`) on that machine. |
| `anthropic_api`, `openai_api` | Anywhere | SDK calls with the same schemas | API keys; for other users of the code. |

Verified for `claude_code` against the Claude Code documentation (December 2026). For `codex`, checked on 9 December 2026 against the text of OpenAI's non-interactive-mode page as returned by a web search (`developers.openai.com/codex/noninteractive`): `codex exec` prints progress to stderr and only the final message to stdout; `--output-schema` takes a JSON Schema file and constrains the final response to it; `-o` / `--output-last-message` writes the final message to a file; `codex exec` expects to run in a Git repository; `--full-auto` is deprecated, so pass `--sandbox` explicitly. Read the page once more when building the worker. OpenAI describes ChatGPT-account sign-in on CI runners as an advanced setup in which the refreshed credential file must persist between runs; that is why the Codex worker runs on the owner's own computer and not on GitHub-hosted runners.

**Schedule.** The Claude worker runs on GitHub Actions right after the daily collection (02:17 UTC, 10:17 in UTC+8) and takes the day's new papers first. The Codex worker runs once a day on the owner's computer at `llm.backends.codex.run_at` (11:47 local time by default) and takes what is left in the queue: overflow from the Claude worker, cards, then backfill. Use a scheduler that catches up after sleep: launchd `StartCalendarInterval` on macOS, Task Scheduler with *Run task as soon as possible after a scheduled start is missed* on Windows, a systemd timer with `Persistent=true` on Linux. The installer `hyperlens/scripts/install-codex-worker.sh` (or `.ps1`) writes that schedule; the owner runs it once.

`hyperlens/scripts/enrich-local.sh`: fetch `hyperlens-data`, run `python -m hyperlens.enrich --backend codex`, commit, push with retry, then dispatch `pages.yml` (with `gh workflow run`, using the owner's GitHub sign-in on that computer); exit quietly if the queue is empty or another enrich run holds the lock file `state/enrich.lock` (a commit with a timestamp, released at the end or after 2 hours). Each run appends one line to `~/.hyperlens/codex-worker.log`.

### 6.3 Router and budget

`daily_calls` per backend and task are in `lens.yaml`. The router takes queued tasks in priority order, sends them to the first enabled backend with budget left, and marks a backend exhausted until the next day when it reports a usage or rate limit. Tasks are idempotent; an interrupted run resumes from the queue. With no backend available, the run ends normally and the site shows unjudged papers.

Backfill from 2023 runs as a separate manual workflow with its own budget, snowball first, then by month from newest to oldest. Grade-1 cards in the backfill use abstracts only.

### 6.4 Terms of use

Both subscriptions are for the owner's personal use. Anthropic's documentation states that subscription OAuth is meant for ordinary use of Claude Code and that products and services must use API keys; it does not address a personal scheduled job explicitly. Keep both workers personal. If the code is ever offered to others, they must bring their own credentials; never route anyone else's requests through the owner's accounts.

## 7. Site data

All files live in `hyperlens-data:site/` and are served from `/hyperlens/data/`. Budget: at most 2 MB transferred before the first render; details load on demand.

| File | Content |
|---|---|
| `meta.json` | Update time, counts (field, judged, new), embedding model, prompt version, coverage by source and month, audit estimate. |
| `lens.json` | Themes (id, name, colour, scope, scope_zh), anchors (key, short, title, status, venue, themes, x, y, φ, links), directions (id, theme, name, name_zh, description, description_zh, x, y, n, momentum and interval), ring cuts, geometry. |
| `points.json` | Columnar arrays of equal length: `id`, `x`, `y` (integers, world units), `ring`, `themes` (bitmask), `dir`, `a1`, `a2` (anchor indices or −1), `month` (months since 2023-01), `flags` (bit 0 judged, bit 1 new today, bit 2 cites an anchor, bit 3 published). |
| `papers/<00–ff>.json` | Details by ID, sharded by the first two hex digits of a hash of the ID: title, authors (name, person ID), venue, date, links (arXiv, DOI, PDF), arXiv abstract (only for arXiv records), judgement (with `why_zh`), card (`en` and `zh`), citation contexts. |
| `people.json` | The 300 people of Section 5.8. |
| `works/<anchor key>.json` | The dossier of each anchor (Section 2.3). |
| `today.json` | Section 5.10, with `brief_en` and `brief_zh`. |
| `fronts.json` | Momentum per direction, the white-space matrix. |
| `feed.xml`, `feed.zh.xml`, `feeds/<anchor>.xml`, `feeds/<anchor>.zh.xml` | Atom feeds. |

## 8. Homepage integration

The homepage keeps its bilingual conventions (`docs/bilingual-maintenance.md`); follow them and add a Hyperlens paragraph there.

1. Pages. `_pages/hyperlens.md`: `permalink: /hyperlens/`, `translation_key: hyperlens`, wide layout without the author sidebar, containing `<div id="hyperlens" data-src="/hyperlens/data/" data-lang="en"></div>` and the script and style tags. `_pages/hyperlens-cn.md`, made like `_pages/publications-cn.md`: `permalink: /cn/hyperlens/`, `lang: zh`, `locale: zh_CN`, `translation_key: hyperlens`, `data-lang="zh"`, the same data path, script and styles. Each page has a short intro and the *About the data* section in its language. Add `hyperlens: {en: /hyperlens/, zh: /cn/hyperlens/}` to `_data/languages.yml`; the masthead's language switch then pairs the two pages.
2. Navigation. The links are written in `_includes/masthead.html`. Add one item after *Research* / 学术研究: **Hyperlens** / **超透镜**, linking to `site.data.languages.hyperlens[site_lang]`, with `aria-current="page"` when `page.translation_key == 'hyperlens'`.
3. Research map (`assets/js/research-hypergraph.js` and its templates), in both languages. English: in the theme panel, "See this theme in Hyperlens" to `/hyperlens/#theme=<id>`; in each work entry, "See its neighbourhood" to `/hyperlens/#anchor=<key>`. Chinese (研究导航图 on `/cn/publications/`): "在超透镜里查看这个研究主题" to `/cn/hyperlens/#theme=<id>`; "看看这篇论文周围的研究" to `/cn/hyperlens/#anchor=<key>`. Put these strings and the navigation labels in `_data/i18n.yml`. Map the homepage theme IDs to those of `lens.yaml`: `transfer-learning` → `transfer`, `multi-source-data` → `multisource`, `generalization` → `generalization`, `agent` → `mas`, `latent-space-model` → `lsm`, `hub-community-detection` → `hub`.
4. Style: the viewport keeps its dark look; the panel uses the homepage fonts and colours. Scope all styles under `#hyperlens` so that nothing leaks into the rest of the site.
5. Validators. Add the pair `("hyperlens", "cn/hyperlens")` to `scripts/validate-bilingual.py` and update its count of paired pages; check `scripts/validate-site-features.py` against the new navigation item; add `node --check` for the Hyperlens scripts to `validate-site.yml`.

## 9. Workflows

`hyperlens-daily.yml`: `schedule: cron "17 2 * * *"` and `workflow_dispatch`; never `pull_request`. Permissions `contents: write`. Concurrency group `hyperlens`, cancel-in-progress false, timeout 60 minutes. Steps: check out `master` and `hyperlens-data`; set up Python with cache; run collect → identity → embed → score → place → people → fronts → build; commit and force-push `hyperlens-data`. `pages.yml` starts on its completion (`workflow_run`).

`hyperlens-enrich.yml`: runs after the daily workflow and on `workflow_dispatch`; needs the secret; runs `python -m hyperlens.enrich --backend claude_code`, rebuilds `site/`, pushes; `pages.yml` starts on its completion. It is skipped when the secret is missing.

GitHub disables schedules in repositories without activity for 60 days; the daily push keeps the schedule alive.

## 10. Milestones

| | Content | Done when |
|---|---|---|
| M0 | `hyperlens/` package, `lens.yaml` loading and validation, resolver for anchors (identifiers, abstracts, embeddings), co-authors and journal ISSNs; exemplar proposal | `python -m hyperlens check` passes and prints 15 resolved anchors (anchors still without an abstract are embedded from the title and flagged); `exemplars.yaml` written |
| M1 | Collect, identity, embed, score, place for a 7-day window; build `site/` | `site/` validates against Section 7 and holds ≥ 100 points |
| M2 | Front end on real data: lens, chips, tooltips, scrubber, panel tabs Today and Work, card modal; `i18n.js`, `typeset.js` and the Chinese page | `/hyperlens/` and `/cn/hyperlens/` served locally with `bundle exec jekyll serve` match the prototype's behaviour in each language and pass the typography audit of Section 2.5 |
| M3 | Branches, `pages.yml` and the switch-over of Section 3.2, daily workflow, navigation and research-map links in both languages | Two consecutive scheduled runs update the live page without intervention |
| M4 | LLM enrichment: interface, router, budget, cache, schemas and prompts; both backends (`claude_code` in `hyperlens-enrich.yml`, `codex` in `hyperlens/scripts/enrich-local.sh` with its installer); today brief; feeds | A run of either backend judges up to its budget and both pages show grades, relations and cards in their language; `hyperlens-enrich.yml` is skipped cleanly when the secret is missing |
| M5 | Backfill from 2023; directions; people; fronts; audit; citations of anchors | All tabs populated; footer shows the recall estimate |
| M6 | Search; reading list; since-last-visit; deep links; a week of daily operation | The available workers run daily for a week with no conflict and no manual step |

Each milestone ends with tests (`pytest` for the pipeline, a Playwright smoke test that loads `/hyperlens/` and `/cn/hyperlens/` and checks for console errors, plus the typography audit from M2 on) and a short note in `hyperlens/CHANGELOG.md`.

## 11. Decisions and inputs from the owner

Settled on 9 December 2026:

1. Chinese page: yes, at `/cn/hyperlens/`, named 超透镜, in the Chinese navigation after 学术研究 (Sections 2.4 and 8).
2. Contact email: `zgj19stat@gmail.com`, already public on the homepage (Section 5.1).
3. Generalization means domain generalization; its scope and keywords in `lens.yaml` say so.
4. Exemplars are proposed by the pipeline (Section 5.3). The owner may review `exemplars.yaml` after M0; nothing is needed from the owner before that.
5. The owner will give the abstracts of Locally-Transfer, LUMEN and Distributed Hub to the coding agent; save them as `hyperlens/abstracts/<key>.txt`.
6. Name: **Hyperlens** in English, **超透镜** in Chinese. Final.
7. Chinese text reads as written in Chinese, and neither page has short last lines (Sections 2.4 and 2.5, `prompts/style-zh.md`).
8. Deployment moves to GitHub Actions with the same Jekyll build as now (Section 3.2).
9. The Codex worker is enabled and runs once a day on the owner's computer (Section 6.2).

What the owner does by hand:

- Optional: store the secret `CLAUDE_CODE_OAUTH_TOKEN` (from `claude setup-token`) in the repository (M4). Without it the Claude worker is skipped and the Codex worker does all LLM work.
- Set the Pages source to GitHub Actions at step 3 of the switch-over (M3).
- Run the Codex worker's installer once on the computer that has `codex login` and `gh auth login` done (M4).
- Optionally, review `exemplars.yaml` after M0.
