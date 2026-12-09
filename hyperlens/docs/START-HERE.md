# Start here: brief for the coding agent

You are implementing **Hyperlens** (Chinese name **超透镜**), a new section of Guojun Zhu's academic homepage. It is published in English at `/hyperlens/` and in Chinese at `/cn/hyperlens/`. The owner's research hypergraph sits at the centre, and the research community around it is collected, placed and summarized every day. This bundle is the complete brief. Read this file first, then the files listed in Section 2. Work one milestone at a time and open one pull request per milestone.

## 1. Before you start

- **Repository**: `zgj19stat/zgj19stat.github.io`. It is public and built with Jekyll (AcademicPages); the default branch is `master`. You need to push branches and open pull requests.
- **Without repository access**: if you are in a chat that cannot reach the repository, say so in your first reply. Ask the owner to run the task in Codex with the repository connected. Do not paste the whole project into the chat.
- **Network**: the pipeline needs `export.arxiv.org`, `arxiv.org`, `api.openalex.org`, `api.semanticscholar.org`, `api.crossref.org` and `huggingface.co` (for the embedding model), plus the usual package registries. If your environment blocks any of these, write the code and tests against recorded fixtures, and list the blocked hosts for the owner.
- **Your first reply**:
  - a plan of at most ten lines;
  - every point where this bundle disagrees with the repository;
  - nothing else.

  Then start M0.

## 2. Read, in this order

1. **`SPEC.md`**, all of it. These sections govern:
   - Section 1: terms. Use each term with one meaning only, in code, data and interface text.
   - Section 2: the page, the Chinese page and typography.
   - Section 3: architecture and deployment.
   - Section 8: homepage integration.
   - Section 10: milestones.
   - Section 11: decisions.
2. **`lens.yaml`**, the configuration. At M0, copy it to `hyperlens/lens.yaml`.
3. **The prototype**: `prototype/hyperlens.html`, opened in a browser and again with `?lang=zh`, and `prototype/hyperlens.src.html` for the source without the inlined d3.
   - It is the reference for look, interaction, wording in both languages, and typography.
   - Its papers, people and venues are generated. Never ship them.
4. **`prompts/style-zh.md`**, the rules for all Chinese text.
5. **In the repository**:
   - `docs/bilingual-maintenance.md`
   - `_data/publications.yml`, `_data/languages.yml`, `_data/i18n.yml`
   - `_includes/masthead.html`
   - `assets/js/research-hypergraph.js`, `assets/js/bilingual.js`
   - `.github/workflows/validate-site.yml`
   - `scripts/validate-*.py`
6. **`figures/architecture.svg`**, for the overview.

Ignore `archive/`; it is a superseded plan.

## 3. Settled decisions: do not reopen them

These are recorded in SPEC Section 11. Do not ask the owner about them.

- **Name**: Hyperlens in English, 超透镜 in Chinese.
- **Pages**: an English page and a Chinese page, with navigation items after *Research* and *学术研究*.
- **Exemplars**: the pipeline proposes them; the owner may prune them later.
- **Generalization** means domain generalization.
- **Contact email**: `zgj19stat@gmail.com` may be sent in the User-Agent and as `mailto` to OpenAlex and Crossref. The address is already public on the homepage.
- **Deployment**: GitHub Actions, using the same `actions/jekyll-build-pages@v1` build that the site uses now (SPEC Section 3.2).
- **Codex worker**: enabled, and runs once a day on the owner's computer.
- **Claude worker**: build it, but it is optional. It runs only when the secret `CLAUDE_CODE_OAUTH_TOKEN` exists and is skipped otherwise.
- **Chinese text** must read as written in Chinese. **Neither page may have short last lines.**

## 4. Rules

- **Existing pages must render exactly as before.** On existing pages, the only allowed differences are the new navigation item and the research-map links of SPEC Section 8.3. The existing validators must keep passing; extend them as SPEC Section 8.5 says.
- **`_data/publications.yml` is the single source of the owner's works and themes.** Read it; never edit it.
  - At M0, check every anchor in `lens.yaml` against that file through `homepage_id`: title, themes, stage and links. Where the two differ, the homepage file wins.
  - Report the differences in the pull request.
- **Statuses** are only *manuscript* and *published* (手稿, 已发表), as on the homepage. Never show *under review*.
- **Things you must not do**:
  - Never commit secrets.
  - Never commit daily data to `master`.
  - Never change repository settings. The owner sets the Pages source and stores secrets (Section 6).
- **Language and wording**:
  - English pages contain no Chinese except the language switch.
  - Chinese wording comes from the prototype's `I18N.zh`. New Chinese text follows `prompts/style-zh.md`.
  - The voice rule of SPEC Section 1 applies: the owner speaks as *I* / 我; the visitor is addressed as *you* only in the visitor's own features.
- **LLM accounts**: the LLM workers use the owner's personal subscriptions. Keep them personal, and never route anyone else's requests through them (SPEC Section 6.4).
- **External interfaces**: before relying on any external interface (Claude Code CLI flags, `codex exec` flags, the four data APIs), check it against its current documentation. SPEC Section 6.2 says what was checked and when.
- **When documents disagree**:
  - Where the SPEC is silent, choose the simplest option that matches the prototype, and say so in the pull request.
  - Where the repository and the SPEC disagree on a file path or a convention, follow the repository and say so.

## 5. How to deliver

- **Branches and pull requests**:
  - One branch per milestone: `hyperlens/m0`, `hyperlens/m1`, and so on, each starting from the previous one.
  - One pull request per milestone into `master`, merged in order.
  - Do not start the next milestone while the current pull request's checks fail.
- **Archive the bundle**: in the M0 pull request, add this bundle to the repository under `hyperlens/docs/`, without `archive/`, so the brief stays with the code. `hyperlens/` is excluded from the Jekyll build.
- **Each pull request description contains**:
  1. At the top, a short Chinese checklist of what the owner must do, or 无需操作 if nothing.
  2. What was built and how to run it.
  3. Test results: `pytest`, the existing validators, and the Playwright smoke test. From M2 on, also the typography audit of SPEC Section 2.5.
  4. From M2 on, screenshots of `/hyperlens/` and `/cn/hyperlens/`.
  5. Every choice you made where the SPEC was silent.
- **Changelog**: keep `hyperlens/CHANGELOG.md`, with one entry per milestone.
- **Switch-over at M3**: do steps 1 and 2 of SPEC Section 3.2, post the HTML comparison in the pull request, then stop and ask the owner to do step 3.

## 6. What the owner does, and when to ask

Ask only when the milestone needs the action.

| When | Owner action |
|---|---|
| Any time before M1 | Give the abstracts of Locally-Transfer, LUMEN and Distributed Hub. Until then, embed those three anchors from their titles and flag them. |
| After M0 (optional) | Prune `hyperlens/exemplars.yaml`. |
| M3 | Set *Settings → Pages → Source* to *GitHub Actions*, after you have shown that the HTML is identical. |
| M4 (optional) | Store `CLAUDE_CODE_OAUTH_TOKEN`, created with `claude setup-token`, as a repository secret. Without it, only the Codex worker writes judgements and cards. |
| M4 | On the computer where `codex login` and `gh auth login` are done, run the Codex worker installer once. |

## 7. Done

The project is done when all of the following hold:

- Both pages are live and update every day without intervention.
- All four tabs show real data, and the footer shows the recall estimate.
- All tests and the typography audit pass at every milestone.
- The table in Section 6 has nothing left for the owner to do.
