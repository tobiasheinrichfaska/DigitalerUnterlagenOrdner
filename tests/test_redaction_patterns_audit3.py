# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Regression tests for review round 3 of the pure pattern search (PR #65): the IBAN shadow must not
swallow tax or phone numbers after an abbreviation like "Nr"."""

import pytest

from core.redaction_patterns import load_patterns

P = load_patterns()


def _find(text):
    return [(m.pattern, m.text) for m in P.find(text, None, 2026)]


@pytest.mark.parametrize("text,expected", [
    ("Steuer-Nr. 2866081508156", ("steuernummer", "2866081508156")),
    ("St.-Nr. 2866 0815 08156", ("steuernummer", "2866 0815 08156")),
    ("Tel.-Nr. 0049 721 12345678", ("telefon", "0049 721 12345678")),
    ("Fax-Nr. 07211234567890", ("telefon", "07211234567890")),
])
def test_an_abbreviation_before_digits_is_no_iban(text, expected):
    assert _find(text) == [expected]


@pytest.mark.parametrize("text", [
    "DE89 3704 0044 0532 0130 01",      # mistyped: check digits fail
    "DE89 3704 0044 0532",              # cut off
])
def test_the_rest_of_a_broken_iban_is_still_no_phone_number(text):
    assert _find(text) == []
