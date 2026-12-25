# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit round 58: a save or export that cannot write says so in German and names a way out,
instead of "[Errno 13] Permission denied: 'C:\\\\...'"."""

import errno
import os

import pytest

from core.api import CoreApi
from tests.helpers import create_valid_pdf

CASES = [
    (PermissionError(errno.EACCES, "Permission denied", "x"), "in einem anderen Programm geöffnet oder schreibgeschützt"),
    (OSError(errno.EROFS, "Read-only file system", "x"), "in einem anderen Programm geöffnet oder schreibgeschützt"),
    (FileNotFoundError(errno.ENOENT, "No such file", "x"), "Zielordner nicht gefunden"),
    (OSError(errno.ENOSPC, "No space left on device", "x"), "kein Platz mehr frei"),
]


@pytest.fixture
def opened(tmp_path):
    api = CoreApi()
    sid = api.open()["session"]
    beleg = tmp_path / "in" / "Beleg.pdf"
    beleg.parent.mkdir()
    beleg.write_bytes(create_valid_pdf())
    assert api.import_paths(sid, [str(beleg)])["ok"]
    return api, sid, tmp_path


def _raising(exc):
    def fail(*_a, **_k):
        raise exc
    return fail


@pytest.mark.parametrize("exc,text", CASES)
@pytest.mark.parametrize("op", ["save", "export"])
def test_a_failed_write_is_explained(opened, monkeypatch, op, exc, text):
    api, sid, tmp = opened
    if op == "save":
        monkeypatch.setattr("core.bridge.save_belegtool", _raising(exc))
        answer = api.save(sid, str(tmp / "Mappe 1.belegtool"))
        name = "Mappe 1.belegtool"
    else:
        monkeypatch.setattr("formats.toc_export.export_pdf", _raising(exc))
        answer = api.export(sid, str(tmp / "Mappe 1.pdf"))
        name = "Mappe 1.pdf"
    assert answer["ok"] is False
    assert answer["error"].startswith(f"{name}: ") and text in answer["error"]
    assert "Errno" not in answer["error"] and str(tmp) not in answer["error"]


def test_other_failures_keep_their_reason(opened, monkeypatch):
    api, sid, tmp = opened
    monkeypatch.setattr("core.bridge.save_belegtool", _raising(ValueError("Baum zu tief")))
    assert api.save(sid, str(tmp / "a.belegtool"))["error"] == "Baum zu tief"
    assert os.listdir(tmp) == ["in"]
