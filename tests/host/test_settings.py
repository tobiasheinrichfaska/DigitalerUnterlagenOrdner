# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Persisted app-settings store — pure, path-injected (no real %APPDATA%)."""
import json

import pytest

from infra.settings import (
    DEFAULTS,
    load_settings,
    save_settings,
    settings_path,
    update_settings,
)
from infra import settings


def test_load_missing_file_returns_defaults(tmp_path):
    assert load_settings(str(tmp_path / "nope.json")) == DEFAULTS
    assert DEFAULTS["datev_mode"] is False  # DATEV off by default → datev never imported


def test_save_then_load_roundtrips_known_keys(tmp_path):
    p = str(tmp_path / "settings.json")
    save_settings({"datev_mode": True, "dms_base_url": "https://h:58452/x"}, p)
    got = load_settings(p)
    assert got["datev_mode"] is True
    assert got["dms_base_url"] == "https://h:58452/x"


def test_save_drops_unknown_keys(tmp_path):
    p = str(tmp_path / "settings.json")
    save_settings({"datev_mode": True, "evil": "x", "__proto__": 1}, p)
    on_disk = json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))
    assert set(on_disk) == set(DEFAULTS)  # only known keys persisted
    assert "evil" not in on_disk


def test_corrupt_file_falls_back_to_defaults(tmp_path):
    p = tmp_path / "settings.json"
    p.write_text("{ not json", encoding="utf-8")
    assert load_settings(str(p)) == DEFAULTS


def test_datev_mode_coerced_to_bool(tmp_path):
    p = tmp_path / "settings.json"
    p.write_text(json.dumps({"datev_mode": 1}), encoding="utf-8")
    assert load_settings(str(p))["datev_mode"] is True


def test_update_settings_merges_and_persists(tmp_path):
    p = str(tmp_path / "settings.json")
    save_settings({"datev_mode": False, "dms_base_url": "https://a"}, p)
    out = update_settings(p, datev_mode=True)
    assert out["datev_mode"] is True
    assert out["dms_base_url"] == "https://a"  # untouched key survives
    assert load_settings(p)["datev_mode"] is True


def test_settings_path_lives_next_to_window_json(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    p = settings_path()
    assert p.endswith("settings.json")
    assert "DigitalerUnterlagenOrdner" in p


def test_non_utf8_file_falls_back_to_defaults(tmp_path):
    # R1-02: a Latin-1/ANSI-edited or half-written file raises UnicodeDecodeError
    # (a ValueError, not JSONDecodeError) — must not abort startup.
    p = tmp_path / "settings.json"
    p.write_bytes(b'{"datev_mode": tru\xe9}')
    assert load_settings(str(p)) == DEFAULTS


def test_save_is_atomic_leaves_no_tmp_and_keeps_old_on_failure(tmp_path, monkeypatch):
    import os
    import pytest
    p = str(tmp_path / "settings.json")
    save_settings({"datev_mode": True}, p)
    assert os.listdir(tmp_path) == ["settings.json"]  # no stray temp file

    def boom(*a, **k):
        raise OSError("replace failed")
    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):  # IO-6: a failed save is reported, not swallowed
        save_settings({"datev_mode": False}, p)
    monkeypatch.undo()
    assert load_settings(p)["datev_mode"] is True  # old content intact
    assert os.listdir(tmp_path) == ["settings.json"]


def test_failed_write_removes_tmp_and_raises(tmp_path, monkeypatch):
    import builtins, errno, os, pytest
    p = str(tmp_path / "settings.json")
    orig = builtins.open

    class W:
        def __init__(w, f): w.f = f
        def write(w, b): raise OSError(errno.ENOSPC, "full")
        def __getattr__(w, k): return getattr(w.f, k)
        def __enter__(w): w.f.__enter__(); return w
        def __exit__(w, *a): return w.f.__exit__(*a)

    def fopen(file, mode="r", *a, **k):
        f = orig(file, mode, *a, **k)
        return W(f) if "w" in mode and str(file).startswith(p) else f

    monkeypatch.setattr(builtins, "open", fopen)
    with pytest.raises(OSError):
        save_settings({"datev_mode": True}, p)
    monkeypatch.undo()
    assert os.listdir(tmp_path) == []


# --- audit s3 (SV)
def test_sv1_deeply_nested_settings_fall_back_to_defaults(tmp_path):
    p = tmp_path / "settings.json"
    p.write_text("[" * 100000 + "]" * 100000)
    assert settings.load_settings(str(p)) == dict(settings.DEFAULTS)


# --- audit v3 (S)
def test_s3_invalid_utf8_settings_load_defaults(tmp_path):
    p = tmp_path / "s.json"
    p.write_bytes(b"\xff\xfe\x00b")
    assert load_settings(str(p)) == DEFAULTS


@pytest.mark.parametrize("address, kept", [("http://h:58452", None), ("file:///c:/x", None), (" HTTPS://h ", "HTTPS://h")])
def test_only_an_encrypted_datev_address_counts(tmp_path, address, kept):
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"dms_base_url": address}))
    assert load_settings(str(p))["dms_base_url"] == kept


def test_s4_settings_types_validated(tmp_path):
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"datev_mode": "false", "dms_base_url": 5}))
    got = load_settings(str(p))
    assert got["datev_mode"] is False and got["dms_base_url"] is None


def test_a_mark_an_editor_puts_at_the_start_keeps_the_settings(tmp_path):
    """Audit round 80."""
    path = tmp_path / "settings.json"
    path.write_bytes(b"\xef\xbb\xbf" + b'{"datev_mode": true}')
    assert settings.load_settings(str(path))["datev_mode"] is True
