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
    (PermissionError(errno.EACCES, "Permission denied", "x"), "Im Zielordner darf nicht geschrieben werden"),
    (OSError(errno.EROFS, "Read-only file system", "x"), "Im Zielordner darf nicht geschrieben werden"),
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


HELD = PermissionError(errno.EACCES, "Permission denied")


def test_a_file_that_is_there_may_be_open_elsewhere(opened, monkeypatch):
    api, sid, tmp = opened
    (tmp / "a.belegtool").write_bytes(b"x")
    monkeypatch.setattr("core.bridge.save_belegtool", _raising(HELD))
    assert "in einem anderen Programm geöffnet" in api.save(sid, str(tmp / "a.belegtool"))["error"]


# --- audit round 59: the first version of these texts named the wrong file or the wrong cause ---

def test_a_split_export_names_the_part_that_is_held_open(opened, monkeypatch):
    api, sid, tmp = opened
    beleg = tmp / "in" / "Zwei.pdf"
    beleg.write_bytes(create_valid_pdf())
    assert api.import_paths(sid, [str(beleg)])["ok"]
    target, options = str(tmp / "Export.pdf"), {"split_pages": 1}
    first = api.export(sid, target, None, options)
    assert first["ok"], first
    held = str(tmp / "Export_Teil_2.pdf")
    assert os.path.isfile(held)
    real = os.replace

    def replace(src, dst):
        if dst == held:
            raise PermissionError(errno.EACCES, "Permission denied", src, None, dst)
        return real(src, dst)
    monkeypatch.setattr(os, "replace", replace)
    answer = api.export(sid, target, None, {**options, "overwrite": True})
    assert answer["error"].startswith("Export_Teil_2.pdf: ") and "geöffnet" in answer["error"]


@pytest.mark.parametrize("where,text", [("fehlt/a.belegtool", "Zielordner nicht gefunden"),
                                        ("a.belegtool", "Im Zielordner darf nicht geschrieben werden"),
                                        ("M" * 240 + ".belegtool", "Pfad ist zu lang")])
def test_not_found_is_told_apart(opened, monkeypatch, where, text):
    api, sid, tmp = opened
    monkeypatch.setattr("core.bridge.save_belegtool", _raising(FileNotFoundError(errno.ENOENT, "No such file")))
    assert text in api.save(sid, str(tmp / where))["error"]


def test_the_place_of_the_only_good_version_is_named(opened, monkeypatch):
    from formats import pdf_storage
    api, sid, tmp = opened
    target = tmp / "M.belegtool"
    target.write_bytes(b"alte Fassung")
    monkeypatch.setattr(pdf_storage.os, "replace", _raising(HELD))
    monkeypatch.setattr(pdf_storage, "_overwrite_in_place", _raising(OSError(errno.ENOSPC, "No space left")))
    real = os.fsync

    def fsync(fd):  # the drive is full once the target itself is being written
        if target.read_bytes() != b"alte Fassung":
            raise OSError(errno.ENOSPC, "No space left on device")
        return real(fd)
    monkeypatch.setattr(pdf_storage.os, "fsync", fsync)
    answer = api.save(sid, str(target))
    baks = [f for f in os.listdir(tmp) if f.endswith(".bak")]
    assert len(baks) == 1 and (tmp / baks[0]).read_bytes() == b"alte Fassung"
    assert "kein Platz mehr frei" in answer["error"] and f"vorherige Fassung: {tmp / baks[0]}" in answer["error"]


def test_a_name_near_the_length_limit_can_be_saved_and_exported(opened):
    api, sid, tmp = opened  # the temporary name was 37 characters longer than the target
    name = "M" * 240
    for answer in (api.save(sid, str(tmp / f"{name}.belegtool")), api.export(sid, str(tmp / f"{name}.pdf"))):
        assert answer["ok"], answer
    assert sorted(os.listdir(tmp)) == [f"{name}.belegtool", f"{name}.pdf", "in"]


def test_a_held_file_with_a_long_path_is_reported_as_held(opened, monkeypatch):
    """Audit round 60: the names of the safety copy were still too long, which hid the real reason."""
    from formats import pdf_storage
    api, sid, tmp = opened
    target = tmp / ("M" * 215 + ".belegtool")
    target.write_bytes(b"alte Fassung")
    monkeypatch.setattr(pdf_storage.os, "replace", _raising(HELD))
    real = open

    def held(path, mode="r", *a, **k):
        if str(path) == str(target) and "+" in mode:
            raise HELD
        return real(path, mode, *a, **k)
    monkeypatch.setattr(pdf_storage, "open", held, raising=False)
    assert "in einem anderen Programm geöffnet" in api.save(sid, str(target))["error"]
    assert target.read_bytes() == b"alte Fassung" and sorted(os.listdir(tmp)) == [target.name, "in"]
