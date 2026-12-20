# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Regression tests for the independent audit of the pattern search (PR #65): ReDoS, silent truncation,
IBAN separators, phone after an IBAN, bad selections, registry gaps. Each one was red on the first version."""

import time

import pytest

from core import redaction_patterns as rp

PS = rp.load_patterns()
IBAN = "DE89 3704 0044 0532 0130 00"
BAD_IBAN = "DE89 3704 0044 0532 0130 01"  # check digits do not fit


def _find(text, ids=None, **kw):
    return [(m.pattern, m.text) for m in PS.find(text, ids, year_max=2026, **kw)]


def _iban(cc, bban):
    """A valid IBAN: compute the two check digits (ISO 13616) for ``cc`` + ``bban``."""
    moved = bban + cc + "00"
    num = int("".join(str(int(c, 36)) for c in moved))
    return f"{cc}{98 - num % 97:02d}{bban}"


# --- 1: no catastrophic backtracking, and a clock inside the search ---------------------

@pytest.mark.parametrize("n_units", [1, 10, 100])
def test_ambiguous_iban_head_before_a_phone_number_is_fast(n_units):
    unit = "AB12" + "A" * 35 + "!0721123456 "
    t = time.monotonic()
    PS.find(unit * n_units, year_max=2026)
    assert time.monotonic() - t < 1.0


def test_deadline_inside_the_search_raises_a_timeout():
    with pytest.raises(rp.PatternTimeout):
        PS.find("0721 123456 " * 5000, year_max=2026, deadline=time.monotonic() - 1)


# --- 3: nothing is dropped silently -----------------------------------------------------

def test_a_valid_steuer_id_after_six_thousand_invoice_numbers_is_still_found():
    inv = " ".join(str(10000000000 + i) for i in range(6000))
    assert ("steuer_id", "86095742719") in _find(inv + " 86095742719", ["steuer_id"])


def test_a_real_iban_after_five_thousand_two_hundred_wrong_ones_is_still_found():
    junk = " ".join("DE00 0000 0000 0000 0000 %02d" % (i % 100) for i in range(5200))
    assert ("iban", IBAN) in _find(junk + " REAL " + IBAN, ["iban"])


def test_more_hits_than_the_limit_is_an_error_not_a_cut_list(monkeypatch):
    monkeypatch.setattr(rp, "MAX_HITS_PER_FORM", 5)
    text = " ".join(f"a{i}@example.de" for i in range(8))
    with pytest.raises(rp.PatternLimit):
        PS.find(text, ["email"], year_max=2026)


# --- 4: separators ----------------------------------------------------------------------

def _spaced(sep):
    return IBAN.replace(" ", sep)


@pytest.mark.parametrize("sep", [
    " ", " ", " ", " ", " ", "　", "\t", "  ", "‑", "‐", "–",
    "​", "­", " ­", "\r\n", "\n"])
def test_iban_separators_of_every_kind_are_tolerated(sep):
    text = "Konto " + _spaced(sep) + " Ende"
    assert _find(text) == [("iban", _spaced(sep))], repr(sep)


def test_iban_in_lower_case_is_found():
    assert _find("de89 3704 0044 0532 0130 00") == [("iban", "de89 3704 0044 0532 0130 00")]


@pytest.mark.parametrize("sep", [" ", " ", " ", " ", "\t", "  ", "‑", "​"])
def test_an_unrecognised_iban_does_not_leave_a_phone_number_behind(sep):
    assert _find(BAD_IBAN.replace(" ", sep)) == []


# --- 5: a phone number AFTER an IBAN is a phone number ----------------------------------

@pytest.mark.parametrize("text", [
    "IBAN " + IBAN + " Tel 0721 1234567",
    IBAN + " Tel. 0721 1234567",
    IBAN + "\nTelefon: 0721 1234567",
    IBAN + " 0721 1234567",
])
def test_phone_after_an_iban_is_found_with_the_iban(text):
    assert _find(text) == [("iban", IBAN), ("telefon", "0721 1234567")]


def test_phone_after_an_unrecognised_iban_is_found():
    assert _find(BAD_IBAN + " Tel 0721 1234567") == [("telefon", "0721 1234567")]


# --- 7 + 8/9: registry and false negatives -----------------------------------------------

REGISTRY = {"BI": 27, "DJ": 27, "FK": 18, "HN": 28, "LY": 25, "MN": 20, "NI": 28, "OM": 23, "RU": 33,
            "SD": 18, "SO": 23, "ST": 25, "SV": 28, "TL": 23, "YE": 30}


@pytest.mark.parametrize("cc", sorted(REGISTRY))
def test_ibans_of_more_registry_countries(cc):
    n = REGISTRY[cc]
    iban = _iban(cc, ("1234567890" * 4)[: n - 4])
    assert len(iban) == n and rp.iban_checksum_ok(iban)
    assert _find("IBAN " + iban + " Ende") == [("iban", iban)]


@pytest.mark.parametrize("vat", ["BG123456789", "BG1234567890", "CY12345678X", "CZ12345678", "DK12345678",
                                 "EE123456789", "EL123456789", "FI12345678", "HR12345678901", "HU12345678",
                                 "LT123456789", "LV12345678901", "MT12345678", "PT123456789", "SE123456789001",
                                 "SI12345678", "SK1234567890", "GB123456789", "CHE-123.456.789"])
def test_more_eu_vat_ids_are_offered(vat):
    assert _find("USt-IdNr. " + vat + " bitte") == [("ustid", vat)]


@pytest.mark.parametrize("text,hit", [
    ("Geburtsdatum: 01. 02. 1980", "01. 02. 1980"),
    ("geboren am 1. Februar 1980", "1. Februar 1980"),
    ("Date of birth: 01.02.1980", "01.02.1980"),
    ("DOB: 01.02.1980", "01.02.1980"),
    ("Born 1980-02-01", "1980-02-01"),
])
def test_more_birth_date_variants(text, hit):
    got = [m for p, m in _find(text) if p == "geburtsdatum"]
    assert got == ([hit] if hit else [])


def test_steuernummer_with_spaces_after_its_label_and_umlaut_mails():
    assert ("steuernummer", "21 815 08150") in _find("Steuernummer 21 815 08150")
    assert ("steuernummer", "21/815/08150") in _find("St.-Nr. 21/815/08150")
    assert _find("jürgen.müller@bücher.de") == [("email", "jürgen.müller@bücher.de")]


# --- 10: a bad selection is a PatternError, never another exception --------------------

@pytest.mark.parametrize("bad", [5, [[1]], [None], {"iban": 1}, ["iban", 3], [["iban"]], 1.5, object()])
def test_a_malformed_selection_is_a_pattern_error(bad):
    with pytest.raises(rp.PatternError):
        PS.find("DE89370400440532013000", bad)
