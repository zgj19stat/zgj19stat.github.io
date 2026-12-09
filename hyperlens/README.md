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
