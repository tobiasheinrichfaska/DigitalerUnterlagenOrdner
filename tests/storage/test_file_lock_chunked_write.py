# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit r9 W13: ``FileLock.overwrite`` writes in bounded chunks (no full RAM copy,
no single oversized WriteFile on SMB). Fake win32 modules -> runs on every platform;
real Win32 behaviour is untested here."""
import sys
import types

from infra import file_lock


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
    monkeypatch.setitem(sys.modules, "win32file", w)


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
