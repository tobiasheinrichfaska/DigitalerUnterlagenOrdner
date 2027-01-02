# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Images become one A4 page: orientation, transparency, bit depth, pixel cap, and no needless loss of quality."""
import io

import pikepdf
import pypdfium2 as pdfium
import pytest
from PIL import Image, ImageDraw

from helpers import pdfium_locked
from services.render import render_pdf_to_images
from universal_importer import converters, converters as C, UniversalImporter
from universal_importer.converters import standard_image


# --- audit m3 (Y-1 ... Y-5)
def test_y3_16bit_grey_png_not_blown_out(tmp_path):
    img = Image.new("I;16", (64, 64), 32768)  # mid grey
    p = tmp_path / "g.png"
    img.save(p)
    conv = converters.standard_image(str(p))
    from belegtool_compress import raster
    doc = raster.open_pdf(conv.data.getvalue())
    try:
        px = doc.render(0, 72, False).convert("L").getpixel((297, 420))  # page centre (A4, image centred)
    finally:
        doc.close()
    assert 100 < px < 160


# --- Y-1 / Y-2: image import -> A4 page, lossless stays lossless ---------------
def _page_info(conv):
    import pikepdf
    with pikepdf.open(io.BytesIO(conv.data.getvalue())) as pdf:
        pg = pdf.pages[0]
        box = [float(x) for x in pg.MediaBox]
        im = next(iter(pg.Resources.XObject.values()))
        return box[2] - box[0], box[3] - box[1], str(im.get("/Filter")), len(pdf.pages)


def test_y1_portrait_300dpi_scan_is_a4(tmp_path):
    p = tmp_path / "s.png"
    Image.new("RGB", (2480, 3508), "white").save(p, dpi=(300, 300))
    w, h, _, n = _page_info(converters.standard_image(str(p)))
    assert n == 1 and abs(w - 595.28) < 0.1 and abs(h - 841.89) < 0.1


def test_y1_landscape_photo_is_landscape_a4_and_fits_centred(tmp_path):
    p = tmp_path / "f.jpg"
    Image.new("RGB", (4000, 3000), "red").save(p)
    conv = converters.standard_image(str(p))
    w, h, _, _ = _page_info(conv)
    assert abs(w - 841.89) < 0.1 and abs(h - 595.28) < 0.1
    from belegtool_compress import raster
    doc = raster.open_pdf(conv.data.getvalue())
    try:
        im = doc.render(0, 72, False).convert("RGB")
    finally:
        doc.close()
    # 4:3 image on 1.414:1 page -> full height, white side margins, red centre
    assert im.getpixel((2, 300)) == (255, 255, 255)
    assert im.getpixel((420, 300))[0] > 200 and im.getpixel((420, 300))[1] < 50


def test_y1_tiny_image_scaled_up_without_distortion(tmp_path):
    p = tmp_path / "t.png"
    Image.new("RGB", (100, 50), "blue").save(p)
    w, h, _, _ = _page_info(converters.standard_image(str(p)))
    assert abs(w - 841.89) < 0.1 and abs(h - 595.28) < 0.1


def test_y2_png_stays_lossless(tmp_path):
    import random
    random.seed(1)
    src = Image.new("RGB", (64, 64))
    src.putdata([(random.randrange(256), random.randrange(256), random.randrange(256)) for _ in range(64 * 64)])
    p = tmp_path / "n.png"
    src.save(p)
    conv = converters.standard_image(str(p))
    assert "DCT" not in _page_info(conv)[2]
    import pikepdf
    with pikepdf.open(io.BytesIO(conv.data.getvalue())) as pdf:
        im = pikepdf.PdfImage(next(iter(pdf.pages[0].Resources.XObject.values()))).as_pil_image().convert("RGB")
    assert im.tobytes() == src.convert("RGB").tobytes() and im.size == src.size


def test_y2_jpeg_embedded_without_reencoding(tmp_path):
    p = tmp_path / "j.jpg"
    Image.new("RGB", (300, 200), (10, 200, 30)).save(p, quality=90)
    conv = converters.standard_image(str(p))
    assert "DCT" in _page_info(conv)[2]
    assert p.read_bytes() in conv.data.getvalue()


