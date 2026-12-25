# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""R20 mutation audit: is_text_only_pdf / RealEngine.release_all / image->A4 branches that
survived mutation."""
import io
import os
import random
import sys
import types
import zlib

for _m in ("pythoncom", "win32com", "win32com.client"):        # Windows COM stubbed: runs anywhere
    if _m not in sys.modules:
        try:
            __import__(_m)
        except ImportError:
            sys.modules[_m] = types.ModuleType(_m)
if not hasattr(sys.modules["win32com"], "client"):
    sys.modules["win32com"].client = sys.modules["win32com.client"]

import pikepdf
import pytest
from PIL import Image

from core.engine import RealEngine, is_text_only_pdf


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


# --------------------------------------------------------------------------- E12
def test_e12_release_all_drops_persisted_variants_and_their_index():
    eng = RealEngine()
    eng._persisted[("digest", 150)] = {"jpg": b"x"}
    eng._pidx["digest"] = {150: True}
    eng._mcache[("d2", 150)] = {"jpg": b"y"}
    eng.release_all()
    assert not eng._persisted and not eng._pidx and not eng._mcache


# --------------------------------------------------------------------------- images -> A4
def _img_pdf(tmp_path, img, name, **save):
    from universal_importer.converters import _image_to_a4_pdf
    p = tmp_path / name
    img.save(p, **save)
    buf = _image_to_a4_pdf(str(p))
    return pikepdf.open(buf)


def _first_image(pdf):
    return pdf.pages[0].Resources.XObject.Im0


def test_i01_square_image_gets_a_portrait_page(tmp_path):
    pdf = _img_pdf(tmp_path, Image.new("RGB", (100, 100), (200, 10, 10)), "sq.png")
    mb = [float(v) for v in pdf.pages[0].MediaBox]
    assert mb[2] < mb[3]                                        # h >= w  ->  portrait


def test_i04_exif_rotated_jpeg_keeps_its_dct_bytes_and_is_turned_on_the_page(tmp_path):
    exif = Image.Exif()
    exif[0x0112] = 6                                            # rotate 90
    pdf = _img_pdf(tmp_path, Image.new("RGB", (60, 30), (10, 200, 10)), "rot.jpg", exif=exif)
    im = _first_image(pdf)
    assert str(im.Filter) == "/DCTDecode"                       # unpacked, a photo takes 15 times the room
    assert (int(im.Width), int(im.Height)) == (60, 30)          # as stored; turned by the page's matrix
    assert b" 0 -1 1 0 0 1 cm" in pdf.pages[0].Contents.read_bytes()


def test_i04_control_plain_jpeg_keeps_its_dct_bytes(tmp_path):
    pdf = _img_pdf(tmp_path, Image.new("RGB", (60, 30), (10, 200, 10)), "plain.jpg")
    assert str(_first_image(pdf).Filter) == "/DCTDecode"


def test_i05_cmyk_jpeg_is_converted_not_embedded_raw(tmp_path):
    pdf = _img_pdf(tmp_path, Image.new("CMYK", (40, 20), (0, 255, 255, 0)), "cmyk.jpg")
    im = _first_image(pdf)
    assert str(im.Filter) == "/FlateDecode" and str(im.ColorSpace) == "/DeviceRGB"
    assert len(im.read_bytes()) == 40 * 20 * 3


@pytest.mark.parametrize("mode,fill", [("1", 1), ("LA", (128, 255))])
def test_i06_bilevel_and_grey_alpha_images_become_8bit_grey(tmp_path, mode, fill):
    pdf = _img_pdf(tmp_path, Image.new(mode, (16, 8), fill), "g.png")
    im = _first_image(pdf)
    assert str(im.ColorSpace) == "/DeviceGray" and len(im.read_bytes()) == 16 * 8


def test_i08_lossless_images_are_actually_deflated(tmp_path):
    pdf = _img_pdf(tmp_path, Image.new("RGB", (400, 400), (3, 4, 5)), "flat.png")
    im = _first_image(pdf)
    assert len(im.read_raw_bytes()) < 400 * 400 * 3 // 20      # a flat colour must shrink >20x
