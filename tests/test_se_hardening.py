# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""bb3 SE-1..SE-5 (planted symlinks / spoofed guard files / permission loss) + R14-1/R14-2."""
import errno
import json
import os
import stat
import sys

import pytest

from core.api import CoreApi
from formats import pdf_storage as ps
from formats import toc_export as te

posix = pytest.mark.skipif(sys.platform == "win32", reason="POSIX permission/symlink semantics")


def _deny_replace(monkeypatch):
    def deny(a, b):
        raise PermissionError(errno.EACCES, "held")
    monkeypatch.setattr(os, "replace", deny)


@pytest.fixture(autouse=True)
def _guard_dir(tmp_path, monkeypatch):
    import infra.settings as st
    monkeypatch.setattr(st, "guard_dir", lambda: _mk(tmp_path / "guarddir"))


def _mk(p):
    os.makedirs(p, mode=0o700, exist_ok=True)
    return str(p)


# ---------------- SE-1 ----------------
@posix
def test_se1_stage_tmp_does_not_follow_planted_symlink(tmp_path):
    victim = tmp_path / "important.txt"
    victim.write_bytes(b"PRECIOUS")
    exp = tmp_path / "Export.pdf"
    for name in (f"Export.pdf.tmp-{os.getpid()}", f"Export.pdf.bak-{os.getpid()}"):
        os.symlink(victim, tmp_path / name)
    exp.write_bytes(b"OLD")
    te._write_atomic(str(exp), b"%PDF-NEW")
    assert victim.read_bytes() == b"PRECIOUS"
    assert exp.read_bytes() == b"%PDF-NEW"


@posix
def test_se1_unique_tmp_name_is_exclusive_and_private(tmp_path):
    t = str(tmp_path / "a.belegtool")
    a, b = ps.unique_tmp_name(t), ps.unique_tmp_name(t)
    assert a != b
    assert stat.S_IMODE(os.lstat(a).st_mode) == 0o600


# ---------------- SE-2 ----------------
@posix
def test_se2_write_file_atomic_keeps_mode(tmp_path):
    t = tmp_path / "doc.belegtool"
    t.write_bytes(b"x")
    os.chmod(t, 0o600)
    ps.write_file_atomic(str(t), b"y")
    assert stat.S_IMODE(os.stat(t).st_mode) == 0o600 and t.read_bytes() == b"y"


@posix
def test_se2_export_keeps_mode_and_new_file_gets_normal_mode(tmp_path):
    t = tmp_path / "Export.pdf"
    t.write_bytes(b"x")
    os.chmod(t, 0o600)
    te._write_atomic(str(t), b"y")
    assert stat.S_IMODE(os.stat(t).st_mode) == 0o600
    n = tmp_path / "new.pdf"
    te._write_atomic(str(n), b"z")
    um = os.umask(0); os.umask(um)
    assert stat.S_IMODE(os.stat(n).st_mode) == 0o666 & ~um


@posix
def test_se2_temp_is_private_while_written(tmp_path):
    t = str(tmp_path / "doc.belegtool")
    open(t, "wb").write(b"x")
    tmp = te._stage_tmp(t, b"data")
    assert stat.S_IMODE(os.stat(tmp).st_mode) == 0o600
    os.remove(tmp)


# ---------------- SE-3 / SE-4 / SE-5 ----------------
def _plant_spoof(tmp_path, T):
    """Old predictable protocol + well-named forged pair with bogus markers."""
    open(T + ".bak", "wb").write(b"ATTACKER-CONTENT")
    open(T + ".swapwip", "wb").write(b"1")
    u = "a" * 32
    open(f"{T}.{u}.bak", "wb").write(b"ATTACKER-CONTENT")
    open(f"{T}.{u}.swapwip", "w").write(json.dumps({"uuid": u, "sha256": "0" * 64, "target": T}))
    u2 = "b" * 32
    open(f"{T}.{u2}.bak", "wb").write(b"ATTACKER-CONTENT")
    open(f"{T}.{u2}.swapwip", "wb").write(b"garbage")


