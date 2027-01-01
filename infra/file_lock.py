# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Exclusive single-writer lock on a file (Windows), used optionally for the
client-server / SMB store so only one person edits a ``.belegtool`` at a time.

Holds a Win32 handle open with share mode = FILE_SHARE_READ for the file's whole
edit lifetime — i.e. others may open it read-only, but **no one else can write,
rename or delete it** (the same intent as Adobe Acrobat's lock). Caveat (r9 W10): the
handle is opened with write access, so every later opener must itself allow
FILE_SHARE_WRITE; a plain read-only opener (e.g. Explorer copy via CopyFile, which
opens the source with FILE_SHARE_READ only) gets a sharing violation — copying the
file while it is being edited is not possible. The OS frees
the handle when the process dies, so there is no stale lock to clean up.

Because the handle denies write-sharing, the app cannot reopen the file with
``open(path, 'wb')`` while it holds the lock — saving must go through ``overwrite``.
Reading is fine (FILE_SHARE_READ allows other read opens, incl. our own).

Windows-only (pywin32). The lock is off by default; only enabled via settings.
"""

from __future__ import annotations

import errno
import os
import sys

from infra.log_config import logger


_WRITE_CHUNK = 4 * 1024 * 1024  # r9 W13: bounded WriteFile size, no whole-file RAM copy


# Windows error -> errno: full disk / quota, access denied, write protected, locked by another program
_ERRNO = {39: errno.ENOSPC, 112: errno.ENOSPC, 1295: errno.ENOSPC,
          5: errno.EACCES, 19: errno.EACCES, 32: errno.EACCES, 33: errno.EACCES}


class FileInUseError(Exception):
    """The file is already open (write-locked) by someone else."""


class FileLock:
    def __init__(self, path: str, share_read: bool = True):
        self.path = path
        self._share_read = share_read
        self._handle = None

    # -- lifecycle ----------------------------------------------------------
    def acquire(self) -> "FileLock":
        if sys.platform != "win32":
            raise RuntimeError("FileLock is only supported on Windows")
        import win32con
        import win32file
        import pywintypes

        share = win32con.FILE_SHARE_READ if self._share_read else 0  # never WRITE/DELETE
        try:
            self._handle = win32file.CreateFile(
                self.path,
                win32con.GENERIC_READ | win32con.GENERIC_WRITE,
                share,
                None,
                win32con.OPEN_EXISTING,
                win32con.FILE_ATTRIBUTE_NORMAL,
                None,
            )
        except pywintypes.error as e:
            if e.winerror == 32:  # ERROR_SHARING_VIOLATION
                raise FileInUseError(self.path) from e
            if e.winerror in (2, 3):  # FILE/PATH_NOT_FOUND
                raise FileNotFoundError(self.path) from e
            raise
        return self

    def release(self) -> None:
        if self._handle is not None:
            try:
                import win32file
                win32file.CloseHandle(self._handle)
            except Exception:
                pass
            self._handle = None

    @property
    def held(self) -> bool:
        return self._handle is not None

    def __enter__(self):
        return self.acquire()

    def __exit__(self, *_exc):
        self.release()

    # -- io through the held handle ----------------------------------------
    def read_all(self) -> bytes:
        """Current file bytes. A normal read open works under FILE_SHARE_READ, so this
        does not need the handle — but it's offered for symmetry/tests."""
        with open(self.path, "rb") as f:
            return f.read()

    def overwrite(self, data: bytes) -> None:
        """Replace the file's contents **through the held handle** (the only way to write
        while the lock denies write-sharing): seek 0, write, truncate, flush to disk."""
        if self._handle is None:
            raise RuntimeError("overwrite called without an acquired lock")
        import pywintypes

        try:
            self._overwrite(data)
        except pywintypes.error as e:  # no OSError, which is what every caller of a write expects
            raise OSError(_ERRNO.get(e.winerror, errno.EIO), e.strerror) from e

    def _overwrite(self, data: bytes) -> None:
        import win32con
        import win32file

        win32file.SetFilePointer(self._handle, 0, win32con.FILE_BEGIN)
        mv = memoryview(data)
        written = 0
        while written < len(mv):
            _hr, n = win32file.WriteFile(self._handle, mv[written:written + _WRITE_CHUNK])
            if n <= 0:
                # N-2 (QS 2026-11-04): an incomplete write must be an ERROR — the old
                # silent `break` continued into SetEndOfFile/Flush, the save counted as
                # success and write_through_lock removed the .bak safety copy.
                raise OSError(f"Unvollständig geschrieben: {written} von {len(mv)} Bytes")
            written += n
        win32file.SetEndOfFile(self._handle)
        win32file.FlushFileBuffers(self._handle)


# -- single-writer disk-I/O policy (stateless; extracted from CoreApi, audit S-1) ----
# These wrap FileLock with the .bak crash-recovery policy. They hold no application
# state, so they live here next to the primitive they build on rather than on CoreApi.

def _own_bak(path: str) -> str:
    """Our safety copy. Until 2027-01 it was ``<path>.bak``, a name people give their own copies:
    that one was overwritten by a save and deleted by the next opening."""
    return path + ".lock.bak"


def _own_wip(path: str) -> str:
    """Our marker „a save is running“. Not the older ``<path>.wip``: left behind by a finished save, it
    made the next opening take the user's own ``<path>.bak`` for our copy (audit round 77)."""
    return path + ".lock.wip"


def _half_bak(path: str) -> str:
    """The safety copy while it is being written; it gets its name only once it is complete."""
    return _own_bak(path) + ".tmp"


def _old_pair(path: str) -> tuple:
    """Copy and marker of versions before 2027. The copy is ours only with the marker beside it: without one
    it is the user's own and is never read, written or deleted (audit round 78)."""
    return path + ".bak", path + ".wip"


def forget_interrupted_save(path: str) -> None:
    """``path`` is complete: nothing may be restored over it any more. The copies go before the markers: a
    marker without a copy does no harm, the reverse order could put the old bytes back (2026-11-04)."""
    old = _old_pair(path)
    for name in (_own_bak(path), _half_bak(path), _own_wip(path), *(old if os.path.exists(old[1]) else ())):
        try:
            os.remove(name)
        except FileNotFoundError:
            pass
        except OSError:
            logger.warning("[lock] could not be removed: %s", os.path.basename(name))


def _looks_complete(path: str) -> bool:
    """A header alone is not enough: a save that broke off behind it lacks the end."""
    try:
        with open(path, "rb") as f:
            head = f.read(1024)
            f.seek(max(0, os.path.getsize(path) - 1024))
            return b"%PDF" in head and b"%%EOF" in f.read()
    except OSError:
        return False


def restore_from_bak(path: str, lock: "FileLock | None" = None) -> bool:
    """Put the previous bytes back if a locked save of ``path`` was interrupted. The marker decides: it exists
    only while a save is running, and a file half new, half old can look complete. Our own copy without a marker
    is used only for a file that lacks its beginning or end. Copy and marker are removed only afterwards
    (R6-I-1: a failed copy used to delete the only good copy) — returns False and keeps both when the restore
    failed. With ``lock`` the bytes are written THROUGH the held handle (it denies our own writes)."""
    bak, wip = _own_bak(path), _own_wip(path)
    if not all(map(os.path.exists, (bak, wip))) and all(map(os.path.exists, _old_pair(path))):
        bak, wip = _old_pair(path)
    if os.path.exists(bak) and (os.path.exists(wip) or not _looks_complete(path)):
        try:
            if lock is not None:
                with open(bak, "rb") as f:
                    lock.overwrite(f.read())
            else:
                import shutil
                shutil.copyfile(bak, path)
            logger.warning("[lock] restored %s from .bak after an interrupted save", path)
        except Exception:
            # SV-5: keep the only good copy and the in-flight marker for a later retry
            logger.exception("[lock] .bak restore failed")
            return False
    forget_interrupted_save(path)
    return True


def acquire_lock(path: str):
    """Take the single-writer lock FIRST (only the holder may restore; a save in flight in
    another process fails here), then restore from a leftover ``.bak`` through the held
    handle. Returns a held ``FileLock``; re-raises ``FileInUseError`` if the file is
    already locked; returns ``None`` on non-Windows / unexpected lock errors (best-effort:
    open without a lock rather than block the user). Raises ``OSError`` when a pending
    restore failed (R6-I-1) — loading the truncated file would lose data."""
    lock = None
    try:
        lock = FileLock(path).acquire()
    except FileInUseError:
        raise
    except Exception:
        logger.warning("[lock] acquire failed; opening without a lock", exc_info=True)
    if not restore_from_bak(path, lock):
        if lock is not None:
            lock.release()
        raise OSError("Wiederherstellung aus der Sicherungskopie (.bak) fehlgeschlagen – "
                      "die Datei wird nicht geöffnet.")
    return lock


def _write_safety_copy(path: str, data: bytes) -> None:
    """All or nothing: with a marker beside it, half a copy would be put in the place of a good file."""
    half = _half_bak(path)
    try:
        with open(half, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(half, _own_bak(path))
    except BaseException:
        try:
            os.remove(half)
        except OSError:
            pass
        raise


def write_through_lock(lock: "FileLock", path: str, data: bytes) -> None:
    """Overwrite ``path`` **through the held handle** (the lock denies our own ``open('wb')``),
    guarding the non-atomic in-place write with a sibling ``.bak`` of the previous bytes,
    removed only after a successful flush. If the current bytes can't be read AND the on-disk
    file is non-empty, abort rather than risk an unrecoverable truncated write."""
    bak, wip = _own_bak(path), _own_wip(path)
    # A leftover marker means the PREVIOUS locked save failed mid-write: the existing
    # .bak still holds the last good bytes — never refresh it from the current on-disk
    # state (Nebenbefund 1, QS 2026-11-04).
    retry_after_failure = os.path.exists(wip) and os.path.exists(bak)
    if not retry_after_failure:
        read_ok = True
        try:
            prev = lock.read_all()
        except Exception:
            prev = b""
            read_ok = False
        if not read_ok:
            try:
                on_disk = os.path.getsize(path)
            except OSError:
                on_disk = 0
            if on_disk:
                raise OSError(
                    f"Konnte die vorhandene Datei vor dem Speichern nicht sichern: {path}")
        if prev:
            _write_safety_copy(path, prev)
    with open(wip, "wb") as f:
        f.write(b"wip")  # in-flight marker; restore_from_bak treats it as authoritative
    lock.overwrite(data)
    forget_interrupted_save(path)
