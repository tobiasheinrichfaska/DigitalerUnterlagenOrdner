# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Filled HTML forms: every field shows its value, hidden and secret ones stay out."""
from io import BytesIO

import pikepdf
import pytest

from helpers import pdfium_page_texts
from universal_importer.converters import html_to_pdf


# --- audit round 54
def _shown(html: str) -> str:
    return " ".join("".join(pdfium_page_texts(html_to_pdf(html, "x.html").data.getvalue())).split())


@pytest.mark.parametrize("tag, mark", [
    ('<input type="checkbox" name="a" value="1">', "[ ]"),
    ('<input type="checkbox" name="a" checked>', "[x]"),
    ('<INPUT CHECKED="checked" TYPE=checkbox />', "[x]"),
    ('<input type="checkbox" name="a" value="checked">', "[ ]"),
    ('<input type="radio" name="r" value="m">', "( )"),
    ('<input type="radio" name="r" value="w" checked>', "(x)"),
])
def test_a_form_shows_what_was_ticked(tag, mark):
    assert f"{mark} Ja" in _shown(f"<table><tr><td>{tag} Ja</td></tr></table>")


@pytest.mark.parametrize("field, shown", [
    ('<input type="text" value="Max Muster <max@x.de>">', "Max Muster <max@x.de>"),
    ('<input onchange="v => pruefe(v)" value="1.234,56">', "1.234,56"),
    ("<input onchange = 'v => pruefe(v)' value='1.234,56'>", "1.234,56"),
    ('<input type="checkbox" onclick="e => x(e)" checked>', "[x]"),
    ('<textarea onchange="v => x(v)">Inhalt 77</textarea>', "Inhalt 77"),
    ('<select onchange="v => x(v)"><option>AT<option selected>DE</select>', "DE"),
    ('<input value=5"> "more" <b class="c">b</b>', '5" "more" b'),  # a sign within an unquoted value opens nothing
])
def test_a_greater_sign_within_a_value_does_not_end_the_field(field, shown):
    """Audit round 91: the amount, the tick or the address was missing without a word."""
    assert _shown(f"<p>Von: {field} Ende</p>") == f"Von: {shown} Ende"


def test_other_and_hidden_fields_are_left_alone():
    shown = _shown('<p>A<input type="hidden" name="h" value="1">B <input type="checkbox" hidden checked>C '
                   '<input type="checkbox" style="display:none" checked>D</p>')
    assert "[" not in shown


# --- audit round 55: the values of a saved form ----------------------------------
def test_every_field_shows_its_own_value():
    """Two fields of one name showed the first value twice; fields without a name were left out."""
    shown = _shown('<p>Miete <input name="betrag[]" value="100,00"></p><p>Strom <input type="number" '
                   'name="betrag[]" value="250,00"></p><p>Konto <input value="IBAN &lt;DE89&gt;"></p>')
    assert "Miete 100,00" in shown and "Strom 250,00" in shown and "Konto IBAN <DE89>" in shown


def test_long_and_multi_line_values_are_complete():
    shown = _shown('<p><input name="a" value="Musterstraße 12, 76133 Karlsruhe, Hinterhaus, zweiter Stock">'
                   '</p><textarea name="t">Zeile eins &amp; mehr\nZeile <b>zwei</textarea>')
    assert "zweiter Stock" in shown and "Zeile eins & mehr Zeile <b>zwei" in shown


def test_a_list_shows_what_was_chosen():
    options = "<option>Januar<option value=2 {}>Februar</option><option {}>März</option>"
    assert _shown(f"<p>Monat <select>{options.format('selected', '')}</select></p>") == "Monat Februar"
    assert _shown(f"<p>Monat <select name=m>{options.format('', '')}</select></p>") == "Monat Januar"
    assert _shown(f"<p>Monate <select multiple>{options.format('selected', 'selected')}</select></p>") \
        == "Monate Februar, März"


def test_secrets_and_hidden_values_stay_out():
    shown = _shown('<p>A<input type="password" name="p" value="geheim1"><input type="hidden" name="h" value="geheim2">'
                   '<input name="s" value="geheim3" style="display: none">B</p>')
    assert "geheim" not in shown


