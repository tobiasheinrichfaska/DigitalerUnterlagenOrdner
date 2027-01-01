# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Logs and start-up never fail and never tell too much: unwritable folders, file names only, command line hints."""
import importlib
import io
import os
import subprocess
import sys

import host


# --- audit R8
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


# --- audit v3 (S)
def _import_log_config(env):
    code = "import infra.log_config as m; print(m.LOGLEVEL)"
    return subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True,
                          cwd=str(__import__("pathlib").Path(__file__).resolve().parents[2]))


def test_s6_log_config_import_robust(tmp_path):
    import os
    env = dict(os.environ, LOCALAPPDATA="/proc/nope/x", PDF_TOOL_LOG_LEVEL="BASIC_FORMAT")
    r = _import_log_config(env)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "99"


def test_the_diagnosis_log_starts_anew_only_when_it_is_big(tmp_path, monkeypatch):
    """Audit round 80."""
    from infra import log_config
    log = tmp_path / "diag.log"
    monkeypatch.setattr(log_config, "_diag_targets", lambda: [str(log)])
    for text in ("eins", "zwei"):
        log_config.diag(text)
    assert [line.split("] ")[1] for line in log.read_text("utf-8").splitlines()] == ["eins", "zwei"]
    log.write_bytes(b"x" * 1_000_001)
    log_config.diag("drei")
    assert log.read_text("utf-8").endswith("] drei\n") and log.stat().st_size < 100


# --- security audit R20
# S-6 ------------------------------------------------------------------------
def test_s6_diag_logs_basename_not_full_path(tmp_path, monkeypatch):
    from core import api as capi
    lines = []
    monkeypatch.setattr(capi, "diag", lines.append)
    a = capi.CoreApi()
    a._datev_mode = True
    d = tmp_path / "Users_MaxMustermann" / "0a0a0a02-1111-2222-3333-444444444444"
    d.mkdir(parents=True)
    f = d / "12345"
    from reportlab.pdfgen import canvas
    b = io.BytesIO(); c = canvas.Canvas(b); c.drawString(50, 700, "x"); c.showPage(); c.save()
    f.write_bytes(b.getvalue())
    a.open(None, str(f))
    text = "\n".join(lines)
    assert "MaxMustermann" not in text and str(tmp_path) not in text
    assert "0a0a0a02-1111-2222-3333-444444444444" in text
