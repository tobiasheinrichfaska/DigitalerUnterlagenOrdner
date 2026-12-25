# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit round 50."""
import base64
import io
import zipfile

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name, String

from core.api import CoreApi
from core.engine import RealEngine
from services.render import render_pdf_to_images

TXT = base64.b64encode(b"Text").decode()


def _names(resp):
    return [c["name"].split(".")[0] for c in resp["tree"]["children"]]


def test_a_dropped_file_goes_next_to_its_neighbour_not_to_a_number():
    api = CoreApi()
    sid = api.open(None, None)["session"]
    for n in ("a", "b", "c"):
        resp = api.import_bytes(sid, f"{n}.txt", TXT)
    a, _b, c = (x["id"] for x in resp["tree"]["children"])
    api.dispatch(sid, {"type": "Delete", "node_id": a})  # while the file is converted
    resp = api.import_bytes(sid, "neu.txt", TXT, None, 2, None, c)
    assert _names(resp) == ["b", "neu", "c"]
    resp = api.import_bytes(sid, "neu2.txt", TXT, None, 2, resp["imported_last"], c)
    assert _names(resp) == ["b", "neu", "neu2", "c"]
    resp = api.import_bytes(sid, "d.txt", TXT, None, 0, "weg", ["kein", "Text"])  # unknown: the number
    assert _names(resp)[0] == "d"


def test_a_position_in_a_deleted_folder_is_no_position_at_the_top():
    api = CoreApi()
    sid = api.open(None, None)["session"]
    api.import_bytes(sid, "a.txt", TXT)
    resp = api.import_bytes(sid, "b.txt", TXT, "gibt-es-nicht", 0)
    assert _names(resp) == ["a", "b"]


# --- forms: one source's /NeedAppearances must not redraw the fields of another ---

def _form(need, value="Müller"):
    pdf = pikepdf.new()
    pdf.add_blank_page(page_size=(400, 200))
    page = pdf.pages[0].obj
    helv = pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica,
                                        Encoding=Name.WinAnsiEncoding))
    fields = []
    for y, name, kind in ((130, "a", Name.Tx), (80, "b", Name.Tx), (30, "c", Name.Btn)):
        field = pdf.make_indirect(Dictionary(
            Type=Name.Annot, Subtype=Name.Widget, T=String(name), Rect=Array([20, y, 380, y + 30]), F=4,
            P=page, FT=kind, DA=String("/Helv 16 Tf 0 g")))
        if name == "a":
            field.V = String(value)
        if kind == Name.Btn:
            field.Ff = 65536
        if not need:
            look = pdf.make_stream(b"/Tx BMC BT /Helv 16 Tf 0 g 4 8 Td (Betrag 1.234,50 EUR) Tj ET EMC")
            look.Type, look.Subtype, look.BBox = Name.XObject, Name.Form, Array([0, 0, 360, 30])
            look.Resources = Dictionary(Font=Dictionary(Helv=helv))
            field.AP = Dictionary(N=look)
        fields.append(field)
    page.Annots = Array(fields)
    pdf.Root.AcroForm = Dictionary(Fields=Array(fields), DR=Dictionary(Font=Dictionary(Helv=helv)),
                                   DA=String("/Helv 0 Tf 0 g"), NeedAppearances=need)
    out = io.BytesIO()
    pdf.save(out)
    return out.getvalue()


def _pixels(data):
    return [im.convert("L").tobytes() for im in render_pdf_to_images(data, 72)]


@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
def test_a_form_without_appearances_leaves_the_other_forms_as_they_are(order):
    sources = [_form(False, "1234.5"), _form(True)]
    want = [_pixels(s)[0] for s in sources]
    merged = RealEngine().merge([sources[i] for i in order])
    assert _pixels(merged) == [want[i] for i in order]
    # a viewer that draws nothing by itself has something to show, too
    with pikepdf.open(io.BytesIO(merged)) as pdf:
        assert not pdf.Root.AcroForm.get("/NeedAppearances", False)
        assert all("/AP" in p.Annots[0] for p in pdf.pages)


def _changed(data, change):
    with pikepdf.open(io.BytesIO(data)) as pdf:
        change(pdf, pdf.pages[0].Annots[0])
        out = io.BytesIO()
        pdf.save(out)
    return out.getvalue()


def _filled_by_a_program(pdf, field):  # new value next to the old look
    look = pdf.make_stream(b"/Tx BMC BT /Helv 16 Tf 0 g 4 8 Td (alt) Tj ET EMC")
    look.Type, look.Subtype, look.BBox = Name.XObject, Name.Form, Array([0, 0, 360, 30])
    look.Resources = pdf.Root.AcroForm.DR
    field.AP = Dictionary(N=look)


def _polish(_pdf, field):
    field.V = String("Łódź Şahin")


def _choice(_pdf, field):
    field.FT, field.Ff, field.V = Name.Ch, 1 << 17, String("1")
    field.Opt = Array([Array([String("1"), String("Österreich")]), Array([String("2"), String("Schweiz")])])


def _checkbox(_pdf, field):  # audit round 52: no state said which of the drawn looks counts
    field.FT, field.V, field.Rect = Name.Btn, Name.Yes, Array([20, 130, 40, 150])
    field.MK = Dictionary(BC=Array([0, 0, 0]), BG=Array([0.5, 1, 0.5]))


