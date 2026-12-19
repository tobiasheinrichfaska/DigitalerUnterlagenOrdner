# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Regression tests for the independent audit of the pattern search (PR #65), PDF level: a decompression
bomb must not hold the pdfium lock, hits outside the visible area are named instead of reported as
redactable, bad pattern selections never raise."""

import io
import time
import zlib

import pikepdf
import pytest
from pikepdf import Name

from core.api import CoreApi
from core.redaction import RedactionError, normalize_regions
from formats.redact_find import find_matches
from redact_find_support import IBAN, make_text_pdf
from redact_support import pdfium_text

LINE = (IBAN, 100, 700, 24)


# --- 2: a decompression bomb page is refused up front, quickly and loudly -----------------

def _bomb(mb):
    pdf = pikepdf.Pdf.new()
    pdf.add_blank_page(page_size=(612, 792))
    comp = zlib.compress(b"q Q " * (mb * 1024 * 1024 // 4), 9)
    s = pikepdf.Stream(pdf, comp)
    s.Filter = Name.FlateDecode
    pdf.pages[0].Contents = pdf.make_indirect(s)
    buf = io.BytesIO()
    pdf.save(buf)
    return buf.getvalue()


@pytest.mark.parametrize("mb", [100, 400])
def test_a_bomb_page_is_refused_fast_with_a_reason(mb):
    data = _bomb(mb)
    t = time.monotonic()
    with pytest.raises(RedactionError, match="zu viel entpackten Inhalt"):
        find_matches(data)
    assert time.monotonic() - t < 5.0


def test_a_normal_page_is_not_touched_by_the_budget():
    assert [m["text"] for m in find_matches(make_text_pdf([[LINE]]))["matches"]] == [IBAN]


# --- 6: a hit outside the visible area is named, never offered as a region ------------------

def test_a_hit_outside_the_crop_box_is_not_a_region_but_is_named():
    pdf = make_text_pdf([[LINE]], crop=[0, 0, 200, 300])  # the IBAN sits at x=100,y=700: far above the crop
    res = find_matches(pdf)
    assert res["matches"] == []
    assert [(o["page"], o["pattern"], o["text"]) for o in res["outside_visible"]] == [(0, "iban", IBAN)]


def test_every_returned_region_is_inside_the_page():
    pdf = make_text_pdf([[LINE, ("0721 1234567", 400, 700, 24)]], crop=[0, 600, 450, 792])
    res = find_matches(pdf)
    assert res["matches"], res
    for m in res["matches"]:
        r = m["region"]
        assert 0.0 <= r["x0"] < r["x1"] <= 1.0 and 0.0 <= r["y0"] < r["y1"] <= 1.0, r
    normalize_regions([m["region"] for m in res["matches"]], 1)  # redact would accept them all


def test_api_warns_about_a_hit_outside_the_visible_area_and_the_text_stays(tmp_path):
    pdf = make_text_pdf([[LINE]], crop=[0, 0, 200, 300])
    api, sid, nid = _open_api(tmp_path, pdf)
    res = api.find_redaction_matches(sid, nid)
    assert res["ok"] and res["matches"] == []
    assert [w["code"] for w in res["warnings"]] == ["outside_visible"]
    assert res["warnings"][0]["details"] == ["1"]
    # nothing was redacted: the hit text is still in the document, so it must not count as redacted
    assert "0532" in pdfium_text(api._sessions[sid].document.find(nid).original_data)


# --- 10: a bad selection never raises --------------------------------------------------------

BAD = [5, [[1]], {"iban": 1}, ["iban", None], 1.5, object()]


@pytest.mark.parametrize("bad", BAD)
def test_find_matches_refuses_a_bad_selection_with_a_reason(bad):
    with pytest.raises(RedactionError, match="Ungültige Musterliste"):
        find_matches(make_text_pdf([[LINE]]), bad)


@pytest.mark.parametrize("bad", BAD)
def test_api_and_bridge_answer_a_bad_selection_as_ok_false(tmp_path, bad):
    api, sid, nid = _open_api(tmp_path, make_text_pdf([[LINE]]))
    res = api.find_redaction_matches(sid, nid, bad)
    assert res == {"ok": False, "error": "Ungültige Musterliste."}


# --- 3 (PDF level): hits beyond the limit are an error, never a silently shortened list -------

def test_the_search_clock_also_runs_inside_the_pure_matching(monkeypatch):
    import core.redaction_patterns as rp
    real = rp.PatternSet.find

    def slow(self, text, pattern_ids=None, year_max=None, deadline=None):
        assert deadline is not None  # find_matches hands its clock down
        return real(self, text, pattern_ids, year_max, deadline=time.monotonic() - 1)

    monkeypatch.setattr(rp.PatternSet, "find", slow)
    with pytest.raises(RedactionError, match="Zeitlimit"):
        find_matches(make_text_pdf([[("0721 1234567 " * 20, 20, 700, 8)]]))


def test_budget_fits_tells_a_bomb_from_a_normal_stream():
    from formats import redact_budget
    pdf = pikepdf.Pdf.new()
    small = pikepdf.Stream(pdf, zlib.compress(b"q Q " * 1000))
    small.Filter = Name.FlateDecode
    big = pikepdf.Stream(pdf, zlib.compress(b"\0" * (40 * 2 ** 20), 9))
    big.Filter = Name.FlateDecode
    plain = pikepdf.Stream(pdf, b"q Q")
    assert redact_budget.fits(small, 2 ** 20) and redact_budget.fits(plain, 2 ** 20)
    assert not redact_budget.fits(big, 32 * 2 ** 20)


def _open_api(tmp_path, pdf):
    p = tmp_path / "t.pdf"
    p.write_bytes(pdf)
    api = CoreApi()
    sid = api.open()["session"]
    r = api.import_paths(sid, [str(p)])
    return api, sid, r["tree"]["children"][0]["id"]
