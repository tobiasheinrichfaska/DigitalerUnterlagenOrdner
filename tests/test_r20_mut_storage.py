# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""R20 mutation audit: tests for pdf_storage guard/atomic-writer branches that survived mutation."""
import errno
import json
import os
import sys

import pytest

from formats import pdf_storage as ps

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
