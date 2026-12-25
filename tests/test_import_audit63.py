# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit round 63: HTML pages and mails that came out different from what their reader saw."""

import base64
import io
import re

import pytest
from PIL import Image

pytest.importorskip("xhtml2pdf")

from pypdf import PdfReader  # noqa: E402

from services.render import render_page  # noqa: E402
from universal_importer.converters import html_to_pdf  # noqa: E402
from universal_importer.html_styles import media_applies, printed_styles  # noqa: E402

TABLE = ('<table><tr><th>Datum</th><th class="steuer">USt</th></tr>'
         '<tr><td>1.2.2026</td><td class="steuer">19 %</td></tr></table>')


def _page(html):
    result = html_to_pdf(html)
    data = result.data.getvalue()
    reader = PdfReader(io.BytesIO(data))
    image = Image.open(io.BytesIO(render_page(data, 0, 72))).convert("RGB")
    return result, "\n".join(p.extract_text() for p in reader.pages), image, len(reader.pages)


def _share(image, wanted) -> float:
    pixels = image.width * image.height
    return sum(n for n, colour in image.getcolors(pixels) if wanted(*colour)) / pixels


def _picture():
    out = io.BytesIO()
    Image.new("RGB", (400, 120), (0, 90, 160)).save(out, "PNG")
    return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode()


@pytest.mark.parametrize("query, applies", [
    ("(max-width:767.98px)", False), ("(max-width: 600px), print", True), ("all and (max-width:40em)", False),
    ("(min-width:768px)", True), ("(min-width:600px) and (max-width:900px)", False), ("(width<=600px)", False),
    ("(400px <= width <= 2000px)", True), ("(max-device-width:480px)", False), ("(orientation:landscape)", False),
    ("(prefers-color-scheme:dark)", False), ("(prefers-color-scheme: light)", True), ("print", True),
    ("screen", False), ("not print", False), ("not screen", True), ("not all and (max-width:600px)", True),
    ("", True), ("(color)", True), ("(hover: hover)", True), ("only print and (min-width: 10cm)", True),
])
def test_media_queries_are_judged_for_the_printed_page(query, applies):
    assert media_applies(query) is applies


def test_only_the_blocks_that_do_not_apply_go():
    sheet = ("<style>a{color:red}@media (max-width:9px){b{c:d}@media print{e{f:g}}}/* } */h{i:j}"
             "@media print{k{l:m}}n{o:p}</style>")
    assert printed_styles(sheet) == "<style>a{color:red}h{i:j}@media all {k{l:m}}n{o:p}</style>"


def test_what_only_a_phone_hides_is_printed():
    _r, text, _i, _n = _page("<style>@media (max-width:767.98px){.steuer{display:none}}</style>" + TABLE)
    assert "USt" in text and "19 %" in text


def test_the_dark_view_is_not_printed():
    _r, text, image, _n = _page("<style>@media (prefers-color-scheme:dark){body{background:#111;color:#fff}}</style>"
                                "<body>" + TABLE + "</body>")
    assert "19 %" in text and _share(image, lambda r, g, b: r > 240) > 0.9


@pytest.mark.parametrize("colour", ["rgb(0 0 0 / 5%)", "rgb(0 0 0 / 0.05)", "rgba(0 0 0 / 5%)"])
def test_a_colour_in_the_new_notation_keeps_its_transparency(colour):
    _r, _t, image, _n = _page(f'<div style="background:{colour};padding:60px">Summe</div>')
    assert _share(image, lambda r, g, b: r < 100) < 0.01 < _share(image, lambda r, g, b: 200 < r < 250)


@pytest.mark.parametrize("source, warned", [("https://x.example/logo.png", False), ("Rechnung-Dateien/logo.png", True)])
def test_a_picture_that_is_not_loaded_is_no_red_block(source, warned):
    result, text, image, pages = _page(f'<p>Oben</p><img src="{source}" width="600"><p>Unten</p>' * 2)
    assert _share(image, lambda r, g, b: r > 200 and g < 100) == 0
    assert pages == 1 and text.count("Unten") == 2
    assert bool(result.warning) is warned


