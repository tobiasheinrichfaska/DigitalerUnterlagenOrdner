# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Two silent misses of the pattern search: a font without a Unicode mapping (visible text, no hit, no
warning) and two phone numbers in one line (the second one stayed partly visible)."""

import io

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name, String
from reportlab.pdfgen.canvas import Canvas

from core.api import CoreApi
from core.redaction_patterns import load_patterns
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


@pytest.mark.parametrize("text, numbers", [
    ("Telefon (0721) 1234-0 / (0721) 1234-99", ["0721) 1234-0", "0721) 1234-99"]),
    ("+49 (0)721 12 34 56 - 0721 123456", ["+49 (0)721 12 34 56", "0721 123456"]),
    ("(0721) 98 76 54 / 0721 123456-0", ["0721) 98 76 54", "0721 123456-0"]),
    ("Tel 0721 123456 / +49 171 1234567", ["0721 123456", "+49 171 1234567"]),
    ("Tel 0721 / 123456", ["0721 / 123456"]),
    ("Tel 0721 - 123 456 78", ["0721 - 123 456 78"]),
    ("Tel.0721 123456", ["0721 123456"]),
])
def test_every_phone_number_of_a_line_is_found_completely(text, numbers):
    assert _phones(text) == numbers


def test_steuer_id_directly_after_the_abbreviation():
    hits = load_patterns().find("IdNr.86095742719")
    assert [(m.pattern, m.text) for m in hits] == [("steuer_id", "86095742719")]
