# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Regression tests for review round 2 of the pure pattern search (PR #65)."""

import pytest

from core.redaction_patterns import load_patterns

P = load_patterns()
IBAN = "DE89370400440532013000"


def _find(text):
    return [(m.pattern, m.text) for m in P.find(text, None, 2026)]


@pytest.mark.parametrize("text", [
    "DE 89 3704 0044 0532 0130 00",
    "D E 8 9 3 7 0 4 0 0 4 4 0 5 3 2 0 1 3 0 0 0",
    "D E 8 9 3704 0044 0532 0130 00",
    "IBAN" + IBAN,
    "DE89.3704.0044.0532.0130.00",
    "DE89  - 3704 0044 0532 0130 00",
    "DE89     3704 0044 0532 0130 00",
    "DE89 3704 0044\u200e 0532 0130 00",
    "DE89 3704 \u2066 0044 0532 0130 00",
    "DE89\u22123704\u22120044\u22120532\u22120130\u221200",
    "DE89 3704\ufe0f0044 0532 0130 00",
])
def test_iban_spellings(text):
    got = _find(text)
    assert [p for p, _ in got] == ["iban"], got
    assert got[0][1] in text and got[0][1].replace(" ", "").endswith("00")


@pytest.mark.parametrize("number", [
    "93815/08152", "181/815/08155", "21/815/08150", "048/123/12345", "75 815 08152", "02/815/08156",
    "013 815 08153", "079/133/12345", "24/815/08151", "133/8150/8159", "22/815/0815/4", "010/815/08182",
    "201/123/12340", "101/815/08154", "29/815/08158", "151/815/08156", "21 / 815 / 08150", "133 / 8150 / 8159",
])
def test_steuernummer_formats_of_the_laender(number):
    assert _find("Steuernummer: " + number) == [("steuernummer", number)]


@pytest.mark.parametrize("number", ["93815/08152", "133/8150/8159", "181/815/08155", "22/815/0815/4",
                                    "21 / 815 / 08150"])
def test_slashed_steuernummer_needs_no_label(number):
    assert _find("Nr. " + number + " vom Amt") == [("steuernummer", number)]


@pytest.mark.parametrize("address", [
    "sean.o'brien@example.com", "o\u2019brien@example.com", "ma\u00adx@example.com", "ma\u2011x@example.com",
    "max@ex\u00adample.com", "maximilian.muster\nmann@example.com", "max.\r\nmustermann@example.com",
    "max@\nexample.com", "max@muster-\nfirma.de",
])
def test_email_is_taken_whole(address):
    assert _find("Mail: " + address) == [("email", address)]


def test_a_word_on_the_line_before_is_not_swallowed_but_flagged():
    hits = P.find("Kontakt\nmann@example.com", None, 2026)
    assert [(m.text, m.partial) for m in hits] == [("mann@example.com", True)]
    assert [m.partial for m in P.find("Mail: mann@example.com", None, 2026)] == [False]


@pytest.mark.parametrize("text", [
    "IBAN DE89/3704/0044/0532/0130/00",
    "DE89 3704 0044 0532 0130 01",
    "DE88.3704.0044.0532.0130.00",
    "DE 88 3704 0044 0532 0130 00",
])
def test_no_rest_of_an_iban_is_offered_as_a_phone_number(text):
    assert [p for p, _ in _find(text) if p == "telefon"] == []


def test_prose_does_not_hide_a_phone_number():
    assert ("telefon", "0721 1234567") in _find("Er is 12 Jahre hier, Telefon 0721 1234567 erreichbar")


@pytest.mark.parametrize("text,pattern,value", [
    ("geb. 1. Feb. 1980", "geburtsdatum", "1. Feb. 1980"),
    ("geboren am 3 Sept 1975", "geburtsdatum", "3 Sept 1975"),
    ("Steuer-ID 86-095-742-719", "steuer_id", "86-095-742-719"),
    ("Tel. 0721\n1234567", "telefon", "0721\n1234567"),
    ("Telefon: +49 721\r\n123456", "telefon", "+49 721\r\n123456"),
])
def test_further_spellings(text, pattern, value):
    assert _find(text) == [(pattern, value)]


def test_an_unlabelled_wrapped_number_is_flagged():
    hits = P.find("0721 123456\n7890", None, 2026)
    assert hits and hits[0].partial
