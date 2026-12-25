# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Pattern search on real PDFs (pdfium): coordinates on rotated / cropped / UserUnit pages, hits
really sit under the bar (redact, then the search and the text layer find nothing), negative
controls, pages without a text layer, and the CoreApi / bridge surface."""

import pytest

from core.api import CoreApi
from core.redaction import RedactionError
from formats.redact_find import find_matches
from redact_find_support import IBAN, dark_fraction, ink_bbox, make_text_pdf
from redact_support import pdfium_text, rd

LINE = (IBAN, 100, 700, 24)

GEOMETRIES = [
    pytest.param(dict(), id="plain"),
    pytest.param(dict(rotate=90), id="rot90"),
    pytest.param(dict(rotate=180), id="rot180"),
    pytest.param(dict(rotate=270), id="rot270"),
    pytest.param(dict(crop=[50, 100, 500, 750]), id="cropbox"),
    pytest.param(dict(rotate=90, crop=[50, 100, 500, 750]), id="rot90+cropbox"),
    pytest.param(dict(rotate=270, crop=[50, 100, 500, 750]), id="rot270+cropbox"),
    pytest.param(dict(user_unit=2.0), id="userunit"),
]


# --- coordinates ---------------------------------------------------------------------

@pytest.mark.parametrize("geo", GEOMETRIES)
def test_region_encloses_the_rendered_ink_and_not_much_more(geo):
    pdf = make_text_pdf([[LINE]], **geo)
    (m,) = find_matches(pdf)["matches"]
    r, ink = m["region"], ink_bbox(pdf)
    tol = 0.004
    assert r["x0"] <= ink[0] + tol and r["y0"] <= ink[1] + tol
    assert r["x1"] >= ink[2] - tol and r["y1"] >= ink[3] - tol
    # and it is tight: at most one glyph height of slack on every side
    assert ink[0] - r["x0"] < 0.02 and ink[1] - r["y0"] < 0.02
    assert r["x1"] - ink[2] < 0.02 and r["y1"] - ink[3] < 0.02
    assert m["page"] == 0 == r["page"] and m["pattern"] == "iban" and m["text"] == IBAN


@pytest.mark.parametrize("geo", GEOMETRIES)
def test_burned_region_hides_the_hit_and_nothing_else(geo, tmp_path):
    """Redact exactly the region the search answered, then the search and the text layer see nothing."""
    pdf = make_text_pdf([[LINE, ("Rechnung 4711 bleibt sichtbar", 100, 500, 18)]], **geo)
    api, sid, nid = _open(tmp_path, pdf)
    found = api.find_redaction_matches(sid, nid)
    assert found["ok"] and len(found["matches"]) == 1
    before = ink_bbox(pdf)
    res = rd(api, sid, nid, [m["region"] for m in found["matches"]], confirmed=True)
    assert res["ok"], res
    out = api._sessions[sid].document.find(nid).original_data
    assert "DE89" not in pdfium_text(out) and "0532" not in pdfium_text(out)
    after = api.find_redaction_matches(sid, nid)
    assert after["ok"] and after["matches"] == []
    assert before is not None
    # the bar is black over the whole region (render of the redacted file)
    assert dark_fraction(out, found["matches"][0]["region"]) > 0.97


def test_negative_control_without_redaction_the_hit_stays_findable(tmp_path):
    pdf = make_text_pdf([[LINE], [("Seite zwei", 100, 700, 24)]])
    api, sid, nid = _open(tmp_path, pdf)
    miss = [{"page": 1, "x0": 0.1, "y0": 0.05, "x1": 0.9, "y1": 0.15}]  # burns page 2 only
    assert rd(api, sid, nid, miss, confirmed=True)["ok"]
    again = api.find_redaction_matches(sid, nid)
    assert again["ok"] and [m["text"] for m in again["matches"]] == [IBAN]


def test_a_bar_beside_the_hit_does_not_hide_it_from_the_raster(tmp_path):
    """The region is what hides it: a region next to it leaves the digits visible in the render."""
    pdf = make_text_pdf([[LINE]])
    (m,) = find_matches(pdf)["matches"]
    r = m["region"]
    beside = dict(r, y0=r["y0"] + 0.2, y1=r["y1"] + 0.2)
    api, sid, nid = _open(tmp_path, pdf)
    assert rd(api, sid, nid, [beside], confirmed=True)["ok"]
    out = api._sessions[sid].document.find(nid).original_data
    assert dark_fraction(out, r) < 0.7  # still text on white, not a bar


def test_wrapped_hit_gets_one_rectangle_per_line():
    pdf = make_text_pdf([[("DE89 3704 0044", 100, 700, 24), ("0532 0130 00", 100, 660, 24)]])
    rects = find_matches(pdf)["matches"]
    assert len(rects) == 2 and {r["match"] for r in rects} == {0}
    assert rects[0]["region"]["y0"] < rects[1]["region"]["y0"]
    assert rects[0]["region"]["x1"] > rects[1]["region"]["x1"]  # the first line is longer
    assert all(r["text"] == IBAN for r in rects)


def test_two_hits_have_two_match_numbers():
    pdf = make_text_pdf([[LINE, ("max@example.de", 100, 600, 14)]])
    nums = {m["pattern"]: m["match"] for m in find_matches(pdf)["matches"]}
    assert nums["iban"] != nums["email"]


def test_pattern_selection_limits_the_answer():
    pdf = make_text_pdf([[LINE, ("max@example.de", 100, 600, 14)]])
    assert {m["pattern"] for m in find_matches(pdf, ["email"])["matches"]} == {"email"}
    assert find_matches(pdf, [])["matches"] == []


def test_small_page_and_other_font_size():
    pdf = make_text_pdf([[(IBAN, 20, 300, 10)]], size=(300, 400))
    (m,) = find_matches(pdf)["matches"]
    r, ink = m["region"], ink_bbox(pdf, dpi=200)
    assert r["x0"] <= ink[0] + 0.004 and r["x1"] >= ink[2] - 0.004
    assert r["y0"] <= ink[1] + 0.004 and r["y1"] >= ink[3] - 0.004


# --- pages without a text layer ------------------------------------------------------

def test_pages_without_text_are_reported_not_searched():
    pdf = make_text_pdf([[LINE], None, [("nur Text", 100, 700, 12)]])
    res = find_matches(pdf)
    assert res["pages_without_text"] == [1] and res["page_count"] == 3
    assert [m["page"] for m in res["matches"]] == [0]


def test_a_scanned_page_has_no_hit_even_if_the_image_shows_an_iban(tmp_path):
    import io
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (600, 200), "white")
    ImageDraw.Draw(img).text((20, 80), IBAN, fill="black")
    buf = io.BytesIO()
    img.save(buf, "PDF")
    res = find_matches(buf.getvalue())
    assert res["matches"] == [] and res["pages_without_text"] == [0]


# --- failures are loud ---------------------------------------------------------------

def test_garbage_is_refused_with_a_reason():
    with pytest.raises(RedactionError, match="kann nicht gelesen"):
        find_matches(b"this is no pdf")


def test_unknown_pattern_is_refused_before_any_work():
    with pytest.raises(RedactionError, match="Unbekanntes Suchmuster"):
        find_matches(make_text_pdf([[LINE]]), ["iban", "ssn"])


def test_time_budget_exhausted_is_an_error_not_a_partial_answer():
    with pytest.raises(RedactionError, match="Zeitlimit"):
        find_matches(make_text_pdf([[LINE]]), time_budget=-1)


def test_too_many_hits_are_refused(monkeypatch):
    monkeypatch.setattr("formats.redact_find.MAX_REGIONS", 3)
    pdf = make_text_pdf([[(f"mail{i}@example.de", 50, 700 - 20 * i, 12) for i in range(6)]])
    with pytest.raises(RedactionError, match="Zu viele Treffer"):
        find_matches(pdf)


def test_pdfium_lock_api_of_the_raster_package_is_still_there():
    """formats/redact_find.py uses the package's lock helper (the package has no text API)."""
    from belegtool_compress import cpu, raster
    assert callable(raster._pdfium_call) and callable(cpu.is_background_thread)
    with raster._pdfium_call(False):
        pass


