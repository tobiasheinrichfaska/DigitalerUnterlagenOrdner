# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Unit tests for the single-writer disk-I/O policy extracted from CoreApi (audit S-1).

`restore_from_bak` and `write_through_lock` are now stateless module functions in
`infra.file_lock`, so they can be exercised directly (cross-platform) with a fake lock —
no Windows handle, no CoreApi, no full save/open round-trip needed.
"""
import os

import pytest

from infra import file_lock


# A valid .belegtool body for the restore heuristic: has a %PDF header AND a %%EOF trailer.
GOOD = b"%PDF-1.7\n" + b"x" * 2000 + b"\n%%EOF\n"
TRUNC = b"%PDF-1.7\n" + b"x" * 50  # header but no trailer → looks like an interrupted save


class _FakeLock:
    """Stand-in for a held FileLock: read_all / overwrite hit the plain file."""
    def __init__(self, path, fail_read=False):
        self.path = path
        self._fail_read = fail_read

    def read_all(self):
        if self._fail_read:
            raise OSError("handle read failed")
        with open(self.path, "rb") as f:
            return f.read()

    def overwrite(self, data):
        with open(self.path, "wb") as f:
            f.write(data)


# ---------------------------------------------------------------- restore_from_bak
def test_restore_noop_without_bak(tmp_path):
    p = tmp_path / "doc.belegtool"
    p.write_bytes(TRUNC)  # truncated, but no .bak → nothing to restore
    file_lock.restore_from_bak(str(p))
    assert p.read_bytes() == TRUNC  # untouched


def test_restore_replaces_truncated_file_from_bak(tmp_path):
    p = tmp_path / "doc.belegtool"
    p.write_bytes(TRUNC)
    (tmp_path / "doc.belegtool.lock.bak").write_bytes(GOOD)
    file_lock.restore_from_bak(str(p))
    assert p.read_bytes() == GOOD                     # restored
    assert not (tmp_path / "doc.belegtool.lock.bak").exists()  # .bak consumed


def test_restore_keeps_complete_file_but_drops_bak(tmp_path):
    p = tmp_path / "doc.belegtool"
    p.write_bytes(GOOD)  # complete (header + trailer)
    (tmp_path / "doc.belegtool.lock.bak").write_bytes(b"%PDF stale\n%%EOF\n")
    file_lock.restore_from_bak(str(p))
    assert p.read_bytes() == GOOD                     # the good file is kept
    assert not (tmp_path / "doc.belegtool.lock.bak").exists()  # stale .bak removed


def _names(tmp_path):
    return sorted(f.name for f in tmp_path.iterdir())


@pytest.mark.parametrize("own_copy_too", [False, True])
def test_a_backup_left_by_an_older_version_still_rescues_the_file(tmp_path, own_copy_too):
    p = tmp_path / "doc.belegtool"
    p.write_bytes(GOOD + b"half")
    (tmp_path / "doc.belegtool.bak").write_bytes(GOOD)
    (tmp_path / "doc.belegtool.wip").write_bytes(b"wip")
    if own_copy_too:  # no marker of ours: nothing was written behind this copy (audit round 78)
        (tmp_path / "doc.belegtool.lock.bak").write_bytes(GOOD + b"half")
    file_lock.restore_from_bak(str(p))
    assert p.read_bytes() == GOOD
    assert _names(tmp_path) == ["doc.belegtool"]


def test_our_own_pair_counts_before_one_of_an_older_version(tmp_path):
    p = tmp_path / "doc.belegtool"
    p.write_bytes(GOOD + b"half")
    for suffix, content in ((".bak", b"%PDF last year\n%%EOF\n"), (".lock.bak", GOOD)):
        (tmp_path / f"doc.belegtool{suffix}").write_bytes(content)
        (tmp_path / f"doc.belegtool{suffix[:-3]}wip").write_bytes(b"wip")
    file_lock.restore_from_bak(str(p))
    assert p.read_bytes() == GOOD


@pytest.mark.parametrize("name, content", [
    ("Archiv.zip", b"PK\x03\x04 a ZIP archive"),
    ("doc.belegtool", GOOD + bytes(2000)),  # readable, with something behind the end
    ("doc.belegtool", TRUNC),  # damaged: opening it says so and offers a repair
])
def test_opening_never_puts_the_users_own_backup_in_place(tmp_path, name, content):
    """Audit round 78: without a marker the copy is not ours, whatever the file looks like."""
    p, own = tmp_path / name, tmp_path / (name + ".bak")
    p.write_bytes(content)
    own.write_bytes(b"%PDF last year\n%%EOF\n")
    assert file_lock.restore_from_bak(str(p)) is True
    assert p.read_bytes() == content
    assert own.read_bytes() == b"%PDF last year\n%%EOF\n"


@pytest.mark.parametrize("ours", [[], [".lock.bak"], [".lock.wip"], [".lock.bak", ".lock.wip"]])
def test_a_finished_save_retires_what_an_older_version_left(tmp_path, ours):
    """Audit round 78: the old pair stayed and the next opening but one put its old content back."""
    p = tmp_path / "doc.belegtool"
    p.write_bytes(GOOD)
    for suffix in (".bak", ".wip", *ours):
        (tmp_path / f"doc.belegtool{suffix}").write_bytes(GOOD + b"old")
    file_lock.write_through_lock(_FakeLock(str(p)), str(p), b"%PDF saved\n%%EOF\n")
    for _ in range(2):
        file_lock.restore_from_bak(str(p))
        assert p.read_bytes() == b"%PDF saved\n%%EOF\n"
    assert _names(tmp_path) == ["doc.belegtool"]


@pytest.mark.parametrize("stop", [OSError(28, "no space left"), KeyboardInterrupt()])
def test_half_a_safety_copy_is_never_put_in_place(tmp_path, monkeypatch, stop):
    """Audit round 78: the marker of the last save had stayed; the next save broke off while it wrote the copy."""
    p = tmp_path / "doc.belegtool"
    p.write_bytes(GOOD)
    (tmp_path / "doc.belegtool.lock.wip").write_bytes(b"wip")
    monkeypatch.setattr(file_lock.os, "fsync", lambda fd: (_ for _ in ()).throw(stop))
    with pytest.raises(type(stop)):
        file_lock.write_through_lock(_FakeLock(str(p)), str(p), b"%PDF new\n%%EOF\n")
    monkeypatch.undo()
    file_lock.restore_from_bak(str(p))
    assert p.read_bytes() == GOOD
    assert _names(tmp_path) == ["doc.belegtool"]


def test_a_marker_left_behind_does_not_switch_the_safety_copy_off(tmp_path):
    """No test noticed a save without a copy when only the marker was there (audit round 78)."""
    p = tmp_path / "doc.belegtool"
    p.write_bytes(GOOD)
    (tmp_path / "doc.belegtool.lock.wip").write_bytes(b"wip")
    with pytest.raises(OSError):
        file_lock.write_through_lock(_FailingLock(str(p)), str(p), b"NEW " * 100)
    file_lock.restore_from_bak(str(p))
    assert p.read_bytes() == GOOD


def test_the_users_own_backup_survives_opening_and_saving(tmp_path):  # audit round 76
    p, own = tmp_path / "doc.belegtool", tmp_path / "doc.belegtool.bak"
    p.write_bytes(GOOD)
    own.write_bytes(b"my own copy")
    file_lock.restore_from_bak(str(p))
    file_lock.write_through_lock(_FakeLock(str(p)), str(p), b"NEW CONTENT")
    with pytest.raises(OSError):
        file_lock.write_through_lock(_FailingLock(str(p)), str(p), b"NEW " * 100)
    file_lock.restore_from_bak(str(p))
    assert p.read_bytes() == b"NEW CONTENT"
    assert own.read_bytes() == b"my own copy"


# -------------------------------------------------------------- write_through_lock
def test_write_overwrites_and_removes_bak(tmp_path):
    p = tmp_path / "doc.belegtool"
    p.write_bytes(b"OLD CONTENT")
    file_lock.write_through_lock(_FakeLock(str(p)), str(p), b"NEW CONTENT")
    assert p.read_bytes() == b"NEW CONTENT"
    assert not (tmp_path / "doc.belegtool.lock.bak").exists()  # removed after a clean flush


def test_write_aborts_when_prev_unreadable_and_file_nonempty(tmp_path):
    p = tmp_path / "doc.belegtool"
    p.write_bytes(b"IMPORTANT EXISTING")
    with pytest.raises(OSError, match="nicht sichern"):
        file_lock.write_through_lock(_FakeLock(str(p), fail_read=True), str(p), b"NEW")
    assert p.read_bytes() == b"IMPORTANT EXISTING"  # not overwritten — no data loss


def test_write_proceeds_when_prev_unreadable_but_file_empty(tmp_path):
    p = tmp_path / "doc.belegtool"
    p.write_bytes(b"")  # nothing to protect → proceed even if read fails
    file_lock.write_through_lock(_FakeLock(str(p), fail_read=True), str(p), b"NEW")
    assert p.read_bytes() == b"NEW"


# --- N-2 + Nebenbefund 1 (QS 2026-11-04): incomplete locked writes ------------------

class _FailingLock(_FakeLock):
    """overwrite() raises after writing only a prefix — an interrupted locked save."""
    def overwrite(self, data):
        with open(self.path, "wb") as f:
            f.write(data[:10])
        raise OSError("Unvollständig geschrieben: 10 von %d Bytes" % len(data))


def test_failed_locked_save_keeps_bak_and_wip(tmp_path):
    p = tmp_path / "doc.belegtool"
    p.write_bytes(GOOD)
    with pytest.raises(OSError):
        file_lock.write_through_lock(_FailingLock(str(p)), str(p), b"NEW " * 100)
    assert (tmp_path / "doc.belegtool.lock.bak").read_bytes() == GOOD  # safety copy kept
    assert (tmp_path / "doc.belegtool.lock.wip").exists()              # marker kept


def test_restore_prefers_bak_when_wip_marker_present(tmp_path):
    """After an interrupted locked save the on-disk file can still carry BOTH markers
    (%PDF head from the new write, %%EOF tail from the old bytes), so the head/tail
    heuristic alone would keep it. The .wip marker forces the restore."""
    p = tmp_path / "doc.belegtool"
    p.write_bytes(GOOD)  # passes the head/tail check
    (tmp_path / "doc.belegtool.lock.bak").write_bytes(b"%PDF previous good\n%%EOF\n")
    (tmp_path / "doc.belegtool.lock.wip").write_bytes(b"wip")
    file_lock.restore_from_bak(str(p))
    assert p.read_bytes() == b"%PDF previous good\n%%EOF\n"       # restored
    assert not (tmp_path / "doc.belegtool.lock.bak").exists()
    assert not (tmp_path / "doc.belegtool.lock.wip").exists()


def test_retry_save_after_failure_keeps_the_good_bak(tmp_path):
    """Second save attempt while .wip is still present: the .bak (last good bytes)
    must NOT be refreshed from the current on-disk state. If the retry fails too,
    the good .bak must still be there."""
    p = tmp_path / "doc.belegtool"
    p.write_bytes(TRUNC)  # current on-disk state after the first failed save
    (tmp_path / "doc.belegtool.lock.bak").write_bytes(GOOD)
    (tmp_path / "doc.belegtool.lock.wip").write_bytes(b"wip")
    with pytest.raises(OSError):
        file_lock.write_through_lock(_FailingLock(str(p)), str(p), b"NEW " * 100)
    assert (tmp_path / "doc.belegtool.lock.bak").read_bytes() == GOOD  # untouched


def test_retry_save_success_clears_bak_and_wip(tmp_path):
    p = tmp_path / "doc.belegtool"
    p.write_bytes(TRUNC)
    (tmp_path / "doc.belegtool.lock.bak").write_bytes(GOOD)
    (tmp_path / "doc.belegtool.lock.wip").write_bytes(b"wip")
    file_lock.write_through_lock(_FakeLock(str(p)), str(p), b"NEW CONTENT")
    assert p.read_bytes() == b"NEW CONTENT"
    assert not (tmp_path / "doc.belegtool.lock.bak").exists()
    assert not (tmp_path / "doc.belegtool.lock.wip").exists()


@pytest.mark.parametrize("left", ["the marker cannot be deleted", "a crash before it is deleted"])
def test_the_users_own_backup_never_replaces_a_finished_save(tmp_path, monkeypatch, left):
    """Audit round 77: only the marker was left behind, and the copy beside it was taken for ours."""
    p, own = tmp_path / "doc.belegtool", tmp_path / "doc.belegtool.bak"
    p.write_bytes(GOOD)
    own.write_bytes(b"%PDF my own old copy\n%%EOF\n")
    remove = os.remove

    def refuse(name):
        if str(name).endswith("wip"):
            raise PermissionError(13, "in use") if left.startswith("the marker") else KeyboardInterrupt
        remove(name)

    monkeypatch.setattr(file_lock.os, "remove", refuse)
    try:
        file_lock.write_through_lock(_FakeLock(str(p)), str(p), b"%PDF saved\n%%EOF\n")
    except KeyboardInterrupt:
        pass
    monkeypatch.setattr(file_lock.os, "remove", remove)
    assert file_lock.restore_from_bak(str(p), _FakeLock(str(p))) is True
    assert p.read_bytes() == b"%PDF saved\n%%EOF\n"
    assert own.read_bytes() == b"%PDF my own old copy\n%%EOF\n"
    assert sorted(f.name for f in tmp_path.iterdir()) == ["doc.belegtool", "doc.belegtool.bak"]


def test_restore_drops_stale_wip_without_bak(tmp_path):
    p = tmp_path / "doc.belegtool"
    p.write_bytes(GOOD)
    (tmp_path / "doc.belegtool.lock.wip").write_bytes(b"wip")  # no .bak to restore from
    file_lock.restore_from_bak(str(p))
    assert p.read_bytes() == GOOD                          # untouched
    assert not (tmp_path / "doc.belegtool.lock.wip").exists()   # stale marker cleaned


class _SneakyRemoveLock(_FakeLock):
    """overwrite() succeeds, but a concurrent reader's restore_from_bak raced us and
    already deleted the .wip marker (and the .bak) mid-save."""
    def overwrite(self, data):
        super().overwrite(data)
        for suffix in (".lock.wip", ".lock.bak"):
            try:
                os.remove(self.path + suffix)
            except OSError:
                pass


def test_successful_save_survives_a_raced_wip_removal(tmp_path):
    """QS-Bewertung 2026-11-04: os.remove(wip) was unguarded — a second process's
    restore_from_bak during the write made a COMPLETED save report FileNotFoundError."""
    p = tmp_path / "doc.belegtool"
    p.write_bytes(GOOD)
    file_lock.write_through_lock(_SneakyRemoveLock(str(p)), str(p), b"NEW CONTENT")
    assert p.read_bytes() == b"NEW CONTENT"  # the save is complete and reported ok


def test_real_overwrite_short_write_raises(tmp_path):
    """Exercise the REAL FileLock.overwrite (not a fake): a WriteFile that returns
    n<=0 must raise before SetEndOfFile — the fix itself, not a paraphrase."""
    win32file = pytest.importorskip("win32file")
    p = tmp_path / "doc.belegtool"
    p.write_bytes(GOOD)
    lock = file_lock.FileLock(str(p)).acquire()
    try:
        calls = {"n": 0}
        real_write = win32file.WriteFile

        def short_write(handle, data):
            calls["n"] += 1
            if calls["n"] == 1:
                real_write(handle, data[:10])
                return (0, 10)  # partial progress
            return (0, 0)  # then the stall the old code swallowed via `break`

        import unittest.mock as mock
        with mock.patch.object(win32file, "WriteFile", side_effect=short_write):
            with pytest.raises(OSError, match="Unvollständig"):
                lock.overwrite(b"X" * 100)
    finally:
        lock.release()


# ---------------------------------------------------------------- R6-I-1 (audit r6)
def _stage_interrupted(tmp_path):
    p = tmp_path / "doc.belegtool"
    p.write_bytes(TRUNC)
    (tmp_path / "doc.belegtool.lock.bak").write_bytes(GOOD)
    (tmp_path / "doc.belegtool.lock.wip").write_bytes(b"wip")
    return p


def test_restore_failure_keeps_bak_and_wip_then_retry_succeeds(tmp_path, monkeypatch):
    import shutil
    p = _stage_interrupted(tmp_path)

    def boom(*a, **k):
        raise PermissionError(32, "sharing violation")
    monkeypatch.setattr(shutil, "copyfile", boom)
    assert file_lock.restore_from_bak(str(p)) is False
    assert (tmp_path / "doc.belegtool.lock.bak").read_bytes() == GOOD   # safety net survives
    assert (tmp_path / "doc.belegtool.lock.wip").exists()
    monkeypatch.undo()
    assert file_lock.restore_from_bak(str(p)) is True
    assert p.read_bytes() == GOOD
    assert not (tmp_path / "doc.belegtool.lock.bak").exists()
    assert not (tmp_path / "doc.belegtool.lock.wip").exists()


def test_acquire_lock_raises_when_restore_fails(tmp_path, monkeypatch):
    p = _stage_interrupted(tmp_path)
    monkeypatch.setattr(file_lock, "restore_from_bak", lambda path, lock=None: False)
    with pytest.raises(OSError):
        file_lock.acquire_lock(str(p))


def test_acquire_lock_takes_lock_before_restoring_and_restores_through_it(tmp_path, monkeypatch):
    p = _stage_interrupted(tmp_path)
    order = []

    class Held(_FakeLock):
        def release(self):
            order.append("release")

    held = Held(str(p))
    monkeypatch.setattr(file_lock.FileLock, "acquire",
                        lambda self: (order.append("lock"), held)[1])
    real = file_lock.restore_from_bak

    def spy(path, lock=None):
        order.append("restore")
        assert lock is held          # a held handle denies our own writes -> go through it
        return real(path, lock)
    monkeypatch.setattr(file_lock, "restore_from_bak", spy)
    assert file_lock.acquire_lock(str(p)) is held
    assert order == ["lock", "restore"]
    assert p.read_bytes() == GOOD


def test_a_lone_marker_of_ours_does_not_hide_the_copy_of_an_older_version(tmp_path):
    """Audit round 79: an older version broke off while saving; its good copy was deleted unused."""
    p = tmp_path / "doc.belegtool"
    p.write_bytes(TRUNC)
    (tmp_path / "doc.belegtool.bak").write_bytes(GOOD)
    (tmp_path / "doc.belegtool.wip").write_bytes(b"wip")
    (tmp_path / "doc.belegtool.lock.wip").write_bytes(b"wip")
    file_lock.restore_from_bak(str(p))
    assert p.read_bytes() == GOOD
    assert _names(tmp_path) == ["doc.belegtool"]