@pytest.mark.parametrize("change", [_filled_by_a_program, _polish, _choice, _checkbox])
def test_the_saved_look_is_the_one_the_preview_shows(change):
    """Audit round 51: pdfium's plain annotation drawing keeps an old look and drops letters."""
    asks, other = _changed(_form(True), change), _form(False)
    assert _pixels(RealEngine().merge([asks, other])) == _pixels(asks) + _pixels(other)


@pytest.mark.parametrize("change", [lambda pdf, _f: pdf.Root.AcroForm.__setitem__("/Fields", Array()),
                                    lambda pdf, _f: pdf.Root.__delitem__("/AcroForm")])
def test_fields_nobody_lists_keep_their_look_too(change):
    """Audit round 51: pages taken out by other tools bring widgets without a field list."""
    other = _changed(_form(False), change)
    # what the page itself brings, never the value of an equally named field of the other form
    assert _pixels(RealEngine().merge([other, _form(True)]))[0] == _pixels(_form(False))[0]


def test_forms_that_all_ask_for_it_keep_the_flag():
    merged = RealEngine().merge([_form(True), _form(True)])
    with pikepdf.open(io.BytesIO(merged)) as pdf:
        assert bool(pdf.Root.AcroForm.NeedAppearances)


def test_a_broken_field_list_does_not_stop_a_tolerant_copy():
    from formats.pdf_forms import concat_pages
    broken = _changed(_form(False), lambda pdf, _f: pdf.Root.AcroForm.__setitem__("/Fields", 5))
    out = concat_pages([(broken, None), (_form(True), None)], on_error=lambda *_a: None)
    with pikepdf.open(io.BytesIO(out)) as pdf:
        assert len(pdf.pages) == 2


# --- saved variants ---

def _with_variants(tmp_path):
    from PIL import Image, ImageFilter
    api = CoreApi()
    sid = api.open(None, None)["session"]
    for i in range(3):
        noise = Image.effect_noise((900, 1200), 40).filter(ImageFilter.GaussianBlur(3)).convert("RGB")
        noise.save(tmp_path / f"b{i}.pdf", resolution=100, quality=95)
    resp = api.import_paths(sid, [str(tmp_path / f"b{i}.pdf") for i in range(3)])
    for child in resp["tree"]["children"]:
        assert api.compress_options(sid, child["id"])["options"]
    target = tmp_path / "Mappe.belegtool"
    assert api.save(sid, str(target))["ok"]
    with pikepdf.open(target) as pdf:
        assert len(pdf.attachments) == 3
    return target


def test_a_cut_off_file_with_saved_variants_is_repaired(tmp_path):
    target = _with_variants(tmp_path)
    target.write_bytes(target.read_bytes()[:-60])
    api = CoreApi()
    fixed = api.repair(api.open(None, str(target))["repair"][0]["token"])
    assert fixed["ok"], fixed
    assert len(api.open(None, fixed["path"])["tree"]["children"]) == 3


def test_our_own_variants_are_no_embedded_files_to_warn_about(tmp_path):
    target = _with_variants(tmp_path)
    with zipfile.ZipFile(tmp_path / "m.zip", "w") as z:
        z.write(target, "Mappe.belegtool")
    api = CoreApi()
    resp = api.import_paths(api.open(None, None)["session"], [str(tmp_path / "m.zip")])
    assert resp["ok"] and not resp.get("notice") and not resp.get("warning"), resp


def test_the_preview_of_a_damaged_pdf_shows_what_will_be_saved():
    """The cross-reference table points one page's content into nowhere: pdfium and pikepdf differ."""
    from infra.tools import prepare_import
    pdf = pikepdf.new()
    for i in range(3):
        pdf.add_blank_page(page_size=(200, 200))
        pdf.pages[i].Contents = pdf.make_stream(b"0 0 100 100 re f")
    out = io.BytesIO()
    pdf.save(out, object_stream_mode=pikepdf.ObjectStreamMode.disable)
    data = out.getvalue().replace(b"\nstartxref\n", b"\nstartxref\n9")
    ready = prepare_import(data)
    assert ready.lost_pages == 0
    saved = RealEngine().merge([ready.data])
    assert _pixels(ready.data) == _pixels(saved)
    with pikepdf.open(io.BytesIO(ready.data)) as fixed:
        assert not fixed.get_warnings()  # both libraries read a sound file from here on


def test_a_page_of_fields_only_is_no_emptied_page():
    """Audit round 52: such a page has no content stream, but it shows the same as before."""
    from infra.tools import prepare_import
    data = _changed(_form(False), lambda pdf, _f: pdf.pages[0].obj.__delitem__("/Contents"))
    start = data.rindex(b"startxref")
    ready = prepare_import(data[:start] + b"startxref\n9999999\n%%EOF\n")
    assert ready.lost_pages == 0
    assert _pixels(ready.data) == _pixels(data)


def test_a_page_dropped_for_its_errors_is_counted():
    """Audit round 53: the second page object lost its text; qpdf leaves the page out while opening."""
    from infra.pdf_pages import dropped_pages
    page = b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]/Resources<<>>>>"
    objects = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Count 3/Kids[3 0 R 4 0 R 5 0 R]>>",
               page, b"<</Rotate 0>>", page]
    data = b"%PDF-1.4\n" + b"".join(b"%d 0 obj\n%s\nendobj\n" % (i, o) for i, o in enumerate(objects, 1))
    data += b"trailer<</Size 6/Root 1 0 R>>\nstartxref\n9\n%%EOF\n"
    with pikepdf.open(io.BytesIO(data), suppress_warnings=True, inherit_page_attributes=False) as pdf:
        assert len(pdf.pages) == 2
        assert dropped_pages(pdf.get_warnings()) == 1
