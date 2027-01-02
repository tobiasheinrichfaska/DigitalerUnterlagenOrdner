# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Pattern search on real PDFs (pdfium): coordinates on rotated / cropped / UserUnit pages, hits really sit under
the bar (redact, then the search and the text layer find nothing), negative controls, hits outside the visible page,
neighbouring numbers in one line, failures, bridge exposure."""
import io
from collections import Counter
import itertools
import json
import math
import random
import time

import pikepdf
import pypdfium2 as pdfium
import pytest
from reportlab.pdfbase.pdfmetrics import stringWidth

from core.api import CoreApi
from core.redaction import normalize_regions, RedactionError
from core.redaction_patterns import DATA_FILE, load_patterns, parse_patterns
from formats import redact_budget, redact_find
from formats.redact_find import find_matches
from helpers import pdfium_locked
from redact_find_support import dark_fraction, IBAN, ink_bbox, make_letter_pdf, make_text_pdf, make_turned_pdf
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


@pytest.mark.parametrize("rotate", [0, 90, 180, 270])
@pytest.mark.parametrize("text", [0, 90, 180, 270])
def test_a_page_lying_the_wrong_way_round_is_read_like_an_upright_one(text, rotate, tmp_path):
    """Audit round 91: on a sheet upside down in a pile of scans the IBAN came backwards and was not offered."""
    lines = ["Rechnung an Max Muster", f"Konto {IBAN} bei der Bank", "Telefon 0721 123456 oder max@muster.de",
             "Steuer-ID 86 095 742 719 geb. 01.02.1980"]
    pdf = make_turned_pdf(lines, text, rotate)
    matches = find_matches(pdf, year_max=2027)["matches"]
    # exactly these: read backwards, the groups of the IBAN look like a phone number (audit round 92)
    assert {IBAN, "0721 123456", "max@muster.de", "86 095 742 719", "01.02.1980"} == {m["text"] for m in matches}
    (iban,) = {m["match"] for m in matches if m["text"] == IBAN}  # once, however often the page is read
    api, sid, nid = _open(tmp_path, pdf)
    assert rd(api, sid, nid, [m["region"] for m in matches if m["match"] == iban], confirmed=True)["ok"]
    image = api._sessions[sid].document.find(nid).original_data
    for region in (m["region"] for m in matches if m["match"] == iban):
        assert dark_fraction(image, region) > 0.95


@pytest.mark.parametrize("rotate", [0, 90, 180, 270])
def test_the_same_value_in_line_after_line_is_found_each_time(rotate):
    """Audit round 94: the bars of two lines overlap at their edges; on a turned page every other line was left out."""
    with pikepdf.open(io.BytesIO(make_turned_pdf(["max@muster.de"] * 6, rotate=rotate))) as page:
        ops = page.pages[0].Contents.read_bytes()
        for row in range(6):  # 11 pt from line to line instead of 20
            ops = ops.replace(b" %d Tm" % (421 - 20 * row), b" %d Tm" % (421 - 11 * row))
        page.pages[0].Contents = page.make_stream(ops)
        page.save(out := io.BytesIO())
    assert len(find_matches(out.getvalue())["matches"]) == 6


LETTERS = ["Tel. 0721 123456\t12,50", "geb. 01.02.1980\t2,50", "BIC COBADEFFXXX\t7,00", "Mail max@muster.de\t9,00",
           "St.-Nr. 133/8150/8159\t1,00", "Summe 47", "\t11,00"] * 3


@pytest.mark.parametrize("rotate", [0, 90, 180, 270])
@pytest.mark.parametrize("text", [0, 90, 180, 270])
def test_text_written_letter_by_letter_is_found(text, rotate):
    """Audit round 95: pdfium ended the line behind every letter of such a page; nothing was found, without a word."""
    matches = find_matches(make_letter_pdf(LETTERS, text, rotate), year_max=2027)["matches"]
    found = Counter(text for _, text in {(m["match"], m["text"]) for m in matches})
    assert found == dict.fromkeys(["0721 123456 12", "01.02.1980", "COBADEFFXXX", "max@muster.de", "133/8150/8159"], 3)


@pdfium_locked
def _letters(text, rotate):
    with pdfium.PdfDocument(make_letter_pdf(LETTERS, text, rotate)) as pdf:
        tp = pdf[0].get_textpage()
        plain, index = redact_find._read_text(tp, tp.count_chars())
        rejoined = redact_find._rejoined(tp, plain, index, math.inf)
    return plain, rejoined and rejoined[0]


@pytest.mark.parametrize("text, rotate", [(0, 0), (90, 90), (180, 180), (270, 0)])
def test_the_letters_of_a_line_are_put_together_again(text, rotate):
    """Audit round 95: blanks between the words and columns, line ends between the lines."""
    plain, rejoined = _letters(text, rotate)
    assert plain.count("\n") > 5 * len(LETTERS)
    assert rejoined.split("\r\n") == [line.replace("\t", " ").strip() for line in LETTERS]


def test_letters_read_backwards_are_not_put_together():
    plain, rejoined = _letters(0, 180)
    assert plain.startswith("0\r\n5\r\n,") and rejoined is None


@pytest.mark.parametrize("stamp", [90, 180, 270])
def test_a_stamp_across_an_upright_page_is_read_too(stamp):
    """Audit round 91: one page, two directions. Round 92: each read for itself, nothing is found backwards."""
    both = make_turned_pdf([f"Konto {IBAN}"]), make_turned_pdf(["Steuer-ID 86 095 742 719"], stamp)
    with pikepdf.open(io.BytesIO(both[0])) as page, pikepdf.open(io.BytesIO(both[1])) as turned:
        ops = page.pages[0].Contents.read_bytes() + b"\n" + b"1 0 0 1 0 -200 cm " + turned.pages[0].Contents.read_bytes()
        page.pages[0].Contents = page.make_stream(ops)
        page.save(out := io.BytesIO())
    assert {m["text"] for m in find_matches(out.getvalue())["matches"]} == {IBAN, "86 095 742 719"}


def test_letters_of_a_negative_size_are_read_the_way_they_show():
    """Audit round 93: pdfium does not count the sign of the size, so upright text seemed to stand on its head."""
    lines = [f"Konto {IBAN}", "Steuer-ID 86 095 742 719", "geb. 01.02.1980", "Tel. 0721 123456"]
    with pikepdf.open(io.BytesIO(make_turned_pdf(lines, size=-10))) as page:
        ops = page.pages[0].Contents.read_bytes().replace(b" 1 0 0 1 ", b" -1 0 0 -1 ")
        page.pages[0].Contents = page.make_stream(ops)
        page.save(out := io.BytesIO())
    found = {m["text"] for m in find_matches(out.getvalue())["matches"]}
    assert found == {IBAN, "86 095 742 719", "01.02.1980", "0721 123456"}


@pytest.mark.parametrize("rotate", [90, 270])
def test_values_in_two_layers_on_a_turned_page_are_kept(rotate):
    """Audit round 93: the text of a scan laid a little beside the printed one; read upright the words interleave.
    Round 95: values without check digits too."""
    lines = [f"Konto {IBAN}", "geb. 01.02.1980", "Mail max@muster.de"]
    with pikepdf.open(io.BytesIO(make_turned_pdf(lines, rotate=rotate))) as page:
        ops = page.pages[0].Contents.read_bytes()
        page.pages[0].Contents = page.make_stream(ops + b"\n3 Tr 1 0 0 1 1.5 1 cm " + ops)
        page.save(out := io.BytesIO())
    assert {IBAN, "01.02.1980", "max@muster.de"} <= {m["text"] for m in find_matches(out.getvalue())["matches"]}


def test_a_hit_that_leans_between_two_directions_is_kept():
    """Audit round 92: text that leans by about 45 degrees; the way most of its letters stand decides."""
    ops, at = [], 0.0
    for part, angle in (("max@muster", 44), (".de", 46)):
        c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
        x, y = 200 + 0.7071 * at, 300 + 0.7071 * at
        ops.append(f"BT /F1 10 Tf {c:.4f} {s:.4f} {-s:.4f} {c:.4f} {x:.2f} {y:.2f} Tm ({part}) Tj ET")
        at += stringWidth(part, "Helvetica", 10)
    with pikepdf.open(io.BytesIO(make_turned_pdf(["x"]))) as page:
        page.pages[0].Contents = page.make_stream("\n".join(ops).encode())
        page.save(out := io.BytesIO())
    assert {m["text"] for m in find_matches(out.getvalue())["matches"]} == {"max@muster.de"}


def test_a_stamp_annotation_upside_down_is_read_too():
    """Audit round 91: what only shows once the annotations are drawn goes the same way."""
    with pikepdf.open(io.BytesIO(make_turned_pdf([f"Konto {IBAN}"], 180))) as pdf:
        page, box = pdf.pages[0], [0, 0, 595, 842]
        look = pdf.make_stream(page.Contents.read_bytes(), Type=pikepdf.Name.XObject, Subtype=pikepdf.Name.Form, BBox=box,
                               Resources=page.Resources)
        page.Annots = pikepdf.Array([pdf.make_indirect(pikepdf.Dictionary(
            Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Stamp, Rect=box, F=4, AP=pikepdf.Dictionary(N=look)))])
        page.Contents = pdf.make_stream(b"")
        pdf.save(out := io.BytesIO())
    assert IBAN in {m["text"] for m in find_matches(out.getvalue())["matches"]}


@pytest.mark.parametrize("text, rotate, reads", [(0, 0, 1), (90, 90, 1), (270, 270, 1), (180, 0, 2), (0, 180, 2)])
def test_an_upright_page_is_read_once(text, rotate, reads, monkeypatch):
    """Audit round 91: reading again costs time; generated blanks and line ends have no direction of their own."""
    seen = []
    real = redact_find._text_hits
    monkeypatch.setattr(redact_find, "_text_hits", lambda *args: seen.append(1) or real(*args))
    find_matches(make_turned_pdf([f"Konto {IBAN}", "Rechnung an Max Muster"], text, rotate))
    assert len(seen) == reads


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

    en = (Path(__file__).resolve().parents[2] / "webui" / "src" / "i18n" / "en.js").read_text(encoding="utf-8")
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


# --- pattern search, first review (PR #65)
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


def _open_api(tmp_path, pdf):
    p = tmp_path / "t.pdf"
    p.write_bytes(pdf)
    api = CoreApi()
    sid = api.open()["session"]
    r = api.import_paths(sid, [str(p)])
    return api, sid, r["tree"]["children"][0]["id"]


# --- pattern search, review round 2 (PR #65)
def test_the_deadline_of_an_earlier_redaction_does_not_reach_the_search():
    data = make_text_pdf([[(IBAN, 50, 700, 12)]])
    redact_budget.start()
    redact_budget._state.deadline -= 1000
    assert find_matches(data)["matches"]
    assert redact_budget._state.deadline is None


def test_outside_visible_is_capped_and_says_so():
    lines = [(f"a{i}@example.com", 700, 700, 8) for i in range(250)]
    found = find_matches(make_text_pdf([lines]))
    assert len(found["outside_visible"]) == 200 and found["outside_visible_truncated"] is True


def test_the_time_limit_is_looked_at_inside_the_character_box_loop(monkeypatch):
    import formats.redact_find as rf
    seen = []
    monkeypatch.setattr(rf, "_check_deadline", lambda d: seen.append(1))
    find_matches(make_text_pdf([[(IBAN, 50, 700 - 14 * i, 12) for i in range(40)]]))
    assert len(seen) > 2


# --- pattern search, review round 4 (PR #65)
P = load_patterns()


# --------------------------------------------------------------------------- B2: shadows
@pytest.mark.parametrize("text,phone", [
    ("DE136695976\nTel. 0721 1234567", "0721 1234567"),
    ("USt-IdNr. DE136695976\n0721 1234567", "0721 1234567"),
    ("DE136695976 / 0721 1234567", "0721 1234567"),
    ("USt-IdNr. DE136695976 Tel 0721 1234567", "0721 1234567"),
    ("DE136695976 Mobil 0171 2345678", "0171 2345678"),
    ("Kunde DE 4711 0815 Tel 0721 1234567 Datum", "0721 1234567"),
    ("DE136695977\nTel. 0721 1234567", "0721 1234567"),
    ("DE136695977 / 0721 1234567", "0721 1234567"),
])
def test_a_number_behind_a_de_identifier_is_found(text, phone):
    assert ("telefon", phone) in [(m.pattern, m.text) for m in P.find(text, None, 2026)]


_VALID = [("telefon", "0721 1234567"), ("telefon", "0171 2345678"), ("iban", "DE89 3704 0044 0532 0130 00"),
          ("steuer_id", "86095742719"), ("ustid", "DE136695976"), ("email", "max@example.de"),
          ("steuernummer", "93815/08152")]
_JUNK = ["DE136695976", "DE 136 695 976", "DE136695977", "DE89 3704 0044 0532 0130 01", "DE89 3704",
         "Kunde DE 4711 0815", "XX89 3704 0044", "Nr 2866081508156", "AT61 1904 3002", "Rechnung", "4711"]
_JOIN = ["\n", " Tel ", " / ", "\nTel. ", ", Tel: ", " Fax: ", "\r\n"]


def test_no_invalid_candidate_displaces_a_valid_hit():
    rng = random.Random(4)
    for _ in range(3000):
        parts = [rng.choice(_JUNK), rng.choice(_JOIN)]
        pattern, value = rng.choice(_VALID)
        if rng.random() < 0.5:
            parts += [rng.choice(_JUNK), rng.choice(_JOIN)]
        text = "".join(parts) + value + rng.choice(["", " Datum", "\nEnde", " / " + rng.choice(_JUNK)])
        found = [(m.pattern, m.text) for m in P.find(text, None, 2026)]
        assert any(p == pattern and value in t for p, t in found), (text, found)


@pytest.mark.parametrize("pattern,value", [v for v in _VALID if v[0] != "telefon"])
@pytest.mark.parametrize("phone", ["0721 1234567", "0171 2345678", "Tel 0721 1234567", "+49 721 1234567"])
def test_a_number_in_front_of_another_hit_is_not_swallowed_by_it(phone, pattern, value):
    """The greedy phone candidate runs into the next value; it must end there instead of vanishing."""
    found = [(m.pattern, m.text) for m in P.find(f"{phone} {value}", None, 2026)]
    assert (pattern, value) in found
    assert ("telefon", phone.replace("Tel ", "")) in found


def test_a_number_in_front_of_another_hit_is_offered_when_only_phones_are_wanted():
    assert [m.text for m in P.find("0721 1234567 86095742719", ["telefon"], 2026)] == ["0721 1234567"]


def test_a_numeric_country_iban_never_holds_letters():
    """"DE89 3704 / 0721 1234567 / DE1" passes mod 97 by chance but is no IBAN and must not take the number."""
    found = [(m.pattern, m.text) for m in P.find("DE89 3704 / 0721 1234567 / DE136695977", None, 2026)]
    assert ("telefon", "0721 1234567") in found


def test_api_lists_the_patterns_of_the_table():
    res = CoreApi().redaction_patterns()
    assert res["ok"]
    assert {p["id"]: p["label"] for p in res["patterns"]} == load_patterns().labels()


def _covered(patterns, text):
    return {i for m in patterns.find(text) if m.pattern == "telefon" for i in range(m.start, m.end)}


@pytest.mark.parametrize("text, numbers", [
    ("Telefon (0721) 1234-0 / (0721) 1234-99", ["(0721) 1234-0", "(0721) 1234-99"]),
    ("+49 (0)721 12 34 56 - 0721 123456", ["+49 (0)721 12 34 56", "0721 123456"]),
    ("(0721) 98 76 54 / 0721 123456-0", ["(0721) 98 76 54", "0721 123456-0"]),
    ("Tel 0721 123456 / +49 171 1234567", ["0721 123456", "+49 171 1234567"]),
    ("Tel 0721 / 123456", ["0721 / 123456"]),
    ("Tel 0721 - 123 456 78", ["0721 - 123 456 78"]),
    ("Tel.0721 123456", ["0721 123456"]),
    ("0171 / 01234567", ["0171 / 01234567"]),
    ("+49 171 / 0123 4567", ["+49 171 / 0123 4567"]),
    ("+49 721 - 0123456789", ["+49 721 - 0123456789"]),
    ("07 21 - 01 23 45 67", ["07 21 - 01 23 45 67"]),
    ("0721 / 00123456", ["0721 / 00123456"]),
])
def test_every_phone_number_of_a_line_is_covered_completely(text, numbers):
    covered = _covered(load_patterns(), text)
    for number in numbers:
        start = text.index(number)
        # an opening bracket in front of the area code carries no digit
        missing = [text[i] for i in range(start, start + len(number)) if i not in covered and text[i] != "("]
        assert missing == []


# the telefon forms of the released search (origin/test 1336eae): the baseline no change may fall below
_RELEASED_PHONE = [
    r"(?<![\w+/\-])(?:\+|00)[1-9][\d \t\u00a0\u2007\u2009\u202f/().\-]{6,22}\d",
    r"(?<![\w+/\-.,])(?=(?P<hit>0[1-9][\d \t\u00a0\u2007\u2009\u202f/()\-]{5,20}\d))",
]


def _released_patterns():
    data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    phone = next(p for p in data["patterns"] if p["id"] == "telefon")
    phone.pop("union_forms", None)
    phone["forms"] = phone["forms"][:1] + [{"regex": r} for r in _RELEASED_PHONE]
    return parse_patterns(data)


def test_no_phone_spelling_is_covered_less_than_by_the_released_rules():
    old, new = _released_patterns(), load_patterns()
    leads = ["", "Tel ", "Tel. ", "Tel.", "Mobil: "]
    firsts = ["0171", "0721", "07 21", "(0721)", "+49 171", "+49 721", "+49 (0)721", "0049 721", "0721 12 34 56", "(0721) 1234-0"]
    joins = [" / ", " - ", "/", "-", " ", " /", "/ ", " | ", "  /  "]
    seconds = ["01234567", "0123 4567", "0123456789", "01 23 45 67", "00123456", "123456", "1234-99",
               "0721 123456", "(0721) 1234-99", "+49 171 1234567", "0721 1234-0 / 0721 1234-99"]
    worse = []
    for lead, first, join, second in itertools.product(leads, firsts, joins, seconds):
        text = f"{lead}{first}{join}{second} Ende"
        if _covered(old, text) - _covered(new, text):
            worse.append(text)
    assert worse == [], f"{len(worse)} spellings, e.g. {worse[:5]}"


def test_steuer_id_directly_after_the_abbreviation():
    hits = load_patterns().find("IdNr.86095742719")
    assert [(m.pattern, m.text) for m in hits] == [("steuer_id", "86095742719")]
