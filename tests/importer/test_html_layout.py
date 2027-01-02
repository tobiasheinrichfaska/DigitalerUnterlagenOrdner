# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""What a reader saw of an HTML page or mail reaches the visible page: long lines, tables over pages, pictures, style sheets,
media rules; what cannot be shown is announced."""
import base64
import io
import re
import time

import pypdfium2 as pdfium
import pytest
from PIL import Image, ImageOps
from pypdf import PdfReader

from helpers import pdfium_locked, pdfium_page_texts
from pdf_support import visible_text
from services.render import render_page
from universal_importer import converters as C
from universal_importer.converters import _without_svg_pictures, html_to_pdf
from universal_importer.html_fields import without_remarks
from universal_importer.html_styles import media_applies, printed_styles


# --- audit round 37
_WORDS = [f"wort{i:03d}" for i in range(60)]
_LINE = " ".join(_WORDS)
_PARA = ("<p>Sehr geehrter Herr Muster, wir bestätigen den Eingang Ihrer Unterlagen und bitten um "
         "Ergänzung der Angaben zu den Vermietungseinkünften.</p>")


@pdfium_locked
def _capital_heights(data: bytes) -> list:
    out = []
    for page in pdfium.PdfDocument(data):
        text = page.get_textpage()
        for i in range(text.count_chars()):
            if text.get_text_range(i, 1) == "S":
                _l, bottom, _r, top = text.get_charbox(i)
                out.append(top - bottom)
    return out


# --- text beyond the right edge -------------------------------------------------
@pytest.mark.parametrize("html", [
    f'<pre class="moz-quote-pre">{_LINE}</pre>',
    f'<pre style="white-space:pre-wrap">{_LINE}</pre>',
    f'<p style="white-space:nowrap">{_LINE}</p>',
    f"<blockquote><pre>{_LINE}</pre></blockquote>",
    f'<table><tr><td style="white-space:nowrap">{_LINE}</td><td>x</td></tr></table>',
    f"<p>https://example.org/{'/'.join(_WORDS)}</p>",
    f'<p style="overflow-wrap:normal">https://example.org/{"/".join(_WORDS)}</p>',
])
def test_long_lines_stay_on_the_page(html):
    result = C.html_to_pdf(html)
    seen = visible_text(result.data.getvalue())
    assert [w for w in _WORDS if w not in seen] == []
    assert result.warning is None


def test_pre_keeps_its_line_breaks():
    text = pdfium_page_texts(C.html_to_pdf("<pre>eins\n  zwei\ndrei</pre>").data.getvalue())[0]
    assert text.split() == ["eins", "zwei", "drei"]
    assert len(text.splitlines()) == 3


def test_text_that_still_leaves_the_page_is_announced():
    assert C.html_to_pdf('<p style="margin-left:900px">Frist 1.3.</p>').warning == C._UNSEEN_NOTE


def test_text_a_mail_hides_on_purpose_is_not_announced():
    html = '<div style="position:absolute;left:-9999px">Vorschautext</div><p>Inhalt</p>'
    assert C.html_to_pdf(html).warning is None


def test_what_the_page_is_compared_with_goes_on_after_the_title_and_the_style_sheet():
    """Audit round 80: it may not end there, or half a mail could be missing without a word."""
    html = "<head><title>Mail</title><style>.no{display:none}</style></head><p>Betrag</p><p class=no>Vorschau</p><p>Ende</p>"
    assert C._html_plain_text(html, C._ShownText) == "Betrag\nEnde"


# --- a long table cell ----------------------------------------------------------
@pytest.mark.parametrize("frame", [
    "<table><tr><td>{}</td></tr></table>",
    "<table><tr><td>Kopf</td></tr><tr><td>{}</td></tr><tr><td>Fuß</td></tr></table>",
    '<table><tr><td width="100">Menü</td><td>{}</td></tr></table>',
])
def test_a_long_table_cell_goes_on_over_pages_in_the_same_size(frame):
    long, short = (C.html_to_pdf(frame.format(_PARA * n)).data.getvalue() for n in (120, 1))
    assert visible_text(long).count("Vermietungseinkünften") == 120
    assert min(_capital_heights(long)) == pytest.approx(min(_capital_heights(short)), abs=0.1)
    assert len(pdfium_page_texts(long)) > 2


@pytest.mark.parametrize("html", [
    '<p>Anfang</p><table><tr><td><p>Rechnung</p><p style="page-break-before:always">Seite</p>'
    "<p>Summe</p></td></tr></table><p>Ende</p>",
    "<style>.pb{page-break-after:always}</style><p>Anfang</p><table><tr><td><table><tr><td><p>Rechnung</p>"
    '<div class="pb">Seite</div><p>Summe</p></td></tr></table></td></tr></table><p>Ende</p>',
    '<p>Anfang</p><table><tr><td><div style="border:1px solid"><p>Rechnung</p>'
    '<p style="page-break-before:right">Seite</p><p>Summe</p></div></td></tr></table><p>Ende</p>',
    '<p>Anfang</p><div style="border:1px solid"><p>Rechnung</p>'
    '<p style="page-break-before:always">Seite</p><p>Summe</p></div><p>Ende</p>',
    '<p>Anfang</p><p>Rechnung</p><p style="page-break-before:always">Seite</p><p>Summe</p><p>Ende</p>',
    # beside a table in the cell (audit round 101: with the rowspan all of it was gone without a word)
    '<p>Anfang</p><table><tr><td rowspan="2"><table><tr><td>Rechnung</td></tr></table>'
    '<div style="page-break-after:always"></div><table><tr><td>Seite</td></tr></table></td><td>Summe</td></tr>'
    "<tr><td></td></tr></table><p>Ende</p>",
    '<p>Anfang</p><table><tr><td><table><tr><td>Rechnung</td></tr></table><h2 style="page-break-before:always">'
    "Seite</h2><table><tr><td>Summe</td></tr></table></td></tr></table><p>Ende</p>",
])
def test_a_page_break_never_removes_text(html):
    result = C.html_to_pdf(html)
    assert visible_text(result.data.getvalue()) == "AnfangRechnungSeiteSummeEnde"
    assert result.warning is None


def test_text_shrunk_to_nothing_is_announced(monkeypatch):
    """Audit round 101: letters without any height were taken for spaces. Text of size 0 is hidden on purpose."""
    monkeypatch.setattr(C.pisa_tables, "PmlFlowingCell", C.PmlFlowingCell)  # the way the table was lost
    amounts = "".join(f"<tr><td>Posten {i}</td><td>1.234,{i}</td></tr>" for i in range(10, 13))
    result = C.html_to_pdf("<p>Sehr geehrte Damen und Herren, wir berechnen wie folgt</p>" * 9 +
                           f'<table><tr><td rowspan="2"><table>{amounts}</table><div style="page-break-after:always">'
                           "</div><table><tr><td>Summe</td></tr></table></td><td>x</td></tr><tr><td>y</td></tr></table>")
    assert result.warning
    hidden = C.html_to_pdf('<div style="font-size:0">Vorschau auf die Mail</div><p>Rechnung</p>')
    assert hidden.warning is None


@pytest.mark.parametrize("html", [
    '<h1 style="opacity:.85">Rechnung</h1><p>Summe</p>',
    '<div style="opacity:.8"><p>Rechnung</p><div style="opacity:.5"><h2>Nr. 7</h2></div><h3>Summe</h3></div>',
    '<div style="position:absolute;z-index:-1;top:200px"><h2>Entwurf</h2></div><p>Rechnung</p>',
])
def test_a_faded_heading_keeps_the_layout(html):
    """Audit round 101: reportlab sets no bookmark in a form, the page came as plain text."""
    assert C.html_to_pdf(html).warning is None


def test_a_picture_gives_way_to_the_words_beside_it():
    """Audit round 101: beside a picture as wide as the page a letterhead stood one letter a line."""
    result = C.html_to_pdf('<table width="100%"><tr><td>Musterfirma GmbH, Musterstr. 12, 89073 Ulm</td>'
                           f'<td width="100%"><img src="{_screenshot(1400, 200)}" width="700"></td></tr></table>')
    assert result.warning is None
    assert "Musterfirma" in pdfium_page_texts(result.data.getvalue())[0]
    # a table does not give way like a picture: its amount was broken
    result = C.html_to_pdf('<table width="100%"><tr><td>Musterfirma GmbH</td><td width="30%"><table><tr>'
                           f'<td><img src="{_screenshot(300, 60)}" width="300"></td><td>Telekommunikation</td>'
                           "<td>1.234,56 EUR</td></tr></table></td></tr></table>")
    assert "1.234,56 EUR" in pdfium_page_texts(result.data.getvalue())[0]


def _screenshot(width=1170, height=2532):
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), "navy").save(buffer, "PNG")
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode()


def test_a_tall_picture_does_not_shrink_the_text_around_it():
    html = f'<table><tr><td>{_PARA * 20}<img src="{_screenshot()}">{_PARA * 20}</td></tr></table>'
    result = C.html_to_pdf(html)
    normal = min(_capital_heights(C.html_to_pdf(_PARA).data.getvalue()))
    assert min(_capital_heights(result.data.getvalue())) == pytest.approx(normal, abs=0.1)
    assert result.warning is None


def test_text_shrunk_until_nobody_can_read_it_is_announced():
    cell = f'<table><tr><td rowspan="2">Logo</td><td>{_PARA * 200}</td></tr><tr><td>b</td></tr></table>'
    assert C.html_to_pdf(cell).warning == C._UNSEEN_NOTE
    assert C.html_to_pdf('<p>Text</p><p style="font-size:2px">vom Absender so klein</p>').warning is None


def test_most_of_the_text_missing_is_announced(monkeypatch):
    monkeypatch.setattr(C, "_cell_content", lambda content: [])
    html = f"<p>Anfang</p><table><tr><td>{_PARA}</td></tr></table>"
    assert C.html_to_pdf(html).warning == C._UNSEEN_NOTE
    hidden = f'<div style="display:none">{_PARA}<br><img src="x">{_PARA}</div><p>Anfang</p>'
    assert C.html_to_pdf(hidden).warning is None


_PLAIN = "<p>Sehr geehrte Damen und Herren, anbei erhalten Sie die Rechnung Nr. 4711.</p>"
_TERMS = "Bitte beachten Sie die Lieferbedingungen und das Zahlungsziel von vierzehn Tagen. "


def _uneven(before, sentences):
    """Nested layout tables whose rows have a different number of columns."""
    inner = (f'<table cellpadding="3"><tr><td>Hinweis</td><td><h2>Ihre Bestellung</h2>{_TERMS * sentences}'
             "</td></tr></table>")
    return (f'{_PLAIN * before}<table cellpadding="3"><tr><td>1</td><td colspan="2"><table><tr><td>{inner}</td>'
            f"</tr><tr><td><p>{_TERMS}</p></td><td>netto</td><td>brutto</td></tr></table></td></tr></table>")


@pytest.mark.parametrize("before", [22, 33])  # 22: beyond the lower edge, 33: over the text above
def test_uneven_nested_tables_stay_on_the_page_and_off_other_text(before):
    html = _uneven(before, 4 if before == 22 else 1)
    result = C.html_to_pdf(html)
    assert C._text_state(result.data.getvalue(), html) == C._CLEAN
    assert result.warning is None


def _statement(cell, rows=40):
    return ('<table width="600">' + "".join(
        f'<tr><td>{cell.format(i)}</td><td align="right">{i}9,99</td></tr>' for i in range(100, 100 + rows)) + "</table>")


@pdfium_locked
def _position(data, text):
    """(page, middle of the line on it) of the first place `text` stands at."""
    doc = pdfium.PdfDocument(data)
    for number, page in enumerate(doc):
        found = page.get_textpage().search(text).get_next()
        if found:
            _left, bottom, _right, top = page.get_textpage().get_charbox(found[0], loose=True)
            return number, (bottom + top) / 2


def test_an_amount_stays_beside_its_position_in_a_table_over_two_pages():
    data = C.html_to_pdf(_statement("Oben {0}<br>Mitte {0}<br>Unten {0}")).data.getvalue()
    for row in (105, 139):  # the first and the last page
        page, height = _position(data, f"Mitte {row}")
        assert _position(data, f"{row}9,99") == (page, pytest.approx(height, abs=3))


def test_a_row_that_fits_the_next_page_is_not_cut():
    data = C.html_to_pdf(_statement(f"Oben {{0}} {_TERMS * 6} Unten {{0}}")).data.getvalue()
    for row in range(100, 140):
        assert _position(data, f"Oben {row}")[0] == _position(data, f"Unten {row}")[0]


def test_a_cell_taller_than_a_page_moves_no_other_row():
    tall = f"<tr><td>{_TERMS * 90}</td><td>lang</td></tr></table>"
    data = C.html_to_pdf(_statement("Oben {0}<br>Mitte {0}<br>Unten {0}", 5).replace("</table>", tall)).data.getvalue()
    page, height = _position(data, "Mitte 103")
    assert _position(data, "1039,99") == (page, pytest.approx(height, abs=3))
    assert _position(data, "lang")[0] == page  # no gap before the tall row


def test_the_head_of_a_table_stands_once_on_a_page_with_a_cut_row():
    rows = "".join(f"<tr><td>{i}.</td><td>Buchung</td></tr>" for i in range(4))
    html = (f"<table><thead><tr><th>Datum</th><th>Beschreibung</th></tr></thead>{rows}"
            f"<tr><td>5.</td><td>{''.join(f'Zeile {i};<br>' for i in range(120))}</td></tr></table>")
    pages = pdfium_page_texts(C.html_to_pdf(html).data.getvalue())
    assert [page.count("Beschreibung") for page in pages] == [1] * len(pages)
    assert all("".join(pages).count(f"Zeile {i};") == 1 for i in range(120))


def test_text_the_page_itself_prints_over_other_text_is_not_announced():
    html = '<div style="position:absolute;top:50px;left:50px">Stempel</div>' * 2
    assert C.html_to_pdf(html).warning is None


@pytest.mark.parametrize("extra", [
    "<select>" + "<option>Deutschland</option>" * 30 + "</select>",
    "<noscript>" + _TERMS * 3 + "</noscript>",
    '<style>.mobil{color:red;display:none}</style><div class="x mobil">' + _TERMS * 3 + "</div>",
])
def test_text_no_reader_ever_saw_is_not_missed(extra):
    assert C.html_to_pdf(f"<p>Kurzer Text.</p>{extra}").warning is None


# --- audit round 58
@pytest.mark.parametrize("size, expected", [
    ("width:100%; max-width:300px", (300, 90)), ("height:100%", (300, 90)), ("width:200px; height:100%", (150, 45)),
])
def test_a_picture_sized_in_percent_by_css_is_shown(size, expected):
    """Audit round 62: such a logo was set 0 pt wide and was missing without a word."""
    from universal_importer.converters import html_to_pdf
    png = io.BytesIO()
    Image.new("RGB", (400, 120), (0, 90, 160)).save(png, "PNG")
    src = base64.b64encode(png.getvalue()).decode()
    data = html_to_pdf(f'<p>Oben</p><img src="data:image/png;base64,{src}" style="{size}"><p>Unten</p>').data
    box = ImageOps.invert(Image.open(io.BytesIO(render_page(data.getvalue(), 0, 72))).convert("L")).crop((0, 0, 595, 400))
    dark = box.point(lambda v: 255 if v > 100 else 0)
    columns = [x for x in range(595) if dark.crop((x, 0, x + 1, 400)).getbbox()]
    rows = [y for y in range(400) if dark.crop((0, y, 595, y + 1)).histogram()[255] > expected[0] * 0.9]
    assert abs(columns[-1] - columns[0] + 1 - expected[0]) <= 2 and abs(len(rows) - expected[1]) <= 2


@pytest.mark.parametrize("target", ["#", "#fehlt"])
def test_a_link_to_nowhere_in_a_button_keeps_the_layout(target):
    """Audit round 62: one dead link in an inline block turned the whole page into plain text."""
    from universal_importer.converters import html_to_pdf
    page = html_to_pdf(f'<a style="display:inline-block" href="{target}">Drucken</a><p>Rechnung</p>')
    assert page.warning is None


# --- audit round 63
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


@pytest.mark.parametrize("align", ["left", "center", "right"])
@pytest.mark.parametrize("width, beside", [("100%", False), ("60%", False), ("50%", True), ("300px", True), ("400px", False)])
def test_boxes_beside_each_other_go_on_in_the_next_line_when_the_line_is_full(align, width, beside):
    """Audit round 89: in a centred block the first column of a newsletter (the address) lay left of the sheet."""
    box = f'<div style="display:inline-block;width:{width};text-align:left">{{}}</div>'
    result = html_to_pdf(f'<div style="text-align:{align}">{box.format("Rechnung 1.234,56")}{box.format("Lieferung")}</div>')
    data = result.data.getvalue()
    first, second = ((_left(data, text), _position(data, text)[1]) for text in ("Rechnung", "Lieferung"))
    assert result.warning is None
    assert first[0] > 20 and second[0] > 20
    assert (abs(first[1] - second[1]) < 5) == beside
    assert beside or abs(first[0] - second[0]) < 5


@pytest.mark.parametrize("sheet", [True, False], ids=["sheet", "tag"])
@pytest.mark.parametrize("spacing", ["letter-spacing:1px", "letter-spacing : .05em", "word-spacing:4px"])
def test_spaced_letters_do_not_run_over_the_amount_beside_them(sheet, spacing):
    """Audit round 90: xhtml2pdf measured the line without the space between the letters and drew it with it."""
    cell = "Wartung der Heizungsanlage im Dezember 2026 pauschal mit Anfahrt"
    html = (f"<style>td{{{spacing}}}</style>" if sheet else "") + (
        '<table width="600"><tr><td width="300"{0}>{1}</td><td width="300"{0}>1.234,56 EUR</td></tr></table>'
        .format("" if sheet else f' style="color:black;{spacing};padding:2px"', cell))
    plain = _line_ends(html_to_pdf(html.replace(spacing, "")).data.getvalue())
    assert _line_ends(html_to_pdf(html).data.getvalue()) == plain
    assert max(end for text, end in plain if "EUR" not in text) < 300


@pytest.mark.parametrize("sheet", [
    "h1{color:red; /* letter-spacing: 1px */} .weg{display:none} /* Ende */",
    "/* Letter-spacing: Outlook */ .weg{display:none} /* Ende */",
    "h1{letter-spacing:calc((1px + 2px) * 2)} .weg{display:none}",
    "@supports (letter-spacing:1px){h1{color:red}} .weg{display:none}",
    ".letter-spacing:hover{color:red} .weg{display:none}",
    "letter-spacing:hover{color:red} .weg{display:none}",
    "h1{letter-spacing:1px /* can't */;} .weg{display:none}",
    "/* background: url(x.png) */ .weg{display:none} /* Ende */",
    "/* --- /* Kopf --- */ .weg{display:none} .da{color:red}",
    "body{background:url(//cdn/*.png)} .weg{display:none} /* Ende */",
    ".leer:before{content:'/*'} .weg{display:none} /* Ende */",
    "/* it's */ .weg{display:none} /* can't */ .da{display:block}",
    ".weg{display:none} /* .da{display:none}",
    "/* background: linear-gradient(#fff,#eee) */ .weg{display:none} /* Ende */",
    "/* width:100%; margin:0 auto */ .weg{display:none} /* Ende */",
    ".da{display:none} /* background: url(x.png) */ .da{display:block} .weg{display:none} /* Ende */",
    r".leer:before{content:'\''} /* .da{ */ .weg{display:none} .leer:after{content:'x'}",
])
def test_a_remark_or_a_spacing_rule_leaves_the_rules_behind_it_alone(sheet):
    """Audit rounds 91 to 94: the end of a remark was taken along; hidden text was printed or shown text was missing."""
    data = html_to_pdf(f'<style>{sheet}</style><p class="da">Hallo</p><p class="weg">VERSTECKT</p>').data.getvalue()
    assert [text for text, _end in _line_ends(data)] == ["Hallo"]


@pytest.mark.parametrize("before", ["a{background:url('Bild (1).png')}", 'a{background:url( "b(1).png" )}', r'a:before{content:"\""}', r"a\'b{c:d}"])
def test_a_remark_behind_a_bracket_or_a_quote_goes(before):
    """Audit round 94: what was read as an address or a text went on to the end of the line."""
    assert without_remarks(before + "/* b{ */ c{d:e}") == before + " c{d:e}"


def test_ten_columns_that_fill_the_line_stay_on_it():
    """Audit round 89: ten times a tenth is a hair more than the whole."""
    box = '<div style="display:inline-block;width:10%">{}</div>'
    data = html_to_pdf(f'<div style="width:314px">{"".join(box.format(f"S{i}") for i in range(10))}</div>').data.getvalue()
    assert len({round(_position(data, f"S{i}")[1]) for i in range(10)}) == 1


def test_a_picture_behind_text_never_passes_the_right_edge():
    """Audit round 89: between text and picture there is a space, and it counts."""
    for width in range(680, 700):
        data = html_to_pdf(f'<p>Foto <img src="{_data_uri(_png(30, 10, (200, 0, 0)))}" width="{width}" height="20"></p>').data.getvalue()
        with fitz.open(stream=data, filetype="pdf") as doc:
            assert doc[0].get_image_info()[0]["bbox"][2] < 567.1, width


@pytest.mark.parametrize("html", [
    '<div style="position:absolute;left:50%;margin-left:-450px;width:900px">Rechnungsbetrag 1.234,56</div>',
    '<div style="display:flex;flex-direction:column;align-items:center">'
    '<div style="width:900px">Rechnungsbetrag 1.234,56</div></div>',
], ids=["placed", "flex"])
def test_text_cut_off_at_the_left_edge_is_announced(html):
    """Audit round 89: only the right and the lower edge were looked at."""
    assert "nicht lesbar" in (html_to_pdf(html).warning or "")


@pytest.mark.parametrize("align", ["left", "center", "right"])
def test_pictures_beside_each_other_go_on_in_the_next_line(align):
    """Audit round 89: three pictures in a row, the first or the last of them beside the sheet."""
    pictures = "".join(f'<img src="{_data_uri(_png(30, 10, color))}" width="300" height="100">'
                       for color in ((200, 0, 0), (0, 200, 0), (0, 0, 200)))
    data = html_to_pdf(f'<div style="text-align:{align}">{pictures}</div>').data.getvalue()
    with fitz.open(stream=data, filetype="pdf") as doc:
        places = [info["bbox"] for info in doc[0].get_image_info()]
    assert len(places) == 3
    assert all(20 < left and right < 575 for left, _top, right, _bottom in places)
    assert len({round(top) for _left, top, _right, _bottom in places}) == 2


# --- dependency updates 2026-12
fitz = pytest.importorskip("fitz")


def _page_text(data: bytes) -> str:
    with fitz.open(stream=data, filetype="pdf") as d:
        return "\n".join(p.get_text() for p in d)


# --- HTML / mail import with inline images ----------------------------------------------------
def _png(w: int, h: int, color) -> bytes:
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (w, h), color).save(b, "PNG")
    return b.getvalue()


def _data_uri(raw: bytes, mime: str = "image/png") -> str:
    return f"data:{mime};base64," + base64.b64encode(raw).decode()


def _image_sizes(data: bytes) -> list:
    with fitz.open(stream=data, filetype="pdf") as d:
        return sorted((i[2], i[3]) for p in d for i in p.get_images())


def test_html_with_several_data_images_and_a_dangling_cid():
    html = (f'<html><body><h1>Rechnung Müller</h1><img src="{_data_uri(_png(13, 7, (200, 0, 0)))}">'
            f'<table><tr><td><img src="{_data_uri(_png(5, 11, (0, 0, 200)))}"></td></tr></table>'
            '<img src="cid:fehlt@example"><p>Ende der Mail</p></body></html>')
    res = html_to_pdf(html, "m.pdf")
    assert res.name == "m.pdf"  # not the "nicht konvertierbar" fallback
    data = res.data.getvalue()
    assert (13, 7) in _image_sizes(data) and (5, 11) in _image_sizes(data)
    assert "Rechnung Müller" in _page_text(data) and "Ende der Mail" in _page_text(data)


# --- audit round 72: white text on a coloured surface that was not drawn could not be read
_WHITE = '<b style="color:#fff">Betrag 4711</b>'
_HEAD = '<td bgcolor="#003366">' + _WHITE + "</td>"


@pytest.mark.parametrize("html", [
    f"<table width=100%><tr><td>Rechnung</td>{_HEAD}</tr></table>",
    f"<table width=100%><tr><td>Rechnung</td></tr><tr bgcolor=#003366><td>{_WHITE}</td></tr></table>",
    f'<body bgcolor="#003366">{_WHITE}</body>', f"<body bgcolor=003366 style='margin:0'>{_WHITE}</body>",
    f'<div style="background-color:#036 !important">{_WHITE}</div>',
    f"<div style='background:#036!important;'>{_WHITE}</div>",
    f'<div style="background:linear-gradient(90deg, #036, #069)">{_WHITE}</div>',
    f'<div style="background-image:linear-gradient(to right, rgb(0,51,102) 0%, #069 100%)">{_WHITE}</div>',
    f"<style>.k{{background:-webkit-linear-gradient(top, navy, #069)}}</style><div class=k>{_WHITE}</div>",
])
def test_the_surface_behind_white_text_is_drawn(html):
    _r, text, image, _n = _page(html)
    assert "4711" in text and _share(image, lambda r, g, b: r < 60 and 80 < b < 160) > 0.005


def test_a_colour_stays_with_the_cell_that_has_it():
    _r, _t, image, _n = _page(f"<table width=100%><tr>{_HEAD}<td>Betrag 4711 EUR</td><td>offen</td></tr></table>")
    assert _share(image, lambda r, g, b: r < 60 and 80 < b < 160) < 0.012  # one cell of three, not the row


# --- audit round 73: a gradient that is no surface covered the text in its own colour
@pytest.mark.parametrize("style", [
    "background:linear-gradient(90deg,#000,#333);-webkit-background-clip:text",
    "background-image:linear-gradient(#000,#000);background-size:100% 1px;background-repeat:no-repeat",
    "background:linear-gradient(90deg,#000 4px,#fff 4px)",
    "background-image:radial-gradient(#000 1px,transparent 1px);background-size:10px 10px",
    "color:#fff;background-color:#036;background-image:linear-gradient(rgba(255,255,255,.2),transparent)",
])
def test_a_gradient_that_is_no_surface_does_not_cover_the_text(style):
    _r, text, image, _n = _page(f'<div style="font-size:60px;{style}">Betrag 4711</div>')
    dark, blue = _share(image, lambda r, g, b: r + g + b < 300), _share(image, lambda r, g, b: r < 60 and 80 < b < 160)
    assert "4711" in text and (blue > 0.05 if "#036" in style else 0.002 < dark < 0.02)


@pytest.mark.parametrize("sheet, body", [("background:#036;color:#fff", 'bgcolor="#ffffff"'),
                                         ("background:#036;color:#fff", 'bgcolor=white text=white')])
def test_a_style_sheet_counts_for_more_than_an_old_body_colour(sheet, body):
    _r, _t, image, _n = _page(f"<html><head><style>body{{{sheet}}}</style></head><body {body}>Betrag 4711</body></html>")
    assert _share(image, lambda r, g, b: r < 60 and 80 < b < 160) > 0.01


def test_a_page_of_white_letters_on_a_dark_ground_keeps_both():
    _r, _t, image, _n = _page('<body bgcolor="#003366" text="#ffffff"><p>Betrag 4711</p></body>')
    assert _share(image, lambda r, g, b: r > 150) > 0 and _share(image, lambda r, g, b: b < 80) == 0


def test_each_list_counts_in_its_own_way():
    _r, text, _i, _n = _page('<ol type="a"><li>eins</li></ol><ol><li>zwei</li></ol><ol type="I"><li>drei</li></ol>')
    assert [line.split()[0] for line in text.splitlines() if line.strip()] == ["a.", "1.", "I."]


@pytest.mark.parametrize("value, written", [
    ("radial-gradient(circle at center, #123456, navy) no-repeat", "background-color:#123456"),
    ("linear-gradient(#036, #069) center / cover", "background-color:#036"),
    ("linear-gradient(rgba(255,255,255,.2), transparent), #036", "background-color:#036"),
    ("linear-gradient(rgba(0,0,0,.5), black), url(x.jpg) !important", "background-color:rgba(0,0,0,.5) !important"),
    ("url(x.jpg)", "background:url(x.jpg)"), ("linear-gradient(var(--a), var(--b))",) * 2,
    # audit round 73: what does not fill its surface evenly stays out
    ("linear-gradient(transparent 60%, yellow 60%)",) * 2,
    ("linear-gradient(#036, #069) 0 100% / 100% 1px", "background:linear-gradient(#036, #069) 0 100% "),
    ("linear-gradient(#000066ff, #06c), navy", "background-color:#000066ff"),
    ("linear-gradient(#00006640, #06c), navy", "background-color:navy"),
    ("linear-gradient(rgba(0,0,102,90%), #06c), navy", "background-color:rgba(0,0,102,90%)"),
    ("linear-gradient(rgba(0,0,102,40%), #06c), navy", "background-color:navy"),
    ("linear-gradient(rgba(0,0,102,nix), #06c), navy", "background-color:navy"),
    ("linear-gradient(rgb(0.5,51.2,102), #06c)", "background-color:rgb(0.5,51.2,102)"),
    ("linear-gradient(#036, #069), linear-gradient(#fff, #eee)", "background-color:#036"),
    ("linear-gradient(transparent, rgba(0,0,0,.8)), url(x.jpg)", "background-color:rgba(0,0,0,.8)"),
    ("linear-gradient(#000 0%, #fff 100%)", "background-color:rgb(128,128,128)"),
    ("linear-gradient(red 50%, #fff 50%)",) * 2, ("linear-gradient(45deg, #000, #fff)", "background-color:rgb(128,128,128)"),
    ("linear-gradient(rgba(0,0,0,.2), rgba(0,0,0,.4)), url('x.jpg')", "background-color:rgba(0,0,0,.4)"),
])
def test_a_gradient_becomes_one_colour(value, written):
    written = written if written.startswith("background") else "background:" + written
    assert printed_styles(f"<style>a{{background:{value}}}</style>") == f"<style>a{{{written}}}</style>"


def test_many_broken_styles_take_no_time():
    started = time.thread_time()  # computing time: a busy machine makes no difference
    for part in ("@media ", "<body bgcolor=" + " " * 200, "background:hsl(" + "1" * 50, "background:", "background:linear-gradient(", "! ", "<body bgcolor=", "style=!important ",
                 "background:gradient(#000)", "background:" + "a" * 50):
        many = part * (250_000 // len(part))  # 1.5 s in all; a slow CI machine needs the double
        printed_styles("<style>" + many + "</style><p style='" + many + "'>")
    assert time.thread_time() - started < 10


# --- audit round 74: white text lost its dark ground again
@pytest.mark.parametrize("style", [
    "background:#036;background:linear-gradient(135deg,var(--a),#069)",
    "background:#036;background:linear-gradient(#000,#fff);background-size:20px 20px",
    "background:linear-gradient(-45deg,#036,#069);background-size:400% 400%",
    "background:linear-gradient(#036,#069);background-size:cover",
    "background:linear-gradient(#036,#069) center / 100% auto no-repeat",
    "background:linear-gradient(#036,#069);background-size:600px 200px",
    "background:hsl(210deg 100% 20%)", "background:linear-gradient(hsl(210,100%,20%),hsl(206 90% 25% / 1))",
    # xhtml2pdf took the size for the colour
    "background:#036 url(http://x.invalid/a.png) center / cover no-repeat",
    "background:#036 url('http://x.invalid/a.png') center/contain", "background:#036 center/cover",
])
def test_white_text_keeps_its_dark_ground(style):
    result, text, image, _n = _page(f'<div style="{style};color:#fff">Betrag 4711</div>')
    assert "4711" in text and result.warning is None
    assert _share(image, lambda r, g, b: r < 60 and 80 < b < 160) > 0.005


def test_a_gradient_from_dark_to_light_leaves_its_text_readable():
    for colour, own in (("#fff", lambda r, g, b: min(r, g, b) > 200), ("#000", lambda r, g, b: max(r, g, b) < 60)):
        _r, _t, image, _n = _page(f'<body bgcolor="#888888"><p style="font-size:60px;color:{colour};'
                                  'background:linear-gradient(#036,#fff)">Betrag 4711</p></body>')
        assert 0.002 < _share(image, own) < 0.1


@pytest.mark.parametrize("html, announced", [
    ('<div style="background:url(http://x.invalid/a.jpg);color:#fff">Betrag 4711</div>', True),
    ("<style>:root{--a:#036}.k{background:linear-gradient(var(--a),var(--a));color:#fff}</style><p class=k>Betrag 4711</p>", True),
    ('<body background="http://x.invalid/a.jpg" text="white">Betrag 4711</body>', True),
    ('<div style="background:url(http://x.invalid/a.jpg)">Betrag 4711</div>', False),
    # hidden by the page itself
    ('<p style="color:#fff">Vorschautext</p><p>Betrag 4711</p>', False),
    ('<div style="background:url(http://x.invalid/a.jpg)"><p style="color:#fff;font-size:1px">Vorschau</p>Betrag</div>', False),
    ('<div style="background:url(http://x.invalid/a.jpg)"><p style="color:#fff;font-size:6px">Vorschau</p>Betrag</div>', False),
])
def test_text_whose_ground_could_not_be_drawn_is_announced(html, announced):
    assert ("nicht lesbar" in (html_to_pdf(html).warning or "")) == announced


def test_the_second_try_without_svg_pictures_is_quick_and_takes_only_those():
    started = time.thread_time()  # computing time: a busy machine makes no difference
    _without_svg_pictures("data:image/svg<img " * 50_000)
    assert time.thread_time() - started < 5
    assert _without_svg_pictures('a<img src="data:image/svg+xml,x">b<img src=c.png>d<img') == "ab<img src=c.png>d<img"


@pytest.mark.parametrize("before", ["", "<!DOCTYPE html>", "<!DOCTYPE html><html lang=de>", "<html><head>"])
def test_old_body_colours_come_before_every_sheet_and_after_the_doctype(before):
    rest = "<style>p{color:red}</style>" + ("</head>" if "<head" in before else "")
    written = printed_styles(f"{before}{rest}<body bgcolor=003366 text='white'>x")
    assert written == f"{before}<style>body{{background-color:#003366;color:white}}</style>{rest}<body bgcolor=003366 text='white'>x"


# --- audit round 75: parts of a page for which the whole page was refused, or that never came to an end
_BILL = '<h1>Rechnung</h1><table border="1" width="100%"><tr><td>Beratung</td><td>119,00</td></tr></table>'


@pytest.mark.parametrize("last", [
    '<table style="page-break-after:avoid">' + "<tr><td>Beratung</td><td>119,00</td></tr>" * 80 + "<tr><td>Ende</td></tr></table>",
    '<div style="break-after:avoid">' + "Beratung<br>" * 90 + "Ende</div>",
])
def test_a_long_end_that_is_to_stay_with_the_next_part_comes_to_an_end(last, monkeypatch):
    def stop(doc, *_a, **_k):
        if doc.page > 20:
            raise AssertionError("no end")
        return page_begin(doc, *_a, **_k)
    page_begin = C.PmlBaseDoc.handle_frameBegin
    monkeypatch.setattr(C.PmlBaseDoc, "handle_frameBegin", stop)
    result = html_to_pdf(last)
    pages = pdfium_page_texts(result.data.getvalue())
    assert result.warning is None and len(pages) in (2, 3) and "Ende" in pages[-1]


@pytest.mark.parametrize("part", [
    '<table><tr><td height="100%">Posten</td></tr></table>',
    "<style>#bodyCell{height:100%}</style><table><tr><td id=bodyCell>Posten</td></tr></table>",
    '<table><tr><td><div style="page-break-inside:avoid">Posten</div></td></tr></table>',
    "<style>@media print{p{page-break-inside:avoid}}</style><table><tr><td><p>Posten</p></td></tr></table>",
    '<table width="600"><tr><td width="20" style="padding:0 20px">&nbsp;</td><td>Posten</td></tr></table>',
    '<table><tr><td width="0"></td><td>Posten</td></tr></table>',
    '<table cellpadding="5"><tr><td width="1">&nbsp;</td><td>Posten</td></tr></table>',
    '<table width="20" cellpadding="20"><tr><td>Posten</td></tr></table>',
    '<table width="600" cellpadding="20"><tr><th width="5%">Nr</th><th>Posten</th></tr></table>',
    '<hr width="600px">Posten', '<hr width="auto">Posten', '<div style="display:flex"><hr></div>Posten',
    '<div style="position:absolute">Posten<hr></div>',
])
def test_a_part_the_library_cannot_lay_out_does_not_cost_the_layout(part):
    result = html_to_pdf(_BILL + part)
    assert result.warning is None
    text = pdfium_page_texts(result.data.getvalue())[0]
    assert "119,00" in text and "Posten" in text


def test_a_rule_is_as_long_as_written():
    lengths = []
    for width in ("300px", "50%"):
        _r, _t, image, _n = _page(f'<hr width="{width}" size="3" color="#000000">')
        box = ImageOps.invert(image.convert("L")).point(lambda v: 255 * (v > 100)).getbbox()
        lengths.append((box[2] - box[0]) / image.width * 595)
    assert lengths == pytest.approx([225, 269], abs=5)


def test_a_ground_of_dots_is_drawn_in_few_steps(monkeypatch):
    drawn = []
    draw = C.canvas.Canvas.drawImage
    monkeypatch.setattr(C.canvas.Canvas, "drawImage", lambda *a, **k: (drawn.append(a[1]), draw(*a, **k))[1])
    dot = base64.b64encode(_png(1, 1, (0, 51, 102))).decode()
    text = '<p style="color:#fff">Betrag 4711</p>' * 20
    _r, _t, image, _n = _page(f'<div style="background-image:url(data:image/png;base64,{dot})">{text}</div>')
    assert len(drawn) < 200
    assert _share(image, lambda r, g, b: b > r + 60) > 0.1  # the ground is there
    drawn.clear()
    html_to_pdf(f'<div style="background-image:url(https://x.invalid/bg.png)">{text}</div>')
    assert not drawn  # a picture that is not loaded


@pytest.mark.parametrize("repeat, wide, high", [("repeat-x", True, False), ("repeat-y", False, True), ("no-repeat", False, False)])
def test_a_small_ground_picture_is_repeated_only_as_written(repeat, wide, high):
    dot = base64.b64encode(_png(8, 8, (0, 51, 102))).decode()
    _r, _t, image, _n = _page(f'<p style="background:url(data:image/png;base64,{dot}) {repeat}">{"Betrag<br>" * 12}</p>')
    mask = Image.frombytes("L", image.size, bytes(255 * (b > r + 60) for r, g, b in image.convert("RGB").getdata()))
    left, top, right, bottom = mask.getbbox()
    points = 595 / image.width
    assert ((right - left) * points > 100, (bottom - top) * points > 100) == (wide, high)


# --- audit round 76: a height in a table is the least one, as in a browser
_NOTE = "Die Zahlung ist ohne Abzug sofort fällig. " * 12 + "Notizende"


@pytest.mark.parametrize("first", [
    f'<td height="20">Eins</td><td>{_NOTE}</td>',
    f'<td style="height:14.2pt">{_NOTE}</td><td style="height:14.2pt">Eins</td>',
    f'<td height="20">Eins</td><td><table><tr><td width="150">{_NOTE}</td></tr></table></td>',
    f'<td height="20">{_NOTE}</td><td rowspan="2">Eins</td>',
    f'<td height="20" colspan="2">Eins {_NOTE}</td>',
])
def test_a_named_row_height_never_lets_text_run_over_the_next_row(first):
    data = html_to_pdf(f'<table border="1" width="400"><tr>{first}</tr><tr><td height="20">Folgezeile</td></tr></table>'
                       "<p>Danach</p>").data.getvalue()
    heights = [_position(data, word)[1] for word in ("Notizende", "Folgezeile", "Danach")]
    assert heights[0] - 9 > heights[1] > heights[2] + 9


def test_a_picture_higher_than_its_row_covers_nothing():
    html = (f'<table width="400"><tr><td height="30"><img src="{_picture()}" width="200" height="120"></td></tr>'
            "<tr><td>Rechnung 4711</td></tr></table>")
    _r, _t, image, _n = _page(html)
    mask = Image.frombytes("L", image.size, bytes(255 * (b > r + 60) for r, g, b in image.getdata()))
    bottom = mask.getbbox()[3] * 842 / image.height
    assert 842 - _position(html_to_pdf(html).data.getvalue(), "Rechnung 4711")[1] > bottom


def test_a_named_row_height_is_still_kept():
    def gap(row):
        data = html_to_pdf(f"<table><tr><td>Oben</td></tr>{row}<tr><td>Unten</td></tr></table>").data.getvalue()
        return _position(data, "Oben")[1] - _position(data, "Unten")[1]
    none = gap("")
    assert gap('<tr><td style="height:80px">Mitte</td></tr>') == pytest.approx(none + 60, abs=1)
    for blank in ("&nbsp;", "", "&#8203;", "<p>&nbsp;</p>"):  # a spacer, often lower than a line of text
        assert gap(f'<tr><td height="4" style="height:4px">{blank}</td></tr>') == pytest.approx(none + 3, abs=1)


def test_named_row_heights_hold_over_pages():
    rows = "".join(f'<tr><td height="20">Nr {i}</td><td>{"Text " * 60}Schluss {i}</td></tr>' for i in range(100, 140))
    data = html_to_pdf(f"<table width='400'>{rows}<tr><td height='60'>{'Lang ' * 9000}Ende 999</td><td>x</td></tr></table>").data.getvalue()
    places = [_position(data, f"Schluss {i}") for i in range(100, 140)] + [_position(data, "Ende 999")]
    assert places == sorted(places, key=lambda place: (place[0], -place[1]))
    assert len({place[0] for place in places}) > 3
    assert C.html_to_pdf(f"<table width='400'>{rows}</table>").warning is None


def test_a_long_strip_as_ground_is_not_multiplied_without_a_limit(monkeypatch):
    sizes = []
    reader = C.ImageReader
    monkeypatch.setattr(C, "ImageReader", lambda image: (sizes.append(image.size), reader(image))[1])
    for size in ((8, 8), (1, 200_000)):
        dot = base64.b64encode(_png(*size, (0, 51, 102))).decode()
        html_to_pdf(f'<p style="background:url(data:image/png;base64,{dot})">Betrag 4711</p>')
    assert sizes == [(256, 256)]


def test_a_small_ground_picture_keeps_its_see_through_parts():
    out = io.BytesIO()
    Image.new("LA", (8, 8), (0, 0)).save(out, "PNG")
    dot = base64.b64encode(out.getvalue()).decode()
    _r, _t, image, _n = _page(f'<p style="background:url(data:image/png;base64,{dot})">{"Betrag<br>" * 12}</p>')
    assert _share(image, lambda r, g, b: r < 100) < 0.05


def test_a_page_that_ends_before_a_row_of_no_height_keeps_the_layout():
    """The row was measured anew and no longer fitted its page: nothing but the text was left."""
    nested = f'<table width="500"><tr><td>{"Text " * 1000}</td><td>x</td></tr></table>'
    for filling in range(62, 72):
        rows = "<tr><td>Zeile</td></tr>" * filling
        result = html_to_pdf(f'<table width="100%">{rows}<tr><td height="0">&nbsp;</td></tr><tr><td height="60">{nested}</td></tr></table>')
        assert result.warning is None, filling


@pytest.mark.parametrize("first", ["", "<tr><td>a</td><td rowspan='2'>b</td></tr><tr><td>c</td></tr>"])
def test_rows_on_later_pages_keep_their_height(first):
    rows = "".join(f'<tr><td style="height:40px">Nr {i}</td></tr>' for i in range(100, 160))
    data = html_to_pdf(f"<table>{first}{rows}</table>").data.getvalue()
    places = [_position(data, f"Nr {i}") for i in range(100, 160)]
    gaps = [a[1] - b[1] for a, b in zip(places, places[1:]) if a[0] == b[0]]
    assert places[-1][0] == 2 and gaps == pytest.approx([30] * len(gaps), abs=0.5)


def test_columns_that_give_way_to_a_narrow_one_are_not_crushed_themselves():
    cells = "".join(f'<td width="{width}">{word}</td>' for width, word in (("1%", "Position"), *[("33%", "Artikel")] * 3))
    result = html_to_pdf(f'<table width="500" cellpadding="65"><tr>{cells}</tr></table>')
    assert result.warning is None
    assert pdfium_page_texts(result.data.getvalue())[0].split() == ["Position", "Artikel", "Artikel", "Artikel"]


@pytest.mark.parametrize("rows", [
    '<tr><td>Kopf</td></tr><tr><td height="{h}" valign="top">Kurzer Text</td></tr><tr><td>Fuss</td></tr>',
    '<tr><td height="{h}" valign="top">Kurzer Text</td></tr><tr><td>Kopf</td></tr><tr><td>Fuss</td></tr>',
    '<thead><tr><td height="{h}">Kopf</td></tr></thead><tr><td height="40">' + "Kurzer Text Fuss<br>" * 30 + "</td></tr>",
], ids=["below a head", "first", "repeated head"])
@pytest.mark.parametrize("height", [680, 800, 1000])
def test_a_row_height_that_fits_no_page_does_not_cost_the_layout(rows, height):
    """Audit round 77: the page was refused, and only its text was taken."""
    got = html_to_pdf("<table>" + rows.replace("{h}", str(height)) + "</table><p><b>Ende</b></p>")
    assert got.warning is None
    text = _page_text(got.data.getvalue())
    assert all(word in text for word in ("Kopf", "Kurzer Text", "Fuss", "Ende"))


# --- audit round 81
_BLOCKS = ("header", "footer", "nav", "main", "article", "section", "aside", "figure", "figcaption", "details",
           "summary", "hgroup", "search", "dialog")


@pytest.mark.parametrize("tag", _BLOCKS)
def test_a_block_of_newer_pages_keeps_its_line_and_its_ground(tag):
    """White text of a <header> stood on white paper, and two of them stuck together."""
    html = f"<style>{tag}{{background:#036;color:#fff;padding:12px}}</style>"
    html += "".join(f"<{tag}><p>{word}</p></{tag}>" for word in ("Muster", "Betrag"))
    image, text = _page(html)[2], pdfium_page_texts(C.html_to_pdf(html).data.getvalue())[0]
    assert text.split() == ["Muster", "Betrag"]
    assert _share(image, lambda r, g, b: b > r + 60) > 0.03


@pytest.mark.parametrize("widths, cell", [
    (("5%", "65%", "10%", "10%", "10%"), "padding:8px"),
    (("5%", "65%", "10%", "10%", "10%"), "padding:8px;font-size:14px"),
    (("40px", None, "60px", "80px", "80px"), "padding:8px"),
    (("1px", None, "1px", "1px", "1px"), "white-space:nowrap;padding:0"),
])
def test_an_amount_is_not_broken_in_a_narrow_column(widths, cell):
    rows = [("Position", "Bezeichnung", "Menge", "Einzelpreis", "Gesamtpreis"),
            ("1", "Steuerberatung", "12,5", "1.234,56", "123.456,78")]
    html = "<table width='100%'>" + "".join("<tr>" + "".join(
        f"<td style='{cell};{'width:' + width if width else ''}'>{text}</td>" for width, text in zip(widths, row)) + "</tr>"
        for row in rows) + "</table>"
    text = pdfium_page_texts(C.html_to_pdf(html).data.getvalue())[0]
    assert all(word in text for row in rows for word in row), text


def test_a_wide_picture_does_not_take_the_room_of_the_other_columns():
    found = _words(f'<table width="100%"><tr><td width="30%"><img src="{_picture()}" width="600"></td>'
                   '<td width="30%">Menge</td><td>Preis</td></tr></table>')
    assert found["Preis"] - found["Menge"] > 120


def test_a_least_height_counts_only_where_something_is_placed_by_it():
    data = C.html_to_pdf("<style>.p{min-height:600px}</style><div class=p>Oben</div><p>Unten</p>").data.getvalue()
    assert _position(data, "Oben")[1] - _position(data, "Unten")[1] < 80


@pytest.mark.parametrize("height, points", [
    ("min-height:400px", 300), ("height:auto;min-height:400px", 300), ("height:400px;min-height:200px", 300),
    ("min-height:10cm", 283.5)])
def test_a_foot_stands_at_the_height_the_page_names(height, points):
    data = C.html_to_pdf(f'<div style="position:relative;{height}"><p style="position:absolute;top:0">Kopf</p>'
                         '<p style="position:absolute;bottom:0">Ende</p></div>').data.getvalue()
    assert _position(data, "Kopf")[1] - _position(data, "Ende")[1] == pytest.approx(points, abs=45)


@pytest.mark.parametrize("least", ["1000px", "100vh", "290mm", "60rem"])
@pytest.mark.parametrize("inline", [False, True])
def test_a_foot_at_the_end_of_a_page_covers_no_text(least, inline):
    page, foot = f"position:relative;min-height:{least}", "position:absolute;bottom:0"
    html = "<style>.p{%s}.f{%s}</style><div class=p>" % (page, foot) if not inline else f'<div style="{page}">'
    html += "".join(f"<p>Leistung{i}</p>" for i in range(5))
    html += ("<div class=f>" if not inline else f'<div style="{foot}">') + "Musterbank</div></div>"
    result = C.html_to_pdf(html)
    (foot_page, foot_at), (text_page, text_at) = (_position(result.data.getvalue(), word) for word in ("Musterbank", "Leistung4"))
    assert foot_page == text_page == 0 and 0 < foot_at < text_at - 100 and result.warning is None


@pytest.mark.parametrize("html", [
    "<div hidden><p>Bezahlt</p></div>", "<template><p>Bezahlt</p></template>",
    '<div style="visibility:hidden"><p>Bezahlt</p></div>',
])
def test_what_the_page_hides_is_not_printed(html):
    result = C.html_to_pdf(html * 30 + "<p>Offen</p>")
    assert visible_text(result.data.getvalue()) == "Offen" and result.warning is None


@pytest.mark.parametrize("cell", ["td", "th"])
def test_a_hidden_cell_keeps_its_place(cell):
    """Audit round 82: the amounts behind it moved one column to the left."""
    row = f'<tr><td>1</td><{cell} style="color:red;visibility:hidden">Weg</{cell}><td>Hundert</td></tr>'
    for html in (row, row.replace(f"</{cell}>", "")):  # the end of a cell may be left out
        found = _words(f"<table width=100%><tr><td>Pos</td><td>Rabatt</td><td>Netto</td></tr>{html * 20}</table><p>Ende</p>")
        assert "Weg" not in found and "Ende" in found and found["Hundert"] == pytest.approx(found["Netto"], abs=1)
        long = html.replace("Weg", "Weg " * 60)
        assert html_to_pdf(f"<table>{long * 3}</table>").warning is None  # what is hidden is not missed
    shown = C._html_plain_text(C.printed_styles(f"<table>{row}</table><p>Ende</p>"), C._ShownText)
    assert shown.split() == ["1", "Hundert", "Ende"]  # what follows the cell still counts


@pytest.mark.parametrize("html", [
    '<div style="visibility:hidden">Weg<p style="visibility:visible">Sichtbar</p></div>',
    '<p style="visibility:hidden;visibility:visible">Sichtbar</p>',
    "<style>.an{visibility: visible}</style><div style='visibility:hidden'><p class=an>Sichtbar</p></div>"])
def test_what_is_made_visible_again_is_never_lost(html):
    assert "Sichtbar" in visible_text(C.html_to_pdf(html).data.getvalue())


@pytest.mark.parametrize("beside", [
    "<p>We improve your visibility, reach and sales. Visibility: good</p>",
    '<script type="application/ld+json">{"visibility": "public", "a": 1}</script>',
    "<style>a{transition-property:visibility,opacity}</style>", "<script>const visibility = 1</script>"])
def test_the_mere_word_does_not_show_what_is_hidden(beside):
    """Audit round 84."""
    data = C.html_to_pdf(f"<div style='visibility:hidden'>Vermerk 4711</div><p>Ende</p>{beside}").data.getvalue()
    assert "Ende" in visible_text(data) and "4711" not in visible_text(data)


@pytest.mark.parametrize("script", [
    "$(b).css({'visibility': ''})", "document.body.style.visibility='visible'", 'b.style.visibility = ""', "b.style['visibility']='inherit'",
    "$(b).css('visibility','visible')", "$(b).css({visibility:'visible'})", 'b.style.setProperty("visibility", "visible")'])
def test_what_a_script_makes_visible_is_shown(script):
    """Audit round 83: such a page hides its text until it is complete; the amounts were missing without a word."""
    quoted = script.replace('"', "&quot;")
    for html in (f"<p>Anfang</p><div style='visibility:hidden'>Betrag</div><script>{script}</script>",
                 f"<body onload=\"{quoted}\"><p>Anfang</p><div style='visibility:hidden'>Betrag</div></body>"):
        assert visible_text(C.html_to_pdf(html).data.getvalue()) == "AnfangBetrag"


@pytest.mark.parametrize("html", [
    "<main hidden><p>Betrag 4711</p></main><script>m.hidden=false</script>",
    "<template><p>Betrag 4711</p></template><script>show()</script>",
    "<body style='visibility:hidden'><p>Betrag 4711</p></body>",
    "<style>body{display:none;background:#eee}</style><p>Betrag 4711</p>"])
def test_a_page_that_hides_everything_is_imported_as_text(html):
    result = C.html_to_pdf(html)
    assert "Betrag4711" in visible_text(result.data.getvalue())
    assert "(die Seite blendet ihren ganzen Text aus)" in result.warning


def test_a_page_without_text_of_its_own_stays_as_it_is():
    picture = io.BytesIO()
    Image.new("RGB", (40, 40), "red").save(picture, "PNG")
    data = base64.b64encode(picture.getvalue()).decode()
    for html in ("<p>&nbsp;</p>", f"<div style='display:none'>Vorschau</div><img src='data:image/png;base64,{data}'>"):
        result = C.html_to_pdf(html)
        assert visible_text(result.data.getvalue()) == "" and result.warning is None


@pytest.mark.parametrize("colour", ["oklch(30% 0.1 250)", "hwb(210 0% 60%)", "color-mix(in srgb, #036, #000)", "lab(20% 0 -30)"])
def test_white_text_on_a_ground_in_an_unknown_colour_is_announced(colour):
    html = f'<div style="background:{colour};padding:9px"><p style="color:#fff">Betrag 4711</p></div>'
    assert C.html_to_pdf(html).warning == C._UNSEEN_NOTE


@pytest.mark.parametrize("size", ["5vw", "5vh", "5vmin", "clamp(20px, 5vw, 40px)"])
def test_a_letter_size_of_the_window_stays_readable(size):
    data = C.html_to_pdf(f'<p style="font-size:{size}">SUMME</p>').data.getvalue()
    assert 5 < min(_capital_heights(data)) < 60


def test_a_price_struck_out_in_the_new_notation_is_struck_out():
    old, new, plain = (_page(f'<p style="font-size:40pt;{style}">lll</p>')[2] for style in
                       ("text-decoration:line-through", "text-decoration-line:line-through", ""))
    assert old.tobytes() == new.tobytes() != plain.tobytes()


# --- audit round 87
@pytest.mark.parametrize("top, page", [("1000px", 0), ("1100px", 1), ("150%", 1), ("12500px", 11)])
def test_a_box_placed_below_the_end_of_the_text_gets_its_page(top, page):
    """xhtml2pdf painted it only if the text went on that far: the total of an invoice was missing without a word."""
    result = html_to_pdf(f'<p>Rechnung</p><div style="position:absolute;top:{top}">Gesamtbetrag 1.234,56</div>')
    data = result.data.getvalue()
    assert result.warning is None and len(pdfium_page_texts(data)) == page + 1
    assert _position(data, "Gesamtbetrag 1.234,56")[0] == page


def test_a_page_break_at_the_end_and_a_box_far_below_go_together():
    box = '<div style="position:absolute;top:1100px">Summe</div>'
    for html in (f'<p>Oben</p>{box}<div style="page-break-after:always"></div>', f'<p>Oben</p>{box}<pdf:nextpage>'):
        pages = pdfium_page_texts(html_to_pdf(html).data.getvalue())
        assert ["Oben" in pages[0], "Summe" in pages[1], len(pages)] == [True, True, 2]


def test_a_box_placed_out_of_reach_is_announced():
    result = html_to_pdf('<p>Rechnung</p><div style="position:absolute;top:9999999px">Summe</div>')
    assert len(pdfium_page_texts(result.data.getvalue())) == 1 and "nicht lesbar" in result.warning


@pytest.mark.parametrize("around", [
    '<div style="display:flex"><div style="width:200px">{}</div></div>',
    '<div style="display:inline-block;width:200px">{}</div>',
    '<div style="position:absolute;top:90px;width:200px">{}</div>'], ids=["flex", "inline-block", "absolute"])
@pytest.mark.parametrize("label", [
    '<div style="position:relative"><p>Karte</p><p>Text</p><div style="position:absolute;bottom:0;right:0">12,50</div></div>',
    '<p>Karte</p><div style="position:absolute">12,50</div>'], ids=["corner", "where-it-stands"])
def test_a_label_placed_in_a_card_is_shown(around, label):
    data = html_to_pdf(around.format(label) + "<p>Danach</p>").data.getvalue()
    assert -2 < _position(data, "Karte")[1] - _position(data, "12,50")[1] < 60


@pytest.mark.parametrize("span", [4, 25, 99, 1000])
@pytest.mark.parametrize("width", ["", ' width="600"'])
def test_a_colspan_beyond_the_table_takes_no_room(span, width):
    def places(columns):
        rows = "".join(f"<tr><td>{i}</td><td>Papier Sorte {i}</td><td>1.249,9{i}</td></tr>" for i in range(3))
        html = (f'<table{width} border="1"><tr><th>Nr</th><th>Bezeichnung</th><th>Betrag</th></tr>{rows}'
                f'<tr><td colspan="{columns}" style="border:1px solid">Summe 3.749,73 EUR</td></tr></table>')
        result = html_to_pdf(html)
        page = render_page(result.data.getvalue(), 0, 60)
        assert result.warning is None and "Summe 3.749,73 EUR" in pdfium_page_texts(result.data.getvalue())[0]
        return page.tobytes() if hasattr(page, "tobytes") else page

    assert places(span) == places(3)


@pytest.mark.parametrize("style", ["ul{display:flex}", "ul{display:flex}li{text-indent:30px}", "li{display:inline-block}"])
@pytest.mark.parametrize("kind", ["ul", "ol"])
def test_list_items_in_a_row_break_no_amount(style, kind):
    page = html_to_pdf(f"<style>{style.replace('ul', kind)}</style><{kind}><li>1.234,56</li><li>98.765,43 EUR</li>"
                       f"<li>Endbetrag</li></{kind}>").data.getvalue()
    text = pdfium_page_texts(page)[0]
    assert "1.234,56" in text and "98.765,43 EUR" in text and "Endbetrag" in text


@pytest.mark.parametrize("box", ['left:-9999px">versteckt', 'left:3000px">versteckt', '">', 'height:30px;background:#eee">'])
def test_a_box_that_shows_nothing_asks_for_no_page(box):
    result = html_to_pdf(f'<p>Rechnung</p><div style="position:absolute;top:2000px;{box}</div>')
    assert len(pdfium_page_texts(result.data.getvalue())) == 1


def test_a_picture_below_the_end_of_the_text_gets_its_page():
    picture = f'<div style="position:absolute;top:2000px"><img width="30" src="{_data_uri(_png(40, 30, (200, 0, 0)))}"></div>'
    assert len(pdfium_page_texts(html_to_pdf(f"<p>Rechnung</p>{picture}").data.getvalue())) == 2


def test_a_card_stays_on_the_line_it_stands_in():
    """The mark at the end of a "position:relative" box is not its last line."""
    data = html_to_pdf('Betrag <div style="display:inline-block;padding:6px"><div style="position:relative">12,50</div></div> EUR')
    data = data.data.getvalue()
    assert _position(data, "Betrag")[1] == pytest.approx(_position(data, "12,50")[1], abs=0.5)


# --- audit round 88
@pdfium_locked
def _left(data: bytes, text: str) -> float:
    """Where the first place `text` stands at begins, counted from the left edge of its page."""
    for page in pdfium.PdfDocument(data):
        found = page.get_textpage().search(text).get_next()
        if found:
            return page.get_textpage().get_charbox(found[0])[0]


@pdfium_locked
def _line_ends(data: bytes) -> list:
    """(text, right edge) of every piece of text on the first page."""
    text = pdfium.PdfDocument(data)[0].get_textpage()
    boxes = [text.get_rect(i) for i in range(text.count_rects())]
    return [(text.get_text_bounded(*box), round(box[2])) for box in boxes]


def _same_line(data: bytes, *texts) -> list:
    """Where each text begins; all have to stand on one line, in this order and inside the sheet."""
    heights = [_position(data, text)[1] for text in texts]
    xs = [_left(data, text) for text in texts]
    assert max(heights) - min(heights) < 2 and xs == sorted(xs) and 0 < xs[0] and xs[-1] < 595
    return xs


def test_the_foot_of_an_invoice_keeps_its_columns():
    """The look whether a placed box needs a page of its own fixed the columns of the table in it at another width."""
    cells = "<td>Bank</td><td>Steuer</td><td>HRB</td>"
    foot = f'<div style="position:absolute;bottom:0;left:0;right:0"><table style="width:100%"><tr>{cells}</tr></table></div>'
    xs = _same_line(html_to_pdf(f"<p>Rechnung</p>{foot}").data.getvalue(), "Bank", "Steuer", "HRB")
    assert xs[1] - xs[0] > 150 and xs[2] - xs[1] > 150


def test_the_foot_of_a_table_stands_below_its_rows():
    """HTML 4 wanted <tfoot> in front of <tbody>; the sum stood above the items (audit round 98)."""
    html = "<table><thead><tr><td>Kopf</td></tr></thead><tfoot><tr><td>Netto</td></tr><tr><td>Summe</td></tr></tfoot>" \
           "<tbody><tr><td>Regal</td></tr></tbody><tbody><tr><td>Lampe</td></tr></tbody></table>"
    assert visible_text(html_to_pdf(html).data.getvalue()).split() == ["KopfRegalLampeNettoSumme"]


@pytest.mark.parametrize("top, page", [("200px", 0), ("1300px", 1)])
@pytest.mark.parametrize("side", ["left:400px", "right:0;width:250px", "left:300px;right:20px"])
def test_a_table_in_a_placed_box_stays_on_the_sheet(top, page, side):
    rows = f"<tr><td>{'Beschreibung der Leistung im Einzelnen ' * 4}</td><td>3 Stk</td><td>1.234,56</td></tr>"
    result = html_to_pdf(f'<p>Rechnung</p><div style="position:absolute;top:{top};{side}">'
                         f'<table style="width:100%">{rows}</table></div>')
    assert result.warning is None
    data = result.data.getvalue()
    assert _position(data, "1.234,56")[0] == page and 300 < _left(data, "1.234,56") < 560


@pytest.mark.parametrize("rows, row", [
    ("<tr><td>Position 1</td><td>2 Stk</td><td rowspan=2>inkl. 19%</td><td>100,00</td></tr>"
     "<tr><td colspan=2>Gesamt</td><td>119,00</td></tr>", ("Gesamt", "119,00")),
    ("<tr><td rowspan=2>A</td><td>B</td><td rowspan=3>C</td><td>D</td></tr><tr><td>Summe</td><td>119,00</td></tr>"
     "<tr><td colspan=2>Rest</td><td>7,00</td></tr>", ("Rest", "7,00")),
    # two that cross: a browser lays them over each other and counts the place once
    ("<tr><td>A</td><td rowspan=2>B</td><td>C</td><td>D</td></tr><tr><td colspan=3>Summe</td><td>119,00</td></tr>",
     ("Summe", "119,00")),
])
def test_no_amount_falls_out_of_a_table_with_rowspan_and_colspan(rows, row):
    result = html_to_pdf(f"<table border=1>{rows}</table>")
    xs = _same_line(result.data.getvalue(), *row)
    assert result.warning is None and xs[1] > 400  # in the last column


@pytest.mark.parametrize("html", [
    '<div style="display:flex;justify-content:{}"><table><tr><td><a style="display:inline-block;width:100%">12,00</a>'
    '</td></tr></table></div>',
    '<div style="display:flex;justify-content:{}"><div><div style="display:flex"><div style="width:50%">12,00</div>'
    '<div style="width:50%">13,00</div></div></div></div>',
    '<div style="position:absolute;top:0;right:0"><div style="display:inline-block;width:49%">12,00</div>'
    '<div style="display:inline-block;width:49%">13,00</div></div>',
    '<div style="display:inline-block"><div style="display:inline-block;width:100%">12,00</div></div>',
], ids=["button", "flex in flex", "two columns", "inline-block"])
@pytest.mark.parametrize("justify", ["flex-end", "center", "flex-start"])
def test_a_share_of_a_width_nobody_named_stays_on_the_sheet(html, justify):
    result = html_to_pdf("<p>Rechnung</p>" + html.format(justify))
    assert result.warning is None and 0 < _left(result.data.getvalue(), "12,00") < 570


@pytest.mark.parametrize("around", [
    '<div style="display:flex"><div>{}</div><div>B</div></div>',
    '<div style="display:flex">{}<div>B</div></div>',
    '<div style="display:inline-block">{}</div>',
    '<div style="position:absolute;top:90px">{}</div>',
    '<div style="position:relative">{}</div>',
], ids=["flex", "flex item itself", "inline-block", "absolute", "relative"])
@pytest.mark.parametrize("part", [
    '<table style="page-break-inside:avoid"><tr><td>Betrag</td><td>12,00</td></tr></table>',
    '<div style="page-break-inside:avoid"><p>Betrag</p><div style="page-break-inside:avoid">12,00</div></div>',
    '<h2 style="page-break-after:avoid">Betrag</h2><p>12,00</p>',
    '<p>Betrag</p><div style="page-break-before:always">12,00</div>',
], ids=["table", "nested", "heading", "break"])
def test_what_is_to_be_kept_together_does_not_cost_the_layout(around, part):
    result = html_to_pdf("<h1>Rechnung</h1>" + around.format(part))
    text = "".join(pdfium_page_texts(result.data.getvalue()))
    assert result.warning is None and "Betrag" in text and "12,00" in text


@pytest.mark.parametrize("around", ["{}", '<div style="display:inline-block">{}</div>', '<div style="display:flex">{}</div>',
                                    '<div style="position:absolute;top:90px;left:300px">{}</div>'],
                         ids=["page", "inline-block", "flex", "absolute"])
@pytest.mark.parametrize("width", ["", 'width="100%"', 'style="width:400px"'])
@pytest.mark.parametrize("cells", [("Betrag", "12,00"), (*"123456789", "10", "Grundstücksverkehrsgenehmigung", "1.234.567,89")],
                         ids=["two", "twelve"])
def test_no_word_is_broken_while_there_is_room(around, width, cells):
    """All columns without a width of their own were equally wide, whatever stood in them."""
    row = "".join(f"<td>{cell}</td>" for cell in cells)
    data = html_to_pdf(around.format(f"<table {width}><tr>{row}</tr></table>")).data.getvalue()
    _same_line(data, *cells[-2:])


def test_a_share_of_its_own_words_does_not_break_them():
    """"width:45%" in a box that follows its content: 45 % of the two words together held one letter a line."""
    inner = "".join(f'<div style="display:inline-block;width:45%">{word}</div>' for word in ("Kunde", "Nummer"))
    data = html_to_pdf(f'<p>Anfang</p><div style="position:absolute;top:10px;left:20px">{inner}</div>').data.getvalue()
    _same_line(data, "Kunde", "Nummer")


@pytest.mark.parametrize("letters", range(4, 16))
@pytest.mark.parametrize("columns", [3, 4, 5, 6])
@pytest.mark.parametrize("beside", [1, 3])
def test_a_table_beside_text_gets_the_room_of_its_words(letters, columns, beside):
    """The frame gave way by half a point, the table in it asked for that much per column: every word broke."""
    words = ["n" * letters + str(number) for number in range(columns)]
    inner = "<table><tr>" + "".join(f"<td>{word}</td>" for word in words) + "</tr></table>"
    data = html_to_pdf(f'<table width="100%"><tr>{"<td>Text</td>" * beside}<td>{inner}</td></tr></table>').data.getvalue()
    _same_line(data, *words)


@pdfium_locked
def _right(data: bytes, text: str) -> float:
    pdf = pdfium.PdfDocument(data)
    page = pdf[0].get_textpage()
    return page.get_charbox(page.get_text_range().index(text) + len(text) - 1)[2]


@pytest.mark.parametrize("width", ["", 'width="50%"', 'width="200"', 'width="2%"'])
@pytest.mark.parametrize("box", ['<div style="padding:10px">{}</div>', '<div style="display:inline-block;width:100%">{}</div>',
                                 '<div style="padding:5px"><div style="border:1px solid">{}</div></div>',
                                 '<div style="display:inline-block"><div style="padding:3px">{}</div></div>',
                                 '<div style="display:flex"><div style="padding:3px">{}</div></div>'],
                         ids=["padding", "inline-block", "two boxes", "box in inline-block", "flex"])
def test_a_table_in_a_box_in_a_table_stands_in_its_column(box, width):
    """The usual build of a newsletter. Measured "without an end", the inner table kept its columns of that
    time: the amount lay millions of points beside the sheet, or in the middle of its column."""
    inner = '<table width="100%"><tr><td>Summe</td><td align="right">1.234,56</td></tr></table>'
    result = html_to_pdf(f'<table width="100%"><tr><td {width}>Kunde</td><td {width}>{box.format(inner)}</td></tr></table>')
    data = result.data.getvalue()
    _same_line(data, "Kunde", "Summe", "1.234,56")
    assert result.warning is None and _right(data, "1.234,56") < 568
    if width == 'width="50%"' and ("width:100%" in box or "display" not in box):  # as wide as its cell, not as its words
        assert _right(data, "1.234,56") > 550


def test_a_cell_over_three_rows_too_tall_for_the_page_stays_on_the_sheet():
    """Laid out again smaller, the table was drawn at the places of its first height: above the upper edge."""
    tall = "Lange Beschreibung der Leistung mit vielen Worten " * 70
    data = html_to_pdf(f'<table width="100%"><tr><td>Kopf</td><td rowspan="3">{tall}</td><td>Menge</td><td>x</td></tr>'
                       "<tr><td>Mitte</td><td>2</td></tr><tr><td>Fuß</td><td>12,00</td></tr></table>").data.getvalue()
    heights = [_position(data, text)[1] for text in ("Kopf", "Mitte", "Fuß")]
    assert 842 > heights[0] > heights[1] > heights[2] > 0


@pytest.mark.parametrize("empty", ["<td></td>", '<td style="padding:0"></td>', '<td style="padding:0"><p></p></td>'])
def test_an_empty_column_takes_no_room_from_the_words(empty):
    """It was given a hundredth of the table, and every word beside it broke."""
    words = [f"N{number}x{number:02}" for number in range(1, 7)]
    inner = "<table><tr>" + "".join(f"<td>{word}</td>" for word in words) + f"{empty}</tr></table>"
    data = html_to_pdf(f'<table width="100%"><tr>{"<td>Grundstück</td>" * 5}<td>{inner}</td></tr></table>').data.getvalue()
    _same_line(data, *words)


def test_an_empty_column_beside_wide_spans_does_not_cost_the_layout():
    """A column without any width was refused, and the whole page came as plain text."""
    inner = ('<table width="100%"><tr><th colspan="2"></th><th></th><th>fett</th><th width="33%"></th>'
             '<th>N3x09N3x10 Text</th><th colspan="20">N3x11 laengerer Text der umbricht und weiter geht</th></tr></table>')
    page = ('<table style="width:100%;border-collapse:collapse"><tr><th colspan="3"></th>'
            f'<th colspan="2">{inner}</th></tr></table>')
    assert html_to_pdf(page).warning is None
