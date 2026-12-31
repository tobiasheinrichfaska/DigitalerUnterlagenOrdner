# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit round 60: "Speichern unter" onto a file another window has open was accepted; the next save
of that window then silently replaced it, while the first document counted as saved."""

import base64

import pytest

from core.api import CoreApi
from tests.helpers import create_valid_pdf

REFUSED = "Diese Datei ist in einem anderen Fenster geöffnet. Bitte einen anderen Namen wählen."


def _document(api, tmp_path, name):
    beleg = tmp_path / f"{name}.pdf"
    beleg.write_bytes(create_valid_pdf())
    sid = api.open()["session"]
    assert api.import_paths(sid, [str(beleg)])["ok"]
    return sid


@pytest.fixture
def two(tmp_path):
    api = CoreApi()
    return api, _document(api, tmp_path, "a"), _document(api, tmp_path, "b"), tmp_path / "m.belegtool"


def test_save_as_onto_a_file_open_in_another_window_is_refused(two):
    api, a, b, target = two
    assert api.save(a, str(target))["ok"]
    before = target.read_bytes()
    answer = api.save(b, str(target))
    assert (answer["ok"], answer["error"]) == (False, REFUSED)
    assert target.read_bytes() == before and api.document_path(b) is None
    assert api.save(a, str(target))["ok"]  # its own window still saves


def test_it_is_free_again_once_that_window_is_closed(two):
    api, a, b, target = two
    assert api.save(a, str(target))["ok"]
    api.close_session(a)
    assert api.save(b, str(target))["ok"]


def test_the_pdf_tool_refuses_it_too(two, tmp_path):
    api, a, _b, target = two
    assert api.save(a, str(target))["ok"]
    first, second = tmp_path / "eins.pdf", tmp_path / "zwei.pdf"
    for path in (first, second):
        path.write_bytes(create_valid_pdf())
    api.open(path=str(second))
    tool = api.open(path=str(first))["session"]
    data = base64.b64encode(create_valid_pdf()).decode()
    answer = api.save_pdf_as(tool, data, str(second))
    assert (answer["ok"], answer["error"]) == (False, REFUSED)
    assert api.save_pdf_as(tool, data, str(tmp_path / "drei.pdf"))["ok"]


def test_opening_a_file_another_window_has_open_says_so(two):
    """Audit round 61: both windows saved over each other without a word."""
    api, a, _b, target = two
    assert api.save(a, str(target))["ok"]
    assert "bereits in einem anderen Fenster geöffnet" in api.open(path=str(target))["notice"]


def test_opening_it_again_in_its_own_window_says_nothing(two):
    api, a, _b, target = two
    assert api.save(a, str(target))["ok"]
    assert "notice" not in api.open(a, str(target))
