# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""What the pattern search reads besides plain page text, and what it names instead of staying silent: form values,
annotations, link appearances, embedded fonts, fonts without a Unicode mapping, inherited resources, scans."""
import io

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name, String
from reportlab.pdfgen.canvas import Canvas

from core.api import CoreApi
from formats import redact_find
from formats.redact_find import find_matches
from formats.redact_pdf import redact_pdf
from redact_find_parts import (
    a4_page, form_with_keys, form_with_resources, letter_page, line_op, save_raw, save_undecoded, text_op,
)
from redact_find_support import IBAN, make_text_pdf
from redact_support import render


# --- pattern search, review round 2 (PR #65)
def _form_field_pdf(rotate=0) -> bytes:
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(50, 750, "SEPA-Mandat")
    c.acroForm.textfield(name="konto", value=IBAN, x=50, y=700, width=300, height=20)
    c.save()
    if not rotate:
        return buf.getvalue()
    pdf = pikepdf.open(io.BytesIO(buf.getvalue()))
    pdf.pages[0].Rotate = rotate
    return save_undecoded(pdf)


def _annot_pdf(contents=True, subtype="FreeText") -> bytes:
    pdf = pikepdf.Pdf.new()
    pg, f = a4_page(pdf, text_op("Notiz"))
    ap = form_with_keys(pdf, text_op(IBAN, 2, 5), Resources=Dictionary(Font=Dictionary(F1=f)))
    annot = Dictionary(Type=Name.Annot, Subtype=Name("/" + subtype), Rect=Array([50, 600, 350, 620]), F=4,
                       AP=Dictionary(N=ap))
    if contents:
        annot.Contents = String(IBAN)
    pg.obj.Annots = Array([pdf.make_indirect(annot)])
    return save_undecoded(pdf)


def _everything(data: bytes) -> str:
    """Every string and decoded stream of every object, as one searchable text without spaces."""
    out = []

    def walk(o, depth):
        if isinstance(o, pikepdf.String):
            out.append(str(o))
        elif isinstance(o, pikepdf.Array) and depth < 20:
            for v in o:
                walk(v, depth + 1)
        elif isinstance(o, (pikepdf.Dictionary, pikepdf.Stream)) and depth < 20:
            if isinstance(o, pikepdf.Stream):
                try:
                    out.append(o.read_bytes().decode("latin-1"))
                except Exception:
                    pass
            for k in o.keys():
                v = o[k]
                if not (getattr(v, "is_indirect", False)):
                    walk(v, depth + 1)
    with pikepdf.open(io.BytesIO(data)) as pdf:
        for obj in pdf.objects:
            walk(obj, 0)
    return "".join(out).replace(" ", "")


@pytest.mark.parametrize("make", [_form_field_pdf, lambda: _form_field_pdf(rotate=90), _annot_pdf,
                                  lambda: _annot_pdf(contents=False), lambda: _annot_pdf(subtype="Text")],
                         ids=["field", "field-rotated", "freetext", "appearance-only", "sticky-note"])
def test_form_values_and_annotation_texts_are_found_and_redacted(make):
    data = make()
    found = find_matches(data)
    hits = [m for m in found["matches"] if m["pattern"] == "iban"]
    assert hits, found
    out = redact_pdf(data, [tuple(m["region"][k] for k in ("page", "x0", "y0", "x1", "y1")) for m in hits])
    again = find_matches(out)
    assert not again["matches"] and not again["outside_visible"]
    assert IBAN.replace(" ", "") not in _everything(out)


def test_the_leak_probe_sees_the_value_before_redaction():
    assert IBAN.replace(" ", "") in _everything(_form_field_pdf())


def test_field_name_gives_the_context_for_a_birth_date():
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(50, 750, "Formular")
    c.acroForm.textfield(name="Geburtsdatum", value="01.02.1980", x=50, y=700, width=200, height=20)
    c.save()
    assert [m["pattern"] for m in find_matches(buf.getvalue())["matches"]] == ["geburtsdatum"]


def test_a_stamp_is_named_as_not_searchable():
    pdf = pikepdf.Pdf.new()
    pg, _ = a4_page(pdf, text_op("Notiz"))
    ap = form_with_keys(pdf, b"0 0 100 20 re f")
    pg.obj.Annots = Array([pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Stamp,
                                                        Rect=Array([50, 600, 150, 620]), AP=Dictionary(N=ap)))])
    assert find_matches(save_undecoded(pdf))["unsearched_annotations"] == [0]


# --- scans, budgets, limits ------------------------------------------------------------------------
def test_an_annotation_without_a_place_is_named_and_does_not_stop_the_search():
    """Audit round 92: unnoticed; the note behind it would have been put at a wrong place or stopped the search."""
    for places in ((None, [50, 600, 150, 620]), ([50, 600, 150, 620], None)):
        pdf = pikepdf.Pdf.new()
        pg, _ = a4_page(pdf, text_op("Notiz"))
        pg.obj.Annots = Array([pdf.make_indirect(Dictionary(
            Type=Name.Annot, Subtype=Name.Text, Contents=String(text), **({"Rect": Array(place)} if place else {})))
            for text, place in zip(("max@muster.de", "eva@muster.de"), places)])
        found = find_matches(save_undecoded(pdf))
        assert found["unsearched_annotations"] == [0]
        assert [m["text"] for m in found["matches"]] == ["eva@muster.de" if places[1] else "max@muster.de"]


def test_signs_pdfium_drops_do_not_move_the_bar():
    """Audit round 92: a font that maps a sign to U+FFFE makes the text shorter than its number of signs; the bar
    slipped to the left and the last digits of the IBAN stayed open."""
    pdf = pikepdf.Pdf.new()
    cmap = (b"/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapName /X def /CMapType 2 def "
            b"1 begincodespacerange <00> <FF> endcodespacerange 1 beginbfrange <20> <7E> <0020> endbfrange "
            b"1 beginbfchar <80> <FFFE> endbfchar endcmap end end")
    font = Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Courier, FirstChar=0, LastChar=255,
                      Widths=Array([600] * 256), ToUnicode=pdf.make_stream(cmap))
    pdf.add_blank_page(page_size=(595, 842))
    pdf.pages[0].Resources = Dictionary(Font=Dictionary(F1=font))
    pdf.pages[0].Contents = pdf.make_stream(b"BT /F1 10 Tf 50 700 Td (\x80\x80\x80 " + IBAN.encode() + b") Tj ET")
    pdf.save(out := io.BytesIO())
    (hit,) = (m for m in find_matches(out.getvalue())["matches"] if m["pattern"] == "iban")
    left = (50 + 4 * 6) / 595
    assert hit["region"]["x0"] == pytest.approx(left, abs=0.01)
    assert hit["region"]["x1"] == pytest.approx(left + len(IBAN) * 6 / 595, abs=0.01)


def test_a_scan_with_only_a_page_number_is_named():
    from PIL import Image
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(595, 842))
    c.drawImage(ImageReader(Image.new("L", (100, 140), 200)), 0, 0, 595, 842)
    c.drawString(500, 20, "Seite 1")
    c.showPage()
    c.drawImage(ImageReader(Image.new("L", (10, 10), 0)), 10, 10, 40, 40)
    c.drawString(50, 700, "Brief mit Logo")
    c.save()
    found = find_matches(buf.getvalue())
    assert found["image_pages"] == [0] and found["pages_without_text"] == []


# --- pattern search, review round 3 (PR #65)
def test_embedded_fonts_with_to_unicode_are_searched():
    import reportlab
    from pathlib import Path
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas
    pdfmetrics.registerFont(TTFont("Vera3", str(Path(reportlab.__file__).parent / "fonts" / "Vera.ttf")))
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    for _ in range(3):
        c.setFont("Vera3", 12)
        c.drawString(50, 700, IBAN)
        c.showPage()
    c.save()
    assert len(find_matches(buf.getvalue())["matches"]) == 3


# --------------------------------------------------------------------------- B4 / B3
def test_text_of_a_link_appearance_is_searched_or_named():
    pdf = pikepdf.new()
    pg, font = letter_page(pdf, line_op("Verweis"))
    ap = form_with_resources(pdf, line_op(IBAN, 2, 5), Dictionary(Font=Dictionary(F1=font)))
    pg.obj.Annots = Array([pdf.make_indirect(Dictionary(
        Type=Name.Annot, Subtype=Name.Link, Rect=Array([72, 500, 372, 520]), AP=Dictionary(N=ap)))])
    result = find_matches(save_raw(pdf))
    assert result["matches"] or result["unsearched_annotations"] == [0]


def _labelled_field(label, value, label_at=(72, 505), rect=(180, 500, 372, 520)) -> bytes:
    pdf = pikepdf.new()
    pg, font = letter_page(pdf, line_op(label, *label_at) + line_op("Ende", 72, 100))
    ap = form_with_resources(pdf, line_op(value, 2, 5), Dictionary(Font=Dictionary(F1=font)), (0, 0, 190, 20))
    widget = pdf.make_indirect(Dictionary(
        Type=Name.Annot, Subtype=Name.Widget, Rect=Array(list(rect)), FT=Name.Tx, T=String("Text12"),
        V=String(value), AP=Dictionary(N=ap)))
    pg.obj.Annots = Array([widget])
    pdf.Root.AcroForm = Dictionary(Fields=Array([widget]))
    return save_raw(pdf)


@pytest.mark.parametrize("label,value,pattern", [
    ("Geburtsdatum:", "01.02.1980", "geburtsdatum"),
    ("BIC:", "COBADEFFXXX", "bic"),
    ("Steuernummer:", "1121081508150", "steuernummer"),
])
@pytest.mark.parametrize("label_at", [(72, 505), (182, 524)], ids=["left", "above"])
def test_a_label_next_to_a_field_counts_as_context(label, value, pattern, label_at):
    result = find_matches(_labelled_field(label, value, label_at))
    assert [(m["pattern"], m["text"]) for m in result["matches"]] == [(pattern, value)]
    assert result["context_unsure_pages"] == [0]


@pytest.mark.parametrize("label_at", [(30, 505), (180, 480), (180, 540)])
def test_the_same_value_beside_a_field_is_a_hit_of_its_own(label_at):
    """Audit round 81: the one in the field may not pass for the one printed in the same line or column."""
    found = find_matches(_labelled_field(IBAN, IBAN, label_at, rect=(300, 500, 560, 520)), ["iban"])["matches"]
    assert sorted(m["region"]["x0"] > 0.4 for m in found) == [False, True]


@pytest.mark.parametrize("other, same_place", [
    ((0.5, 0.5, 2.5, 2.5), True), ((1.5, 1.5, 9, 9), False), ((0, 1.5, 2, 3.5), False), ((0.2, 0.2, 9, 0.8), False),
    ((-1, -1, 9, 9), True), ((3, 0, 5, 2), False), ((-3, 0, -1, 2), False), ((0, 3, 2, 5), False), ((0, -3, 2, -1), False)])
def test_hits_beside_each_other_are_not_at_the_same_place(other, same_place):
    here = (0, 0, 2, 2)
    assert redact_find._same_place(here, other) is redact_find._same_place(other, here) is same_place


def test_filled_fields_are_named_even_without_a_label():
    result = find_matches(_labelled_field("Sonstiges", "01.02.1980"))
    assert result["matches"] == [] and result["context_unsure_pages"] == [0]
    only_shapes = find_matches(_labelled_field("Konto", IBAN), ["iban"])
    assert only_shapes["context_unsure_pages"] == []


def test_the_api_warns_about_filled_fields():
    from core.api import CoreApi
    assert "Formularfeld" in CoreApi._FIELD_CONTEXT_WARNING


# --- pattern search, review round 4 (PR #65)
_GLYPHS = {"0": "zero", "1": "one", "2": "two", "3": "three", "4": "four", "5": "five", "6": "six",
           "7": "seven", "8": "eight", "9": "nine", "D": "D", "E": "E", " ": "space"}


def _build(kind: str, inherit: bool = True, annot: str = "Square", pages: int = 1) -> bytes:
    """A page whose text comes from plain contents, a form XObject or a font with /Differences."""
    pdf = pikepdf.Pdf.new()
    font = Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica)
    if kind == "differences":
        chars = sorted(set(IBAN))
        codes = {c: 65 + i for i, c in enumerate(chars)}
        font.Encoding = Dictionary(Type=Name.Encoding,
                                   Differences=Array([65] + [Name("/" + _GLYPHS[c]) for c in chars]))
        shown = bytes(codes[c] for c in IBAN)
    else:
        shown = IBAN.encode()
    font = pdf.make_indirect(font)
    res = Dictionary(Font=Dictionary(F1=font))
    text = b"BT /F1 12 Tf 72 700 Td (" + shown + b") Tj ET"
    if kind == "form":
        xobject = pdf.make_stream(text, Type=Name.XObject, Subtype=Name.Form, BBox=Array([0, 0, 612, 792]),
                                  Resources=res)
        res = Dictionary(XObject=Dictionary(Fm0=xobject), Font=Dictionary(F1=font))
        text = b"/Fm0 Do"
    for _ in range(pages):
        pdf.add_blank_page(page_size=(612, 792))
        page = pdf.pages[-1].obj
        page.Contents = pdf.make_stream(text)
        if inherit:
            del page.Resources
            pdf.Root.Pages.Resources = res
        else:
            page.Resources = res
        if annot:
            ap = pdf.make_stream(b"0 0 20 20 re S", Type=Name.XObject, Subtype=Name.Form,
                                 BBox=Array([0, 0, 20, 20]))
            entry = Dictionary(Type=Name.Annot, Subtype=Name("/" + annot), Rect=Array([500, 100, 520, 120]),
                               AP=Dictionary(N=ap), F=4)
            if annot == "Widget":
                entry.FT, entry.T, entry.V = Name.Tx, String("a"), String("x")
            page.Annots = Array([pdf.make_indirect(entry)])
            if annot == "Widget":
                pdf.Root.AcroForm = Dictionary(Fields=Array([page.Annots[0]]))
    buf = io.BytesIO()
    pdf.save(buf)
    return buf.getvalue()


def _ink(data: bytes, page: int = 0) -> bytes:
    """The rendered line of text (dark pixels only)."""
    image = render(data, page, 100).convert("L").crop((90, 95, 420, 135))
    return image.point(lambda v: 0 if v < 128 else 255).tobytes()


@pytest.mark.parametrize("annot", ["Square", "Link", "Widget"])
@pytest.mark.parametrize("inherit", [True, False])
@pytest.mark.parametrize("kind", ["plain", "form", "differences"])
def test_page_text_is_read_whatever_an_annotation_does_to_the_page(kind, inherit, annot):
    result = find_matches(_build(kind, inherit, annot), ["iban"])
    assert [m["text"] for m in result["matches"]] == [IBAN]


@pytest.mark.parametrize("kind", ["form", "differences"])
def test_the_redaction_keeps_the_text_of_pages_with_inherited_resources(kind):
    """The redaction core renders without flattening and copies kept pages with their inherited resources."""
    data = _build(kind, pages=2)
    ink = _ink(data)
    assert ink.count(0) > 100, "the fixture text is visible"
    out = redact_pdf(data, [(0, 0.8, 0.8, 0.9, 0.9)])  # a box far from the text on page 1
    assert _ink(out, 1) == _ink(data, 1), "kept page"
    burned = sum(a != b for a, b in zip(_ink(out, 0), _ink(data, 0)))
    assert burned < len(_ink(data, 0)) // 50, "burned page shows the same text"
    assert [m["page"] for m in find_matches(out, ["iban"])["matches"]] == [1]


@pytest.mark.parametrize("kind", ["plain", "form", "differences"])
def test_every_page_sharing_inherited_resources_is_read(kind):
    result = find_matches(_build(kind, pages=3), ["iban"])
    assert [(m["page"], m["text"]) for m in result["matches"]] == [(0, IBAN), (1, IBAN), (2, IBAN)]


def _unmapped_font_pdf(kind: str) -> bytes:
    pdf = pikepdf.Pdf.new()
    pdf.add_blank_page(page_size=(612, 792))
    page = pdf.pages[0]
    if kind == "type1_unknown_glyphs":
        encoding = Dictionary(Type=Name.Encoding, Differences=Array([65] + [Name(f"/g{i}") for i in range(26)]))
        font = Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica, Encoding=encoding)
        shown = b"(ABCDEF) Tj"
    else:
        descriptor = pdf.make_indirect(Dictionary(
            Type=Name.FontDescriptor, FontName=Name("/ABCDEF+X"), Flags=4, FontBBox=Array([0, 0, 1000, 1000]),
            ItalicAngle=0, Ascent=800, Descent=-200, CapHeight=700, StemV=80))
        cid = pdf.make_indirect(Dictionary(
            Type=Name.Font, Subtype=Name.CIDFontType2, BaseFont=Name("/ABCDEF+X"), DW=600, FontDescriptor=descriptor,
            CIDSystemInfo=Dictionary(Registry=String("Adobe"), Ordering=String("Identity"), Supplement=0)))
        font = Dictionary(Type=Name.Font, Subtype=Name.Type0, BaseFont=Name("/ABCDEF+X"),
                          Encoding=Name("/Identity-H"), DescendantFonts=Array([cid]))
        shown = b"<000300040005000600070008> Tj"
    page.Resources = Dictionary(Font=Dictionary(F1=pdf.make_indirect(font)))
    page.Contents = pdf.make_stream(b"BT /F1 24 Tf 100 700 Td " + shown + b" ET")
    buf = io.BytesIO()
    pdf.save(buf)
    return buf.getvalue()


@pytest.mark.parametrize("kind", ["type1_unknown_glyphs", "cid_without_tounicode"])
def test_a_font_without_unicode_mapping_is_reported(kind):
    found = find_matches(_unmapped_font_pdf(kind))
    assert found["matches"] == [] and found["unmapped_pages"] == [0]


def test_a_stamp_in_a_font_without_unicode_mapping_is_reported():  # audit round 83: untested
    with pikepdf.open(io.BytesIO(_unmapped_font_pdf("type1_unknown_glyphs"))) as pdf:
        page = pdf.pages[0].obj
        look = pdf.make_indirect(pikepdf.Stream(
            pdf, page.Contents.read_bytes(), Type=Name.XObject, Subtype=Name.Form, BBox=page.MediaBox, Resources=page.Resources))
        page.Contents = pdf.make_stream(b"")
        page.Annots = Array([pdf.make_indirect(Dictionary(
            Type=Name.Annot, Subtype=Name.Stamp, Rect=page.MediaBox, F=4, AP=Dictionary(N=look)))])
        buf = io.BytesIO()
        pdf.save(buf)
    assert find_matches(buf.getvalue())["unmapped_pages"] == [0]


def test_ordinary_text_is_not_reported_as_unmapped():
    buf = io.BytesIO()
    canvas = Canvas(buf)  # reportlab writes WinAnsi fonts without a ToUnicode map: the common case
    canvas.drawString(72, 700, "Zeile eins: ÄÖÜ ß € 12,50 - fi")
    canvas.drawString(72, 660, "Zeile zwei, tren-")
    canvas.drawString(72, 640, "nung und\u00adweich")
    canvas.save()
    assert find_matches(buf.getvalue())["unmapped_pages"] == []
    assert find_matches(make_text_pdf([[("Zeile eins", 72, 700, 12)]]))["unmapped_pages"] == []


def test_api_warns_with_the_page_number(tmp_path):
    path = tmp_path / "u.pdf"
    path.write_bytes(_unmapped_font_pdf("type1_unknown_glyphs"))
    api = CoreApi()
    sid = api.open()["session"]
    tree = api.import_paths(sid, [str(path)])["tree"]
    res = api.find_redaction_matches(sid, tree["children"][0]["id"])
    warning = next(w for w in res["warnings"] if w["code"] == "unreadable_text")
    assert warning["details"] == ["1"] and warning["text"] == CoreApi._UNMAPPED_WARNING


def test_a_plain_note_without_a_look_of_its_own_does_not_stop_the_search():  # audit round 79: untested
    with pikepdf.open(io.BytesIO(make_text_pdf([[("Seite eins", 50, 700, 12)]]))) as pdf:
        pdf.pages[0].Annots = Array([pdf.make_indirect(Dictionary(
            Type=Name.Annot, Subtype=Name.Text, Rect=[50, 600, 350, 620], Contents=String(IBAN)))])
        out = io.BytesIO()
        pdf.save(out)
    assert [m["text"] for m in find_matches(out.getvalue())["matches"]] == [IBAN]
