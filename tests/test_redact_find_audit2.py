# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Regression tests for review round 2 of the pattern search (PR #65)."""

import base64
import io
import random
import string
import zlib

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name, String

from core.redaction import RedactionError
from formats import redact_budget
from formats.redact_find import find_matches
from formats.redact_pdf import redact_pdf
from redact_find_support import IBAN, make_text_pdf


def _save(pdf) -> bytes:
    buf = io.BytesIO()
    pdf.save(buf, stream_decode_level=pikepdf.StreamDecodeLevel.none)
    return buf.getvalue()


def _page(pdf, ops=b""):
    pdf.add_blank_page(page_size=(595, 842))
    pg = pdf.pages[-1]
    f = pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))
    pg.Resources = Dictionary(Font=Dictionary(F1=f))
    pg.Contents = pdf.make_stream(ops)
    return pg, f


def _text(t, x=50, y=750):
    t = t.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    return f"BT /F1 12 Tf {x} {y} Td ({t}) Tj ET\n".encode("latin-1")


def _form(pdf, ops, **extra):
    s = pdf.make_stream(ops)
    s.Type, s.Subtype, s.BBox = Name.XObject, Name.Form, Array([0, 0, 300, 20])
    for k, v in extra.items():
        s[Name("/" + k)] = v
    return s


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
    return _save(pdf)


def _annot_pdf(contents=True, subtype="FreeText") -> bytes:
    pdf = pikepdf.Pdf.new()
    pg, f = _page(pdf, _text("Notiz"))
    ap = _form(pdf, _text(IBAN, 2, 5), Resources=Dictionary(Font=Dictionary(F1=f)))
    annot = Dictionary(Type=Name.Annot, Subtype=Name("/" + subtype), Rect=Array([50, 600, 350, 620]), F=4,
                       AP=Dictionary(N=ap))
    if contents:
        annot.Contents = String(IBAN)
    pg.obj.Annots = Array([pdf.make_indirect(annot)])
    return _save(pdf)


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
    pg, _ = _page(pdf, _text("Notiz"))
    ap = _form(pdf, b"0 0 100 20 re f")
    pg.obj.Annots = Array([pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Stamp,
                                                        Rect=Array([50, 600, 150, 620]), AP=Dictionary(N=ap)))])
    assert find_matches(_save(pdf))["unsearched_annotations"] == [0]


# --- bomb pre-check: fail closed, expanded cost ----------------------------------------------------
# pdfium must NEVER parse a page of these files here: unguarded, the nested and the self-calling forms take more
# than 10 GB (2026-12-19). The trap stands in for the page parse, so a broken pre-check fails the test instead.

@pytest.fixture
def no_page_parse(monkeypatch):
    def trap(*a, **k):
        raise AssertionError("the pre-check let the file through to the pdfium page parse")
    monkeypatch.setattr("formats.redact_find._scan_page", trap)


def _raw(objs):
    out = bytearray(b"%PDF-1.7\n")
    off = []
    for i, o in enumerate(objs):
        off.append(len(out))
        out += b"%d 0 obj\n" % (i + 1) + o + b"\nendobj\n"
    x = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for o in off:
        out += b"%010d 00000 n \n" % o
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, x)
    return bytes(out)


@pytest.mark.parametrize("kids", [b"[3 0 R 2 0 R]", b"[null 3 0 R]", b"[3 0 R 7]", b"[3 0 R 99 0 R]",
                                  b"[3 0 R 3 0 R]"])
@pytest.mark.usefixtures("no_page_parse")
def test_a_page_tree_that_cannot_be_checked_is_refused(kids):
    z = zlib.compress(b" " * (40 * 2 ** 20), 9)
    doc = _raw([b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids " + kids + b" /Count 1 >>",
                b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R >>",
                b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(z) + z + b"\nendstream"])
    with pytest.raises(RedactionError):
        find_matches(doc)


@pytest.mark.usefixtures("no_page_parse")
def test_a_file_the_precheck_cannot_open_is_refused(monkeypatch):
    def boom(*a, **k):
        raise pikepdf.PdfError("nope")
    data = make_text_pdf([[(IBAN, 50, 700, 12)]])
    monkeypatch.setattr(pikepdf, "open", boom)
    with pytest.raises(RedactionError, match="geprüft"):
        find_matches(data)


def _nest_pdf(depth, fan=8):
    pdf = pikepdf.Pdf.new()
    pg, f = _page(pdf, b"/X Do " + _text("hallo"))
    prev = _form(pdf, _text("x", 0, 0), Resources=Dictionary(Font=Dictionary(F1=f)))
    for _ in range(depth):
        prev = _form(pdf, b"q /X Do Q " * fan, Resources=Dictionary(XObject=Dictionary(X=prev)))
    pg.Resources.XObject = Dictionary(X=prev)
    return _save(pdf)


@pytest.mark.usefixtures("no_page_parse")
def test_nested_form_repetition_is_refused():
    with pytest.raises(RedactionError, match="Inhalt"):
        find_matches(_nest_pdf(7))


def test_modest_form_nesting_is_searched():
    assert find_matches(_nest_pdf(2))["page_count"] == 1


