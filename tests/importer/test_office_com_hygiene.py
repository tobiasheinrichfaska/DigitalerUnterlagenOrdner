# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit r9 (W1/W2/W3/W4/W17): COM hygiene of ``office_via_com`` / ``UniversalImporter``.

Runs on EVERY platform with hand-written fake COM objects (no Office, no pywin32) — the
real Win32/COM behaviour is UNTESTED here (Windows not available); these tests only pin
the call order and arguments the code sends to COM.
"""
import gc
import os
import sys
import types

import pytest

try:  # Linux CI: pythoncom / win32com do not exist -> minimal placeholders so the import works
    import pythoncom  # noqa: F401
    import win32com.client  # noqa: F401
except ImportError:  # pragma: no cover - platform dependent
    _pc = types.ModuleType("pythoncom")
    _pc.CoInitialize = lambda *a, **k: None
    _pc.CoUninitialize = lambda *a, **k: None
    _pc.com_error = type("com_error", (Exception,), {})
    _w = types.ModuleType("win32com")
    _wc = types.ModuleType("win32com.client")
    _wc.DispatchEx = _wc.Dispatch = lambda *a, **k: None
    _w.client = _wc
    sys.modules.setdefault("pythoncom", _pc)
    sys.modules.setdefault("win32com", _w)
    sys.modules.setdefault("win32com.client", _wc)

from universal_importer import converters  # noqa: E402
from universal_importer.converters import office_via_com  # noqa: E402

_PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\n%%EOF\n"


class _Fake:
    """Records attribute sets, method calls and its own destruction in ``log``.
    Self-cycle: only gc.collect() (not refcount) frees it — pins the explicit collect."""

    def __init__(self, log, name, fail_save=False):
        object.__setattr__(self, "_log", log)
        object.__setattr__(self, "_name", name)
        object.__setattr__(self, "_fail_save", fail_save)
        object.__setattr__(self, "_me", self)  # cycle

    def __setattr__(self, k, v):
        self._log.append(("set", self._name, k, v))
        object.__setattr__(self, k, v)

    def __del__(self):
        self._log.append(("del", self._name))

    def _call(self, meth, *a, **k):
        self._log.append(("call", self._name, meth, a, k))

    def Quit(self, *a, **k):
        self._call("Quit", *a, **k)

    def Close(self, *a, **k):
        self._call("Close", *a, **k)

    def SaveAs(self, out, *a, **k):
        self._call("SaveAs", out, *a, **k)
        if self._fail_save:
            raise RuntimeError("COM exploded")
        open(out, "wb").write(_PDF)

    def ExportAsFixedFormat(self, fmt, out, *a, **k):
        self._call("Export", fmt, out, *a, **k)
        open(out, "wb").write(_PDF)


class _Coll:
    Count = 0  # what real Office reports once our file is closed (the quit guard reads it)

    def __init__(self, log, name, child_name, fail_save):
        self._args = (log, child_name, fail_save)
        self.log = log

    def Open(self, *a, **k):
        self.log.append(("call", "coll", "Open", a, k))
        return _Fake(self._args[0], self._args[1], self._args[2])


def _install(monkeypatch, log, app_name, fail_save=False, co_init_raises=False):
    child = {"Word": "doc", "Excel": "wb", "PowerPoint": "ppt"}[app_name]
    coll = {"Word": "Documents", "Excel": "Workbooks", "PowerPoint": "Presentations"}[app_name]

    def dispatch_ex(prog):
        app = _Fake(log, app_name)
        object.__setattr__(app, coll, _Coll(log, app_name, child, fail_save))
        object.__setattr__(app, "Options", types.SimpleNamespace())
        return app

    class _PC:
        class com_error(Exception):
            pass

        @staticmethod
        def CoInitialize():
            log.append(("init",))
            if co_init_raises:
                raise _PC.com_error("changed mode")

        @staticmethod
        def CoUninitialize():
            log.append(("uninit",))

    monkeypatch.setattr(converters, "pythoncom", _PC)
    monkeypatch.setattr(converters.win32com.client, "DispatchEx", dispatch_ex)


def _src(tmp_path, name):
    p = tmp_path / name
    p.write_bytes(b"stub")
    return str(p)


@pytest.mark.parametrize("ext,app", [(".docx", "Word"), (".xlsx", "Excel"), (".pptx", "PowerPoint")])
def test_w1_com_proxies_freed_before_couninitialize(tmp_path, monkeypatch, ext, app):
    log = []
    _install(monkeypatch, log, app)
    office_via_com(_src(tmp_path, "a" + ext), ext)
    gc.collect()
    dels = [i for i, e in enumerate(log) if e[0] == "del"]
    assert dels, "fake COM objects were never destroyed"
    assert log.index(("uninit",)) > max(dels), log


def test_w1_proxies_freed_before_couninitialize_on_error_path(tmp_path, monkeypatch):
    log = []
    _install(monkeypatch, log, "Word", fail_save=True)
    with pytest.raises(RuntimeError, match="COM exploded"):
        office_via_com(_src(tmp_path, "a.docx"), ".docx")
    dels = [i for i, e in enumerate(log) if e[0] == "del"]
    assert dels and log.index(("uninit",)) > max(dels), log


def test_w2_no_couninitialize_when_coinitialize_failed(tmp_path, monkeypatch):
    log = []
    _install(monkeypatch, log, "Word", co_init_raises=True)
    office_via_com(_src(tmp_path, "a.docx"), ".docx")
    assert ("uninit",) not in log


def test_w3_word_never_prompts_to_save(tmp_path, monkeypatch):
    log = []
    _install(monkeypatch, log, "Word")
    office_via_com(_src(tmp_path, "a.docx"), ".docx")
    assert ("set", "Word", "DisplayAlerts", 0) in log
    closes = [e for e in log if e[:3] == ("call", "doc", "Close")]
    assert closes and closes[0][4] == {"SaveChanges": 0}
    quits = [e for e in log if e[:3] == ("call", "Word", "Quit")]
    assert quits and quits[0][4] == {"SaveChanges": 0}
    assert log.index(("set", "Word", "DisplayAlerts", 0)) < log.index(quits[0])


def test_w3_excel_no_alerts_and_close_without_save(tmp_path, monkeypatch):
    log = []
    _install(monkeypatch, log, "Excel")
    office_via_com(_src(tmp_path, "a.xlsx"), ".xlsx")
    assert ("set", "Excel", "DisplayAlerts", False) in log
    closes = [e for e in log if e[:3] == ("call", "wb", "Close")]
    assert closes and closes[0][3] == (False,)


def test_w3_powerpoint_marked_saved_before_close(tmp_path, monkeypatch):
    log = []
    _install(monkeypatch, log, "PowerPoint")
    office_via_com(_src(tmp_path, "a.pptx"), ".pptx")
    close = next(e for e in log if e[:3] == ("call", "ppt", "Close"))
    assert ("set", "ppt", "Saved", True) in log
    assert log.index(("set", "ppt", "Saved", True)) < log.index(close)


def test_w17_output_path_independent_of_document_name(tmp_path, monkeypatch):
    log = []
    _install(monkeypatch, log, "Word")
    # 120 characters: long enough to show up in a derived output name, short enough for the stub to be
    # writable under a long Windows temp path (MAX_PATH)
    office_via_com(_src(tmp_path, ("x" * 120) + ".docx"), ".docx")
    out = next(e for e in log if e[:3] == ("call", "doc", "SaveAs"))[3][0]
    assert len(out) < 100 or len(os.path.basename(out)) < 20, out


def test_w4_unlink_failure_does_not_discard_result(monkeypatch):
    from universal_importer import UniversalImporter

    calls = []
    real_unlink = os.unlink

    def bad_unlink(p, *a, **k):
        calls.append(p)
        raise PermissionError("held by scanner")

    monkeypatch.setattr(os, "unlink", bad_unlink)
    monkeypatch.setattr("time.sleep", lambda s: None)
    try:
        res = UniversalImporter.convert(_PDF, name="x.pdf")
    finally:
        monkeypatch.undo()
        for p in set(calls):
            try:
                real_unlink(p)
            except OSError:
                pass
    assert res.data.getvalue().startswith(b"%PDF")
    assert calls
