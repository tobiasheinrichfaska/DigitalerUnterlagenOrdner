# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit round 37: text of an imported mail / HTML / text file that did not reach the visible page
(off the edge, shrunk to nothing, replaced by "?"), cut text files, fax images, empty export parts."""

import base64
import io

import pikepdf
import pypdfium2 as pdfium
import pytest
from PIL import Image

from core.api import CoreApi
from formats.toc_export import _pack_units, _split_at_boundaries
from universal_importer import converters
from universal_importer import converters as C
from tests.helpers import pdfium_locked, pdfium_page_texts

_WORDS = [f"wort{i:03d}" for i in range(60)]
_LINE = " ".join(_WORDS)
_PARA = ("<p>Sehr geehrter Herr Muster, wir bestätigen den Eingang Ihrer Unterlagen und bitten um "
         "Ergänzung der Angaben zu den Vermietungseinkünften.</p>")


@pdfium_locked
def _visible(data: bytes) -> str:
    """Characters whose box lies on the page, without white space."""
    out = []
    doc = pdfium.PdfDocument(data)
    for page in doc:
        text, (w, h) = page.get_textpage(), page.get_size()
        for i in range(text.count_chars()):
            left, bottom, right, top = text.get_charbox(i)
            if left >= -1 and right <= w + 1 and bottom >= -1 and top <= h + 1:
                out.append(text.get_text_range(i, 1))
    return "".join("".join(out).split())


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
    seen = _visible(result.data.getvalue())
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


# --- a long table cell ----------------------------------------------------------

@pytest.mark.parametrize("frame", [
    "<table><tr><td>{}</td></tr></table>",
    "<table><tr><td>Kopf</td></tr><tr><td>{}</td></tr><tr><td>Fuß</td></tr></table>",
    '<table><tr><td width="100">Menü</td><td>{}</td></tr></table>',
])
def test_a_long_table_cell_goes_on_over_pages_in_the_same_size(frame):
    long, short = (C.html_to_pdf(frame.format(_PARA * n)).data.getvalue() for n in (120, 1))
    assert _visible(long).count("Vermietungseinkünften") == 120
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
])
def test_a_page_break_never_removes_text(html):
    result = C.html_to_pdf(html)
    assert _visible(result.data.getvalue()) == "AnfangRechnungSeiteSummeEnde"
    assert result.warning is None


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


# --- characters the built-in fonts do not have ------------------------------------

def _both(text):
    return [C.txt_to_pdf(text), C.html_to_pdf(f"<p>{text}</p>")]


def test_minus_and_accented_names_stay_readable():
    for result in _both("Yıldırım Şahin, Łódź: \u221250,00 € \u2264 5"):
        assert _visible(result.data.getvalue()) == "YildirimSahin,Lódz:-50,00€<=5"
        assert result.warning is None


def test_characters_given_as_html_entities_are_treated_alike():
    result = C.html_to_pdf("<p>&minus;50,00 &#8364; &#x130;zmir &#1040; &lt;b&gt; &amp;minus;</p>")
    assert _visible(result.data.getvalue()) == "-50,00€Izmir?<b>&minus;"
    assert result.warning == C._LOST_CHARS_NOTE


def test_a_stand_in_never_becomes_markup():
    result = C.html_to_pdf("<p>a \u2264b\uff1e \uff1cb\uff1e &amp;lt;</p>")
    assert _visible(result.data.getvalue()) == "a<=b><b>&lt;"


def test_a_lost_letter_nobody_sees_is_not_announced():
    html = "<html><head><title>Иван</title><style>/* Иван */</style></head><body><p>Hallo</p></body></html>"
    assert C.html_to_pdf(html).warning is None


def test_raised_digits_and_fractions_do_not_become_another_number():
    text = "10\u2076 Euro, 10\u207b\u00b3 und 2\u2153 Anteile, \u2153 allein, Schritt 1\u2460, CO\u2082"
    for result in _both(text):
        seen = " ".join(pdfium_page_texts(result.data.getvalue())[0].split())
        assert seen == "10^6 Euro, 10^-\u00b3 und 2 1/3 Anteile, 1/3 allein, Schritt 1(1), CO2"
    entity = C.html_to_pdf("<p>10&#8310; 2&#8531;</p>").data.getvalue()
    assert _visible(entity) == "10^621/3"


def test_tick_boxes_keep_their_meaning():
    for result in _both("\u2611 Ja \u2610 Nein \u2612 Post \u2713 fertig"):
        assert _visible(result.data.getvalue()) == "[x]Ja[]Nein[x]Post[x]fertig"
        assert result.warning is None


def test_a_replaced_letter_is_announced_an_emoji_is_not():
    assert [r.warning for r in _both("Иван")] == [C._LOST_CHARS_NOTE] * 2
    assert [r.warning for r in _both("Danke \U0001F600")] == [None] * 2


# --- a cut text file ----------------------------------------------------------------

def test_a_cut_text_file_is_announced(monkeypatch, tmp_path):
    monkeypatch.setattr(converters, "_TXT_MAX_CHARS", 50)
    path = tmp_path / "Protokoll.txt"
    path.write_text("Buchung " * 20, encoding="utf-8")
    api = CoreApi()
    resp = api.import_paths(api.open()["session"], [str(path)])
    assert resp["ok"]
    assert resp["warning"] == f"Protokoll.txt: {C._CUT_NOTE}"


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


# --- split export: a part of its own for nothing but empty folders ------------------

def test_an_empty_folder_gets_no_part_of_its_own(monkeypatch):
    from formats import toc_export
    monkeypatch.setattr(toc_export, "count_node_pages", len)
    assert _split_at_boundaries(["", "aaaaaa", "bbbbb"], 5) == [["", "aaaaaa"], ["bbbbb"]]
    assert _pack_units([("leer", 0), ("a", 6), ("b", 5)], 5) == [["leer", "a"], ["b"]]
