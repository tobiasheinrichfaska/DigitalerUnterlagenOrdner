# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Regression tests for review round 4 of the pattern search (PR #65): inherited page resources plus an
annotation lost the page text; a shadow of the IBAN pattern swallowed valid numbers behind it."""

import io
import random

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name, String

from core.redaction_patterns import load_patterns
from formats.redact_find import find_matches
from formats.redact_pdf import redact_pdf
from redact_support import render

P = load_patterns()
IBAN = "DE89 3704 0044 0532 0130 00"
_GLYPHS = {"0": "zero", "1": "one", "2": "two", "3": "three", "4": "four", "5": "five", "6": "six",
           "7": "seven", "8": "eight", "9": "nine", "D": "D", "E": "E", " ": "space"}


def _build(kind: str, inherit: bool = True, annot: str = "Square", pages: int = 1) -> bytes:
    """A page whose text comes from plain contents, a form XObject or a font with /Differences."""
    pdf = pikepdf.Pdf.new()
    font = Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica)
    if kind == "differences":
        chars = sorted(set(IBAN))
        codes = {c: 65 + i for i, c in enumerate(chars)}
        font.Encoding = Dictionary(Type=Name.Encoding,
                                   Differences=Array([65] + [Name("/" + _GLYPHS[c]) for c in chars]))
        shown = bytes(codes[c] for c in IBAN)
    else:
        shown = IBAN.encode()
    font = pdf.make_indirect(font)
    res = Dictionary(Font=Dictionary(F1=font))
    text = b"BT /F1 12 Tf 72 700 Td (" + shown + b") Tj ET"
    if kind == "form":
        xobject = pdf.make_stream(text, Type=Name.XObject, Subtype=Name.Form, BBox=Array([0, 0, 612, 792]),
                                  Resources=res)
        res = Dictionary(XObject=Dictionary(Fm0=xobject), Font=Dictionary(F1=font))
        text = b"/Fm0 Do"
    for _ in range(pages):
        pdf.add_blank_page(page_size=(612, 792))
        page = pdf.pages[-1].obj
        page.Contents = pdf.make_stream(text)
        if inherit:
            del page.Resources
            pdf.Root.Pages.Resources = res
        else:
            page.Resources = res
        if annot:
            ap = pdf.make_stream(b"0 0 20 20 re S", Type=Name.XObject, Subtype=Name.Form,
                                 BBox=Array([0, 0, 20, 20]))
            entry = Dictionary(Type=Name.Annot, Subtype=Name("/" + annot), Rect=Array([500, 100, 520, 120]),
                               AP=Dictionary(N=ap), F=4)
            if annot == "Widget":
                entry.FT, entry.T, entry.V = Name.Tx, String("a"), String("x")
            page.Annots = Array([pdf.make_indirect(entry)])
            if annot == "Widget":
                pdf.Root.AcroForm = Dictionary(Fields=Array([page.Annots[0]]))
    buf = io.BytesIO()
    pdf.save(buf)
    return buf.getvalue()


def _ink(data: bytes, page: int = 0) -> bytes:
    """The rendered line of text (dark pixels only)."""
    image = render(data, page, 100).convert("L").crop((90, 95, 420, 135))
    return image.point(lambda v: 0 if v < 128 else 255).tobytes()


@pytest.mark.parametrize("annot", ["Square", "Link", "Widget"])
@pytest.mark.parametrize("inherit", [True, False])
@pytest.mark.parametrize("kind", ["plain", "form", "differences"])
def test_page_text_is_read_whatever_an_annotation_does_to_the_page(kind, inherit, annot):
    result = find_matches(_build(kind, inherit, annot), ["iban"])
    assert [m["text"] for m in result["matches"]] == [IBAN]


@pytest.mark.parametrize("kind", ["form", "differences"])
def test_the_redaction_keeps_the_text_of_pages_with_inherited_resources(kind):
    """The redaction core renders without flattening and copies kept pages with their inherited resources."""
    data = _build(kind, pages=2)
    ink = _ink(data)
    assert ink.count(0) > 100, "the fixture text is visible"
    out = redact_pdf(data, [(0, 0.8, 0.8, 0.9, 0.9)])  # a box far from the text on page 1
    assert _ink(out, 1) == _ink(data, 1), "kept page"
    burned = sum(a != b for a, b in zip(_ink(out, 0), _ink(data, 0)))
    assert burned < len(_ink(data, 0)) // 50, "burned page shows the same text"
    assert [m["page"] for m in find_matches(out, ["iban"])["matches"]] == [1]


# --------------------------------------------------------------------------- B2: shadows

@pytest.mark.parametrize("text,phone", [
    ("DE136695976\nTel. 0721 1234567", "0721 1234567"),
    ("USt-IdNr. DE136695976\n0721 1234567", "0721 1234567"),
    ("DE136695976 / 0721 1234567", "0721 1234567"),
    ("USt-IdNr. DE136695976 Tel 0721 1234567", "0721 1234567"),
    ("DE136695976 Mobil 0171 2345678", "0171 2345678"),
    ("Kunde DE 4711 0815 Tel 0721 1234567 Datum", "0721 1234567"),
    ("DE136695977\nTel. 0721 1234567", "0721 1234567"),
    ("DE136695977 / 0721 1234567", "0721 1234567"),
])
def test_a_number_behind_a_de_identifier_is_found(text, phone):
    assert ("telefon", phone) in [(m.pattern, m.text) for m in P.find(text, None, 2026)]


_VALID = [("telefon", "0721 1234567"), ("telefon", "0171 2345678"), ("iban", "DE89 3704 0044 0532 0130 00"),
          ("steuer_id", "86095742719"), ("ustid", "DE136695976"), ("email", "max@example.de"),
          ("steuernummer", "93815/08152")]
_JUNK = ["DE136695976", "DE 136 695 976", "DE136695977", "DE89 3704 0044 0532 0130 01", "DE89 3704",
         "Kunde DE 4711 0815", "XX89 3704 0044", "Nr 2866081508156", "AT61 1904 3002", "Rechnung", "4711"]
_JOIN = ["\n", " Tel ", " / ", "\nTel. ", ", Tel: ", " Fax: ", "\r\n"]


def test_no_invalid_candidate_displaces_a_valid_hit():
    rng = random.Random(4)
    for _ in range(3000):
        parts = [rng.choice(_JUNK), rng.choice(_JOIN)]
        pattern, value = rng.choice(_VALID)
        if rng.random() < 0.5:
            parts += [rng.choice(_JUNK), rng.choice(_JOIN)]
        text = "".join(parts) + value + rng.choice(["", " Datum", "\nEnde", " / " + rng.choice(_JUNK)])
        found = [(m.pattern, m.text) for m in P.find(text, None, 2026)]
        assert any(p == pattern and value in t for p, t in found), (text, found)


@pytest.mark.parametrize("pattern,value", [v for v in _VALID if v[0] != "telefon"])
@pytest.mark.parametrize("phone", ["0721 1234567", "0171 2345678", "Tel 0721 1234567", "+49 721 1234567"])
def test_a_number_in_front_of_another_hit_is_not_swallowed_by_it(phone, pattern, value):
    """The greedy phone candidate runs into the next value; it must end there instead of vanishing."""
    found = [(m.pattern, m.text) for m in P.find(f"{phone} {value}", None, 2026)]
    assert (pattern, value) in found
    assert ("telefon", phone.replace("Tel ", "")) in found


def test_a_number_in_front_of_another_hit_is_offered_when_only_phones_are_wanted():
    assert [m.text for m in P.find("0721 1234567 86095742719", ["telefon"], 2026)] == ["0721 1234567"]


def test_a_numeric_country_iban_never_holds_letters():
    """"DE89 3704 / 0721 1234567 / DE1" passes mod 97 by chance but is no IBAN and must not take the number."""
    found = [(m.pattern, m.text) for m in P.find("DE89 3704 / 0721 1234567 / DE136695977", None, 2026)]
    assert ("telefon", "0721 1234567") in found


@pytest.mark.parametrize("kind", ["plain", "form", "differences"])
def test_every_page_sharing_inherited_resources_is_read(kind):
    result = find_matches(_build(kind, pages=3), ["iban"])
    assert [(m["page"], m["text"]) for m in result["matches"]] == [(0, IBAN), (1, IBAN), (2, IBAN)]
