# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit r9 W13: ``FileLock.overwrite`` writes in bounded chunks (no full RAM copy,
no single oversized WriteFile on SMB). Fake win32 modules -> runs on every platform;
real Win32 behaviour is untested here."""
import errno
import sys
import types

import pytest

from infra import file_lock


class _WinError(Exception):
    """pywin32's own: an Exception, no OSError."""
    def __init__(self, winerror, function, text):
        super().__init__(winerror, function, text)
        self.winerror, self.strerror = winerror, text


def _fake_win32(monkeypatch, sizes):
    con = types.ModuleType("win32con")
    con.FILE_BEGIN = 0
    w = types.ModuleType("win32file")
    w.SetFilePointer = lambda *a: None
    w.SetEndOfFile = lambda h: None
    w.FlushFileBuffers = lambda h: None

    def write(h, buf):
        sizes.append(len(buf))
        return 0, len(buf)

    w.WriteFile = write
    monkeypatch.setitem(sys.modules, "win32con", con)
    monkeypatch.setitem(sys.modules, "pywintypes", types.SimpleNamespace(error=_WinError))
    monkeypatch.setitem(sys.modules, "win32file", w)
    return w


def test_overwrite_writes_in_bounded_chunks(monkeypatch):
    sizes = []
    _fake_win32(monkeypatch, sizes)
    lock = file_lock.FileLock("x")
    lock._handle = object()
    data = b"a" * (file_lock._WRITE_CHUNK * 2 + 123)
    lock.overwrite(data)
    assert sum(sizes) == len(data)
    assert max(sizes) <= file_lock._WRITE_CHUNK
    assert len(sizes) == 3


@pytest.mark.parametrize("code, number", [
    (39, errno.ENOSPC), (112, errno.ENOSPC), (1295, errno.ENOSPC), (5, errno.EACCES), (19, errno.EACCES),
    (32, errno.EACCES), (33, errno.EACCES), (59, errno.EIO)])
def test_a_refusal_of_windows_arrives_as_the_error_every_write_reports(monkeypatch, code, number):
    """Audit round 80: callers catch OSError; the raw one crossed the bridge, after DATEV had the new version already."""
    def refuse(*_a):
        raise _WinError(code, "WriteFile", "Grund von Windows")

    _fake_win32(monkeypatch, []).WriteFile = refuse
    lock = file_lock.FileLock("x")
    lock._handle = object()
    with pytest.raises(OSError, match="Grund von Windows") as caught:
        lock.overwrite(b"a")
    assert caught.value.errno == number