def test_y2_alpha_png_over_white_lossless(tmp_path):
    p = tmp_path / "a.png"
    Image.new("RGBA", (20, 20), (0, 0, 0, 0)).save(p)
    conv = converters.standard_image(str(p))
    assert "DCT" not in _page_info(conv)[2]


# --- audit v3 (F)
def _page_size(conv):
    with pikepdf.open(io.BytesIO(conv.data.getvalue())) as pdf:
        box = [float(x) for x in pdf.pages[0].MediaBox]
        return box[2] - box[0], box[3] - box[1]


def test_f1_exif_orientation_applied(tmp_path):
    img = Image.new("RGB", (200, 100), (200, 10, 10))
    exif = Image.Exif()
    exif[0x0112] = 6
    p = tmp_path / "o.jpg"
    img.save(p, exif=exif)
    w, h = _page_size(converters.standard_image(str(p)))
    assert h > w


def test_f2_transparent_png_is_white(tmp_path):
    p = tmp_path / "t.png"
    Image.new("RGBA", (20, 20), (0, 0, 0, 0)).save(p)
    conv = converters.standard_image(str(p))
    from belegtool_compress import raster
    doc = raster.open_pdf(conv.data.getvalue())
    try:
        px = doc.render(0, 72, False).convert("RGB").getpixel((2, 2))
    finally:
        doc.close()
    assert min(px) > 240


# --- audit R3
@pdfium_locked
def _first_page(pdf_bytes):
    doc = pdfium.PdfDocument(pdf_bytes)
    page = doc[0]
    w, h = page.get_size()
    img = page.render(scale=1).to_pil().convert("RGB")
    return (w, h), img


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


@pytest.mark.parametrize("ext,fmt", [(".gif", "GIF"), (".jfif", "JPEG")])
def test_gif_jfif_extensions(tmp_path, ext, fmt):
    p = tmp_path / f"a{ext}"
    Image.new("RGB", (20, 20), "red").save(p, format=fmt)
    assert UniversalImporter.convert(str(p)).data.getvalue().startswith(b"%PDF")
    assert ext in UniversalImporter.get_supported_extensions()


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


