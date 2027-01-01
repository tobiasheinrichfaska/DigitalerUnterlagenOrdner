# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Limits of the HTML and text import: size, nesting and tag count are measured the way a browser reads the page, so hostile pages
are refused fast and ordinary mails are not."""
import base64
import io
import time

import pytest
from PIL import Image

from universal_importer import converters
from universal_importer.converters import _check_html_complexity


# --- audit u3 (IM)
def test_im2_deeply_nested_html_refused_fast():
    t = time.thread_time()
    with pytest.raises(ValueError):
        converters.html_to_pdf(b"<div>" * 3000 + b"x")
    assert time.thread_time() - t < 3


def test_im2_many_table_rows_refused_fast():
    t = time.thread_time()
    with pytest.raises(ValueError):
        converters.html_to_pdf(b"<table>" + b"<tr><td>c</td><td>d</td></tr>" * 30000 + b"</table>")
    assert time.thread_time() - t < 3


def test_im2_html_size_cap():
    with pytest.raises(ValueError):
        converters.html_to_pdf(b"a" * (3 * 1024 * 1024))


def test_im2_normal_html_still_converts():
    assert converters.html_to_pdf(b"<html><body><p>Hallo</p><table><tr><td>a</td></tr></table></body></html>").data.getvalue().startswith(b"%PDF")


# --- review round 10
N = 8000


def _refused_fast(html):
    t = time.thread_time()
    with pytest.raises(ValueError):
        converters.html_to_pdf(html)
    assert time.thread_time() - t < 3


def test_r10_1_data_prefix_does_not_swallow_markup():
    _refused_fast(("data:" + "A" * 64 + "<div>") * N)


def test_r10_1_svg_script_cdata_difference():
    _refused_fast("<svg><script>" + "<div>" * N)


@pytest.mark.parametrize("ctx", ["<svg><style>", "<textarea>", "<svg><script>"])
def test_r10_1_cdata_like_contexts(ctx):
    _refused_fast(ctx + "<div>" * 500)


@pytest.mark.parametrize("body", [
    "<img src='data:image/png;base64," + "QUJD" * 5000 + "'><p>hi</p>",
    "<p>x" * 150,
    "<ul>" + "<li>y" * 150 + "</ul>",
    "<div><blockquote>" * 60 + "</blockquote></div>" * 60,
    "<table>" + "<tr><td>a</td><td>b</td><td>c</td><td>d</td></tr>" * 1200 + "</table>",
    "<svg>" + "<path/>" * 300 + "</svg>",
])
def test_r10_1_legit_mail_still_passes(body):
    out = converters.html_to_pdf("<html><body>" + body + "</body></html>")
    assert out.data.getvalue().startswith(b"%PDF")


# --- review round 11
MANY = 500


@pytest.mark.parametrize("html", [
    "<table>" + "<tr><td>a<td>b" * MANY + "</table>",
    "<table>" + "<tr><th>a<td>b" * MANY,
    "<table><thead>" + "<tr><th>a" * MANY + "<tbody>" + "<tr><td>b" * MANY + "<tfoot><tr><td>c",
    "<table>" + "<tbody><tr><td>a" * MANY,
    "<ul>" + "<li>x" * MANY,
    "<ol>" + "<li><p>x" * MANY,
    "<dl>" + "<dt>a<dd>b" * MANY,
    "<select>" + "<option>a" * MANY,
    "<p>x" * MANY,
    "<p>x<div>y" * 100 + "<p>a<ul><li>b</ul><table></table><h1>x" * 50,
])
def test_optional_end_tags_do_not_count_as_nesting(html):
    _check_html_complexity(html)


def test_end_tag_of_ancestor_pops_everything_above():
    _check_html_complexity(("<div><table><tr><td>" + "<b>" * 100 + "</div>") * 5)
    _check_html_complexity(("<table><tr><td>a<td>b</table>") * MANY)


@pytest.mark.parametrize("html", ["<div>" * 5000, "<table><tr><td>" + "<table><tr><td>" * 300, "<ul>" + "<li><ul>" * 300])
def test_real_deep_nesting_still_refused(html):
    with pytest.raises(ValueError):
        _check_html_complexity(html)


# --- review round 9
def _ok(html):
    out = converters.html_to_pdf(html)
    assert out.data.getvalue().startswith(b"%PDF")
    return out


# --- R9-1 ---------------------------------------------------------------
def test_r9_1_inline_data_uri_does_not_count_against_html_cap():
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), (255, 0, 0)).save(buf, "PNG")
    b64 = base64.b64encode(buf.getvalue()).decode()
    big = "A" * (3 * 1024 * 1024)  # 3 MB payload, as a mail with a big inline image
    html = f'<html><body><p>Hallo</p><img src="data:image/png;base64,{b64}{big}"></body></html>'
    assert len(html) > converters._HTML_MAX_BYTES
    _ok(html)


def test_r9_1_real_markup_is_still_capped():
    with pytest.raises(ValueError, match="zu groß"):
        converters.html_to_pdf("<p>" + "a" * (converters._HTML_MAX_BYTES + 10))


# --- R9-2 ---------------------------------------------------------------
@pytest.mark.parametrize("html", [
    "".join(f"<p>Zeile {i}\n" for i in range(150)),
    "<ul>" + "".join(f"<li>Punkt {i}\n" for i in range(150)) + "</ul>",
    "<dl>" + "".join(f"<dt>a{i}<dd>b{i}" for i in range(150)) + "</dl>",
    "<table>" + "".join(f"<tr><td>{i}<td>x" for i in range(150)) + "</table>",
    "<div><blockquote>Antwort " * 60 + "</blockquote></div>" * 60,
])
def test_r9_2_implied_end_tags_are_not_nesting(html):
    t = time.thread_time()
    converters._check_html_complexity(html)
    assert time.thread_time() - t < 5


def test_r9_2_real_deep_nesting_still_refused_fast():
    for html in ("<div>" * 5000 + "x" + "</div>" * 5000, "<div>" * 50_000):
        t = time.thread_time()
        with pytest.raises(ValueError, match="tief verschachtelt"):
            converters.html_to_pdf(html)
        assert time.thread_time() - t < 3


def test_r9_2_accepted_worst_case_nesting_converts_in_bounded_time():
    t = time.thread_time()
    _ok("<div><blockquote>Antwort " * 60 + "x" + "</blockquote></div>" * 60)
    assert time.thread_time() - t < 30


# --- R9-3 ---------------------------------------------------------------
def test_r9_3_big_ordinary_table_passes_tag_cap():
    html = "<table>" + "".join(
        f"<tr><td>a{i}</td><td>b</td><td>c</td><td>d</td></tr>" for i in range(1200)) + "</table>"
    converters._check_html_complexity(html)
    t = time.thread_time()
    _ok(html)
    assert time.thread_time() - t < 30


def test_r9_3_tag_flood_still_refused():
    with pytest.raises(ValueError, match="zu komplex"):
        converters.html_to_pdf("<p>" + "<b>x</b>" * 60_000)


# --- audit R3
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


def _shown(uri):
    import base64
    return Image.open(io.BytesIO(base64.b64decode(converters.block_remote_link(uri, "").split(",", 1)[1])))


def test_a_16_bit_picture_in_a_page_is_shown():
    """Audit round 82: reportlab left it white."""
    shown = _shown("data:image/png;base64," + _png_b64((10, 10), "I;16", 40000))
    assert shown.mode == "L" and shown.getpixel((0, 0)) == 156


@pytest.mark.parametrize("fmt", ["JPEG", "PNG"])
def test_a_photo_in_a_page_stands_as_the_camera_says(fmt):
    """Audit round 82: it lay on its side."""
    import base64
    img, exif, buf = Image.new("RGB", (40, 20), "white"), Image.Exif(), io.BytesIO()
    img.paste("black", (0, 0, 10, 20))  # left as stored = top once turned
    exif[274] = 6
    img.save(buf, fmt, exif=exif)
    shown = _shown("data:image/x;base64," + base64.b64encode(buf.getvalue()).decode()).convert("L")
    assert shown.size == (20, 40) and shown.getpixel((10, 3)) < 40 and shown.getpixel((10, 30)) > 215


@pytest.mark.parametrize("uri", ["http://127.0.0.1:9/x;base64,AAAA", "file:///c:/x;base64,AAAA", "//srv/x;base64,AAAA"])
def test_an_address_that_only_looks_like_inline_data_is_blocked(uri):
    assert converters.block_remote_link(uri, "") == converters._BLOCKED_PLACEHOLDER


# ---- R3N-4 / R3N-5 (audit r4) -------------------------------------------------
def _png_b64(size, mode="1", colour=0):
    import base64
    buf = io.BytesIO()
    Image.new(mode, size, colour).save(buf, format="PNG")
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


# --- audit m3 (Y-1 ... Y-5)
def test_y5_empty_svg_data_uri_degrades():
    svg = base64.b64encode(b'<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100"/>').decode()
    conv = converters.html_to_pdf(f'<p>hi</p><img src="data:image/svg+xml;base64,{svg}">')
    assert conv.data.getvalue().startswith(b"%PDF")
