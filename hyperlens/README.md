# Hyperlens

Run from this directory using Python 3.10 or later.

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[test]'
python -m pytest
python -m hyperlens check
```

The first check needs internet access for public academic metadata and the pinned
SPECTER model weights (about 440 MB). Later checks can use
`python -m hyperlens --offline check` with the populated cache. To use a local
copy of the same Hugging Face snapshot, set `HYPERLENS_MODEL_DIR` to its directory.
The pinned revision is in `src/hyperlens/embed.py`.

Works, statuses, links and theme memberships come from `../_data/publications.yml`.
`lens.yaml` adds the scopes, display labels, author identities and journal ISSNs.
The three owner-supplied texts in `abstracts/` fill gaps for works without public
identifiers. The check prints each abstract's source and writes the resolved
catalog, identity evidence, HTTP cache and float16 embeddings to the ignored
`.state/` directory. Jekyll excludes the entire pipeline directory.

`exemplars.yaml` holds the editable initial proposal. To compare a fresh proposal
without overwriting any manual edits, run:

```sh
python -m hyperlens exemplars --propose --output .state/new-exemplars.yaml
```

An entry's `cited_by` lists the works within that theme whose indexed references
contain the entry. Coverage depends on the sources' reference lists. Ranking uses
the number of distinct citing anchors first and SPECTER cosine similarity second.
Optional API credentials are read from `OPENALEX_API_KEY` and `S2_API_KEY` in the
environment. The program uses public access when they are absent.

## Build the seven-day field (M1)

From this directory, use the same Python environment as for M0. The snapshot writer
uses a filesystem lock and an atomic symbolic-link switch on macOS or Linux.

```sh
python -m hyperlens window --until 2026-12-08 --min-points 100
python -m hyperlens validate-site .state/m1/current/site --min-points 100
python -m hyperlens --offline window --until 2026-12-08 --min-points 100
```

The end date is inclusive and defaults to yesterday in UTC. The bootstrap covers
seven complete UTC dates. The collectors read the arXiv OAI update stream, the
configured Crossref journals, the OpenAlex co-author and citation graph, and
Semantic Scholar citation edges. A paper is eligible if its earliest known
appearance falls in the window. For arXiv-linked works the collector verifies the Atom first-version date and rejects IDs issued in a month before the window. OAI update dates and revisions cannot pull an older paper into a new window. Version resolution prefers shared identifiers;
a preprint and journal record can also match on a unique, identical normalized
title and the same ordered author surnames and first initials. The published
record supplies the display metadata. Only a verified arXiv abstract is included
in the public paper details.

The field uses the configured theme gates. Direct citation links to an anchor
bypass a gate and place the paper in the core. The bootstrap calibrates from the
window's linked papers when a theme has at least 30; otherwise it uses the default
threshold. It expands from the first-pass core once, adding up to 200 distinct new
identities in stable ID order. Semantic Scholar throttling is recorded in
`meta.json`; OpenAlex citation evidence is also used. Missing abstracts fall back
to the title. The public bundle records the model and the per-theme thresholds.

### Duplicate works and saved links

Daily collection and backfill compare incoming records with the complete data
branch before final scoring. Shared persistent IDs and explicit version links
take precedence. Separate DOI records can also match if the full ordered names
and the exact title and nonempty abstract agree. The comparison uses the
encoder input digest already stored in the vector path. Similarity scores never
establish identity. An unambiguous arXiv and journal pair can also match across
harvests by normalized title (at least five words) and compatible ordered
names. Conflicting full given names block an initials match.

The earliest discovery controls the new-work flag. The retained record pools
citations and links. Old paper URLs resolve through the current lens index.
When guides compete, prefer a verified full-text guide, then body excerpts,
then an abstract. The guide keeps its judgement, comparison work, input vector
and evidence references. A second version does not restart the reading window.

### Repeated title batches

After deduplication, a separate filter looks for at least three distinct
nonempty title-and-abstract digests with the same exact title (ten or more
words), publication day and ordered author names. This controls discovery
only. It makes no claims about authorship or research quality.

With `scoring.batch_filter.include_variants`, a batch with three such digests
under one DOI prefix can also match titles with a single insertion of one
or two words on the same day and prefix. At least four words must remain
unchanged on each side. Zenodo and arXiv prefixes cannot link variants.
Matches never seed more variants.

These works cannot seed recommendations and are omitted from the assessment
queue, reading queue and public site. Records, identifiers and existing readings
stay in the archive. To restore a paper, add its ID or alias to
`scoring.batch_filter.allow_ids` in `lens.yaml` and rebuild the site.
Set `enabled` to false there to disable all batch screening.

To prepare a separate, validated snapshot from an existing data checkout,
run the following command from the hyperlens directory. It performs no network
requests or model calls and leaves the input checkout untouched.

```sh
PYTHONPATH=src python -m hyperlens.dedup --previous /path/to/data --output /path/to/new-snapshot
```

Each successful build writes an immutable snapshot under `.state/m1/snapshots/`.
`current/site/` points to the latest validated output. Its sibling `candidates.json`
includes rejected candidates, scores and source records. The HTTP cache, embeddings,
recorded collection and snapshots stay in the ignored state directory. Offline
mode reads the last recorded inputs for the same window and configuration.
`new` is relative to discovery in a window: on the first build, all included
papers are new. Subsequent overlapping windows preserve each work's earliest
observed window end. The public output provides paper shards, anchor dossiers
and bilingual Atom feeds. Judgements, audit estimates, people and fronts become
available in later milestones.

With Playwright and its Chromium installed, run
`node tests/browser-data.cjs .state/m1/current/site` to check shard lookups,
anchor dossiers and localized feeds in both browser locales.

## M2 · Local bilingual preview

The English and Chinese pages live at `/hyperlens/` and `/cn/hyperlens/`.
Both read the same snapshot from `/hyperlens/data/`. The compact map records
`theme1` and `theme2` as zero-based indices in score order (−1 for a missing
second theme). The full membership mask supports theme intersections. Older
bundles can be opened using the theme mask in catalogue order.

From the repository root, with the site gems installed and an M1 snapshot built:

```sh
preview_dir=$(mktemp -d)
mkdir -p "$preview_dir/site/hyperlens/data"
cp -R hyperlens/.state/m1/current/site/. "$preview_dir/site/hyperlens/data/"
printf '%s\n' 'keep_files: ["hyperlens/data"]' 'url: "http://127.0.0.1:4000"' > "$preview_dir/local.yml"
bundle exec jekyll serve --no-watch --host 127.0.0.1 --port 4000 \
  --config "_config.yml,$preview_dir/local.yml" --destination "$preview_dir/site"
