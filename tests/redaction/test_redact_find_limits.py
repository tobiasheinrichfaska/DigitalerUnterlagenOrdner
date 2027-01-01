# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Resource limits of the pattern search: decompression bombs, repeated forms, broken page trees and filter chains are
refused BEFORE pdfium parses a page. The bombs are small (at most 100 MiB unpacked) and ``no_page_parse`` traps the
page parse, so a regression fails instead of filling the memory."""
import base64
import io
import random
import string
import time
import zlib

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name, String

from core.redaction import RedactionError
from formats import redact_budget
from formats.redact_find import find_matches
from formats.redact_pdf import redact_pdf
from redact_find_parts import (
    a4_page, form_with_keys, form_with_resources, letter_page, line_op, save_raw, save_undecoded, text_op,
)
from redact_find_support import IBAN, make_text_pdf


# --- pattern search, first review (PR #65)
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
    t = time.thread_time()
    with pytest.raises(RedactionError, match="zu viel entpackten Inhalt"):
        find_matches(data)
    assert time.thread_time() - t < 5.0


def test_a_normal_page_is_not_touched_by_the_budget():
    assert [m["text"] for m in find_matches(make_text_pdf([[LINE]]))["matches"]] == [IBAN]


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


# --- pattern search, review round 2 (PR #65)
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
    pg, f = a4_page(pdf, b"/X Do " + text_op("hallo"))
    prev = form_with_keys(pdf, text_op("x", 0, 0), Resources=Dictionary(Font=Dictionary(F1=f)))
    for _ in range(depth):
        prev = form_with_keys(pdf, b"q /X Do Q " * fan, Resources=Dictionary(XObject=Dictionary(X=prev)))
    pg.Resources.XObject = Dictionary(X=prev)
    return save_undecoded(pdf)


@pytest.mark.usefixtures("no_page_parse")
def test_nested_form_repetition_is_refused():
    with pytest.raises(RedactionError, match="Inhalt"):
        find_matches(_nest_pdf(7))


def test_modest_form_nesting_is_searched():
    assert find_matches(_nest_pdf(2))["page_count"] == 1


@pytest.mark.usefixtures("no_page_parse")
def test_the_sum_of_content_streams_is_limited():
    pdf = pikepdf.Pdf.new()
    pg, _ = a4_page(pdf)
    z = zlib.compress(b" " * (12 * 2 ** 20), 9)
    arr = []
    for _ in range(6):
        s = pdf.make_stream(b"")
        s.write(z, filter=Name.FlateDecode)
        arr.append(pdf.make_indirect(s))
    pg.Contents = Array(arr)
    with pytest.raises(RedactionError, match="Inhalt"):
        find_matches(save_undecoded(pdf))


@pytest.mark.usefixtures("no_page_parse")
def test_one_form_invoked_very_often_is_refused():
    pdf = pikepdf.Pdf.new()
    pg, _ = a4_page(pdf, b"q /X#31 %c\n Do Q " * 100)
    pg.Resources.XObject = Dictionary(X1=form_with_keys(pdf, b" " * (2 ** 20)))
    with pytest.raises(RedactionError, match="Inhalt"):
        find_matches(save_undecoded(pdf))


def test_the_number_of_forms_on_a_page_is_limited(monkeypatch):
    import formats.redact_find as rf
    pdf = pikepdf.Pdf.new()
    pg, _ = a4_page(pdf, b"/X1 Do " * 4)
    pg.Resources.XObject = Dictionary(X1=form_with_keys(pdf, b" "))
    data = save_undecoded(pdf)
    monkeypatch.setattr(rf, "MAX_FORMS_PER_PAGE", 4)
    find_matches(data)
    monkeypatch.setattr(rf, "MAX_FORMS_PER_PAGE", 3)
    with pytest.raises(RedactionError, match="Inhalt"):
        find_matches(data)


@pytest.mark.usefixtures("no_page_parse")
def test_a_form_that_calls_itself_is_refused():
    pdf = pikepdf.Pdf.new()
    pg, _ = a4_page(pdf, b"/X Do")
    form = pdf.make_indirect(form_with_keys(pdf, b"/X Do /X Do"))
    form.Resources = Dictionary(XObject=Dictionary(X=form))
    pg.Resources.XObject = Dictionary(X=form)
    with pytest.raises(RedactionError):
        find_matches(save_undecoded(pdf))


@pytest.mark.usefixtures("no_page_parse")
def test_a_form_field_tree_with_multiplied_kids_is_refused():
    pdf = pikepdf.Pdf.new()
    pg, _ = a4_page(pdf, text_op("x"))
    node = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, FT=Name.Tx, Rect=Array([0, 0, 9, 9])))
    pg.obj.Annots = Array([node])
    for _ in range(7):
        node = pdf.make_indirect(Dictionary(T=String("n"), Kids=Array([node] * 10)))
    pdf.Root.AcroForm = Dictionary(Fields=Array([node]))
    with pytest.raises(RedactionError, match="Formular"):
        find_matches(save_undecoded(pdf))


# --- filter chains ---------------------------------------------------------------------------------
def _a85_flate_pdf(rows=300):
    random.seed(1)
    lines = ["".join(random.choice(string.ascii_letters) for _ in range(80)) for _ in range(rows)]
    ops = b"".join(text_op(t, 30, 800 - (i % 100) * 7) for i, t in enumerate(lines)) + text_op("IBAN " + IBAN, 30, 30)
    raw = base64.a85encode(zlib.compress(ops)) + b"~>"
    assert len(raw) > 17_000
    pdf = pikepdf.Pdf.new()
    pg, _ = a4_page(pdf)
    s = pdf.make_stream(b"")
    s.write(raw, filter=Array([Name.ASCII85Decode, Name.FlateDecode]))
    pg.Contents = s
    a4_page(pdf, text_op("zweite Seite"))
    return save_undecoded(pdf)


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


# --- pattern search, review round 3 (PR #65)
LIMIT = 10 * 2 ** 20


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
    pg, _f = letter_page(pdf)
    pg.Contents = _predictor_bomb(pdf)
    with pytest.raises(RedactionError, match="zu viel entpackten Inhalt"):
        find_matches(save_raw(pdf))


# --------------------------------------------------------------------------- B5: gaps of the pre-check
def _type3(pdf):
    return pdf.make_indirect(Dictionary(
        Type=Name.Font, Subtype=Name.Type3, FontBBox=Array([0, 0, 10, 10]),
        FontMatrix=Array([.1, 0, 0, .1, 0, 0]), CharProcs=Dictionary(a=_big(pdf, prefix=b"10 0 d0 ")),
        Encoding=Dictionary(Differences=Array([97, Name.a])), FirstChar=97, LastChar=97, Widths=Array([10]),
        Resources=Dictionary()))


def _link_ap():
    pdf = pikepdf.new()
    pg, _f = letter_page(pdf)
    pg.obj.Annots = Array([pdf.make_indirect(Dictionary(
        Type=Name.Annot, Subtype=Name.Link, Rect=Array([72, 500, 372, 520]),
        AP=Dictionary(N=form_with_resources(pdf, b"", box=(0, 0, 100, 20)))))])
    pg.obj.Annots[0].AP.N.write(zlib.compress(b" " * (40 * 2 ** 20), 9), filter=Name.FlateDecode)
    return pdf


def _type3_in_form():
    pdf = pikepdf.new()
    pg, _f = letter_page(pdf, b"/X Do")
    x = form_with_resources(pdf, b"BT /T3 12 Tf 10 5 Td (a) Tj ET", Dictionary(Font=Dictionary(T3=_type3(pdf))))
    pg.Resources.XObject = Dictionary(X=x)
    return pdf


def _to_unicode():
    pdf = pikepdf.new()
    _pg, font = letter_page(pdf, line_op("A"))
    font.ToUnicode = _big(pdf)
    return pdf


@pytest.mark.parametrize("make", [_link_ap, _type3_in_form, _to_unicode])
def test_the_precheck_counts_it(make, no_page_parse):
    with pytest.raises(RedactionError, match="zu viel entpackten Inhalt"):
        find_matches(save_raw(make()))


def test_an_xobject_name_that_is_not_utf8_is_still_counted(no_page_parse):
    pdf = pikepdf.new()
    pg, _f = letter_page(pdf, b"/QQ Do")
    x = form_with_resources(pdf, b"")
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
