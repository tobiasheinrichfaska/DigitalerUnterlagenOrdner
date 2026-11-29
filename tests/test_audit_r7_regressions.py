# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit R7: regression guards for the R6 follow-ups that were mutation-blind (R6N-1/2/5)."""
import sys
import types

from core.api import CoreApi


# ---- R6N-1: a failed .bak restore (OSError from acquire_lock) must refuse the open
def test_open_returns_error_and_does_not_load_when_lock_restore_fails(monkeypatch, tmp_path):
    from infra import file_lock
    import core.api as api_mod
    p = tmp_path / "t.belegtool"
    p.write_bytes(b"truncated")

    def boom(path):
        raise OSError("restore failed")

    loaded = []
    monkeypatch.setattr(file_lock, "acquire_lock", boom)
    monkeypatch.setattr(api_mod, "load_belegtool", lambda *a, **k: loaded.append(a) or None)
    api = CoreApi()
    api._file_lock_enabled = True
    r = api.open(path=str(p))
    assert r["ok"] is False and "restore failed" in r["error"]
    assert loaded == []  # the truncated file is never parsed


# ---- R6N-2: save-as relock only locks (FileLock.acquire), never restores from a stale .bak
def test_relock_after_save_as_uses_plain_acquire_not_acquire_lock(monkeypatch, tmp_path):
    from infra import file_lock
    calls = []

    class FakeLock:
        def __init__(self, path):
            calls.append(("init", path))

        def acquire(self):
            calls.append(("acquire",))
            return self

        def release(self):
            pass

    def forbidden(path):
        raise AssertionError("acquire_lock (restore path) must not be used after save-as")

    monkeypatch.setattr(file_lock, "FileLock", FakeLock)
    monkeypatch.setattr(file_lock, "acquire_lock", forbidden)
    api = CoreApi()
    api._file_lock_enabled = True
    new = str(tmp_path / "new.belegtool")
    api._relock_after_save_as("s1", new)
    assert ("acquire",) in calls
    assert api._locks.get("s1") is not None


# ---- R6N-5: host._prewarm runs both housekeeping sweeps
def test_prewarm_calls_both_sweeps(monkeypatch):
    try:
        import webview  # noqa: F401
    except ImportError:
        monkeypatch.setitem(sys.modules, "webview", types.ModuleType("webview"))
    import host
    import core.api as api_mod
    seen = []
    monkeypatch.setattr(api_mod, "sweep_stale_view_dirs", lambda *a, **k: seen.append("views"))

    def second(*a, **k):
        seen.append("backups")
        raise RuntimeError("stop here")  # prewarm is best-effort and swallows it; skips the heavy warm-up

    monkeypatch.setattr(api_mod, "sweep_old_datev_backups", second)
    host._prewarm()
    assert seen == ["views", "backups"]