```

With Playwright and its Chromium installed, run this from a second terminal.
The optional final argument is a directory for desktop screenshots.
`PLAYWRIGHT_PACKAGE` can point to an existing Playwright installation.

```sh
node hyperlens/tests/interface-browser.cjs http://127.0.0.1:4000 /tmp/hyperlens-previews
node --test hyperlens/tests/interface.test.mjs
```

The audit exercises both languages at 1360, 1024 and 390 CSS pixels, including
all anchor dossiers, keyboard focus, sampled paper tooltips, paper modals,
BibTeX downloads, theme intersections, zoom, playback and line endings.

## M3 · Daily updates and Pages

GitHub schedules `Hyperlens daily` at 10:16 Singapore time (02:16 UTC). Recovery checks at
14:46, 20:46 and 01:46 Singapore time dispatch the collector only if the published
UTC window is behind. GitHub may deliver any of these schedules late. The collector
rechecks under the shared lock before installing dependencies. A manual dispatch
can uncheck `only_if_behind` to rebuild the same date after a catalog edit.
The collector reads the last successful
harvest end date, overlaps the final two dates to pick up late indexing, and
extends through yesterday UTC. A missed day is included in the next harvest.
The public data branch keeps the full field, rejected candidates for later audit,
stable IDs and SPECTER vectors. Only arXiv abstracts are included. Raw API
responses, publisher abstracts, credentials and model weights stay off the branch.

The repository Actions secret `OPENALEX_API_KEY` supplies the collector's bearer
token. A quota probe logs only whether authentication was confirmed. The client
backs off on transient errors and honors Retry-After. Long 429 cooldowns are
saved separately in Actions cache as host names and deadlines only.

`state/catalog-cache.json` holds verified identifiers, references and vector
references for works and exemplars. Unchanged entries are refreshed weekly.
A temporary outage can defer a refresh for unchanged records up to age 30 days.
Changed titles, IDs, supplied abstracts or identity pins require fresh checks.
The first run needs a complete verified catalog. Primary arXiv harvest failures
and invalid identities abort before publication. Transient outages in Crossref,
OpenAlex and Semantic Scholar supplements are tracked by earliest missing date
in `collection.pending_since` in site/meta.json and retried on the next daily
collection. Deferred catalog refreshes appear in `collection.deferred_refresh`.

To bootstrap an empty data branch from a validated M1 snapshot, run
`python -m hyperlens.daily .state/m1/current .state/embeddings /tmp/initial-field`
from this directory, then put its `state/` and `site/` on the parentless
`hyperlens-data` branch. Subsequent runs use
`python -m hyperlens daily --previous /path/to/data-checkout --output /tmp/next-field`
with a new output directory. The workflow publishes with a lease on the revision
it read. On Mondays it creates an ISO-week release from the exact data commit.

`Hyperlens Pages` builds on master updates, successful daily/enrichment runs,
`repository_dispatch` type `hyperlens-updated`, or manual dispatch on master.
It runs the existing Pages Jekyll action and copies just `site/` from the data
branch into the resulting `_site/hyperlens/data/`. The published artifact
serves both languages' requests from this same directory. In branch publishing
mode the two Hyperlens pages read the public data branch directly.

For the initial handover, compare the uploaded `github-pages` artifact with the
live HTML at the same master revision on all six existing routes. After reviewing
the comparison (reproducible with `python hyperlens/scripts/compare-pages.py artifact.tar <master-SHA>`), the owner selects **Settings → Pages → Source → GitHub Actions**.
Then run **Hyperlens Pages → Run workflow** on master. The deploy job reads the
actual Pages mode on each build and runs only in Actions mode. To roll back,
select **Deploy from a branch → master → /(root)**. Two successive scheduled
harvests with successful live deployments complete the M3 acceptance check.

### Paper assessment and AI readings (M4)

Each paper has a SPECTER score. The footer shows how many eligible papers received an AI assessment,
including papers subsequently judged out of scope. Every eligible paper enters the
assessment queue. Papers without an accessible abstract receive a provisional,
title-only assessment and remain available outside the core. The core requires an
abstract-backed grade 3 assessment with a concrete shared research question, method
or evaluation. Grade 2 places a paper in the near ring, grade 1 in the outer ring,
and grade 0 removes it from the display. Verified citations are recorded separately.
Older grade-3 assessments are queued for a stricter review. The map opens on the
core ring. Paper details show the AI's comparison first and place cosine scores
in an expandable section.

Every new core admission enters the reading queue, including an older paper first
admitted after a delayed abstract. Each reading stays visible for seven collection
days from the later of publication and admission. Existing records without an admission
date use their publication date. The reader checks for outdated reading versions
independently of the relevance prompt, so a format upgrade reuses the assessments.

A single bilingual response covers the main finding, mechanism, supporting evidence,
limitations, comparison with the assessed work, a practical implication and two short
digest sentences per language. The comparison and implication are labelled as AI
analysis. For core papers the assessed anchor is also used for dossiers, map
highlighting and feeds. Geometry and the expandable cosine ranking are unchanged.

The worker tries arXiv HTML and PDF, OpenAlex open copies, and the DOI or repository
page's PDF metadata and download links. It also accepts matching HTML articles
with substantial, addressable introductory and results or discussion sections.
When no arXiv ID is known it also checks for
a preprint with a matching title and author. Retrieval uses public HTTPS addresses
only, checks redirects and limits file size to 48 MB. Install Poppler's `pdftotext`
on the worker to enable PDF extraction. It checks the title and, when supplied,
an author surname on the opening pages. PDF evidence links use physical file page
numbers, including covers and blank pages in the numbering. No downloaded papers
are retained. The comparison work uses the same reader and may have an additional
public preprint in `reading_preprints`.

The relevance assessment gives the reader a question to check against the text,
especially for theses with multiple studies. The UI labels the evidence for each
side independently. The reader selects passages above 200,000 extracted characters
for the paper or 80,000 for the comparison. Text extraction does not read image-only
content. During the seven-day window each new collection date triggers another
check for papers with abstract-only readings. An unsuccessful lookup preserves
the existing reading without another model call. A validated upgrade refreshes
the guide and its digest without rejudging relevance. If neither a usable abstract
nor text is available, the item stays pending. Unrecognized reference IDs fail validation.
Optional charts require method labels and corresponding numeric cells in a common
row or column of one cited table. This structural check does not verify every claim.

### Daily full-text review (policy B)

After screening, the scheduled local reader checks each new core admission
against the owner's works. It shares the source retrieval with the reading
guide and runs a separate structured review. It requires full text and
matching passages from two distinct body blocks. Missing text keeps the
paper in place and is checked again on a later day. Failed inference and
invalid evidence stay eligible for retry. A review can outlive the seven-day
guide window. The local reader must be awake and authenticated.

Only a high-confidence topic-only match or a confounded direct comparison
without another concrete match moves one ring outward. The original judge
and guide remain available in the ledger. The public projection runs on
both collection and enrichment. A specific limitation may appear as a
bilingual reading note with source links, including after the guide expires.
Suspected contradictions require separate verification before correction.
The worker stores a compact decision, source URL, identifiers, hashes and
optional display text. It never caches the raw review response. A change
to the embedding, comparison work, grade, basis or review version triggers
reassessment. The assessment-only command skips both guides and reviews.

### Private core review preview

Run this from the Hyperlens directory against a copy of the data branch. Use
a new output directory for each run and keep the review files outside the
checkout. The daily collector and reader do not run this preview.

```sh
PYTHONPATH=src python -m hyperlens.quality --root . --data "$SNAPSHOT" \
  --receipts "$PRIVATE/receipts.json" --output "$PRIVATE/preview"