# --- CoreApi + bridge ----------------------------------------------------------------

def _open(tmp_path, pdf):
    p = tmp_path / "t.pdf"
    p.write_bytes(pdf)
    api = CoreApi()
    sid = api.open()["session"]
    r = api.import_paths(sid, [str(p)])
    return api, sid, r["tree"]["children"][0]["id"]


def test_api_answers_matches_in_the_redact_format(tmp_path):
    api, sid, nid = _open(tmp_path, make_text_pdf([[LINE], None]))
    res = api.find_redaction_matches(sid, nid)
    assert res["ok"] is True and res["node"] == nid
    (m,) = res["matches"]
    assert set(m["region"]) == {"page", "x0", "y0", "x1", "y1"}
    assert res["pages_without_text"] == [1]
    (w,) = res["warnings"]
    assert w["code"] == "pages_without_text" and w["details"] == ["2"] and "OCR" in w["text"]
    assert api.find_redaction_matches(sid, nid, ["iban"])["matches"] == res["matches"]


def test_api_without_scanned_pages_has_no_warning(tmp_path):
    api, sid, nid = _open(tmp_path, make_text_pdf([[LINE]]))
    assert api.find_redaction_matches(sid, nid)["warnings"] == []


def test_api_errors_are_ok_false_with_a_reason(tmp_path):
    api, sid, nid = _open(tmp_path, make_text_pdf([[LINE]]))
    assert api.find_redaction_matches(sid, nid, ["nope"]) == {"ok": False, "error": "Unbekanntes Suchmuster."}
    assert api.find_redaction_matches(sid, nid, "iban")["ok"] is False
    assert api.find_redaction_matches("nosession", nid)["ok"] is False
    assert api.find_redaction_matches(sid, "nonode")["ok"] is False
    root = api._sessions[sid].document.root.id
    assert api.find_redaction_matches(sid, root)["ok"] is False


