# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Cleaning up after ourselves at startup: only our own prefixes, only old ones, backups of DATEV files stay local."""
import os
import sys
import time
import types

from core.api import CoreApi, sweep_stale_view_dirs


# --- audit R6
# ---- P3: DATEV backups live in LOCALAPPDATA, old ones are swept (also the legacy roaming dir)
def test_datev_backup_dir_is_local_not_roaming(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "roam"))
    d = CoreApi._datev_backup_dir()
    assert d.startswith(str(tmp_path / "local")) and "datev_backups" in d


def _aged(path, days, now):
    path.write_bytes(b"x")
    t = now - days * 86400
    os.utime(path, (t, t))


def test_sweep_old_datev_backups(tmp_path):
    from core.api import sweep_old_datev_backups
    now = time.time()
    d1, d2 = tmp_path / "local", tmp_path / "roam"
    d1.mkdir(); d2.mkdir()
    _aged(d1 / "datev_backup_a_1.pdf", 31, now)
    _aged(d1 / "datev_backup_b_2.pdf", 1, now)
    _aged(d1 / "notes.txt", 90, now)
    _aged(d2 / "datev_backup_c_3.pdf", 40, now)
    removed = sweep_old_datev_backups([str(d1), str(d2)], now=now)
    assert sorted(os.path.basename(r) for r in removed) == ["datev_backup_a_1.pdf", "datev_backup_c_3.pdf"]
    assert (d1 / "datev_backup_b_2.pdf").exists() and (d1 / "notes.txt").exists()


# ---- P4: crash sweep for our other temp prefixes
def test_sweep_stale_temp_only_own_prefixes_and_old(tmp_path):
    from core.api import sweep_stale_view_dirs
    now = time.time()
    for name, age in [("beleg_import_old", 3), ("beleg_import_new", 0), ("beleg_datev_export_old", 3),
                      ("belegtool_office_old", 3), ("datevprobe_out_old", 3), ("beleg_view_old", 3),
                      ("fremd_old", 3)]:
        d = tmp_path / name
        d.mkdir()
        t = now - age * 86400
        os.utime(d, (t, t))
    sweep_stale_view_dirs(root=str(tmp_path), now=now)
    left = sorted(p.name for p in tmp_path.iterdir())
    assert left == ["beleg_import_new", "fremd_old"]


# --- audit R7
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


# --- audit z4 (WP)
def test_sweep_ignores_glob_metacharacters(tmp_path):
    root = tmp_path / "Max[1]"
    root.mkdir()
    d = root / "beleg_view_ab12cd34"
    d.mkdir()
    os.utime(d, (1, 1))
    removed = sweep_stale_view_dirs(root=str(root))
    assert removed == [str(d)] and not d.exists()
