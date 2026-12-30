from copy import deepcopy
import hashlib

import pytest

from hyperlens.collect.identity import alias, links, merge
from hyperlens.collect.versions import corroborate_versions
from hyperlens.daily import accumulate
from hyperlens.dedup import consolidate, reconcile
from hyperlens.embed import REVISION, input_text
from hyperlens.llm import reading
from hyperlens.window import remember_identities, restore_versions

DAY = "2026-12-29"
EARLY = "2026-12-25"
ARTICLE = "doi:10.1234/article"
MIRROR = "doi:10.5281/zenodo.25"
PREPRINT = "arxiv:2612.12345"


def paper(uid, text="Evidence from a benchmark", *, public=False, authors=("Amy Cheung", "Jane Kim"), day=DAY):
    title = "How to evaluate agents under distribution shifts"
    key = hashlib.sha256(input_text(title, text).encode()).hexdigest()
    return dict(id=uid, aliases=[uid], title=title, authors=[dict(name=name) for name in authors],
                date=day, venue="Journal" if public else "Zenodo", published=public,
                arxiv_first=day if uid.startswith("arxiv:") else None,
                arxiv_abstract=text if uid.startswith("arxiv:") else "",
                links=links([uid]), sources=["journal" if public else "repository"],
                references=[], cites_anchors=[], cited_by_anchors=[], contexts=[], new=day == DAY,
                score={"included": True}, embedding=f"{REVISION}/{key}.f16")


def note(p, basis, key="CHASE"):
    return dict(embedding=p["embedding"], version=1,
                judge=dict(id=p["id"], grade=3, closest_anchor=key, core_basis="evaluation"),
                assessment=dict(basis="abstract"), core_since=p["date"],
                card=dict(version=reading.VERSION, basis=basis, anchor=key, url=p["links"].get("doi"),
                          en=dict(takeaway="Evidence"), zh=dict(takeaway="证据")))


def run(records, ledger=None):
    ids = {k: [p["date"], p["id"], p["date"]] for p in records for k in p["aliases"]}
    notes = {"papers": ledger or {}}
    research = {"directions": [{"members": list(ids)}]}
    rows, retired = consolidate(records, ids, notes, DAY, 1)
    reconcile(rows, notes, research, 1)
    return rows, ids, retired, notes["papers"], research


def test_journal_mirror_joins_across_days_and_preserves_links_and_citations():
    old = paper(ARTICLE, public=True, day=EARLY)
    old.update(cites_anchors=["LADDER"], contexts=[{"id": 1}])
    new = paper(MIRROR)
    del new["embedding"]
    new.update(abstract="Evidence from a benchmark", cited_by_anchors=["CHASE"], contexts=[{"id": 1}])
    a = run([old, new])
    assert a == run([new, old])
    (p,), ids, retired, _, research = a
    assert p["id"] == ARTICLE and retired == {MIRROR: ARTICLE}
    assert p["date"] == EARLY and not p["new"] and p["published"]
    assert p["cites_anchors"] == ["LADDER"] and p["cited_by_anchors"] == ["CHASE"]
    assert p["contexts"] == [{"id": 1}]
    assert p["links"] == {"doi": "https://doi.org/10.1234/article", "zenodo": "https://doi.org/10.5281/zenodo.25"}
    assert ids[MIRROR] == ids[ARTICLE] == [EARLY, ARTICLE, EARLY]
    assert research["directions"][0]["members"] == [ARTICLE]

    # Only the repository is observed in the next harvest. Never readmit the paper.
    observed = merge(restore_versions([dict(new, source="openalex-version")], ids))
    later = "2026-12-30"
    ids = remember_identities(ids, observed, later)
    refreshed = accumulate([p], observed, ids, later)
    assert refreshed == [dict(p, sources=["journal", "openalex-version", "repository"])]
    assert consolidate(refreshed, ids, {"papers": {}}, later, 1) == (refreshed, {})


@pytest.mark.parametrize("left,right,winner", [
    ("fulltext", "abstract", "A"), ("abstract", "fulltext", "B"),
    ("abstract", "excerpts", "B"), ("excerpts", "fulltext", "B"), ("fulltext", "fulltext", "A")
])
def test_move_best_intact_reading_with_its_judgement(left, right, winner):
    a, b = paper(ARTICLE, public=True, day=EARLY), paper(MIRROR)
    ledger = {ARTICLE: note(a, left, "A"), MIRROR: note(b, right, "B")}
    expected = deepcopy(ledger[ARTICLE if winner == "A" else MIRROR]["card"])
    _, _, _, ledger, _ = run([a, b], ledger)
    assert list(ledger) == [ARTICLE]
    best = ledger[ARTICLE]
    assert best["judge"]["id"] == ARTICLE and best["judge"]["closest_anchor"] == winner
    assert best["card"] == expected and best["core_since"] == EARLY and reading.current(best)