def test_api_search_changes_nothing(tmp_path):
    api, sid, nid = _open(tmp_path, make_text_pdf([[LINE]]))
    node = api._sessions[sid].document.find(nid)
    before = node.original_data
    api._sessions[sid].mark_saved()  # the import made it dirty; the search must not
    undo = len(api._sessions[sid]._undo)
    api.find_redaction_matches(sid, nid)
    assert api._sessions[sid].document.find(nid).original_data is before
    assert len(api._sessions[sid]._undo) == undo
    assert not api._sessions[sid]._redo


def test_api_a_replaced_document_during_the_search_is_refused(tmp_path, monkeypatch):
    api, sid, nid = _open(tmp_path, make_text_pdf([[LINE]]))
    import formats.redact_find as rf
    real = rf.find_matches

    def slow(data, ids=None, **kw):
        out = real(data, ids, **kw)
        api._purge_epoch += 1  # a redaction purged the caches while we read the old bytes
        return out

    monkeypatch.setattr(rf, "find_matches", slow)
    res = api.find_redaction_matches(sid, nid)
    assert res["ok"] is False and "währenddessen" in res["error"]


def test_api_search_error_is_passed_on(tmp_path, monkeypatch):
    api, sid, nid = _open(tmp_path, make_text_pdf([[LINE]]))
    import formats.redact_find as rf

    def boom(*a, **k):
        raise RedactionError("Zeitlimit der Mustersuche überschritten. Es wurde nichts übernommen.")

    monkeypatch.setattr(rf, "find_matches", boom)
    res = api.find_redaction_matches(sid, nid)
    assert res == {"ok": False, "error": "Zeitlimit der Mustersuche überschritten. Es wurde nichts übernommen."}


def test_bridge_exposes_the_search_without_raw_core_access(tmp_path):
    pytest.importorskip("webview", reason="host.py needs pywebview (Windows host dependency)")
    import host

    core = CoreApi()
    exposed = {}

    class Win:
        def expose(self, *fns):
            exposed.update({f.__name__: f for f in fns})

    host._expose_api(Win(), host.HostApi(core, uid="w"))
    sid = exposed["open"]()["session"]  # the window's own session (the bridge refuses a foreign one)
    p = tmp_path / "t.pdf"
    p.write_bytes(make_text_pdf([[LINE]]))
    nid = core.import_paths(sid, [str(p)])["tree"]["children"][0]["id"]
    assert "find_redaction_matches" in exposed
    res = exposed["find_redaction_matches"](sid, nid, ["iban"])
    assert res["ok"] and [m["pattern"] for m in res["matches"]] == ["iban"]
    assert not any(n.startswith("_") or n == "core" for n in exposed)


def test_every_static_text_of_the_search_is_in_the_english_table():
    """The UI translates backend texts by their German wording (en.js); a text missing there shows German."""
    from pathlib import Path
    from core.redaction_patterns import load_patterns

    en = (Path(__file__).resolve().parent.parent / "webui" / "src" / "i18n" / "en.js").read_text(encoding="utf-8")
    texts = [CoreApi._NO_TEXT_WARNING, "Nur ein Beleg kann durchsucht werden.", "Unbekanntes Suchmuster.",
             "Ungültige Musterliste.", "Das PDF kann nicht gelesen werden (beschädigt oder verschlüsselt).",
             "Zu viele Seiten für die Mustersuche.",
             "Zu viele Treffer für eine Schwärzung – bitte die Suche auf einzelne Muster einschränken.",
             "Zeitlimit der Mustersuche überschritten. Es wurde nichts übernommen.",
             "Die Seiten des PDFs können nicht auf Text untersucht werden.",
             "Eine Seite enthält zu viel Text für die Mustersuche.", "Die Mustersuche ist nicht verfügbar.",
             CoreApi._OUTSIDE_VISIBLE_WARNING, "Eine Seite enthält zu viel entpackten Inhalt für die Mustersuche.",
             "Das Dokument wurde währenddessen geändert.", CoreApi._UNMAPPED_WARNING]
    same_in_english = {"IBAN", "BIC", "E-Mail"}  # labels that read the same need no entry
    texts += [lbl for lbl in load_patterns().labels().values() if lbl not in same_in_english]
    missing = [t for t in texts if f"'{t}':" not in en]
    assert not missing, missing
