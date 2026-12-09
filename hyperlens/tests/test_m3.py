from copy import deepcopy
from datetime import date
import numpy as np
import pytest

from hyperlens.daily import accumulate, harvest_start
from hyperlens.embed import Encoder, MODEL, REVISION


def test_harvest_resumes_after_outage_and_refuses_older_dates():
    window = {"start": "2026-12-02", "end": "2026-12-08"}
    assert harvest_start(window, date(2026, 12, 15)) == date(2026, 12, 7)
    with pytest.raises(ValueError, match="rewind"):
        harvest_start(window, date(2026, 12, 7))


def test_daily_joins_a_late_published_version_and_keeps_other_days():
    first = "2026-12-02"
    previous = dict(id="arxiv:2612.00001", aliases=["arxiv:2612.00001"], date=first,
                    arxiv_first=first, arxiv_abstract="Public abstract", sources=["arxiv"],
                    cites_anchors=["LADDER"], cited_by_anchors=[], references=[], contexts=[],
                    links={}, published=False, title="Preprint", new=True)
    untouched = dict(previous, id="oa:w12", aliases=["oa:w12"])
    paper = dict(previous, published=True, id="doi:10.1/p", aliases=["doi:10.1/p"],
                 title="Article", arxiv_first=None, arxiv_abstract="", cites_anchors=[],
                 date="2026-12-09", sources=["crossref"])
    versions = {p["id"]: [first, p["id"], first] for p in (previous, untouched)}
    versions[paper["id"]] = versions[previous["id"]]
    records = accumulate([previous, untouched], [paper], versions, "2026-12-09")
    assert len(records) == 2 and not any(p["new"] for p in records)
    merged = records[0]
    assert merged["date"] == first and merged["title"] == "Article"
    assert merged["arxiv_abstract"] == "Public abstract" and merged["arxiv_first"] == first
    assert set(merged["links"]) >= {"arxiv", "doi"} and merged["cites_anchors"] == ["LADDER"]
    assert accumulate(records, [deepcopy(paper)], versions, "2026-12-09") == records


def test_archived_vectors_are_reused_without_the_original_abstract(tmp_path):
    ref = REVISION + "/" + "a" * 64 + ".f16"
    path = tmp_path / ref
    path.parent.mkdir()
    vector = np.zeros(768, dtype="<f2")
    vector[0] = 1
    vector.tofile(path)
    encoder = Encoder(tmp_path, MODEL, offline=True)
    assert np.array_equal(encoder.encode([{"embedding": ref}])[0], vector)
    with pytest.raises(ValueError, match="Unknown archived embedding"):
        encoder.encode([{"embedding": "../foo"}])
    np.zeros(768, dtype="<f2").tofile(path)
    with pytest.raises(ValueError, match="Invalid archived"):
        encoder.encode([{"embedding": ref}])