def test_distinct_contents_under_the_same_title_and_authors_do_not_collapse():
    a = paper(ARTICLE, "First experiment")
    b = paper(MIRROR, "First experiment")
    c = paper("doi:10.1234/other", "Second experiment")
    d = paper("doi:10.5281/zenodo.55", "Second experiment")
    rows, _, retired, _, _ = run([a, b, c, d])
    assert len(rows) == 2 and retired == {MIRROR: ARTICLE, d["id"]: c["id"]}


def test_no_inferences_from_a_title_only_shared_cosine_or_initials():
    assert len(run([paper(ARTICLE, ""), paper(MIRROR, "")])[0]) == 2
    a, b = paper(ARTICLE), paper(MIRROR, authors=("Andy Cheung", "Jane Kim"))
    assert len(run([a, b])[0]) == 2
    assert len(run([a, paper(MIRROR, authors=())])[0]) == 2
    pre = paper(PREPRINT, authors=("Andy Cheung", "Jane Kim"))
    assert not corroborate_versions([dict(a, published=True, source="crossref"),
                                     dict(pre, source="arxiv-submission")])


def test_late_journal_version_preserves_arxiv_and_its_reading_input():
    pre = paper(PREPRINT, "Preprint abstract", day=EARLY)
    journal = paper(ARTICLE, "Edited journal abstract", public=True, authors=("A Cheung", "Jane Kim"))
    rows, ids, _, ledger, _ = run([pre, journal], {PREPRINT: note(pre, "fulltext")})
    p, = rows
    assert p["id"] == PREPRINT and p["arxiv_first"] == EARLY and not p["new"]
    assert p["venue"] == "Journal" and set(p["links"]) == {"doi", "arxiv", "pdf"}
    assert ledger[PREPRINT]["embedding"] == p["embedding"] == pre["embedding"]
    assert ids[ARTICLE] == ids[PREPRINT]
    assert len(run([pre, journal, paper("doi:10.1111/third", "Another paper", public=True)])[0]) == 3


def test_stale_reading_never_displaces_current_one():
    a, b = paper(ARTICLE, public=True, day=EARLY), paper(MIRROR)
    stale = dict(note(b, "fulltext"), embedding="old")
    _, _, _, ledger, _ = run([a, b], {ARTICLE: note(a, "abstract"), MIRROR: stale})
    assert ledger[ARTICLE]["card"]["basis"] == "abstract"


def test_versioned_and_url_identifiers():
    assert alias("https://dx.doi.org/10.1234/Article") == ARTICLE
    assert alias("http://arxiv.org/pdf/2612.12345v2.pdf?download=1") == PREPRINT
    assert alias("10.48550/arXiv.2612.12345v2") == PREPRINT


def test_explicit_id_bridge_from_later_harvest_keeps_fulltext_source():
    from hyperlens.dedup import join_history

    a = paper(ARTICLE, "Published abstract", public=True, day=EARLY)
    b = paper(PREPRINT, "Earlier version")
    index = {ARTICLE: [EARLY, ARTICLE, EARLY], PREPRINT: [DAY, PREPRINT, DAY]}
    linked = dict(a, aliases=[ARTICLE, PREPRINT], abstract="Updated text")
    index = remember_identities(index, [linked], DAY)
    notes = {"papers": {ARTICLE: note(a, "abstract"), PREPRINT: note(b, "fulltext")}}
    rows = join_history([a, b], [linked], index, DAY, notes, 1)
    reconcile(rows, notes, {}, 1)
    assert len(rows) == 1 and not rows[0]["new"] and "abstract" not in rows[0]
    assert rows[0]["embedding"] == notes["papers"][ARTICLE]["embedding"] == b["embedding"]
    assert notes["papers"][ARTICLE]["card"]["basis"] == "fulltext"
    assert set(notes["papers"]) == {ARTICLE}


def test_redirects_reject_multiple_live_owners():
    a, b = paper(ARTICLE), paper(MIRROR)
    a["aliases"].append(MIRROR)
    with pytest.raises(ValueError, match="more than one work"):
        reconcile([a, b], {"papers": {}}, {}, 1)