@pytest.mark.parametrize("side", ["left", "right"])
def test_an_aligned_picture_sized_in_percent_keeps_the_layout(side):
    result, _t, image, _n = _page(f'<p><img align="{side}" src="{_picture()}" style="width:100%;max-width:200px">Firma</p>')
    assert result.warning is None and _share(image, lambda r, g, b: b > 140 and r < 60) > 0.03


def test_a_picture_the_page_hides_stays_hidden():
    _r, _t, image, _n = _page(f'<p>Oben</p><img src="{_picture()}" style="width:0;height:0"><p>Unten</p>')
    assert _share(image, lambda r, g, b: b > 140 and r < 60) == 0


@pytest.mark.parametrize("width", ['width="1%" nowrap', 'style="width:1%"'])
def test_a_column_as_narrow_as_its_content_is_not_one_letter_wide(width):
    _r, text, _i, _n = _page(f'<table width="100%"><tr><td {width}>Rechnungsdatum</td><td>01.02.2026</td></tr></table>')
    assert "Rechnungsdatum" in text


@pytest.mark.parametrize("link", ['onclick="if(a>b)x()" href="#"', 'href=" #"', 'href="&#35;x"'])
def test_a_dead_link_in_another_spelling_keeps_the_layout(link):
    assert html_to_pdf(f'<a style="display:inline-block" {link}>Drucken</a><p>Rechnung</p>').warning is None


def _words(html):
    """Left edge of each word on the first page, in points."""
    import pypdfium2
    from belegtool_compress import raster
    data = html_to_pdf(html).data.getvalue()
    with raster._pdfium_call(False), pypdfium2.PdfDocument(data) as doc:
        text = doc[0].get_textpage()
        words = re.findall(r"[A-ZÄÖÜ][a-zäöüß]+", text.get_text_range())
        return {word: text.get_charbox(text.search(word).get_next()[0])[0] for word in words}


def test_a_margin_of_a_few_percent_stays_narrow():
    """Audit round 64: such a column took a third of the page, twice nested most of it."""
    def framed(inner):
        return (f'<table width="100%" cellpadding="0"><tr><td width="3%">&nbsp;</td><td>{inner}</td>'
                '<td width="3%">&nbsp;</td></tr></table>')
    edge = _words("<p>Rand</p>")["Rand"]
    assert _words(framed(framed("Inhalt")))["Inhalt"] < edge + 60


@pytest.mark.parametrize("widths", [("3%", None, "10%", "20%"), ("2%", "50%", "50%"), ("3%", "60%", "47%"),
                                    ("1%", "50%", "50%"), ("1%", None, None)])
def test_a_narrow_column_is_as_wide_as_its_longest_word_needs(widths):
    names = ("Position", "Artikel", "Menge", "Preis")
    cells = "".join(f'<td{f" width={w}" if w else ""}>{name}</td>' for w, name in zip(widths, names))
    found = _words(f'<table width="100%"><tr>{cells}</tr></table>')
    assert 25 < found["Artikel"] - found["Position"] < 40


@pytest.mark.parametrize("source", ["", "#", "about:blank", "blob:https://x.example/1"])
def test_no_notice_for_a_picture_that_names_no_file(source):
    assert html_to_pdf(f'<p>Oben</p><img src="{source}" width="20">').warning is None


def test_columns_a_newsletter_puts_side_by_side_stand_below_each_other_when_they_do_not_fit():
    """Audit round 64: the usual two columns of an MJML newsletter left the page."""
    column = '<div class="half" style="display:inline-block;width:100%;vertical-align:top"><p>{}</p></div>'
    html = ("<style>@media only screen and (min-width:480px){.half{width:50%!important}}</style><table><tr><td>"
            + column.format("Linke Spalte mit Text") + column.format("Rechte Spalte mit Text") + "</td></tr></table>")
    result, text, _i, _n = _page(html)
    assert result.warning is None and "Linke Spalte" in text and "Rechte Spalte" in text
