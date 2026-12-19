# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Two silent misses of the pattern search: a font without a Unicode mapping (visible text, no hit, no
warning) and two phone numbers in one line (the second one stayed partly visible)."""

import io
import itertools
import json

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name, String
from reportlab.pdfgen.canvas import Canvas

from core.api import CoreApi
from core.redaction_patterns import DATA_FILE, load_patterns, parse_patterns
from formats.redact_find import find_matches
from redact_find_support import make_text_pdf


def _unmapped_font_pdf(kind: str) -> bytes:
    pdf = pikepdf.Pdf.new()
    pdf.add_blank_page(page_size=(612, 792))
    page = pdf.pages[0]
    if kind == "type1_unknown_glyphs":
        encoding = Dictionary(Type=Name.Encoding, Differences=Array([65] + [Name(f"/g{i}") for i in range(26)]))
        font = Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica, Encoding=encoding)
        shown = b"(ABCDEF) Tj"
    else:
        descriptor = pdf.make_indirect(Dictionary(
            Type=Name.FontDescriptor, FontName=Name("/ABCDEF+X"), Flags=4, FontBBox=Array([0, 0, 1000, 1000]),
            ItalicAngle=0, Ascent=800, Descent=-200, CapHeight=700, StemV=80))
        cid = pdf.make_indirect(Dictionary(
            Type=Name.Font, Subtype=Name.CIDFontType2, BaseFont=Name("/ABCDEF+X"), DW=600, FontDescriptor=descriptor,
            CIDSystemInfo=Dictionary(Registry=String("Adobe"), Ordering=String("Identity"), Supplement=0)))
        font = Dictionary(Type=Name.Font, Subtype=Name.Type0, BaseFont=Name("/ABCDEF+X"),
                          Encoding=Name("/Identity-H"), DescendantFonts=Array([cid]))
        shown = b"<000300040005000600070008> Tj"
    page.Resources = Dictionary(Font=Dictionary(F1=pdf.make_indirect(font)))
    page.Contents = pdf.make_stream(b"BT /F1 24 Tf 100 700 Td " + shown + b" ET")
    buf = io.BytesIO()
    pdf.save(buf)
    return buf.getvalue()


@pytest.mark.parametrize("kind", ["type1_unknown_glyphs", "cid_without_tounicode"])
def test_a_font_without_unicode_mapping_is_reported(kind):
    found = find_matches(_unmapped_font_pdf(kind))
    assert found["matches"] == [] and found["unmapped_pages"] == [0]


def test_ordinary_text_is_not_reported_as_unmapped():
    buf = io.BytesIO()
    canvas = Canvas(buf)  # reportlab writes WinAnsi fonts without a ToUnicode map: the common case
    canvas.drawString(72, 700, "Zeile eins: ÄÖÜ ß € 12,50 - fi")
    canvas.drawString(72, 660, "Zeile zwei, tren-")
    canvas.drawString(72, 640, "nung und\u00adweich")
    canvas.save()
    assert find_matches(buf.getvalue())["unmapped_pages"] == []
    assert find_matches(make_text_pdf([[("Zeile eins", 72, 700, 12)]]))["unmapped_pages"] == []


def test_api_warns_with_the_page_number(tmp_path):
    path = tmp_path / "u.pdf"
    path.write_bytes(_unmapped_font_pdf("type1_unknown_glyphs"))
    api = CoreApi()
    sid = api.open()["session"]
    tree = api.import_paths(sid, [str(path)])["tree"]
    res = api.find_redaction_matches(sid, tree["children"][0]["id"])
    warning = next(w for w in res["warnings"] if w["code"] == "unreadable_text")
    assert warning["details"] == ["1"] and warning["text"] == CoreApi._UNMAPPED_WARNING


def test_api_lists_the_patterns_of_the_table():
    res = CoreApi().redaction_patterns()
    assert res["ok"]
    assert {p["id"]: p["label"] for p in res["patterns"]} == load_patterns().labels()


def _phones(text):
    return [m.text for m in load_patterns().find(text) if m.pattern == "telefon"]


def _covered(patterns, text):
    return {i for m in patterns.find(text) if m.pattern == "telefon" for i in range(m.start, m.end)}


@pytest.mark.parametrize("text, numbers", [
    ("Telefon (0721) 1234-0 / (0721) 1234-99", ["(0721) 1234-0", "(0721) 1234-99"]),
    ("+49 (0)721 12 34 56 - 0721 123456", ["+49 (0)721 12 34 56", "0721 123456"]),
    ("(0721) 98 76 54 / 0721 123456-0", ["(0721) 98 76 54", "0721 123456-0"]),
    ("Tel 0721 123456 / +49 171 1234567", ["0721 123456", "+49 171 1234567"]),
    ("Tel 0721 / 123456", ["0721 / 123456"]),
    ("Tel 0721 - 123 456 78", ["0721 - 123 456 78"]),
    ("Tel.0721 123456", ["0721 123456"]),
    ("0171 / 01234567", ["0171 / 01234567"]),
    ("+49 171 / 0123 4567", ["+49 171 / 0123 4567"]),
    ("+49 721 - 0123456789", ["+49 721 - 0123456789"]),
    ("07 21 - 01 23 45 67", ["07 21 - 01 23 45 67"]),
    ("0721 / 00123456", ["0721 / 00123456"]),
])
def test_every_phone_number_of_a_line_is_covered_completely(text, numbers):
    covered = _covered(load_patterns(), text)
    for number in numbers:
        start = text.index(number)
        # an opening bracket in front of the area code carries no digit
        missing = [text[i] for i in range(start, start + len(number)) if i not in covered and text[i] != "("]
        assert missing == []


# the telefon forms of the released search (origin/test 1336eae): the baseline no change may fall below
_RELEASED_PHONE = [
    r"(?<![\w+/\-])(?:\+|00)[1-9][\d \t\u00a0\u2007\u2009\u202f/().\-]{6,22}\d",
    r"(?<![\w+/\-.,])(?=(?P<hit>0[1-9][\d \t\u00a0\u2007\u2009\u202f/()\-]{5,20}\d))",
]


def _released_patterns():
    data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    phone = next(p for p in data["patterns"] if p["id"] == "telefon")
    phone.pop("union_forms", None)
    phone["forms"] = phone["forms"][:1] + [{"regex": r} for r in _RELEASED_PHONE]
    return parse_patterns(data)


def test_no_phone_spelling_is_covered_less_than_by_the_released_rules():
    old, new = _released_patterns(), load_patterns()
    leads = ["", "Tel ", "Tel. ", "Tel.", "Mobil: "]
    firsts = ["0171", "0721", "07 21", "(0721)", "+49 171", "+49 721", "+49 (0)721", "0049 721", "0721 12 34 56", "(0721) 1234-0"]
    joins = [" / ", " - ", "/", "-", " ", " /", "/ ", " | ", "  /  "]
    seconds = ["01234567", "0123 4567", "0123456789", "01 23 45 67", "00123456", "123456", "1234-99",
               "0721 123456", "(0721) 1234-99", "+49 171 1234567", "0721 1234-0 / 0721 1234-99"]
    worse = []
    for lead, first, join, second in itertools.product(leads, firsts, joins, seconds):
        text = f"{lead}{first}{join}{second} Ende"
        if _covered(old, text) - _covered(new, text):
            worse.append(text)
    assert worse == [], f"{len(worse)} spellings, e.g. {worse[:5]}"


def test_steuer_id_directly_after_the_abbreviation():
    hits = load_patterns().find("IdNr.86095742719")
    assert [(m.pattern, m.text) for m in hits] == [("steuer_id", "86095742719")]