```

The default replay reads an existing file of structured reviews. Add
`--assess N` to retrieve papers and use the configured local reader for
up to N pending works, saving the review after each attempt. A review
requires verifiable passages in two separate body blocks. The receipts
keep hashes, source locations and short judgements. Matching text verifies
the location only. It cannot establish that a scientific claim is correct.
Missing sources, incomplete evidence and outdated reviews preserve the
existing position. An apparent contradiction calls for independent checking.

Use `--evidence-only` to move only works whose key comparison fails to
isolate the effect underlying the recommendation. The default also moves
topic-only matches. Both previews retain all papers, move at most one
ring, and leave the original readings and scores untouched. Optionally
pass `--corrections FILE` with individually verified bilingual limitations
keyed by paper ID and bound to the corresponding review token.

### Reading digests

Each rebuild derives the bilingual digest and Atom summaries from the available
readings for the current batch. A retry adds missing entries without a second digest
call. Earlier readings in the seven-day window remain accessible in the same list.

For a local preview, use a disposable copy of the data branch and run from
the hyperlens directory in the project Python environment:

```sh
python -m hyperlens.enrich --root . --data /path/to/staging-data --backend codex --core-only
python -m hyperlens validate-site /path/to/staging-data/site
```

GitHub collects at **10:16 Singapore time**. On the owner's Mac, use a persistent
Python environment with the reader dependencies and run `python scripts/install-worker.py`.
This installs a snapshot of the worker and a launchd job. The Mac checks for
new collections every 15 minutes and has a calendar check at **11:47 Singapore
time** (Mac time zone set to Singapore). An unchanged collection pauses between
checks, with an hourly retry when assessment work remains. Before
the full-queue configuration reaches master, the job writes its receipts to
`~/.local/state/hyperlens/pending-codex.json`. After merge, the same job publishes
validated results with the signed-in GitHub account. Reinstall the snapshot after
merging a reader upgrade. The scheduled cursor checks the reading version so the
first pass can refresh existing readings even if the collection is unchanged.

The reader requests GPT-6.2 Sol with xhigh reasoning. If the account cannot select
Sol it requests the account default with the same effort and records the effective
model. Quota exhaustion leaves pending papers for the next run. Completed papers
are reused across collection days; a changed embedding or prompt version invalidates
the earlier judgement. The Codex reading queue has no daily count cap.
Use `--assess-only` to backfill grades and bilingual explanations.
The optional Claude workflow checks the repository secret after a successful
collection and skips its worker when absent. The Claude worker can supply guides and briefs. Relevance assessments use Codex.
Structured results are validated before publication. Public state contains
the generated results and receipts. Raw full text, prompts and publisher
abstracts fetched for the reading pass stay out of the data branch.

Playback opens at the latest real date. A short collection window and busy months
replay by observed publication day. Sparse historical months each get one stop.
Past snapshots without days show only the months present. With a single stop the
date is shown on its own.

### Historical coverage and research views (M5)

The backfill command prepends a contiguous historical slice to a local copy of
the data branch. With no `--from`, it retrieves the preceding seven days. Use the
new snapshot as the next run's input, working backward to January 2023. The
daily collection still extends the latest date. Backfill retains prior paper IDs,
judgements and guides. arXiv history is collected by first submission date.
Crossref history uses publication dates, and OpenAlex uses basic pagination for
bounded queries when a key is unavailable. Each historical slice records the
sources and any partial citation coverage.

```sh
python -m hyperlens backfill --previous /path/to/data-checkout --output /path/to/staged-slice
python -m pip install -e '.[directions]'
python -m hyperlens directions --data /path/to/staged-slice
python -m hyperlens audit --data /path/to/staged-slice
```

Directions use UMAP and HDBSCAN on each paper's primary theme, and retain IDs when
membership overlaps the previous set. The Fronts tab shows theme overlap and,
with 24 complete months of data, direction momentum. The audit samples recent excluded candidates in four bands.
The interval includes sampling uncertainty and bounds the effects of unresolved
samples whose abstracts could not be verified. Its estimate applies to the
collected pool in the stated audit period.

After M5 deployment, reinstall the Mac reader from the released checkout with the
direction dependencies available to its persistent Python environment. The reader
refreshes directions monthly and the recall audit weekly when complete windows
are available. The current release plan ends at M5.