def test_se3_spoofed_guard_files_never_restored(tmp_path, monkeypatch):
    T = os.path.realpath(str(tmp_path / "doc.belegtool"))
    open(T, "wb").write(b"GOOD")
    _plant_spoof(tmp_path, T)
    _deny_replace(monkeypatch)
    ps.write_file_atomic(T, b"NEW")
    assert open(T, "rb").read() == b"NEW"


@posix
def test_se3_fifo_and_symlink_bak_do_not_hang_or_overwrite(tmp_path, monkeypatch):
    T = os.path.realpath(str(tmp_path / "doc.belegtool"))
    open(T, "wb").write(b"GOOD")
    victim = tmp_path / "important.txt"
    victim.write_bytes(b"PRECIOUS")
    os.mkfifo(T + ".bak")
    u = "c" * 32
    os.symlink(victim, f"{T}.{u}.bak")
    open(f"{T}.{u}.swapwip", "w").write(json.dumps({"uuid": u, "sha256": "0" * 64, "target": T}))
    _deny_replace(monkeypatch)
    ps.write_file_atomic(T, b"NEW")
    assert open(T, "rb").read() == b"NEW" and victim.read_bytes() == b"PRECIOUS"


def test_se3_genuine_interrupted_guard_is_still_restored(tmp_path):
    T = os.path.realpath(str(tmp_path / "a.belegtool"))
    open(T, "wb").write(b"v1")
    ps._make_guard(T)
    open(T, "wb").write(b"v1-hybr")  # crash mid in-place write
    ps._recover_interrupted(T)
    assert open(T, "rb").read() == b"v1"
    assert os.listdir(tmp_path) == ["a.belegtool", "guarddir"] or sorted(os.listdir(tmp_path)) == ["a.belegtool", "guarddir"]


def test_se3_guard_falls_back_to_private_dir_when_sibling_denied(tmp_path, monkeypatch):
    T = os.path.realpath(str(tmp_path / "a.belegtool"))
    open(T, "wb").write(b"v1")
    real_open = os.open
    def fake_open(p, *a, **k):
        if os.path.dirname(os.path.abspath(str(p))) == str(tmp_path) and str(p).endswith((".bak", ".swapwip")):
            raise PermissionError(errno.EACCES, "ro")
        return real_open(p, *a, **k)
    with monkeypatch.context() as m:
        m.setattr(os, "open", fake_open)
        bak, wip = ps._make_guard(T)
    assert os.path.dirname(bak) == str(tmp_path / "guarddir")
    open(T, "wb").write(b"hybrid")
    ps._recover_interrupted(T)
    assert open(T, "rb").read() == b"v1"


def test_se4_clear_stale_guard_keeps_foreign_bak(tmp_path):
    T = str(tmp_path / "doc.belegtool")
    open(T, "wb").write(b"v1")
    open(T + ".bak", "wb").write(b"user-version")
    open(T + ".swapwip", "wb").write(b"planted")
    tmp = ps.unique_tmp_name(T)
    open(tmp, "wb").write(b"v2")
    ps.swap_file_in(tmp, T)
    assert open(T + ".bak", "rb").read() == b"user-version"


@posix
def test_se5_guard_bak_is_private(tmp_path):
    T = str(tmp_path / "doc.belegtool")
    open(T, "wb").write(b"secret")
    bak, wip = ps._make_guard(T)
    assert stat.S_IMODE(os.stat(bak).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(wip).st_mode) == 0o600


# ---------------- R14 ----------------
def test_r14_1_invisible_only_names_fall_back():
    f = CoreApi._safe_filename
    for n in ("\u200d", "\u200c", "\u2060", "\u200e\u200f", "\u2061\u2062\u2064", "\ufe0f", " \u200d \u200c"):
        assert f(n, "Ansicht") == "Ansicht", repr(n)
    assert f("a\u200db", "X") == "a\u200db"
    assert f("👨‍👩‍👧", "X") == "👨‍👩‍👧"


def test_r14_2_dialog_error_is_static_german_with_detail():
    import host
    r = host._dialog_error(OSError("C:\\secret\\path"))
    assert r["ok"] is False
    assert r["error"] == "Dialog konnte nicht geöffnet werden."
    assert r["detail"] == "OSError" and "secret" not in json.dumps(r)