@pytest.mark.parametrize("clear", [0, 40000])
def test_the_transparent_value_of_16_bit_grey_becomes_white(clear):
    """Audit round 80: it kept the grey stored under it, usually black."""
    img = Image.new("I;16", (3, 1), clear)
    img.putpixel((1, 0), 200 * 256)
    img.putpixel((2, 0), clear + 1)  # the same 8-bit grey, but not transparent
    data = io.BytesIO()
    img.save(data, "PNG", transparency=clear)
    shown = converters._to_rgb(Image.open(data))
    assert [shown.getpixel((x, 0))[0] for x in range(3)] == [255, 200, clear // 256]


@pytest.mark.parametrize("mode", ["L", "I;16", "RGBA", "CMYK", "P", "RGB", "1"])
@pytest.mark.parametrize("orientation", [3, 6, 8])
def test_a_turned_tiff_shows_its_picture(tmp_path, mode, orientation):
    """Audit round 82: Pillow maps an uncompressed file it gets by name, with width and height already exchanged."""
    upright = Image.new("L", (60, 90), 255)
    upright.paste(0, (0, 0, 20, 45))
    back = {3: Image.Transpose.ROTATE_180, 6: Image.Transpose.ROTATE_90, 8: Image.Transpose.ROTATE_270}[orientation]
    stored = upright.transpose(back)
    stored = Image.frombytes(mode, stored.size, b"".join(bytes((0, v)) for v in stored.tobytes())) if mode == "I;16" \
        else stored.convert("RGB").convert(mode)
    path = tmp_path / "scan.tif"
    stored.save(path, tiffinfo={274: orientation})
    _, page = _first_page(standard_image(str(path)).data.getvalue())
    w, h = page.size
    assert w < h
    dark = [[page.convert("L").getpixel((int(w * x), int(h * y))) < 128 for x in (.1, .25, .5, .9)] for y in (.1, .4, .6, .9)]
    assert dark == [[True, True, False, False]] * 2 + [[False] * 4] * 2


def test_16_bit_grey_in_which_zero_is_white_is_no_negative(tmp_path):
    """Audit round 82: Pillow turns such values round for 1 and 8 bit only."""
    path = tmp_path / "scan.tif"
    Image.new("I;16", (8, 8), 60000).save(path, tiffinfo={262: 0})
    with Image.open(path) as saved:
        assert saved.tag_v2[262] == 0
    _, page = _first_page(standard_image(str(path)).data.getvalue())
    assert page.getpixel((page.width // 2, page.height // 2))[0] == pytest.approx(255 - 60000 // 256, abs=2)


def _raw_tiff(path, order, tags, strips):
    """An uncompressed TIFF as no writer of Pillow makes it; ``tags`` of type SHORT."""
    mark, number = {"<": (b"II*\0", "little"), ">": (b"MM\0*", "big")}[order]
    tags = {256: [4], 257: [4], 259: [1], 278: [4], **tags, 273: [0] * len(strips), 279: [len(s) for s in strips]}
    start = 8 + 2 + 12 * len(tags) + 4
    body = sum(2 * len(v) for v in tags.values() if len(v) > 2)
    at = start + body
    for i, strip in enumerate(strips):
        tags[273][i], at = at, at + len(strip)
    entries = values = b""
    for tag in sorted(tags):
        raw = b"".join(v.to_bytes(2, number) for v in tags[tag])
        if len(raw) > 4:
            raw, values = (start + len(values)).to_bytes(4, number), values + raw
        entries += tag.to_bytes(2, number) + (3).to_bytes(2, number) + len(tags[tag]).to_bytes(4, number) + raw.ljust(4, b"\0")
    path.write_bytes(mark + (8).to_bytes(4, number) + len(tags).to_bytes(2, number) + entries + bytes(4) + values + b"".join(strips))
    return str(path)


@pytest.mark.parametrize("order", "<>")
def test_16_bit_colours_in_planes_of_their_own(tmp_path, order):
    """Audit round 95: Pillow reads them as 8 bit; the picture came striped and shifted, without a word."""
    planes = [b"".join(v.to_bytes(2, {"<": "little", ">": "big"}[order]) for v in [left, left, right, right] * 4)
              for left, right in ((0xC810, 0x0A20), (0x3220, 0x6430), (0x0030, 0xFA40))]
    path = _raw_tiff(tmp_path / "scan.tif", order, {258: [16] * 3, 262: [2], 277: [3], 284: [2]}, planes)
    with Image.open(path) as img:
        shown = converters._to_rgb(img)
    assert [shown.getpixel((x, y)) for y in (0, 3) for x in (0, 3)] == [(200, 50, 0), (10, 100, 250)] * 2


def test_the_transparency_in_a_16_bit_plane_of_its_own(tmp_path):
    """Audit round 96: the plane that says how much shows through was still read as 8 bit."""
    planes = [b"".join(v.to_bytes(2, "little") for v in row * 4)
              for row in ([0xC8C8] * 4, [0x3232] * 4, [0] * 4, [0xFF00, 0xFF00, 0x0010, 0x0010])]
    path = _raw_tiff(tmp_path / "scan.tif", "<", {258: [16] * 4, 262: [2], 277: [4], 284: [2], 338: [2]}, planes)
    with Image.open(path) as img:
        shown = converters._to_rgb(img)
    assert [shown.getpixel((x, 3)) for x in range(4)] == [(200, 50, 0)] * 2 + [(255, 255, 255)] * 2


def test_16_bit_cmyk_in_planes_is_refused_not_shown_wrong(tmp_path):
    path = _raw_tiff(tmp_path / "scan.tif", "<", {258: [16] * 4, 262: [5], 277: [4], 284: [2]}, [bytes(32)] * 4)
    with pytest.raises(ValueError, match="beschädigte oder ungültige Datei"):
        standard_image(path)


def test_grey_with_premultiplied_transparency_is_imported(tmp_path):
    """Audit round 95: refused with an English message about modes."""
    path = _raw_tiff(tmp_path / "scan.tif", "<", {258: [8, 8], 262: [1], 277: [2], 338: [1]}, [bytes((60, 255, 0, 0)) * 8])
    with Image.open(path) as img:
        assert img.mode == "La"
        shown = converters._to_rgb(img)
    assert [shown.getpixel((x, 0))[0] for x in (0, 1)] == [60, 255]


# --- security audit R20
# S-2 ------------------------------------------------------------------------
def test_s2_image_pixel_cap_checked_before_decode(tmp_path, monkeypatch):
    from universal_importer import converters
    f = tmp_path / "big.png"
    Image.new("RGB", (200, 100)).save(f)
    monkeypatch.setattr(converters, "MAX_IMAGE_PIXELS", 10_000)

    def boom(self, *a, **k):
        raise AssertionError("decoded")
    monkeypatch.setattr(Image.Image, "load", boom)
    with pytest.raises(ValueError, match="Bild zu groß"):
        converters.standard_image(str(f))


def test_s2_normal_image_still_imports(tmp_path):
    from universal_importer import converters
    f = tmp_path / "ok.png"
    Image.new("RGB", (200, 100)).save(f)
    assert converters.standard_image(str(f)).data.getvalue().startswith(b"%PDF")


# --- mutation audit R20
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


# --- audit round 37
# --- fax: different resolution across and down --------------------------------------
def _drawn_size(path):
    with pikepdf.open(C.standard_image(str(path)).data) as pdf:
        page = pdf.pages[0]
        matrix = next(op.operands for op in pikepdf.parse_content_stream(page) if str(op.operator) == "cm")
        return float(matrix[0]), float(matrix[3]), [float(v) for v in page.MediaBox]


def test_a_fax_page_keeps_its_shape(tmp_path):
    path = tmp_path / "fax.tif"
    Image.new("1", (1728, 1078), 1).save(path, dpi=(204, 98))
    w, h, box = _drawn_size(path)
    assert box[3] > box[2]
    assert w / h == pytest.approx((1728 / 204) / (1078 / 98), rel=0.01)


@pytest.mark.parametrize("dpi", [None, (96, 96), (0, 72)])
def test_an_ordinary_image_keeps_its_pixel_shape(tmp_path, dpi):
    path = tmp_path / "bild.tif"
    Image.new("RGB", (400, 200)).save(path, **({"dpi": dpi} if dpi else {}))
    w, h, _box = _drawn_size(path)
    assert w / h == pytest.approx(2, rel=0.01)


def test_the_resolution_turns_with_the_exif_orientation(tmp_path):
    path = tmp_path / "gedreht.jpg"
    exif = Image.Exif()
    exif[0x0112] = 6
    Image.new("RGB", (400, 200)).save(path, dpi=(200, 100), exif=exif)
    w, h, _box = _drawn_size(path)  # shown as 200 x 400 pixels at 100 x 200 dpi
    assert w / h == pytest.approx(1, rel=0.01)


# --- audit round 54
@pytest.mark.parametrize("mode, clear, ink", [("RGB", (0, 0, 0), (1, 1, 1)), ("L", 0, 1), ("1", 0, 1)])
def test_a_picture_with_one_transparent_colour_gets_a_white_ground(tmp_path, mode, clear, ink):
    img = Image.new(mode, (600, 300), clear)
    ImageDraw.Draw(img).line((50, 200, 550, 100), fill=ink, width=20)
    path = tmp_path / "unterschrift.png"
    img.save(path, transparency=clear)
    page = render_pdf_to_images(standard_image(str(path)).data.getvalue(), 40)[0].convert("L")
    assert page.getpixel((page.width // 2, 5 + page.height // 3)) > 240
    if mode != "1":
        assert page.getextrema()[0] < 60  # the line itself


# --- audit round 67
_COLOURS = {(0, 0): (220, 0, 0), (1, 0): (0, 180, 0), (0, 1): (0, 0, 220), (1, 1): (230, 200, 0)}
# where a camera's orientation tag puts the raw quarter (column, row)
_SHOWN = {1: lambda c, r: (c, r), 2: lambda c, r: (1 - c, r), 3: lambda c, r: (1 - c, 1 - r),
          4: lambda c, r: (c, 1 - r), 5: lambda c, r: (r, c), 6: lambda c, r: (1 - r, c),
          7: lambda c, r: (1 - r, 1 - c), 8: lambda c, r: (r, 1 - c)}


def _quarters():
    image = Image.new("RGB", (640, 320))
    for (col, row), colour in _COLOURS.items():
        image.paste(colour, (col * 320, row * 160, col * 320 + 320, row * 160 + 160))
    return image


def _picture(pdf: bytes):
    with pikepdf.open(io.BytesIO(pdf)) as doc:
        stream = next(iter(doc.pages[0].Resources.XObject.values()))
        return str(stream.Filter), stream.read_raw_bytes()


@pytest.mark.parametrize("orientation", range(1, 9))
def test_a_photo_keeps_its_jpeg_data_and_stands_as_the_camera_says(tmp_path, orientation):
    exif = Image.Exif()
    exif[0x0112] = orientation
    path = tmp_path / "foto.jpg"
    _quarters().save(path, quality=90, exif=exif)
    pdf = standard_image(str(path)).data.getvalue()
    assert _picture(pdf) == ("/DCTDecode", path.read_bytes())
    page = render_pdf_to_images(pdf, 72)[0].convert("RGB")
    turned = orientation >= 5
    assert (page.width < page.height) == turned
    wide, high = (page.width, page.width * 2) if turned else (page.width, page.width / 2)
    if high > page.height:
        wide, high = page.height * wide / high, page.height
    left, top = (page.width - wide) / 2, (page.height - high) / 2
    for quarter, colour in _COLOURS.items():
        col, row = _SHOWN[orientation](*quarter)
        seen = page.getpixel((int(left + wide * (0.25 + col / 2)), int(top + high * (0.25 + row / 2))))
        assert max(abs(a - b) for a, b in zip(seen, colour)) < 25, (quarter, seen)


def test_a_photo_with_a_second_picture_inside_keeps_the_first_as_it_is(tmp_path):
    """Phones write such files (MPO) under the name .jpg."""
    path = tmp_path / "foto.jpg"
    _quarters().save(path, format="MPO", save_all=True, append_images=[Image.new("RGB", (640, 320))], quality=90)
    with Image.open(path) as check:
        assert check.format == "MPO"
    kind, raw = _picture(standard_image(str(path)).data.getvalue())
    assert kind == "/DCTDecode" and path.read_bytes().startswith(raw) and len(raw) < path.stat().st_size
    with Image.open(io.BytesIO(raw)) as first:
        assert first.convert("RGB").getpixel((100, 50))[0] > 200


def test_such_a_photo_with_a_comment_added_later_keeps_its_lower_edge(tmp_path):
    """Audit round 68: a tool that writes metadata leaves the size named in the file as it was."""
    path = tmp_path / "foto.jpg"
    _quarters().save(path, format="MPO", save_all=True, append_images=[Image.new("RGB", (640, 320))], quality=90)
    data = path.read_bytes()
    note = b"\xff\xfe" + (6002).to_bytes(2, "big") + b"x" * 6000
    path.write_bytes(data[:2] + note + data[2:])
    with Image.open(path) as check:
        assert check.format == "MPO"
    _kind, raw = _picture(standard_image(str(path)).data.getvalue())
    with Image.open(io.BytesIO(raw)) as first:
        first.load()  # raises when cut off
        assert max(abs(a - b) for a, b in zip(first.convert("RGB").getpixel((500, 310)), _COLOURS[1, 1])) < 25


@pytest.mark.parametrize("kind", ["JPEG", "PNG", "TIFF", "GIF", "BMP"])
def test_a_picture_cut_off_while_copying_is_refused_in_german(tmp_path, kind):
    """Audit round 89: the message was Pillow's own („image file is truncated“)."""
    buffer = io.BytesIO()
    Image.effect_noise((300, 300), 90).save(buffer, kind)
    path = tmp_path / "foto.bin"
    path.write_bytes(buffer.getvalue()[:len(buffer.getvalue()) // 2])
    with pytest.raises(ValueError, match="^beschädigte oder ungültige Datei$"):
        converters.standard_image(str(path))


def test_a_disk_that_cannot_be_read_is_not_called_a_damaged_picture(tmp_path, monkeypatch):
    path = tmp_path / "foto.png"
    Image.new("RGB", (5, 5)).save(path)

    def gone(_img):
        raise OSError(5, "Input/output error")

    monkeypatch.setattr(converters, "_to_rgb", gone)
    with pytest.raises(OSError, match="Input/output error"):
        converters.standard_image(str(path))
