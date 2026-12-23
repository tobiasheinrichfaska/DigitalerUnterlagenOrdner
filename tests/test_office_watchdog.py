# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit 2026-12-21 #4: the Office COM conversion had no time limit and no password argument. A
password-protected legacy .doc/.xls/.ppt (or an encrypted ODF / OOXML in its OLE container) made
Office wait on an invisible password dialog: the import hung for good. Now
  * recognisably encrypted files are refused BEFORE Office starts (readable reason),
  * Word and Excel get a dummy password (a wrong password fails at once instead of asking),
  * a watchdog refuses the import after ``OFFICE_TIMEOUT_S`` and ends the private Office process.

No real Office here: fake COM objects (pattern of test_office_com_hygiene.py) and a minimal OLE
compound-file writer for the fixtures. The behaviour under REAL Office is a hand test (see the PR).
"""
import struct
import sys
import threading
import time
import types
import zipfile

import pytest

try:  # Linux CI: no pywin32 -> placeholders so the import works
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


# --- a minimal OLE compound file (v3, 512-byte sectors, every stream >= 4096 bytes: no mini stream) ---
_FREE, _END, _FAT = 0xFFFFFFFF, 0xFFFFFFFE, 0xFFFFFFFD
_OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def _ole(streams: dict) -> bytes:
    """``streams``: name -> bytes (padded to 4096). Enough for olefile and for Office's own sniffing
    of the container magic; not a valid Word/Excel/PowerPoint document."""
    data, chains, sector = [], [], 0
    for name, body in streams.items():
        body = body.ljust(max(4096, -(-len(body) // 512) * 512), b"\0")
        n = len(body) // 512
        chains.append((name, sector, len(body)))
        data.append(body)
        sector += n
    entries = 1 + len(streams)
    dir_sectors = -(-entries * 128 // 512)
    dir_start = sector
    fat_sector = dir_start + dir_sectors
    fat = []
    for _name, start, size in chains:
        n = size // 512
        fat += [start + i + 1 for i in range(n - 1)] + [_END]
    fat += [dir_start + i + 1 for i in range(dir_sectors - 1)] + [_END]
    fat += [_FAT]
    assert len(fat) <= 128
    fat += [_FREE] * (128 - len(fat))

    def entry(name, etype, start, size, child=_FREE, right=_FREE):
        raw = (name + "\0").encode("utf-16-le") if name else b""
        return (raw.ljust(64, b"\0") + struct.pack("<HBB", len(raw), etype, 1)
                + struct.pack("<III", _FREE, right, child) + b"\0" * 16 + b"\0" * 4 + b"\0" * 16
                + struct.pack("<IIi", start, size, 0)).ljust(128, b"\0")

    names = list(streams)
    dirents = [entry("Root Entry", 5, _END, 0, child=1 if names else _FREE)]
    for i, (name, start, size) in enumerate(chains):  # a right-leaning chain is a valid red-black tree here
        dirents.append(entry(name, 2, start, size, right=(i + 2) if i + 1 < len(chains) else _FREE))
    directory = b"".join(dirents).ljust(dir_sectors * 512, b"\0")
    header = (_OLE_MAGIC + b"\0" * 16 + struct.pack("<HHHHH", 0x3E, 3, 0xFFFE, 9, 6)
              + b"\0" * 6 + struct.pack("<IIIIIIII", 0, 1, dir_start, 0, 4096, _END, 0, _END)
              + struct.pack("<I", 0) + struct.pack("<109I", fat_sector, *([_FREE] * 108)))
    return header.ljust(512, b"\0") + b"".join(data) + directory + struct.pack("<128I", *fat)


def _word_doc(encrypted: bool) -> bytes:
    flags = 0x0100 if encrypted else 0
    fib = struct.pack("<HHHHHH", 0xA5EC, 0x00C1, 0, 0x0407, 0, flags)
    return _ole({"WordDocument": fib, "1Table": b"\0"})


def _xls(encrypted: bool) -> bytes:
    bof = struct.pack("<HH", 0x0809, 16) + b"\0" * 16
    recs = bof + (struct.pack("<HH", 0x002F, 6) + b"\x01\x00" * 3 if encrypted else b"")
    recs += struct.pack("<HH", 0x0042, 2) + b"\xe4\x04" + struct.pack("<HH", 0x000A, 0)
    return _ole({"Workbook": recs})


def _ppt(encrypted: bool) -> bytes:
    streams = {"PowerPoint Document": b"\0" * 8, "Current User": b"\0" * 8}
    if encrypted:
        streams["EncryptedSummary"] = b"\0" * 8
    return _ole(streams)


def _odf(tmp_path, encrypted: bool) -> str:
    p = tmp_path / ("enc.odt" if encrypted else "plain.odt")
    entry = ('<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml">'
             + ('<manifest:encryption-data manifest:checksum-type="SHA1/1K"/>' if encrypted else "")
             + "</manifest:file-entry>")
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("mimetype", "application/vnd.oasis.opendocument.text")
        z.writestr("META-INF/manifest.xml", f'<manifest:manifest xmlns:manifest="x">{entry}</manifest:manifest>')
        z.writestr("content.xml", "<x/>")
    return str(p)


# --- fake COM ------------------------------------------------------------------------------------
class _App:
    def __init__(self, log, kind, block=None):
        self.log, self.kind, self.block = log, kind, block
        self.Options = types.SimpleNamespace()
        coll = {"word": "Documents", "excel": "Workbooks", "powerpoint": "Presentations"}[kind]
        setattr(self, coll, self)

    def Open(self, *a, **k):
        self.log.append(("Open", self.kind, a, k))
        if self.block is not None:
            self.block.wait(30)  # Office sits on its (invisible) password dialog
            raise RuntimeError("RPC server unavailable")  # what COM reports once the process is gone
        return _Doc()

    def Quit(self, *a, **k):
        self.log.append(("Quit", self.kind))


class _Doc:
    Saved = False

    def SaveAs(self, out, *a, **k):
        open(out, "wb").write(_PDF)

    def ExportAsFixedFormat(self, fmt, out, *a, **k):
        open(out, "wb").write(_PDF)

    def Close(self, *a, **k):
        pass


@pytest.fixture
def com(monkeypatch):
    """Fake DispatchEx; ``com.block`` makes Open hang until the watchdog's kill releases it."""
    state = types.SimpleNamespace(log=[], block=None, killed=[], started=[])

    def dispatch_ex(prog):
        kind = {"Word.Application": "word", "Excel.Application": "excel",
                "PowerPoint.Application": "powerpoint"}[prog]
        state.started.append(kind)
        return _App(state.log, kind, state.block)

    def kill(pid):
        state.killed.append(pid)
        if state.block is not None:
            state.block.set()
        return True

    monkeypatch.setattr(converters.win32com.client, "DispatchEx", dispatch_ex)
    monkeypatch.setattr(converters.pythoncom, "CoInitialize", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(converters.pythoncom, "CoUninitialize", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(converters, "_office_pid", lambda app, kind: 4242, raising=False)
    monkeypatch.setattr(converters, "_kill_process", kill, raising=False)
    yield state
    if state.block is not None:
        state.block.set()


def _write(tmp_path, name, data):
    p = tmp_path / name
    p.write_bytes(data)
    return str(p)


def _run_bounded(fn, seconds):
    """Runs ``fn`` on a helper thread: a conversion that never returns FAILS here instead of hanging."""
    box = {}

    def go():
        try:
            box["value"] = fn()
        except BaseException as e:  # noqa: BLE001
            box["error"] = e

    t = threading.Thread(target=go, daemon=True)
    t.start()
    t.join(seconds)
    assert not t.is_alive(), f"conversion still running after {seconds} s (no time limit)"
    return box


# --- 1. recognised encryption is refused before Office starts ------------------------------------
@pytest.mark.parametrize("name,data", [
    ("geheim.doc", _word_doc(True)),
    ("geheim.xls", _xls(True)),
    ("geheim.ppt", _ppt(True)),
    ("geheim.docx-als.doc", _ole({"EncryptionInfo": b"\0", "EncryptedPackage": b"\0"})),
])
def test_encrypted_legacy_file_is_refused_before_office_starts(tmp_path, com, name, data):
    path = _write(tmp_path, name, data)
    ext = "." + name.rsplit(".", 1)[1]
    box = _run_bounded(lambda: office_via_com(path, ext), 10)
    assert isinstance(box.get("error"), ValueError), box
    assert "kennwortgeschützt" in str(box["error"])
    assert com.started == []                                     # Office never started


def test_encrypted_odf_is_refused_before_office_starts(tmp_path, com):
    box = _run_bounded(lambda: office_via_com(_odf(tmp_path, True), ".odt"), 10)
    assert isinstance(box.get("error"), ValueError) and "kennwortgeschützt" in str(box["error"])
    assert com.started == []


@pytest.mark.parametrize("ext,data,kind", [(".doc", _word_doc(False), "word"),
                                           (".xls", _xls(False), "excel"),
                                           (".ppt", _ppt(False), "powerpoint")])
def test_unencrypted_legacy_file_still_converts(tmp_path, com, ext, data, kind):
    res = office_via_com(_write(tmp_path, "offen" + ext, data), ext)
    assert res.data.getvalue().startswith(b"%PDF")
    assert com.started == [kind]


def test_unencrypted_odf_still_converts(tmp_path, com):
    assert office_via_com(_odf(tmp_path, False), ".odt").data.getvalue().startswith(b"%PDF")
    assert com.started == ["word"]


def test_detection_is_by_content_and_tolerates_damaged_files(tmp_path):
    assert converters.office_password_protected(_write(tmp_path, "x.xls", _word_doc(True)))
    assert not converters.office_password_protected(_write(tmp_path, "y.doc", _OLE_MAGIC + b"kaputt"))
    assert not converters.office_password_protected(_write(tmp_path, "z.doc", b"stub"))
    assert not converters.office_password_protected(str(tmp_path / "fehlt.doc"))


# --- 2. Word / Excel get a dummy password ---------------------------------------------------------
def test_word_and_excel_open_with_a_dummy_password(tmp_path, com):
    office_via_com(_write(tmp_path, "a.docx", b"stub"), ".docx")
    office_via_com(_write(tmp_path, "b.xls", _xls(False)), ".xls")
    (_o, _k, _a, word_kw), (_o2, _k2, _a2, excel_kw) = [e for e in com.log if e[0] == "Open"]
    assert word_kw["PasswordDocument"] and word_kw["WritePasswordDocument"]
    assert word_kw["ReadOnly"] is True and word_kw["AddToRecentFiles"] is False
    assert excel_kw["Password"] and excel_kw["WriteResPassword"]
    assert excel_kw["ReadOnly"] is True and excel_kw["UpdateLinks"] == 0
    assert excel_kw["IgnoreReadOnlyRecommended"] is True


# --- 3. the watchdog ------------------------------------------------------------------------------
@pytest.mark.parametrize("ext", [".docx", ".xlsx", ".pptx"])
def test_a_hanging_conversion_is_refused_and_office_is_ended(tmp_path, com, monkeypatch, ext):
    monkeypatch.setattr(converters, "OFFICE_TIMEOUT_S", 0.5, raising=False)
    com.block = threading.Event()
    path = _write(tmp_path, "haengt" + ext, b"stub")
    t0 = time.monotonic()
    box = _run_bounded(lambda: office_via_com(path, ext), 10)
    assert isinstance(box.get("error"), ValueError), box
    assert "nicht innerhalb von" in str(box["error"]) and "Sekunden" in str(box["error"])
    assert time.monotonic() - t0 < 5
    assert com.killed == [4242]                                  # the private instance was ended


def test_the_watchdog_does_not_cut_a_normal_conversion(tmp_path, com, monkeypatch):
    monkeypatch.setattr(converters, "OFFICE_TIMEOUT_S", 5.0, raising=False)
    assert office_via_com(_write(tmp_path, "ok.docx", b"stub"), ".docx").data.getvalue().startswith(b"%PDF")
    assert com.killed == []


def test_office_pid_never_names_this_process(monkeypatch):
    """The kill must only ever hit the private Office instance."""
    import os
    fake_gui = types.ModuleType("win32gui")
    fake_gui.FindWindow = lambda cls, caption: 7
    fake_proc = types.ModuleType("win32process")
    fake_proc.GetWindowThreadProcessId = lambda hwnd: (1, os.getpid())
    monkeypatch.setitem(sys.modules, "win32gui", fake_gui)
    monkeypatch.setitem(sys.modules, "win32process", fake_proc)
    assert converters._office_pid(types.SimpleNamespace(Hwnd=5), "excel") is None
    fake_proc.GetWindowThreadProcessId = lambda hwnd: (1, 9999)
    assert converters._office_pid(types.SimpleNamespace(Hwnd=5), "excel") == 9999
    assert converters._office_pid(types.SimpleNamespace(HWND=5), "powerpoint") == 9999
    assert converters._office_pid(types.SimpleNamespace(), "word") == 9999   # caption + FindWindow("OpusApp")
    assert converters._office_pid(types.SimpleNamespace(), "excel") is None  # no Hwnd -> no guess
