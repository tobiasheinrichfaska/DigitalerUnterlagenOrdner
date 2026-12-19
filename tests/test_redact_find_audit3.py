# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Regression tests for review round 3 of the pattern search (PR #65).

The bombs are small (at most 100 MiB unpacked) and the search tests never let pdfium parse a page, so a
regression fails instead of exhausting memory."""

import io
import zlib

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name, String

from core.redaction import RedactionError
from formats import redact_budget, redact_find
from formats.redact_find import find_matches
from redact_find_support import IBAN

LIMIT = 10 * 2 ** 20


def _save(pdf) -> bytes:
    buf = io.BytesIO()
    pdf.save(buf, compress_streams=False, stream_decode_level=pikepdf.StreamDecodeLevel.none,
             recompress_flate=False)
    return buf.getvalue()


def _page(pdf, ops=b""):
    pdf.add_blank_page(page_size=(612, 792))
    pg = pdf.pages[-1]
    font = pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))
    pg.Resources = Dictionary(Font=Dictionary(F1=font))
    pg.Contents = pdf.make_stream(ops)
    return pg, font


def _text(t, x=72, y=700):
    return f"BT /F1 12 Tf {x} {y} Td ({t}) Tj ET\n".encode("latin-1")


def _form(pdf, ops, resources=None, box=(0, 0, 300, 20)):
    s = pdf.make_stream(ops)
    s.Type, s.Subtype, s.BBox = Name.XObject, Name.Form, Array(list(box))
    if resources is not None:
        s.Resources = resources
    return s


def _zeros(mib: int) -> bytes:
    c = zlib.compressobj(9)
    return b"".join([c.compress(bytes(2 ** 20)) for _ in range(mib)] + [c.flush()])


def _predictor_bomb(pdf, mib=40):
    """[Flate, Flate] with a PNG predictor on the first stage: the first stage alone decodes to one row."""
    inner = _zeros(mib)
    s = pikepdf.Stream(pdf, b"")
    s.write(zlib.compress(b"\x00" + inner, 9), filter=Array([Name.FlateDecode] * 2),
            decode_parms=Array([Dictionary(Predictor=12, Columns=len(inner)), None]))
    return pdf.make_indirect(s)


def _big(pdf, mib=40, prefix=b""):
    s = pikepdf.Stream(pdf, b"")
    s.write(zlib.compress(prefix + b" " * (mib * 2 ** 20), 9), filter=Name.FlateDecode)
    return s


@pytest.fixture
def no_page_parse(monkeypatch):
    def trap(*_a, **_k):
        raise AssertionError("pdfium was given a page the pre-check must refuse")
    monkeypatch.setattr(redact_find, "_scan_page", trap)


# --------------------------------------------------------------------------- B1: the bound of a filter chain

def test_a_predictor_before_the_last_stage_is_unbounded(monkeypatch):
    pdf = pikepdf.new()
    s = _predictor_bomb(pdf)
    redact_budget.start()
    try:
        assert not redact_budget.fits(s, LIMIT)
        assert redact_budget.generalized_size(s) >= 40 * 2 ** 20
        with pytest.raises(redact_budget.TooLarge):
            redact_budget.decode_limited(s, LIMIT)
        monkeypatch.setattr(redact_budget, "DIGEST_LIMIT", LIMIT)
        assert redact_budget.decoded_digest(s) is None
    finally:
        redact_budget.reset()


def test_a_damaged_middle_stage_is_unbounded():
    pdf = pikepdf.new()
    s = pikepdf.Stream(pdf, b"")
    s.write(b"\x78\x9c" + b"\xff" * 64, filter=Array([Name.FlateDecode] * 2))
    assert not redact_budget.fits(s, 1000)


def test_a_huge_predictor_row_is_not_a_small_stream():
    pdf = pikepdf.new()
    s = pikepdf.Stream(pdf, b"")
    s.write(zlib.compress(b"\x00ab"), filter=Name.FlateDecode,
            decode_parms=Dictionary(Predictor=12, Columns=500_000_000))
    assert not redact_budget.fits(s, LIMIT)


def test_a_middle_stage_is_not_materialised_beyond_its_own_limit(monkeypatch):
    monkeypatch.setattr(redact_budget, "MIDDLE_LIMIT", 2 ** 20)
    pdf = pikepdf.new()
    s = pikepdf.Stream(pdf, b"")
    s.write(zlib.compress(_zeros(1) + bytes(3 * 2 ** 20), 9), filter=Array([Name.FlateDecode] * 2))
    assert not redact_budget.fits(s, 1024 * 2 ** 20)


def test_ordinary_chains_still_fit():
    import base64
    pdf = pikepdf.new()
    s = pikepdf.Stream(pdf, b"")
    s.write(base64.a85encode(zlib.compress(b"x y " * 50_000), adobe=True)[2:],
            filter=Array([Name.ASCII85Decode, Name.FlateDecode]))
    assert redact_budget.fits(s, LIMIT)
    s.write(zlib.compress(b"\x00ab" * 1000), filter=Name.FlateDecode,
            decode_parms=Dictionary(Predictor=12, Columns=2))
    assert redact_budget.fits(s, LIMIT)


def test_search_refuses_the_predictor_bomb(no_page_parse):
    pdf = pikepdf.new()
    pg, _f = _page(pdf)
    pg.Contents = _predictor_bomb(pdf)
    with pytest.raises(RedactionError, match="zu viel entpackten Inhalt"):
        find_matches(_save(pdf))


# --------------------------------------------------------------------------- B5: gaps of the pre-check

def _type3(pdf):
    return pdf.make_indirect(Dictionary(
        Type=Name.Font, Subtype=Name.Type3, FontBBox=Array([0, 0, 10, 10]),
        FontMatrix=Array([.1, 0, 0, .1, 0, 0]), CharProcs=Dictionary(a=_big(pdf, prefix=b"10 0 d0 ")),
        Encoding=Dictionary(Differences=Array([97, Name.a])), FirstChar=97, LastChar=97, Widths=Array([10]),
        Resources=Dictionary()))


def _link_ap():
    pdf = pikepdf.new()
    pg, _f = _page(pdf)
    pg.obj.Annots = Array([pdf.make_indirect(Dictionary(
        Type=Name.Annot, Subtype=Name.Link, Rect=Array([72, 500, 372, 520]),
        AP=Dictionary(N=_form(pdf, b"", box=(0, 0, 100, 20)))))])
    pg.obj.Annots[0].AP.N.write(zlib.compress(b" " * (40 * 2 ** 20), 9), filter=Name.FlateDecode)
    return pdf


def _type3_in_form():
    pdf = pikepdf.new()
    pg, _f = _page(pdf, b"/X Do")
    x = _form(pdf, b"BT /T3 12 Tf 10 5 Td (a) Tj ET", Dictionary(Font=Dictionary(T3=_type3(pdf))))
    pg.Resources.XObject = Dictionary(X=x)
    return pdf


def _to_unicode():
    pdf = pikepdf.new()
    _pg, font = _page(pdf, _text("A"))
    font.ToUnicode = _big(pdf)
    return pdf


@pytest.mark.parametrize("make", [_link_ap, _type3_in_form, _to_unicode])
def test_the_precheck_counts_it(make, no_page_parse):
    with pytest.raises(RedactionError, match="zu viel entpackten Inhalt"):
        find_matches(_save(make()))


def test_an_xobject_name_that_is_not_utf8_is_still_counted(no_page_parse):
    pdf = pikepdf.new()
    pg, _f = _page(pdf, b"/QQ Do")
    x = _form(pdf, b"")
    x.write(zlib.compress(b" " * (40 * 2 ** 20), 9), filter=Name.FlateDecode)
    pg.Resources.XObject = Dictionary(QQ=x)
    buf = io.BytesIO()
    pdf.save(buf, compress_streams=False, object_stream_mode=pikepdf.ObjectStreamMode.disable,
             stream_decode_level=pikepdf.StreamDecodeLevel.none, recompress_flate=False)
    # same length, so every offset stays valid
    data = buf.getvalue().replace(b"/QQ", b"/\xffQ")
    with pikepdf.open(io.BytesIO(data)) as check:
        assert list(check.pages[0].obj.Resources.XObject.keys()) == ["/\udcffQ"]
    with pytest.raises(RedactionError, match="zu viel entpackten Inhalt"):
        find_matches(data)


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
    pg, font = _page(pdf, _text("Verweis"))
    ap = _form(pdf, _text(IBAN, 2, 5), Dictionary(Font=Dictionary(F1=font)))
    pg.obj.Annots = Array([pdf.make_indirect(Dictionary(
        Type=Name.Annot, Subtype=Name.Link, Rect=Array([72, 500, 372, 520]), AP=Dictionary(N=ap)))])
    result = find_matches(_save(pdf))
    assert result["matches"] or result["unsearched_annotations"] == [0]


def _labelled_field(label, value, label_at=(72, 505), rect=(180, 500, 372, 520)) -> bytes:
    pdf = pikepdf.new()
    pg, font = _page(pdf, _text(label, *label_at) + _text("Ende", 72, 100))
    ap = _form(pdf, _text(value, 2, 5), Dictionary(Font=Dictionary(F1=font)), (0, 0, 190, 20))
    widget = pdf.make_indirect(Dictionary(
        Type=Name.Annot, Subtype=Name.Widget, Rect=Array(list(rect)), FT=Name.Tx, T=String("Text12"),
        V=String(value), AP=Dictionary(N=ap)))
    pg.obj.Annots = Array([widget])
    pdf.Root.AcroForm = Dictionary(Fields=Array([widget]))
    return _save(pdf)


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


def test_filled_fields_are_named_even_without_a_label():
    result = find_matches(_labelled_field("Sonstiges", "01.02.1980"))
    assert result["matches"] == [] and result["context_unsure_pages"] == [0]
    only_shapes = find_matches(_labelled_field("Konto", IBAN), ["iban"])
    assert only_shapes["context_unsure_pages"] == []


def test_the_api_warns_about_filled_fields():
    from core.api import CoreApi
    assert "Formularfeld" in CoreApi._FIELD_CONTEXT_WARNING