@pytest.mark.parametrize("style, tag", [
    ("", '<input type="checkbox" id="nav" style="display:none !important">'),
    ("#nav{display:none}", '<input type="checkbox" id="nav">'),
    (".menu > input.nav {color:red; display : none}", '<input type="checkbox" class="big nav">'),
    ("p{color:red} /* x */ input, b {display:none!important}", '<input type="checkbox">'),
    ('input[type="checkbox"]{display:none}', '<input type="checkbox">'),
])
def test_a_hidden_menu_switch_is_no_field(style, tag):
    assert _shown(f"<style>{style}</style><p>{tag}Neues im Mai</p>") == "Neues im Mai"


def test_an_empty_box_with_an_ordinary_rule_is_shown_and_a_hidden_list_is_not():
    """Audit round 92: both unnoticed."""
    assert _shown('<style>.c{color:red}</style><p><input type="checkbox" class="c">Neu</p>') == "[ ] Neu"
    assert _shown('<p>Land <select style="display:none"><option>AT</select> Ende</p>') == "Land Ende"


@pytest.mark.parametrize("style", [
    ".c{position:absolute;left:0;z-index:-1;opacity:0}", "@media print{.c{display:none}}", ".c:focus{display:none}",
    ".c{display:none}",  # drawn by the page itself: what was ticked must stay visible
])
def test_a_styled_box_stands_before_its_label(style):
    page = (f"<style>{style}</style><div style='position:relative'><input type=checkbox class=c checked>"
            "<label>Einverstanden</label></div>")
    assert _shown(page).replace("] ", "]") == "[x]Einverstanden"
    assert not html_to_pdf(page, "x.html").warning


# --- audit round 56 ------------------------------------------------------------------
def test_neighbouring_values_stay_apart():
    """Pages without a space between label and field: 19,99 and 2 were read as 19,992."""
    assert _shown('<p><span>Preis 19,99</span><input value="2"><span>Stück</span></p>') == "Preis 19,99 2 Stück"
    assert _shown('<p><label>Zeit</label><input value="1"><input value="30"><select><option>Uhr</select></p>') \
        == "Zeit 1 30 Uhr"
    assert _shown('<p>Ja<input type="checkbox" checked>AGB</p>') == "Ja [x] AGB"


@pytest.mark.parametrize("field", [
    '<select name="x"><option value=""></option><option>Herr</option><option>Frau</option></select>',
    '<select name="x" multiple><option>Herr</option><option>Frau</option></select>',
])
def test_a_list_without_an_answer_shows_none(field):
    data = html_to_pdf(f"<p>Anrede: {field}</p>", "x.html").data.getvalue()
    assert "Herr" not in "".join(pdfium_page_texts(data))
    with pikepdf.open(BytesIO(data)) as pdf:
        assert "/AcroForm" not in pdf.Root  # a PDF list would show its first entry as chosen


@pytest.mark.parametrize("sheet, attributes", [
    ("<style>.dialog .f{display:none}</style>", 'class="f"'),  # another part of the page
    ("<style>.dialog input, .dialog > select, .dialog textarea{display:none}</style>", ""),
    ("<style>.f{display:none}</style>", 'class="f" style="display: inline-block"'),  # shown by a script
    ("<style>.f{display:none} .f.an{display:block}</style>", 'class="f an"'),
    ("<style>.f{display:none} @media (min-width:768px){.g{display:block}}</style>", 'class="f g"'),
    ('<style media="print">.f{display:none}</style>', 'class="f"'),
])
def test_an_answer_is_never_dropped_because_of_a_style_sheet(sheet, attributes):
    """Audit round 57: whether a rule really hides a field needs the whole cascade; a hidden value
    too many does no harm, a lost answer does."""
    for field in (f'<input {attributes} value="Umzug">', f"<textarea {attributes}>Umzug</textarea>",
                  f"<select {attributes}><option>Umzug</option></select>"):
        assert _shown(f"{sheet}<p>Grund {field}</p>") == "Grund Umzug"


def test_a_class_of_another_element_hides_no_field():  # audit round 79: only the opposite was tested
    shown = _shown('<style>.weg{display:none}</style><p><input type="checkbox"> Ja</p>'
                   '<p><input type="checkbox" class="weg"> Nein</p>')
    assert "[ ] Ja" in shown and "[ ] Nein" not in shown and "Nein" in shown
