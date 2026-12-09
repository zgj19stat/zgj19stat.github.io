# Hyperlens changelog

## M0 · 2026-12-09

Resolved the 15 works and six themes from the homepage research map. All 15 have
title-and-abstract SPECTER embeddings, including the three abstracts supplied by
the author. Recorded the owner's OpenAlex profile, five co-author profiles and
Crossref ISSNs for eleven journals. The initial exemplar proposal records the
citing anchors for each entry. The original handoff is under `docs/`.

## M1 · 2026-12-09

Built the seven-day public metadata collectors, version resolution, theme gates,
deterministic map geometry and Section 7 data bundle. The initial window covers
2–8 December 2026 UTC. It uses the official arXiv OAI endpoint and records
coverage by source. The local build retains rejected candidates for later audit,
checks all paper shards and only switches to a snapshot after validation.

## M2 · 2026-12-09

Added the paired Hyperlens pages with a zoomable lens, theme intersections, a
monthly scrubber, Today and Work panels, paper details and BibTeX export. Both
languages use the same real snapshot. Small screens use the lists. The compact
point index now carries the two highest-ranked theme indices for colour. Paper
details are fetched by shard when opened or displayed in a list.

## M3 · 2026-12-09

Connected the bilingual navigation and research-map links to the matching theme or
work. The daily workflow resumes from the public data branch, keeps historical
papers and identity links, and replaces its single root commit after validation.
The Pages build adds the data snapshot to the Jekyll output. Deployment follows
the publishing source selected by the owner.

## M4 · 2026-12-09

Added bilingual relevance judgements, evidence-labelled reading guides, a daily
brief and feed summaries. The 2–8 December preview processed the five initial
core papers with Codex using full text. Collection, per-paper judgements, guides,
and the two subscription workers have distinct counts and responsibilities.
Playback follows the dates present in the snapshot. Historical backfill, fronts,
reading lists and week-long operations validation belong to M5 and M6.

## M5 · In development

Hide zero-count statistics and replace fog with a relevance filter. Make the
bilingual Research map and timeline usable on touchscreens. Add historical
snapshot backfill, research directions, People and Fronts, and a weekly sampled
recall estimate. The initial local preview uses the existing research data and
a short historical slice. The owner ended the plan at M5.
