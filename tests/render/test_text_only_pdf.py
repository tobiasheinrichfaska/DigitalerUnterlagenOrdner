# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""is_text_only_pdf: a PDF that is only text skips the raster variants; every doubt counts as "not text only", and the check
itself stays bounded."""
import io
import os
import random
import time
import zlib

import pikepdf
import pytest

from core.engine import is_text_only_pdf
from doc_support import api_with_data
from pdf_support import lines_pdf


# --- backend round 2026-11-28
def _image_pdf() -> bytes:
    import fitz
    doc = fitz.open()
    page = doc.new_page()
    pm = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 200, 200), False)
    pm.set_rect(pm.irect, (200, 30, 30))
    page.insert_image(page.rect, pixmap=pm)
    data = doc.tobytes()
    doc.close()
    return data


# --- CP-4 -------------------------------------------------------------------
def test_text_only_detection():
    assert is_text_only_pdf(lines_pdf(3)) is True
    assert is_text_only_pdf(_image_pdf()) is False
    assert is_text_only_pdf(b"not a pdf") is False


def test_compress_options_text_pdf_is_fast_and_marks_no_gain():
    from formats.compress_pdf_bytes import recompress_with_pikepdf
    data = recompress_with_pikepdf(lines_pdf(320, compressed=True))  # already structurally minimal
    api, sid, nid = api_with_data(data)
    t0 = time.process_time()
    r = api.compress_options(sid, nid, 150)
    dt = time.process_time() - t0
    assert r["ok"] and r["options"] == []
    assert dt < 20, f"text-only evaluation took {dt:.1f}s"
    node = api._sessions[sid].document.find(nid)
    assert node.compression_no_gain is True


def test_compress_options_text_pdf_only_offers_structural_method():
    api, sid, nid = api_with_data(lines_pdf(320))  # uncompressed streams: pikepdf wins
    t0 = time.process_time()
    r = api.compress_options(sid, nid, 150)
    assert time.process_time() - t0 < 20
    assert [o["method"] for o in r["options"]] == ["pikepdf"]


# --- audit R15/R16
def _mk(content, ap_image=False, ap_content=b"q 100 0 0 100 0 0 cm /Im0 Do Q"):
    pdf = pikepdf.new()
    pdf.add_blank_page(page_size=(200, 200))
    p = pdf.pages[0]
    p.Contents = pdf.make_stream(content)
    if ap_image:
        img = pdf.make_stream(b"\x00\xff\xff\x00")
        img.Type, img.Subtype = pikepdf.Name.XObject, pikepdf.Name.Image
        img.Width = img.Height = 2
        img.ColorSpace, img.BitsPerComponent = pikepdf.Name.DeviceGray, 8
        ap = pdf.make_stream(ap_content)
        ap.Type, ap.Subtype, ap.BBox = pikepdf.Name.XObject, pikepdf.Name.Form, [0, 0, 100, 100]
        if b"/Im0" in ap_content:
            ap.Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary(Im0=img))
        ann = pdf.make_indirect(pikepdf.Dictionary(
            Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Stamp, Rect=[0, 0, 100, 100],
            AP=pikepdf.Dictionary(N=ap)))
        p.Annots = pikepdf.Array([ann])
    b = io.BytesIO()
    pdf.save(b)
    return b.getvalue()


def test_inline_and_annotation_images_are_not_text_only():
    assert is_text_only_pdf(_mk(b"BT /F1 12 Tf 10 10 Td (hi) Tj ET"))
    for sep in (b"/", b" /", b"\n/", b"<<"):
        inl = b"q 100 0 0 100 0 0 cm BI" + sep + b"W 2/H 2/CS/G/BPC 8 ID \x00\xff\xff\x00\nEI Q"
        assert not is_text_only_pdf(_mk(inl)), sep
        assert not is_text_only_pdf(_mk(b"BT ET", ap_image=True, ap_content=inl)), sep  # a stamp (audit round 80)
    assert is_text_only_pdf(_mk(b"BT ET", ap_image=True, ap_content=b"0 0 9 9 re f"))
    assert not is_text_only_pdf(_mk(b"BT ET", ap_image=True))


def test_r16_text_only_shared_stream_bomb_is_fast():
    import time
    import zlib
    raw = b"0 0 m 1 1 l S\n" * (40 * 1024 * 1024 // 14)
    pdf = pikepdf.new()
    st = pikepdf.Stream(pdf, zlib.compress(raw, 9))
    st.Filter = pikepdf.Name.FlateDecode
    st = pdf.make_indirect(st)
    for _ in range(40):
        pdf.add_blank_page()
        pdf.pages[-1].obj.Contents = st
    import io
    b = io.BytesIO()
    pdf.save(b)
    t = time.thread_time()
    assert is_text_only_pdf(b.getvalue()) is False
    assert time.thread_time() - t < 5


# --- mutation audit R20
# --------------------------------------------------------------------------- helpers
def _pdf(build, pages=1):
    pdf = pikepdf.new()
    for _ in range(pages):
        pdf.add_blank_page(page_size=(200, 200))
    build(pdf)
    buf = io.BytesIO()
    pdf.save(buf, compress_streams=False, stream_decode_level=pikepdf.StreamDecodeLevel.none)
    return buf.getvalue()


def _stream(pdf, data, **kw):
    s = pikepdf.Stream(pdf, data)
    for k, v in kw.items():
        s["/" + k] = v
    return s


def _content(pdf, data: bytes, compress=True):
    s = pikepdf.Stream(pdf, b"")
    if compress:
        s.write(zlib.compress(data), filter=pikepdf.Name.FlateDecode)
    else:
        s.write(data)
    return s


# --------------------------------------------------------------------------- baseline control
def test_control_plain_text_pdf_is_text_only():
    def b(pdf):
        pdf.pages[0].Contents = _content(pdf, b"BT /F1 12 Tf (hi) Tj ET")
    assert is_text_only_pdf(_pdf(b)) is True


# --------------------------------------------------------------------------- E01
def test_e01_a_heavy_page_is_not_text_only_even_without_images():
    def b(pdf):                                # ~30 KB of uncompressed vector ops on ONE page
        pdf.pages[0].Contents = _content(pdf, random.Random(7).randbytes(40_000).replace(b"B", b"b"), compress=False)
    data = _pdf(b)
    assert len(data) > 20_000
    assert is_text_only_pdf(data) is False


# --------------------------------------------------------------------------- E02 / E15
def _shared_content_pdf(n_pages, body_len):
    def b(pdf):
        st = _content(pdf, b" " * body_len)                    # one stream, flate-tiny on disk
        for p in pdf.pages:
            p.Contents = st
    return _pdf(b, pages=n_pages)


def test_e15_a_content_stream_shared_by_many_pages_is_scanned_once():
    data = _shared_content_pdf(40, 2_000_000)                  # 40 x 2 MB would exceed the 64 MB total
    assert len(data) / 40 < 20_000
    assert is_text_only_pdf(data) is True


def test_e02_total_inflated_bytes_are_capped_per_document():
    def b(pdf):
        for p in pdf.pages:                                    # 18 pages x 3.9 MB = 70 MB, each stream < 4 MB cap
            p.Contents = _content(pdf, b" " * 3_900_000)
    data = _pdf(b, pages=18)
    assert len(data) / 18 < 20_000
    assert is_text_only_pdf(data) is False


# --------------------------------------------------------------------------- E04 / E05
@pytest.mark.parametrize("key", ["/Pattern", "/Shading"])
def test_e04_e05_pattern_or_shading_resources_are_never_text_only(key):
    def b(pdf):
        pdf.pages[0].Resources = pikepdf.Dictionary({key: pikepdf.Dictionary()})
        pdf.pages[0].Contents = _content(pdf, b"q Q")
    assert is_text_only_pdf(_pdf(b)) is False


# --------------------------------------------------------------------------- E07 / E08
def _form(pdf, body: bytes, resources=None):
    f = _stream(pdf, body, Type=pikepdf.Name.XObject, Subtype=pikepdf.Name.Form,
                BBox=[0, 0, 10, 10])
    if resources is not None:
        f["/Resources"] = resources
    return f


def test_e07_inline_image_inside_a_form_xobject_is_detected():
    def b(pdf):
        f = _form(pdf, b"q 5 0 0 5 0 0 cm BI /W 1 /H 1 /BPC 8 /CS /G ID \x80 EI Q")
        pdf.pages[0].Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary(F0=f))
        pdf.pages[0].Contents = _content(pdf, b"/F0 Do")
    assert is_text_only_pdf(_pdf(b)) is False


def test_e08_deeply_nested_forms_are_doubt_not_text_only():
    def b(pdf):
        inner = _form(pdf, b"q Q")
        for _ in range(12):                                    # 12 levels > the depth guard (8)
            inner = _form(pdf, b"/N Do", pikepdf.Dictionary(XObject=pikepdf.Dictionary(N=inner)))
        pdf.pages[0].Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary(F0=inner))
        pdf.pages[0].Contents = _content(pdf, b"/F0 Do")
    assert is_text_only_pdf(_pdf(b)) is False


# --------------------------------------------------------------------------- E09 / E10
def _annot_pdf(ap):
    def b(pdf):
        a = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Stamp,
                                                 Rect=[0, 0, 10, 10], AP=ap(pdf)))
        pdf.pages[0].Annots = pikepdf.Array([a])
        pdf.pages[0].Contents = _content(pdf, b"q Q")
    return _pdf(b)


def test_e09_annotation_with_image_appearance_is_not_text_only():
    def ap(pdf):
        img = _stream(pdf, b"\x00", Type=pikepdf.Name.XObject, Subtype=pikepdf.Name.Image, Width=1, Height=1,
                      ColorSpace=pikepdf.Name.DeviceGray, BitsPerComponent=8)
        n = _form(pdf, b"/I Do", pikepdf.Dictionary(XObject=pikepdf.Dictionary(I=img)))
        return pikepdf.Dictionary(N=n)
    assert is_text_only_pdf(_annot_pdf(ap)) is False


def test_e10_annotation_appearance_too_wide_to_inspect_is_doubt():
    def ap(pdf):
        d = pikepdf.Dictionary()
        shared = _form(pdf, b"q Q")                            # one stream: keeps the file small
        for i in range(300):                                   # > the 256-step inspection budget
            d[f"/S{i}"] = shared
        return pikepdf.Dictionary(N=d)
    assert is_text_only_pdf(_annot_pdf(ap)) is False


def test_e10_control_small_plain_appearance_stays_text_only():
    def ap(pdf):
        return pikepdf.Dictionary(N=_form(pdf, b"BT (x) Tj ET"))
    assert is_text_only_pdf(_annot_pdf(ap)) is True


# --------------------------------------------------------------------------- E11
def test_e11_chained_filters_with_a_big_raw_stream_are_not_inflated_blindly():
    raw = os.urandom(700_000)                                  # incompressible: raw stays > cap//8
    once = zlib.compress(raw)
    twice = zlib.compress(once)

    def b(pdf):
        st = _stream(pdf, twice, Filter=pikepdf.Array([pikepdf.Name.FlateDecode, pikepdf.Name.FlateDecode]))
        for p in pdf.pages:
            p.Contents = st                                    # shared: 40 pages keep bytes/page < 20 KB
    data = _pdf(b, pages=40)
    assert len(data) / 40 < 20_000
    assert is_text_only_pdf(data) is False