@pytest.mark.usefixtures("no_page_parse")
def test_the_sum_of_content_streams_is_limited():
    pdf = pikepdf.Pdf.new()
    pg, _ = _page(pdf)
    z = zlib.compress(b" " * (12 * 2 ** 20), 9)
    arr = []
    for _ in range(6):
        s = pdf.make_stream(b"")
        s.write(z, filter=Name.FlateDecode)
        arr.append(pdf.make_indirect(s))
    pg.Contents = Array(arr)
    with pytest.raises(RedactionError, match="Inhalt"):
        find_matches(_save(pdf))


@pytest.mark.usefixtures("no_page_parse")
def test_one_form_invoked_very_often_is_refused():
    pdf = pikepdf.Pdf.new()
    pg, _ = _page(pdf, b"q /X#31 %c\n Do Q " * 100)
    pg.Resources.XObject = Dictionary(X1=_form(pdf, b" " * (2 ** 20)))
    with pytest.raises(RedactionError, match="Inhalt"):
        find_matches(_save(pdf))


@pytest.mark.usefixtures("no_page_parse")
def test_a_form_that_calls_itself_is_refused():
    pdf = pikepdf.Pdf.new()
    pg, _ = _page(pdf, b"/X Do")
    form = pdf.make_indirect(_form(pdf, b"/X Do /X Do"))
    form.Resources = Dictionary(XObject=Dictionary(X=form))
    pg.Resources.XObject = Dictionary(X=form)
    with pytest.raises(RedactionError):
        find_matches(_save(pdf))


@pytest.mark.usefixtures("no_page_parse")
def test_a_form_field_tree_with_multiplied_kids_is_refused():
    pdf = pikepdf.Pdf.new()
    pg, _ = _page(pdf, _text("x"))
    node = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, FT=Name.Tx, Rect=Array([0, 0, 9, 9])))
    pg.obj.Annots = Array([node])
    for _ in range(7):
        node = pdf.make_indirect(Dictionary(T=String("n"), Kids=Array([node] * 10)))
    pdf.Root.AcroForm = Dictionary(Fields=Array([node]))
    with pytest.raises(RedactionError, match="Formular"):
        find_matches(_save(pdf))


# --- filter chains ---------------------------------------------------------------------------------

def _a85_flate_pdf(rows=300):
    random.seed(1)
    lines = ["".join(random.choice(string.ascii_letters) for _ in range(80)) for _ in range(rows)]
    ops = b"".join(_text(t, 30, 800 - (i % 100) * 7) for i, t in enumerate(lines)) + _text("IBAN " + IBAN, 30, 30)
    raw = base64.a85encode(zlib.compress(ops)) + b"~>"
    assert len(raw) > 17_000
    pdf = pikepdf.Pdf.new()
    pg, _ = _page(pdf)
    s = pdf.make_stream(b"")
    s.write(raw, filter=Array([Name.ASCII85Decode, Name.FlateDecode]))
    pg.Contents = s
    _page(pdf, _text("zweite Seite"))
    return _save(pdf)


def test_ascii85_flate_content_is_searched():
    assert [m["pattern"] for m in find_matches(_a85_flate_pdf())["matches"]] == ["iban"]


def test_redaction_keeps_the_text_of_an_ascii85_flate_page():
    """The core measured Flate only as the FIRST filter and rasterised such a kept page."""
    out = redact_pdf(_a85_flate_pdf(), [(1, 0.0, 0.0, 1.0, 1.0)])
    assert [m["page"] for m in find_matches(out)["matches"]] == [0]


def _stream(data, filters):
    pdf = pikepdf.Pdf.new()
    s = pdf.make_stream(b"")
    s.write(data, filter=Array(filters))
    return pdf, s


def _lzw(data: bytes) -> bytes:
    """Smallest legal LZW: literal codes with a clear code often enough to stay at 9 bits."""
    codes = [256]
    for i, b in enumerate(data):
        if i and i % 200 == 0:
            codes.append(256)
        codes.append(b)
    codes.append(257)
    bits = "".join(f"{c:09b}" for c in codes)
    bits += "0" * (-len(bits) % 8)
    return int(bits, 2).to_bytes(len(bits) // 8, "big")


@pytest.mark.parametrize("filters,encode", [
    ([Name.ASCII85Decode, Name.FlateDecode], lambda d: base64.a85encode(zlib.compress(d)) + b"~>"),
    ([Name.ASCIIHexDecode, Name.FlateDecode], lambda d: zlib.compress(d).hex().encode() + b">"),
    ([Name.FlateDecode, Name.ASCII85Decode], lambda d: zlib.compress(base64.a85encode(d) + b"~>")),
    ([Name.LZWDecode], _lzw),
    ([Name.RunLengthDecode], lambda d: b"".join(bytes([127]) + d[i:i + 128] for i in range(0, len(d), 128)) + b"\x80"),
], ids=["a85-flate", "hex-flate", "flate-a85", "lzw", "runlength"])
def test_filter_chains_are_measured_not_guessed(filters, encode):
    random.seed(2)
    data = bytes(random.randrange(32, 126) for _ in range(128 * 800))
    pdf, s = _stream(encode(data), filters)
    if Name.RunLengthDecode not in filters:  # qpdf does not decode it at its default level
        assert s.read_bytes() == data
    assert redact_budget.fits(s, 2 ** 18)
    assert not redact_budget.fits(s, 2 ** 16)


# --- scans, budgets, limits ------------------------------------------------------------------------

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
