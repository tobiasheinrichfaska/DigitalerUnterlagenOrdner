# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit r8 packaging findings (R8-P2/P3/P5/P6/P7/P9).

The PowerShell scripts cannot run on Linux: they are checked STATICALLY (source regexes).
Windows behaviour is UNVERIFIED."""
import importlib
import os
import re
import sys

import pytest

import host
import version_info

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


# --- R8-P2: build_msix must not pack a stale dist ----------------------------

def test_build_msix_checks_build_ps1_exit_code():
    lines = _read("packaging", "build_msix.ps1").splitlines()
    idx = [i for i, l in enumerate(lines) if "build.ps1" in l and l.lstrip().startswith("&")]
    assert idx, "build.ps1 invocation not found"
    for i in idx:
        assert any("$LASTEXITCODE" in l for l in lines[i + 1:i + 4]), \
            "build_msix.ps1 must check $LASTEXITCODE right after calling build.ps1"


def test_build_ps1_refuses_when_dist_could_not_be_removed():
    src = _read("build.ps1")
    rm = src.index('Remove-Item -Recurse -Force "$Root\\dist"')
    assert re.search(r'Test-Path "\$Root\\dist"\)\s*\{\s*throw', src[rm:rm + 600])


# --- R8-P3: uninstall order ---------------------------------------------------

def test_uninstall_removes_files_before_keys_and_checks_running_process():
    src = _read("packaging", "install-machinewide.ps1")
    start = src.index("if ($Uninstall)")
    block = src[start:src.index("return", start)]
    assert "Get-Process" in block
    files = block.index("Remove-Item $InstallDir")
    keys = block.index("Remove-Item $k")
    assert block.index("Get-Process") < files < keys


# --- R8-P9: version / MinVersion texts ---------------------------------------

def test_manifest_and_installer_version_texts_are_current():
    man = _read("packaging", "AppxManifest.xml")
    m = re.search(r'<Identity[^>]*?\sVersion="([\d.]+)"', man, re.S)
    assert m and m.group(1) == version_info.VERSION + ".0"
    inst = _read("packaging", "install-machinewide.ps1")
    assert f"$ver = '{version_info.VERSION}'" in inst


def test_packaging_readme_minversion_matches_manifest():
    man = _read("packaging", "AppxManifest.xml")
    mv = re.search(r'TargetDeviceFamily[^>]*MinVersion="10\.0\.(\d+)\.0"', man).group(1)
    readme = _read("packaging", "README.md")
    assert mv in readme and "requires Windows **2004" not in readme


# --- R8-P6: log dir creation must not abort the import -----------------------

def test_log_config_survives_unwritable_log_dir(monkeypatch):
    import infra.log_config as lc
    real = os.makedirs

    def boom(path, *a, **k):
        if "PDF-Storage" in str(path):
            raise PermissionError("denied")
        return real(path, *a, **k)

    monkeypatch.setattr(os, "makedirs", boom)
    try:
        mod = importlib.reload(lc)
        assert os.path.isdir(os.path.dirname(mod.LOGFILE))
    finally:
        monkeypatch.undo()
        importlib.reload(lc)


# --- R8-P5: startup-log fallback is per-machine-user (LOCALAPPDATA), not Roaming

def test_startup_log_fallback_uses_localappdata(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    targets = host._startup_log_targets()
    assert any(t.startswith(str(tmp_path / "local")) for t in targets)
    assert not any(t.startswith(str(tmp_path / "roaming")) for t in targets)


# --- R8-P7: a command-line argument that is not opened must be reported ------

def test_startup_argv_hint(tmp_path):
    good = tmp_path / "a.belegtool"
    good.write_bytes(b"x")
    txt = tmp_path / "a.txt"
    txt.write_bytes(b"x")
    assert host._startup_argv_hint(["host.py"]) is None
    assert host._startup_argv_hint(["host.py", str(good)]) is None
    assert "missing.belegtool" in host._startup_argv_hint(["host.py", "missing.belegtool"])
    assert "a.txt" in host._startup_argv_hint(["host.py", str(txt)])
    assert host._startup_argv_hint(["host.py", str(good), "extra.pdf"])  # extra arg ignored
    # the target resolution itself is unchanged
    assert host._startup_target_from_argv(["host.py", "missing.belegtool"]) is None
