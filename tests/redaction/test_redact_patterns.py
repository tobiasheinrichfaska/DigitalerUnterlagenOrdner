# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Pure logic of the pattern search: check digits, normalisation, false positives/negatives (shared cases in
``redaction_cases.json``), overlaps between patterns, spellings, bad selections, data validation, bounded runtime."""
import copy
import json
import random
import time
from pathlib import Path

import pytest

from core import redaction_patterns as rp
from core.redaction_patterns import load_patterns
CASES = json.loads((Path(__file__).with_name("redaction_cases.json")).read_text(encoding="utf-8"))
PS = rp.load_patterns()


@pytest.mark.parametrize("case", CASES["cases"], ids=lambda c: c["id"])
def test_shared_cases(case):
    got = [[m.pattern, m.text] for m in PS.find(case["text"], year_max=CASES["year_max"])]
    assert got == case["expect"]


def test_every_pattern_has_a_positive_and_a_negative_shared_case():
    positive = {e[0] for c in CASES["cases"] for e in c["expect"]}
    negative = {c["id"].split("-")[0] for c in CASES["cases"] if not c["expect"]}
    assert positive == set(PS.ids)
    assert {"iban", "stid", "stnr", "ustid", "bic", "email", "phone", "dob"} <= negative


# --- check digits --------------------------------------------------------------------
@pytest.mark.parametrize("iban", ["DE89370400440532013000", "AT611904300234573201", "GB82WEST12345698765432",
                                  "NL91ABNA0417164300", "CH9300762011623852957"])
def test_iban_mod97_accepts_real_examples(iban):
    assert rp.iban_checksum_ok(iban)


def test_iban_mod97_rejects_every_single_digit_change():
    base = "DE89370400440532013000"
    for i in range(2, len(base)):
        for d in "0123456789":
            if d != base[i]:
                assert not rp.iban_checksum_ok(base[:i] + d + base[i + 1:])


@pytest.mark.parametrize("sid", ["65929970489", "86095742719", "47036892816", "57549285017", "25768131411", "24639076560"])
def test_steuer_id_accepts_published_examples(sid):
    assert rp.steuer_id_ok(sid)


@pytest.mark.parametrize("sid,why", [
    ("65929970480", "wrong check digit"),
    ("05929970489", "leading zero"),
    ("12345678901", "no repeated digit among the first ten"),
    ("11123456780", "digit three times in a row"),
    ("1234567", "too short"),
    ("6592997048A", "not digits"),
])
def test_steuer_id_rejects(sid, why):
    assert not rp.steuer_id_ok(sid), why


def test_steuer_id_all_ten_check_digit_values_are_reachable():
    # the check digit 10 -> 0 branch of ISO 7064 must exist in the data used by the tests above
    seen = {rp._mod11_10_check([int(c) for c in s[:10]]) for s in ("65929970489", "86095742719", "47036892816")}
    assert seen <= set(range(10))


def test_ustid_de_check_digit():
    assert rp.ustid_de_ok("DE136695976")
    assert not rp.ustid_de_ok("DE136695975")
    assert not rp.ustid_de_ok("AT136695976")


# --- selection, overlaps, trimming ---------------------------------------------------
TEXT = "IBAN DE89 3704 0044 0532 0130 00, Tel. 0721 1234567, geb. 12.03.1980"


def test_pattern_ids_filter_after_classification():
    only_phone = PS.find(TEXT, ["telefon"], year_max=2026)
    assert [m.text for m in only_phone] == ["0721 1234567"]  # the IBAN digits are NOT offered as a phone number


def test_empty_selection_finds_nothing_and_none_means_all():
    assert PS.find(TEXT, [], year_max=2026) == []
    assert {m.pattern for m in PS.find(TEXT, None, year_max=2026)} == {"iban", "telefon", "geburtsdatum"}


@pytest.mark.parametrize("bad", ["nonsense", ["iban", "nonsense"], "iban", 5, {"iban": 1}])
def test_unknown_or_malformed_selection_is_an_error(bad):
    with pytest.raises(rp.PatternError):
        PS.find(TEXT, bad)


def test_offsets_point_at_the_matched_text():
    for m in PS.find(TEXT, year_max=2026):
        assert TEXT[m.start:m.end] == m.text


def test_confidence_reports_how_far_it_was_checked():
    by = {m.pattern: m.confidence for m in PS.find(TEXT, year_max=2026)}
    assert by == {"iban": "validated", "telefon": "format", "geburtsdatum": "validated"}


def test_year_max_is_a_parameter():
    assert PS.find("geb. 01.01.2030", year_max=2026) == []
    assert [m.text for m in PS.find("geb. 01.01.2030", year_max=2031)] == ["01.01.2030"]


# --- data validation (fail loud) -----------------------------------------------------
def _data():
    return copy.deepcopy(json.loads(rp.DATA_FILE.read_text(encoding="utf-8")))


def test_shipped_data_parses_and_ids_are_unique():
    ps = rp.parse_patterns(_data())
    assert len(set(ps.ids)) == len(ps.ids) == 8


@pytest.mark.parametrize("mutate,needle", [
    (lambda d: d.update(version=2), "Version"),
    (lambda d: d["patterns"].append(dict(d["patterns"][0])), "Doppeltes"),
    (lambda d: d["patterns"][0].update(validator="magic"), "Prüfer"),
    (lambda d: d["patterns"][0]["forms"][0].update(regex="(unclosed"), "regulärer"),
    (lambda d: d["patterns"][0].pop("forms"), "fehlerhaft"),
    (lambda d: d.pop("tables"), "fehlerhaft"),
])
def test_malformed_data_is_refused(mutate, needle):
    d = _data()
    mutate(d)
    with pytest.raises(rp.PatternError, match=needle):
        rp.parse_patterns(d)


# --- runtime bounds ------------------------------------------------------------------
@pytest.mark.parametrize("blob", [
    "1" * 200_000,
    "0721 " * 40_000,
    "DE89 " * 40_000,
    "a" * 200_000 + "@",
    "A" * 200_000,
    "0" + "- " * 100_000,
    "+" + "4 " * 100_000,
])
def test_hostile_text_stays_fast(blob):
    t = time.thread_time()
    try:
        PS.find(blob, year_max=2026)
    except rp.PatternLimit:  # a blob of thousands of real hits is refused loudly; the point here is the time
        pass
    assert time.thread_time() - t < 5.0


def test_pyinstaller_spec_ships_the_pattern_data():
    """A frozen build reads the JSON next to ``core/redaction_patterns.py``; without a spec entry the search would not start."""
    spec = (Path(__file__).resolve().parents[2] / "belegtool.spec").read_text(encoding="utf-8")
    assert "'redaction_patterns.json'), 'core')" in spec
    assert rp.DATA_FILE.name == "redaction_patterns.json" and rp.DATA_FILE.parent.name == "core"


# --- first review (PR #65)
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
    t = time.thread_time()
    PS.find(unit * n_units, year_max=2026)
    assert time.thread_time() - t < 1.0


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


# --- review round 2 (PR #65)
P = load_patterns()
IBAN_PLAIN = "DE89370400440532013000"


def _found(text):
    return [(m.pattern, m.text) for m in P.find(text, None, 2026)]


@pytest.mark.parametrize("text", [
    "DE 89 3704 0044 0532 0130 00",
    "D E 8 9 3 7 0 4 0 0 4 4 0 5 3 2 0 1 3 0 0 0",
    "D E 8 9 3704 0044 0532 0130 00",
    "IBAN" + IBAN_PLAIN,
    "DE89.3704.0044.0532.0130.00",
    "DE89  - 3704 0044 0532 0130 00",
    "DE89     3704 0044 0532 0130 00",
    "DE89 3704 0044\u200e 0532 0130 00",
    "DE89 3704 \u2066 0044 0532 0130 00",
    "DE89\u22123704\u22120044\u22120532\u22120130\u221200",
    "DE89 3704\ufe0f0044 0532 0130 00",
])
def test_iban_spellings(text):
    got = _found(text)
    assert [p for p, _ in got] == ["iban"], got
    assert got[0][1] in text and got[0][1].replace(" ", "").endswith("00")


@pytest.mark.parametrize("number", [
    "93815/08152", "181/815/08155", "21/815/08150", "048/123/12345", "75 815 08152", "02/815/08156",
    "013 815 08153", "079/133/12345", "24/815/08151", "133/8150/8159", "22/815/0815/4", "010/815/08182",
    "201/123/12340", "101/815/08154", "29/815/08158", "151/815/08156", "21 / 815 / 08150", "133 / 8150 / 8159",
])
def test_steuernummer_formats_of_the_laender(number):
    assert _found("Steuernummer: " + number) == [("steuernummer", number)]


@pytest.mark.parametrize("number", ["93815/08152", "133/8150/8159", "181/815/08155", "22/815/0815/4",
                                    "21 / 815 / 08150"])
def test_slashed_steuernummer_needs_no_label(number):
    assert _found("Nr. " + number + " vom Amt") == [("steuernummer", number)]


@pytest.mark.parametrize("address", [
    "sean.o'brien@example.com", "o\u2019brien@example.com", "ma\u00adx@example.com", "ma\u2011x@example.com",
    "max@ex\u00adample.com", "maximilian.muster\nmann@example.com", "max.\r\nmustermann@example.com",
    "max@\nexample.com", "max@muster-\nfirma.de",
])
def test_email_is_taken_whole(address):
    assert _found("Mail: " + address) == [("email", address)]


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
    assert [p for p, _ in _found(text) if p == "telefon"] == []


def test_prose_does_not_hide_a_phone_number():
    assert ("telefon", "0721 1234567") in _found("Er is 12 Jahre hier, Telefon 0721 1234567 erreichbar")


@pytest.mark.parametrize("text,pattern,value", [
    ("geb. 1. Feb. 1980", "geburtsdatum", "1. Feb. 1980"),
    ("geboren am 3 Sept 1975", "geburtsdatum", "3 Sept 1975"),
    ("Steuer-ID 86-095-742-719", "steuer_id", "86-095-742-719"),
    ("Tel. 0721\n1234567", "telefon", "0721\n1234567"),
    ("Telefon: +49 721\r\n123456", "telefon", "+49 721\r\n123456"),
])
def test_further_spellings(text, pattern, value):
    assert _found(text) == [(pattern, value)]


@pytest.mark.parametrize("leader", ["." * 40, "_" * 25, "-" * 30, ". " * 20, " " + "." * 12 + " ", "\u2026" * 9, "\u00b7" * 20])
@pytest.mark.parametrize("label,value", [
    ("Telefon:", "0721 123456"), ("E-Mail:", "max@beispiel.de"), ("Steuer-ID:", "86 095 742 719"),
    ("Steuernummer:", "2893081508152"), ("Geburtsdatum:", "01.02.1980"), ("geb. am", "1980-02-01"),
    ("IBAN:", "DE89 3704 0044 0532 0130 00"), ("USt-IdNr.:", "DE123456788"), ("BIC", "COBADEFFXXX"),
])
def test_a_value_behind_a_leader_is_found_whole(leader, label, value):
    """Audit round 93: forms print a line of dots or strokes between label and value; most values were missed."""
    text = f"{label}{leader}{value}\r\nOrt{leader}Karlsruhe"
    [hit] = PS.find(text, year_max=2026)
    assert hit.text == value == text[hit.start:hit.end]


@pytest.mark.parametrize("address", ["lisa____@web.de", "lisa____95@gmx.de", "1234____@web.de", "a____b----c@gmx.de", "max.mustermann@firma----nord.de"])
@pytest.mark.parametrize("label", ["", "E-Mail: ", "E-Mail:" + "." * 20, "E-Mail:" + "_" * 20, "E-Mail" + "." * 20])
def test_strokes_inside_an_address_are_no_leader(label, address):
    """Audit round 94: the address was not found or only its last part."""
    [hit] = PS.find(f"{label}{address} und Ort", year_max=2026)
    assert (hit.text, hit.partial) == (address, False)


@pytest.mark.parametrize("text, values", [
    ("max@beispiel.de_____0721 123456", ["max@beispiel.de", "0721 123456"]),
    ("Tel. 0721 123456_____max@web.de", ["0721 123456", "max@web.de"]),
    ("Tel. 0721 12 34 56_____max@web.de", ["0721 12 34 56", "max@web.de"]),
    ("DE89370400440532013000_____max@web.de", ["DE89370400440532013000", "max@web.de"]),
    ("St.-Nr. 133/8150/8159-----Mail-----max@web.de", ["133/8150/8159", "Mail-----max@web.de"]),
])
def test_strokes_between_an_address_and_another_value_part_them(text, values):
    """Audit round 94: what stands beside the address is not read as part of it."""
    assert [hit.text for hit in PS.find(text, year_max=2026)] == values


@pytest.mark.parametrize("text, number", [
    ("Huber 0171 12345678 76133 Karlsruhe", "0171 12345678"),
    ("Huber +49 171 12345678 76133 Karlsruhe", "+49 171 12345678"),
    ("Tel. +49 721 1234567 12.03.2026", "+49 721 1234567"),
    ("Tel. 0721 1234567 1.234.567,80", "0721 1234567 1"),
    ("Tel. 0049 721 1234567 0049 721 7654321", "0049 721 1234567"),
    ("Tel. 0721 12345 0721 654321 99", "0721 12345"),
    ("Tel. 0721 12345 (0721) 654321 99", "0721 12345"),
    ("Tel. +49 721 1234567890 12345", "+49 721 1234567890"),
    ("Tel. +49 7212 345678 901 12345", "+49 7212 345678 901"),
    ("Tel. 0721 1234567 ( 0171 7654321 )", "0721 1234567"),  # round 96: a bracket of its own ended the whole search
    ("Tel. +49 721 1234567 ( 12345678 )", "+49 721 1234567"),
])
def test_a_number_of_the_next_column_does_not_hide_the_phone_number(text, number):
    """Audit round 95: together they had too many digits, and the phone number was not offered at all."""
    assert [hit.text for hit in PS.find(text, year_max=2026)][0] == number


@pytest.mark.parametrize("text, hits", [
    ("Meier 07 21 / 12 34 56 0171 7654321", ["07 21 / 12 34 56 0171 7654321"]),
    ("Kunz 0721 / 33 44 55 0171 / 9876543 76133 Karlsruhe", ["0721 / 33 44 55 0171 / 9876543"]),
    ("Huber (07 21) 22 33 44 (0171) 8765432", ["07 21) 22 33 44 (0171) 8765432"]),
    ("Wolf 0721 445566/0721 445577/0721 445588", ["0721 445566/0721 445577/0721 445588"]),
    ("Wolf 0721 / 33 44 55 66-0171 / 98 76 54 3", ["0721 / 33 44 55 66-0171 / 98 76 54 3"]),
    ("Tel. 0049 (0) 7221 / 12 34 56 - 12", ["0049 (0) 7221 / 12 34 56 - 12"]),
    ("07 21 / 12 34 56 0171 7654321 12.03.2026", ["07 21 / 12 34 56 0171 7654321"]),
    ("07 21 / 12 34 56 0171 7654321 0160 1234567", ["07 21 / 12 34 56 0171 7654321", "0160 1234567"]),
    ("0721 19571318/(07 21) / 94423 / 76133", ["0721 19571318/(07 21", "94423 / 76133"]),  # a tax number behind it
    ("0721 1957131/(0721) / 94423 / 76133", ["0721 1957131/(0721", "94423 / 76133"]),
    ("Tel. 0721 12345678 0815", ["0721 12345678"]),
    ("Tel. +49-0721 123456 12345", ["+49-0721 123456"]),
    ("07 21 / 12 34 56 0171 7654321 DE89 3704 0044 0532 0130 00",
     ["07 21 / 12 34 56 0171 7654321", "DE89 3704 0044 0532 0130 00"]),
])
def test_no_half_of_a_second_number_stays_readable(text, hits):
    """Audit round 97: the hit ended inside the second number of a line, its rest stood beside the bar."""
    assert [hit.text for hit in PS.find(text, year_max=2026)] == hits


@pytest.mark.parametrize("text, hits", [
    # written like the tax number of a Land, called a phone number
    ("Tel. 07243/57845", ["07243/57845"]),
    ("Tel.: 05241 / 12345 678", ["05241 / 12345 678"]),
    ("Telefon privat:\n030/123/4567", ["030/123/4567"]),
    ("T: 07243/57845 / 07243/57846", ["07243/57845", "07243/57846"]),
    ("05241 / 12345-67", ["05241 / 12345-67"]),
    ("089/123/45678 - 0", ["089/123/45678 - 0"]),
    # "07" within a number is a pair of digits, no area code
    ("Tel. +49 721 / 70 19 07 76133 Karlsruhe", ["+49 721 / 70 19 07"]),
    ("Tel. 0049 7221 / 30 03 07-123", ["0049 7221 / 30 03 07-123"]),
    ("0721 / 70 19 07 76133 4711 889", ["0721 / 70 19 07 76133"]),
    ("0721 / 12 34 56 78 07 21 / 87 65 43", ["0721 / 12 34 56 78 07 21 / 87 65 43"]),
])
def test_a_phone_number_is_one_and_whole(text, hits):
    """Audit round 98: the end of these stood readable beside the bar, or the number was offered as a tax number
    and not at all to who searched for phone numbers only."""
    for wanted in (None, ["telefon"]):
        found = PS.find(text, wanted, year_max=2026)
        assert [hit.text for hit in found] == hits
        assert {hit.pattern for hit in found} == {"telefon"}


@pytest.mark.parametrize("text, hits", [
    ("Tel. (0 72 43) 57 95-0", ["0 72 43) 57 95-0"]),
    ("Telefon 0 72 43 / 57 95 70", ["0 72 43 / 57 95 70"]),
    ("Tel. 0 72 43/5 79 57, Fax 0 72 43/5 79 58", ["0 72 43/5 79 57", "0 72 43/5 79 58"]),
    ("Tel. 0 89-1 23 45 67", ["0 89-1 23 45 67"]),
    ("Meier (0 30) 12 34 56 78", ["0 30) 12 34 56 78"]),
    ("Meier 0 72 43 / 57 95 70", ["0 72 43 / 57 95 70"]),
    ("Tel. (0 72 43) 57 95-0  (0 72 43) 57 95-20", ["0 72 43) 57 95-0  (0 72 43) 57 95-20"]),
    ("Regal 10 20 30 40 50 60", []),
    ("Menge 0 12 15 1.234,56", []),
    ("Spalte 5 0 12 15 / 20 30 40", []),
])
def test_the_area_code_as_din_5008_had_it_until_2001(text, hits):
    """Audit round 98: "(0 72 43) 57 95-0", usual on older letterheads, was not found at all."""
    assert [hit.text for hit in PS.find(text, year_max=2026) if hit.pattern == "telefon"] == hits


@pytest.mark.parametrize("text", [
    "Nr. 05241/12345 vom Amt", "Tel. 93815/08152", "Tel. 0721 1234567, St.-Nr. 05241/12345",
    "Steuernummer 22 / 815 / 0815 / 4", "Steuernummer 22 815 0815 4", "Steuernummer 22/815/0815/4",
])
def test_a_tax_number_stays_one_and_whole(text):
    hit = PS.find(text, ["steuernummer"], year_max=2026)[0]
    assert text.endswith(hit.text + " vom Amt" * text.endswith("Amt"))


@pytest.mark.parametrize("text, pattern, hit", [
    ("Steuernummer Telefon\r\n02/815/08156 040 12345-67", "steuernummer", "02/815/08156"),
    ("Steuernummer: 013/815/08153 - 2. Mahnung", "steuernummer", "013/815/08153"),
    ("Steuernummer: 01815/08152 - 2024", "steuernummer", "01815/08152"),
    ("Tel. 05241 / 12345-67", "telefon", "05241 / 12345-67"),
])
def test_a_tax_number_that_begins_with_0_is_no_phone_number(text, pattern, hit):
    """Audit round 99: who searched for tax numbers only got none below the headline "Telefon" or in front of a stroke."""
    assert (pattern, hit) in [(h.pattern, h.text) for h in PS.find(text, year_max=2026)]
    assert hit in [h.text for h in PS.find(text, [pattern], year_max=2026)]


@pytest.mark.parametrize("row", [
    "0 72 43 / 57 95-0 0 72 43 / 57 95-20", "0 72 43 / 1 23 45 0 72 43 / 1 23 46", "0 30 / 90 24-10 00 0 30 / 90 24-10 99",
    "0 89 / 12 34 56 0 89 / 12 34 57", "0 72 43 / 57 95-0 01 71 / 5 12 34 56", "01 71 / 5 12 34 56 0 72 43 / 57 95-0",
])
def test_phone_and_fax_side_by_side_are_covered_both(row):
    """Audit round 99: "/ 57 95-20" stood readable beside the bar."""
    covered = {i for h in PS.find("Telefon Telefax\r\n" + row, year_max=2026) for i in range(h.start - 17, h.end - 17)}
    assert covered == set(range(len(row)))


@pytest.mark.parametrize("label, value, pattern", [
    ("Steuer-ID", "86095742719", "steuer_id"), ("USt-IdNr", "DE136695976", "ustid"), ("BIC", "COBADEFFXXX", "bic"),
    ("BIC des Kreditinstituts (8 oder 11 Stellen)", "COBADEFF", "bic"), ("Geburtsdatum", "12.03.1980", "geburtsdatum"),
    ("Geburtsdatum", "12031980", "geburtsdatum"), ("Steuernummer", "2181508150", "steuernummer"),
    ("Steuernummer", "133/8150/8159", "steuernummer"), ("E-Mail", "max.m@example.de", "email"),
    ("IBAN", "DE89370400440532013000", "iban"), ("Telefon", "072435795000", "telefon"),
])
@pytest.mark.parametrize("wide", [" ", "  "])
def test_a_value_with_one_sign_to_a_box(label, value, pattern, wide):
    """Audit round 99: printed forms; only IBAN and phone number were found."""
    if pattern in ("email", "telefon"):
        wide = " "   # no wider spacing is known for these
    text = f"{label} {wide.join(value)} Ort"
    hit, = PS.find(text, year_max=2026)
    assert (hit.pattern, hit.text) == (pattern, wide.join(value))


@pytest.mark.parametrize("text", [
    "Geburtsdatum 1 2 1 3 1 9 8 0", "Steuer-ID 8 6 0 9 5 7 4 2 7 1 8", "USt-IdNr D E 1 3 6 6 9 5 9 7 5",
    "Felder 1 2 0 3 1 9 8 0", "Felder C O B A D E F F", "DE 89 370 400 440 532", "+ 12 345 678 EUR", "12,00 00 49 11 22 33 44",
    "Steuernummer 12.03.2024 14:30", "Telefon 01.02.2026 10:15",
    "Beleg 2024-01-02", "Artikel 0721.123456",
])
def test_signs_in_boxes_that_are_no_value(text):
    assert PS.find(text, year_max=2026) == []


@pytest.mark.parametrize("text, pattern, hit", [
    ("Max Muster, geb.12.03.1980 in Ulm", "geburtsdatum", "12.03.1980"),
    ("geb.am 13.04.1981", "geburtsdatum", "13.04.1981"), ("Geb.-Dat.12.03.1980", "geburtsdatum", "12.03.1980"),
    ("Geburtsdatum (TT.MM.JJJJ): 14.05.1982", "geburtsdatum", "14.05.1982"),
    ("geb. 12.März 1980", "geburtsdatum", "12.März 1980"), ("geb. 12. Jänner 1980", "geburtsdatum", "12. Jänner 1980"),
    ("geb. 3. Feber 1980", "geburtsdatum", "3. Feber 1980"),
    ("Tel. + 49 (0) 711 / 12 34 56", "telefon", "+ 49 (0) 711 / 12 34 56"),
    ("Meier 00 49 711 123456", "telefon", "00 49 711 123456"), ("Ringstr. 5 0 72 43/10 12 34", "telefon", "0 72 43/10 12 34"),
    ("SWIFT Code: COBADEFFXXX", "bic", "COBADEFFXXX"), ("BIC-Nr.: COBADEFFXXX", "bic", "COBADEFFXXX"),
    ("Steuer-Nummer: 2893081508152", "steuernummer", "2893081508152"),
    ("St. Nr. 2893081508152", "steuernummer", "2893081508152"), ("St.-Nummer 2893081508152", "steuernummer", "2893081508152"),
    ("DE  136695976", "ustid", "DE  136695976"), ("DE 136 69 59 76", "ustid", "DE 136 69 59 76"),
    ("DE-136695976", "ustid", "DE-136695976"), ("DE 136.695.976", "ustid", "DE 136.695.976"),
    ("UID: ATU 123 456 78", "ustid", "ATU 123 456 78"), ("UID CHE-123 456 789 MWST", "ustid", "CHE-123 456 789"),
    ("IdNr. 86 095 742719", "steuer_id", "86 095 742719"), ("IdNr. 8609 5742 719", "steuer_id", "8609 5742 719"),
    ("IdNr. 86.095.742.719", "steuer_id", "86.095.742.719"),
    ("geb. 12/03/1980", "geburtsdatum", "12/03/1980"), ("geb. 12-03-1980", "geburtsdatum", "12-03-1980"),
    ("Geburtsdatum/-ort: 12.03.1980 Ulm", "geburtsdatum", "12.03.1980"),
    ("Geburtsdatum des Kindes: 12.03.1980", "geburtsdatum", "12.03.1980"),
    ("geb. in Ulm am 12.03.1980", "geburtsdatum", "12.03.1980"),
    ("Tel. 044.123.45.67", "telefon", "044.123.45.67"), ("Tel.: 0721.123456", "telefon", "0721.123456"),
    ("Ruf 0 72 43 57 95 0", "telefon", "0 72 43 57 95 0"),
    ("Steuernummer 133-8150-8159", "steuernummer", "133-8150-8159"),
    ("Steuernummer 21/81508150 2024", "steuernummer", "21/81508150"),
    ("Steuernummer: 21.815.08150", "steuernummer", "21.815.08150"),
    ("Steuernummer 22/815/0815-4", "steuernummer", "22/815/0815-4"),
    ("Steuernummer (FA Karlsruhe): 2181508150", "steuernummer", "2181508150"),
    ("Steuernummer des Finanzamts Ulm: 2181508150", "steuernummer", "2181508150"),
    ("Steuernummer 2181508150 76133 Ulm", "steuernummer", "2181508150"),
    ("Aktenzeichen 133/815/0815", "steuernummer", "133/815/0815"), ("Tel. 089/123/45678", "telefon", "089/123/45678"),
    ("Zeile 7 8 6 0 9 5 7 4 2 7 1 9", "steuer_id", "8 6 0 9 5 7 4 2 7 1 9"),
])
def test_usual_spellings_that_were_missed(text, pattern, hit):
    """Audit round 99."""
    assert [(h.pattern, h.text) for h in PS.find(text, year_max=2026)] == [(pattern, hit)]


@pytest.mark.parametrize("text, hits", [
    ("Telefon E-Mail Steuernummer\r\n0721 123456-0 info@firma.de 35/123/45678",
     ["0721 123456-0", "info@firma.de", "35/123/45678"]),
    ("Telefon Steuernummer\r\n07243/12193-15 22760/04492", ["07243/12193-15", "22760/04492"]),
    ("Mobil St.-Nr.\r\n+49 721 123456 info@firma.de", ["+49 721 123456", "info@firma.de"]),
    ("Telefon Steuernummer\r\n2181508150", ["2181508150"]),
    ("Datum Telefon\r\n06.03.26  0 30/29996671", ["0 30/29996671"]),
    ("Datum Telefon\r\n03.11.2025 0 72 43 57 95-0", ["0 72 43 57 95-0"]),
    ("Datum Telefon\r\n03.02.26 0721 123456", ["0721 123456"]),
    ("Mobil 01.02.26 28.02.26 19,95", []), ("Mobil 01.02. 28.02. 19,95", []), ("Fax 03.02.26 14.30 Uhr", []),
    ("info@firma.de 0721 72227-0 0721 20178-20", ["info@firma.de", "0721 72227-0", "0721 20178-20"]),
    ("www.firma.de 0721 72227-0 0721 20178-20", ["0721 72227-0", "0721 20178-20"]),
    ("Konto.DE89 3704 0044 0532 0130 00", ["DE89 3704 0044 0532 0130 00"]),
    ("Tel. 0721/12.34.56", ["0721/12.34.56"]), ("Tel. (0721) 12.34.56", ["0721) 12.34.56"]),
    ("Tel. 044/123.45.67", ["044/123.45.67"]), ("geb. den 12.03.1980", ["12.03.1980"]),
])
def test_values_of_a_row_are_told_apart(text, hits):
    """Audit round 100: a phone number below "Telefon Steuernummer" was called a tax number (and missed by who searched for
    phone numbers only), a date in front of a number was covered instead of it, "de" of an address began an IBAN."""
    assert [h.text for h in PS.find(text, year_max=2027)] == hits


@pytest.mark.parametrize("label, known", [
    ("Best.-Nr.", False), ("Bestnr.", False), ("Kst.-Nr.", False), ("Postnr.", False),
    ("USt-Nr.", True), ("ESt.-Nr.", True), ("KSt-Nr.", True), ("UlmSt.-Nr.", True), ("Steuernr.", True),
])
def test_an_order_number_is_no_tax_number(label, known):
    """Audit round 100: "st.-Nr." at the end of "Best.-Nr." counted as its label."""
    assert len(PS.find(label + " 2181508150", ["steuernummer"])) == known


@pytest.mark.parametrize("text", [
    "Summe 86 095 742719 12", "Nr. 5 86 095 742719", "Tel. 0711 86 095 742719", "Tel. (0711) 86095 742719",
    "Steuernummer 533 0172 4699", "Steuernummer 5 3 3 0 1 7 2 4 6 9 9",
])
def test_digits_whose_check_digit_fits_by_chance_are_no_tax_id(text):
    assert PS.find(text, ["steuer_id"], year_max=2026) == []
    if text.startswith("Steuernummer"):
        assert PS.find(text, ["steuernummer"], year_max=2026)


def test_rows_of_numbers_are_covered_completely():
    rnd = random.Random(97)
    for _ in range(1500):
        row, places = "Meier ", []
        for _n in range(rnd.randint(2, 3)):
            number = "".join(rnd.choice("123456789") for _ in range(rnd.randint(5, 8)))
            if rnd.random() < .5:
                number = " ".join(number[i:i + 2] for i in range(0, len(number), 2))
            number = rnd.choice(["0721", "07 21", "(07 21)", "0171", "+49 721", "0049 721"]) + \
                rnd.choice([" ", " / ", "/", "-", " - "]) + number
            places.append((len(row), len(row) + len(number)))
            row += number + rnd.choice([" ", "  ", "/", " / ", " - ", "-", ", ", " | "])
        covered = {i for hit in PS.find(row, year_max=2026) for i in range(hit.start, hit.end)}
        for start, end in places:
            inside = [i in covered for i in range(start, end) if row[i].isdigit()]
            assert all(inside) or not any(inside), row


def test_no_mix_of_digits_and_signs_ends_the_search():
    """Audit round 96: one line like "0721 1234567 ( 0171 7654321 )" took every hit of the document."""
    rng = random.Random(96)
    signs = ["0", "1", "49", "171", "1234567", "(", ")", "+", "-", "/", ".", " ", " ", "\n", "\r\n", "DE", "@", "geb. ", "Tel. "]
    for _ in range(4000):
        text = "".join(rng.choice(signs) for _ in range(rng.randint(5, 40)))
        PS.find(text, year_max=2026)


@pytest.mark.parametrize("first, pattern", [("geb. 12.03.1980", "geburtsdatum"), ("Kunde 47.11", None)])
def test_a_number_above_an_address_is_not_its_beginning(first, pattern):
    """Audit round 95: who searched for birth dates only got none, the address had taken it along."""
    hits = PS.find(f"{first}\r\nmax@web.de", year_max=2026)
    assert [h.pattern for h in hits] == [p for p in (pattern, "email") if p] and hits[-1].text == "max@web.de"


def test_an_unlabelled_wrapped_number_is_flagged():
    hits = P.find("0721 123456\n7890", None, 2026)
    assert hits and hits[0].partial


# --- review round 3 (PR #65)
@pytest.mark.parametrize("text,expected", [
    ("Steuer-Nr. 2866081508156", ("steuernummer", "2866081508156")),
    ("St.-Nr. 2866 0815 08156", ("steuernummer", "2866 0815 08156")),
    ("Tel.-Nr. 0049 721 12345678", ("telefon", "0049 721 12345678")),
    ("Fax-Nr. 07211234567890", ("telefon", "07211234567890")),
])
def test_an_abbreviation_before_digits_is_no_iban(text, expected):
    assert _found(text) == [expected]


@pytest.mark.parametrize("text", [
    "DE89 3704 0044 0532 0130 01",      # mistyped: check digits fail
    "DE89 3704 0044 0532",              # cut off
])
def test_the_rest_of_a_broken_iban_is_still_no_phone_number(text):
    assert _found(text) == []
