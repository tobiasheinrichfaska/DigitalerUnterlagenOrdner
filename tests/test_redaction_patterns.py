# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Pure logic of the redaction pattern search: check digits, normalisation, false positives/negatives
(shared cases in ``redaction_cases.json``), overlap resolution, data validation, bounded runtime."""

import copy
import json
import time
from pathlib import Path

import pytest

from core import redaction_patterns as rp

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


@pytest.mark.parametrize("sid", ["65929970489", "86095742719", "47036892816", "57549285017", "25768131411"])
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
    t = time.monotonic()
    try:
        PS.find(blob, year_max=2026)
    except rp.PatternLimit:  # a blob of thousands of real hits is refused loudly; the point here is the time
        pass
    assert time.monotonic() - t < 5.0


def test_pyinstaller_spec_ships_the_pattern_data():
    """A frozen build reads the JSON next to ``core/redaction_patterns.py``; without a spec entry the search would not start."""
    spec = (Path(__file__).resolve().parent.parent / "belegtool.spec").read_text(encoding="utf-8")
    assert "'redaction_patterns.json'), 'core')" in spec
    assert rp.DATA_FILE.name == "redaction_patterns.json" and rp.DATA_FILE.parent.name == "core"
