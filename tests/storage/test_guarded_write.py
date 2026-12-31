# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Writing a file atomically and, where the folder is read-only, in place behind a verified backup: planted links, spoofed or
stale guard files, permissions, failures halfway (formats/pdf_storage and the export writer)."""
import errno
import json
import os
import stat
import sys

import pytest

from formats import pdf_storage as ps, toc_export as te


# --- mutation audit R20
posix = pytest.mark.skipif(sys.platform == "win32", reason="POSIX symlink/FIFO semantics")


@pytest.fixture(autouse=True)
def _guard_dir(tmp_path, monkeypatch):
    import infra.settings as st
    d = tmp_path / "guarddir"
    os.makedirs(d, mode=0o700, exist_ok=True)
    monkeypatch.setattr(st, "guard_dir", lambda: str(d))


def _deny_replace(monkeypatch):
    def deny(a, b):
        raise PermissionError(errno.EACCES, "held")
    monkeypatch.setattr(os, "replace", deny)


def _plant(T, u, bak_bytes, *, uuid_in_marker=None, sha=None, target=None):
    open(f"{T}.{u}.bak", "wb").write(bak_bytes)
    open(f"{T}.{u}.swapwip", "w").write(json.dumps({
        "uuid": uuid_in_marker or u,
        "sha256": sha if sha is not None else ps._sha256(bak_bytes),
        "target": target or T}))


def test_s01_uuid_hex_is_exactly_32_hex_chars():
    assert ps._is_uuid_hex("a" * 32)
    assert not ps._is_uuid_hex("a" * 31)
    assert not ps._is_uuid_hex("a" * 33)
    assert not ps._is_uuid_hex("g" * 32)


def test_s02_excl_create_never_overwrites_an_existing_file(tmp_path):
    p = tmp_path / "x.bak"
    p.write_bytes(b"USER")
    with pytest.raises(FileExistsError):
        ps._excl_create(str(p), b"OURS")
    assert p.read_bytes() == b"USER"


@posix
def test_s04_read_regular_and_marker_refuse_a_fifo(tmp_path):
    f = str(tmp_path / "fifo")
    os.mkfifo(f)
    with pytest.raises(OSError):
        ps._read_regular(f)
    with pytest.raises(OSError):
        ps._read_marker(f)


@pytest.mark.parametrize("kind", ["wrong_target", "uuid_mismatch", "sha_mismatch"])
def test_s07_s08_s09_spoofed_guard_is_never_restored_over_the_target(tmp_path, monkeypatch, kind):
    """The old spoof test only asserted the FINAL content after the new write, which is NEW
    even if the attacker bak had been restored first. Observe the restore itself."""
    T = os.path.realpath(str(tmp_path / "doc.belegtool"))
    open(T, "wb").write(b"GOOD")
    u = "a" * 32
    if kind == "wrong_target":
        _plant(T, u, b"ATTACKER", target=str(tmp_path / "other.belegtool"))
    elif kind == "uuid_mismatch":
        _plant(T, u, b"ATTACKER", uuid_in_marker="b" * 32)
    else:
        _plant(T, u, b"ATTACKER", sha="0" * 64)
    ps._recover_interrupted(T)
    assert open(T, "rb").read() == b"GOOD"


def test_s11_valid_marker_without_bak_is_cleaned_up(tmp_path):
    T = os.path.realpath(str(tmp_path / "doc.belegtool"))
    open(T, "wb").write(b"GOOD")
    u = "c" * 32
    _plant(T, u, b"OLD")
    os.remove(f"{T}.{u}.bak")                       # bak gone, marker still ours
    ps._recover_interrupted(T)
    assert open(T, "rb").read() == b"GOOD"
    assert not os.path.exists(f"{T}.{u}.swapwip")


def test_s12_unverifiable_marker_is_left_alone_by_clear_stale(tmp_path):
    T = os.path.realpath(str(tmp_path / "doc.belegtool"))
    open(T, "wb").write(b"v1")
    u = "d" * 32
    open(f"{T}.{u}.swapwip", "wb").write(b"garbage")   # not ours: never touched
    ps._clear_stale_guard(T)
    assert os.path.exists(f"{T}.{u}.swapwip")


def test_s13_clear_stale_keeps_a_bak_whose_sha_does_not_match(tmp_path):
    T = os.path.realpath(str(tmp_path / "doc.belegtool"))
    open(T, "wb").write(b"v1")
    u = "e" * 32
    _plant(T, u, b"user-content", sha="0" * 64)         # marker looks ours, bak is foreign
    ps._clear_stale_guard(T)
    assert open(f"{T}.{u}.bak", "rb").read() == b"user-content"


def test_s14_make_guard_propagates_non_permission_errors(tmp_path, monkeypatch):
    T = str(tmp_path / "doc.belegtool")
    open(T, "wb").write(b"v1")

    real = ps._excl_create

    def full(path, data=b""):
        if os.path.dirname(path) == str(tmp_path):      # only the sibling dir is "full"
            raise OSError(errno.ENOSPC, "disk full")
        return real(path, data)
    monkeypatch.setattr(ps, "_excl_create", full)
    with pytest.raises(OSError) as ei:
        ps._make_guard(T)
    assert ei.value.errno == errno.ENOSPC               # no silent switch to the guard dir
    assert os.listdir(tmp_path / "guarddir") == []


@posix
def test_s16_swap_file_in_replaces_the_symlink_target_not_the_link(tmp_path):
    real = tmp_path / "real.bin"
    real.write_bytes(b"old")
    link = tmp_path / "link.bin"
    os.symlink(real, link)
    tmp = ps.unique_tmp_name(str(link))
    open(tmp, "wb").write(b"new")
    ps.swap_file_in(tmp, str(link))
    assert os.path.islink(link) and real.read_bytes() == b"new"


def test_s17_tmp_is_removed_on_keyboard_interrupt(tmp_path, monkeypatch):
    T = str(tmp_path / "a.bin")
    open(T, "wb").write(b"old")
    tmp = ps.unique_tmp_name(T)
    open(tmp, "wb").write(b"new")

    def boom(*a):
        raise KeyboardInterrupt
    monkeypatch.setattr(ps, "apply_original_attrs", boom)
    with pytest.raises(KeyboardInterrupt):
        ps.swap_file_in(tmp, T)
    assert not os.path.exists(tmp) and open(T, "rb").read() == b"old"


def test_s19_failed_fallback_write_of_a_new_file_leaves_nothing(tmp_path, monkeypatch):
    T = os.path.realpath(str(tmp_path / "new.bin"))
    tmp = ps.unique_tmp_name(T)
    open(tmp, "wb").write(b"payload")
    _deny_replace(monkeypatch)

    def bad_fsync(fd):
        raise OSError(errno.EIO, "io")
    monkeypatch.setattr(os, "fsync", bad_fsync)
    with pytest.raises(OSError):
        ps.swap_file_in(tmp, T)
    assert not os.path.exists(T) and not os.path.exists(tmp)


@posix
def test_s05_atomic_write_preserves_a_non_default_mode(tmp_path):
    """The SE-2 tests used 0600 - the same mode the private temp already has - so dropping the
    copymode step went unnoticed. Use a mode that differs from the temp's."""
    t = tmp_path / "doc.belegtool"
    t.write_bytes(b"x")
    os.chmod(t, 0o640)
    ps.write_file_atomic(str(t), b"y")
    import stat
    assert stat.S_IMODE(os.stat(t).st_mode) == 0o640 and t.read_bytes() == b"y"


@posix
@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() != 0, reason="chown to a foreign uid needs root")
def test_s24_atomic_write_preserves_the_owner_when_root(tmp_path):
    t = tmp_path / "doc.belegtool"
    t.write_bytes(b"x")
    os.chown(t, 12345, 12345)
    ps.write_file_atomic(str(t), b"y")
    st = os.stat(t)
    assert (st.st_uid, st.st_gid) == (12345, 12345)


# --- audit bb3 (SE), R14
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
