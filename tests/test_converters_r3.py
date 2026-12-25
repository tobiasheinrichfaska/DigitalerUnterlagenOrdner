# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit R3 (R3-01..R3-07): image/text/HTML converter correctness + pixel cap."""
import io

import pypdfium2 as pdfium
import pytest
from PIL import Image
from pypdf import PdfReader

from universal_importer import UniversalImporter, converters
from tests.helpers import pdfium_locked


@pdfium_locked
def _first_page(pdf_bytes):
    doc = pdfium.PdfDocument(pdf_bytes)
    page = doc[0]
    w, h = page.get_size()
    img = page.render(scale=1).to_pil().convert("RGB")
    return (w, h), img


def _text(pdf_bytes):
    return "".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(pdf_bytes)).pages)


# ---- R3-01 EXIF orientation -------------------------------------------------
@pytest.mark.parametrize("orientation,swapped", [(6, True), (8, True), (3, False)])
def test_exif_orientation_is_applied(tmp_path, orientation, swapped):
    im = Image.new("RGB", (200, 100), "white")
    ex = im.getexif()
    ex[274] = orientation
    p = tmp_path / "foto.jpg"
    im.save(p, exif=ex)
    res = UniversalImporter.convert(str(p))
    (w, h), _ = _first_page(res.data.getvalue())
    # Y-1: every image becomes an A4 page whose orientation follows the (EXIF-corrected) image
    # shape -> swapped = portrait page, otherwise landscape.
    assert (h > w) == swapped


# ---- R3-02 transparency -> white -------------------------------------------
@pytest.mark.parametrize("mode", ["RGBA", "LA", "P"])
def test_transparent_png_renders_white(tmp_path, mode):
    p = tmp_path / "t.png"
    if mode == "RGBA":
        Image.new("RGBA", (40, 40), (0, 0, 0, 0)).save(p)
    elif mode == "LA":
        Image.new("LA", (40, 40), (0, 0)).save(p)
    else:
        Image.new("P", (40, 40)).save(p, transparency=0)
    res = UniversalImporter.convert(str(p))
    _, img = _first_page(res.data.getvalue())
    assert img.getpixel((20, 20)) == (255, 255, 255)


# ---- R3-03 pixel cap --------------------------------------------------------
def test_oversized_image_refused_before_decode(tmp_path, monkeypatch):
    p = tmp_path / "big.png"
    Image.new("1", (13000, 13000)).save(p)
    from PIL import ImageFile

    def _boom(self, *a, **k):
        raise AssertionError("image was decoded despite pixel cap")

    monkeypatch.setattr(ImageFile.ImageFile, "load", _boom)
    with pytest.raises(ValueError, match="zu groß"):
        converters.standard_image(str(p))


def test_oversized_data_uri_is_blocked():
    buf = io.BytesIO()
    Image.new("1", (13000, 13000)).save(buf, format="PNG")
    import base64
    uri = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    assert converters.block_remote_link(uri, "") == converters._BLOCKED_PLACEHOLDER


def test_small_data_uri_passes():
    buf = io.BytesIO()
    Image.new("RGB", (10, 10)).save(buf, format="PNG")
    import base64
    uri = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    assert converters.block_remote_link(uri, "") == uri


# ---- R3-04 text / HTML decoding --------------------------------------------
@pytest.mark.parametrize("raw", [
    "Müller Straße €".encode("cp1252"),
    b"\xef\xbb\xbf" + "Müller Straße €".encode("utf-8"),
    "Müller Straße €".encode("utf-16"),
    "Müller Straße €".encode("utf-8"),
])
def test_text_decoding(raw):
    out = converters.txt_to_pdf(raw).data.getvalue()
    assert "Müller Straße" in _text(out)
    assert "�" not in _text(out) and "■" not in _text(out)


def test_text_tab_is_expanded():
    out = converters.txt_to_pdf(b"a\tb").data.getvalue()
    assert "■" not in _text(out) and "\t" not in _text(out)


def test_html_cp1252_and_meta_charset():
    html = '<html><head><meta charset="windows-1252"></head><body>Müller Straße</body></html>'
    out = converters.html_to_pdf(html.encode("cp1252")).data.getvalue()
    assert "Müller Straße" in _text(out)


def test_html_bom_utf8():
    out = converters.html_to_pdf(b"\xef\xbb\xbf<html><body>M\xc3\xbcller</body></html>").data.getvalue()
    assert "Müller" in _text(out)


# ---- R3-07 extensions -------------------------------------------------------
def test_htm_extension(tmp_path):
    p = tmp_path / "a.htm"
    p.write_bytes(b"<html><body>Hallo</body></html>")
    assert UniversalImporter.convert(str(p)).data.getvalue().startswith(b"%PDF")


@pytest.mark.parametrize("ext,fmt", [(".gif", "GIF"), (".jfif", "JPEG")])
def test_gif_jfif_extensions(tmp_path, ext, fmt):
    p = tmp_path / f"a{ext}"
    Image.new("RGB", (20, 20), "red").save(p, format=fmt)
    assert UniversalImporter.convert(str(p)).data.getvalue().startswith(b"%PDF")
    assert ext in UniversalImporter.get_supported_extensions()


# ---- R3N-4 / R3N-5 (audit r4) -------------------------------------------------
def _png_b64(size, mode="1"):
    import base64
    buf = io.BytesIO()
    Image.new(mode, size).save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


@pytest.mark.parametrize("prefix", [
    "data:application/octet-stream;base64,",
    "data:;base64,",
    "DATA:text/plain;charset=x;base64,",
    "data:image/png;base64,",
])
def test_r3n_4_pixel_cap_applies_to_every_data_uri_mime(prefix):
    uri = prefix + _png_b64((13000, 13000))
    assert converters.block_remote_link(uri, "") == converters._BLOCKED_PLACEHOLDER


def test_r3n_4_small_octet_stream_data_uri_and_non_image_pass():
    uri = "data:application/octet-stream;base64," + _png_b64((10, 10), "RGB")
    assert converters.block_remote_link(uri, "") == uri
    svg = "data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg'/>"
    assert converters.block_remote_link(svg, "") == svg


def test_r3n_5_16bit_grey_is_scaled_not_clipped(tmp_path):
    for value, expect in ((40000, 156), (200, 0), (65535, 255)):
        p = tmp_path / f"g{value}.png"
        Image.new("I;16", (8, 8), value).save(p)
        res = converters.standard_image(str(p))
        _, img = _first_page(res.data.getvalue())
        got = img.getpixel((img.width // 2, img.height // 2))[0]  # Y-1: image sits centred on an A4 page
        assert abs(got - expect) <= 3, (value, got)


@pytest.mark.parametrize("order", ["I;16", "I;16B"])
def test_16_bit_grey_in_either_byte_order_is_scaled(order):
    """Audit round 61: Pillow cannot scale the big-endian mode, so such a TIFF was refused."""
    img = Image.new("I;16", (1, 1), 40000)
    if order == "I;16B":
        img = Image.frombytes(order, (1, 1), (40000).to_bytes(2, "big"))
    assert converters._to_rgb(img).getpixel((0, 0)) == (156, 156, 156)
