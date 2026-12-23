# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit 2026-12-21 #4: the Office COM conversion had no time limit and no password argument. A
password-protected legacy .doc/.xls/.ppt (or an encrypted ODF / OOXML in its OLE container) made
Office wait on an invisible password dialog: the import hung for good. Now
  * recognisably encrypted files for Word/PowerPoint, and encrypted ODF for every app, are refused
    BEFORE Office starts (readable reason); other Excel files never (Excel's built-in default
    password, see the FILEPASS test),
  * Word and Excel get a dummy password (a wrong password fails at once instead of asking),
  * a watchdog refuses the import after ``OFFICE_TIMEOUT_S``, ends ONLY an Office process this call
    provably started (never the user's PowerPoint that DispatchEx attached to) and says what happened.

No real Office here: fake COM objects (pattern of test_office_com_hygiene.py) and a minimal OLE
compound-file writer for the fixtures. The behaviour under REAL Office is a hand test (see the PR).
"""
import os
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

from universal_importer import converters, office_process  # noqa: E402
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


def _odf(tmp_path, encrypted: bool, ext: str = ".odt") -> str:
    p = tmp_path / (("enc" if encrypted else "plain") + ext)
    entry = ('<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml">'
             + ('<manifest:encryption-data manifest:checksum-type="SHA1/1K"/>' if encrypted else "")
             + "</manifest:file-entry>")
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("mimetype", "application/vnd.oasis.opendocument.text")
        z.writestr("META-INF/manifest.xml", f'<manifest:manifest xmlns:manifest="x">{entry}</manifest:manifest>')
        z.writestr("content.xml", "<x/>")
    return str(p)


# --- fake COM + fake process list ------------------------------------------------------------------
class _App:
    def __init__(self, state, kind):
        self.state, self.kind = state, kind
        self.Options = types.SimpleNamespace()
        coll = {"word": "Documents", "excel": "Workbooks", "powerpoint": "Presentations"}[kind]
        setattr(self, coll, self)

    def Open(self, *a, **k):
        self.state.log.append(("Open", self.kind, a, k))
        if self.state.block is not None:
            self.state.block.wait(30)  # Office sits on its (invisible) dialog
            raise RuntimeError("RPC server unavailable")  # what COM reports once the process is gone
        return _Doc(self.state)

    def Quit(self, *a, **k):
        self.state.log.append(("Quit", self.kind))

    @property
    def Count(self):  # Presentations.Count: what else is open in the (single) PowerPoint instance
        if self.state.open_names is not None:
            return len(self.state.open_names)
        if self.state.ppt_count is None:
            raise RuntimeError("RPC call rejected")
        return self.state.ppt_count

    def Item(self, i):  # 1-based, like the Office collections
        return types.SimpleNamespace(FullName=self.state.open_names[i - 1])


class _Doc:
    Saved = False

    def __init__(self, state=None):
        self.state = state

    def SaveAs(self, out, *a, **k):
        open(out, "wb").write(_PDF)

    def ExportAsFixedFormat(self, fmt, out, *a, **k):
        open(out, "wb").write(_PDF)

    def Close(self, *a, **k):
        if self.state is not None and self.state.close_fails:
            raise RuntimeError("Close rejected")


class _Proc:
    def __init__(self, state, pid):
        self.state, self.pid, self.closed = state, pid, False

    def terminate(self):
        if self.closed:
            return False
        self.state.killed.append(self.pid)
        if self.state.block is not None:
            self.state.block.set()
        return True

    def close(self):
        self.closed = True


_IMAGE = {"word": "winword.exe", "excel": "excel.exe", "powerpoint": "powerpnt.exe"}


@pytest.fixture
def com(monkeypatch):
    """Fake DispatchEx and process list: every start adds a new process, except PowerPoint when one
    already runs (single instance: DispatchEx attaches to it). ``com.block`` makes Open hang."""
    state = types.SimpleNamespace(log=[], block=None, killed=[], started=[], running={100: "explorer.exe"},
                                  next_pid=[5000], table_ok=True, hint=None, tmp_dirs=[],
                                  ppt_count=0, visible=set(), window_unknown=False, close_fails=False,
                                  open_names=None)

    def dispatch_ex(prog):
        kind = {"Word.Application": "word", "Excel.Application": "excel",
                "PowerPoint.Application": "powerpoint"}[prog]
        state.started.append(kind)
        if not (kind == "powerpoint" and "powerpnt.exe" in state.running.values()):
            state.next_pid[0] += 1
            state.running[state.next_pid[0]] = _IMAGE[kind]
        return _App(state, kind)

    real_mkdtemp = converters.tempfile.mkdtemp

    def mkdtemp(*a, **k):
        d = real_mkdtemp(*a, **k)
        state.tmp_dirs.append(d)
        return d

    monkeypatch.setattr(converters.win32com.client, "DispatchEx", dispatch_ex)
    monkeypatch.setattr(converters.pythoncom, "CoInitialize", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(converters.pythoncom, "CoUninitialize", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(converters, "_window_pid", lambda app, kind: state.hint, raising=False)
    # the names of the first watchdog version (pid from the window, os.kill): with them the same tests
    # show what that version did, e.g. ending the user's PowerPoint
    monkeypatch.setattr(converters, "_office_pid", lambda app, kind: state.hint, raising=False)
    monkeypatch.setattr(converters, "_kill_process", lambda pid: _Proc(state, pid).terminate(), raising=False)
    monkeypatch.setattr(office_process, "process_table", lambda: dict(state.running) if state.table_ok else None)
    monkeypatch.setattr(office_process, "open_process", lambda pid, image: _Proc(state, pid))
    monkeypatch.setattr(office_process, "main_window_visible",
                        lambda pid, kind: None if state.window_unknown else pid in state.visible, raising=False)
    monkeypatch.setattr(converters.tempfile, "mkdtemp", mkdtemp)
    yield state
    if state.block is not None:
        state.block.set()
    # a hung PowerPoint worker of this test must not leave the turn taken or the hung flag set
    deadline = time.monotonic() + 10
    while converters._PPT_SERIAL.locked() and time.monotonic() < deadline:
        time.sleep(0.05)
    converters._ppt_hung[0] = False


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


# --- 1. recognised encryption is refused before Word / PowerPoint start ---------------------------
@pytest.mark.parametrize("name,data", [
    ("geheim.doc", _word_doc(True)),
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


@pytest.mark.parametrize("ext", [".odt", ".ods", ".odp", ".xlsx", ".docx"])
def test_encrypted_odf_is_refused_before_office_starts(tmp_path, com, ext):
    """Audit round 4: the Excel exception (default-password .xls) does not apply to ODF, which always
    needs a real password; an encrypted .ods went to Excel and waited for the time limit. Round 5:
    decided by content, so an encrypted ODS renamed to .xlsx is refused too."""
    box = _run_bounded(lambda: office_via_com(_odf(tmp_path, True, ext), ext), 10)
    assert isinstance(box.get("error"), ValueError) and "kennwortgeschützt" in str(box["error"])
    assert com.started == []
    assert not converters.office_password_protected(_odf(tmp_path, False, ext), ext)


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


def test_xls_with_filepass_is_not_refused_up_front_but_opened_with_the_dummy_password(tmp_path, com):
    """Audit follow-up: Excel 97-2003 also writes FILEPASS for workbooks WITHOUT a password to open
    (write/structure protection under Excel's built-in default password) and opens them without asking.
    A refusal on FILEPASS alone refused those; Excel's ``Password`` argument decides instead."""
    for name, data in (("schreibschutz.xls", _xls(True)),):
        com.started.clear()
        res = office_via_com(_write(tmp_path, name, data), ".xls")
        assert res.data.getvalue().startswith(b"%PDF")
        assert com.started == ["excel"]
        opened = [e for e in com.log if e[0] == "Open"][-1]
        assert opened[3]["Password"] and opened[3]["WriteResPassword"]
    assert not converters.office_password_protected(_write(tmp_path, "x.xls", _word_doc(True)), ".xls")


@pytest.mark.parametrize("ext", [".docx", ".xlsx", ".pptx", ".doc", ".xls", ".ppt"])
def test_encrypted_ooxml_is_refused_with_the_password_reason_not_as_unexpected_content(tmp_path, com, ext):
    """PR #81 audit 4: Office stores a .docx/.xlsx/.pptx with a password to open in an OLE container.
    The magic gate refused it as "Unerwarteter Inhalt … beginnt nicht wie ein .docx", which tells the
    user nothing (MT-03d expected the password message). It stays refused, for Excel too (no `.rels`
    scan is possible and the dummy password is public), but with the password reason."""
    from universal_importer.importer import UniversalImporter
    data = _ole({"EncryptionInfo": b"\0" * 8, "EncryptedPackage": b"\0" * 8})
    for source, name in ((_write(tmp_path, "geheim" + ext, data), None), (data, "anhang" + ext)):
        with pytest.raises(ValueError) as err:
            UniversalImporter.convert(source, name=name)
        assert str(err.value) == converters.PASSWORD_REFUSAL
    assert com.started == []
    # audit 2026-12-23: renamed to .xls it went to Excel, which opened it with the public dummy password
    # and no `.rels` scan; any other OLE file under an OOXML name keeps the old refusal
    if ext in (".docx", ".xlsx", ".pptx"):
        with pytest.raises(ValueError, match="Unerwarteter Inhalt"):
            UniversalImporter.convert(_write(tmp_path, "falsch" + ext, _word_doc(False)))


def test_detection_is_by_content_and_tolerates_damaged_files(tmp_path):
    assert converters.office_password_protected(_write(tmp_path, "x.ppt", _word_doc(True)), ".ppt")
    assert not converters.office_password_protected(_write(tmp_path, "y.doc", _OLE_MAGIC + b"kaputt"), ".doc")
    assert not converters.office_password_protected(_write(tmp_path, "z.doc", b"stub"), ".doc")
    assert not converters.office_password_protected(str(tmp_path / "fehlt.doc"), ".doc")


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
def _hang(tmp_path, com, monkeypatch, ext):
    monkeypatch.setattr(converters, "OFFICE_TIMEOUT_S", 0.5, raising=False)
    com.block = threading.Event()
    path = _write(tmp_path, "haengt" + ext, b"stub")
    t0 = time.monotonic()
    box = _run_bounded(lambda: office_via_com(path, ext), 15)
    assert isinstance(box.get("error"), ValueError), box
    assert "nicht innerhalb von" in str(box["error"])
    assert time.monotonic() - t0 < 12
    return str(box["error"])


@pytest.mark.parametrize("ext", [".docx", ".xlsx"])
def test_a_hanging_conversion_is_refused_and_the_office_we_started_is_ended(tmp_path, com, monkeypatch, ext):
    msg = _hang(tmp_path, com, monkeypatch, ext)
    assert com.killed == [5001]                                  # exactly the process our call started
    assert "wurde beendet" in msg
    assert "Kennwortabfrage" in msg and "sehr große Datei" in msg   # not only "a password prompt"


def test_a_hanging_powerpoint_we_started_is_not_ended_by_force(tmp_path, com, monkeypatch):
    """Audit 2 of PR #81: PowerPoint is single-instance, so a presentation the user opens while our
    conversion hangs lands in OUR hidden instance; ending it would destroy that work. PowerPoint is
    therefore never terminated; the message says so and names the process."""
    msg = _hang(tmp_path, com, monkeypatch, ".pptx")
    assert com.killed == []
    assert "PowerPoint wurde nicht beendet, weil darin auch eigene Präsentationen" in msg
    assert "POWERPNT.EXE" in msg


@pytest.mark.parametrize("count,quit_expected", [(0, True), (1, False), (None, False)])
def test_powerpoint_is_quit_only_when_it_holds_no_other_presentation(tmp_path, com, count, quit_expected):
    """A user who opened a presentation in our instance meanwhile (or a count that cannot be read)
    keeps PowerPoint open; only an instance with nothing left in it is quit."""
    com.ppt_count = count
    assert office_via_com(_write(tmp_path, "h.pptx", b"stub"), ".pptx").data.getvalue().startswith(b"%PDF")
    assert (("Quit", "powerpoint") in com.log) is quit_expected


@pytest.mark.parametrize("ext,kind", [(".docx", "word"), (".xlsx", "excel")])
@pytest.mark.parametrize("count,quit_expected", [(0, True), (1, False), (None, False)])
def test_word_and_excel_are_quit_only_when_they_hold_no_other_file(tmp_path, com, ext, kind, count, quit_expected):
    """Audit round 3 (2026-12-23): a file the user opens from Explorer can land in our hidden
    automation instance; Quit (no save) would close it and discard the user's changes."""
    com.ppt_count = count  # the fake's Documents/Workbooks.Count
    assert office_via_com(_write(tmp_path, "a" + ext, b"stub"), ext).data.getvalue().startswith(b"%PDF")
    assert (("Quit", kind) in com.log) is quit_expected


@pytest.mark.parametrize("ext,kind", [(".docx", "word"), (".xlsx", "excel"), (".pptx", "powerpoint")])
@pytest.mark.parametrize("others,quit_expected", [([], True), (["C:/Nutzer/eigene"], False)])
def test_an_instance_whose_close_failed_is_quit_when_only_our_file_is_left(tmp_path, com, ext, kind,
                                                                           others, quit_expected):
    """Audit round 4: after a failed Close our own file still counts, so the quit guard kept a hidden
    Office (holding the source file) running for good. Only our file left -> quit; anything else -> stays."""
    path = _write(tmp_path, "zu" + ext, b"stub")
    com.close_fails = True
    com.open_names = [os.path.normpath(os.path.abspath(path)).upper()] + [o + ext for o in others]
    with pytest.raises(Exception):
        office_via_com(path, ext)
    assert (("Quit", kind) in com.log) is quit_expected


@pytest.mark.parametrize("ext", [".docx", ".xlsx"])
def test_a_hanging_word_or_excel_is_not_ended_when_its_window_cannot_be_checked(tmp_path, com, monkeypatch, ext):
    """Audit round 4: an unknown window answer counted as "no window" and the process was ended; the
    check is the only guard against ending an instance the user joined, so unknown keeps it running."""
    com.window_unknown = True
    msg = _hang(tmp_path, com, monkeypatch, ext)
    assert com.killed == []
    assert "läuft eventuell unsichtbar weiter" in msg


@pytest.mark.parametrize("ext,app", [(".docx", "Word"), (".xlsx", "Excel")])
def test_a_hanging_word_or_excel_that_shows_a_window_is_not_ended(tmp_path, com, monkeypatch, ext, app):
    """Our instance is hidden; a visible main window means the user works in it (a file opened
    from Explorer landed there). Ending it would destroy that work — it stays, the message says so."""
    com.visible = {5001}
    msg = _hang(tmp_path, com, monkeypatch, ext)
    assert com.killed == []
    assert f"{app} wurde nicht beendet, weil darin inzwischen ein Fenster offen ist" in msg
    assert app.upper().replace("WORD", "WINWORD") + ".EXE" in msg


def test_powerpoint_conversions_run_one_after_another(tmp_path, com, monkeypatch):
    """Two imports would share the one PowerPoint instance and the first to finish would quit it under
    the other. After a conversion ran into the time limit and still hangs, every further PowerPoint
    file is refused AT ONCE (audit 3 of PR #81: an import of many .pptx waited the full limit each)."""
    _hang(tmp_path, com, monkeypatch, ".pptx")                   # its worker still sits in Open
    monkeypatch.setattr(converters, "OFFICE_TIMEOUT_S", 30, raising=False)
    t0 = time.monotonic()
    box = _run_bounded(lambda: office_via_com(_write(tmp_path, "zwei.pptx", b"stub"), ".pptx"), 15)
    assert isinstance(box.get("error"), ValueError) and str(box["error"]) == converters.PPT_HUNG
    assert time.monotonic() - t0 < 2                             # no wait for the turn
    assert "POWERPNT.EXE" in converters.PPT_HUNG
    assert com.started == ["powerpoint"]                         # the second never touched PowerPoint
    com.block.set()                                              # the first returns and frees the turn
    com.block = None
    deadline = time.monotonic() + 10
    while converters._PPT_SERIAL.locked() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert office_via_com(_write(tmp_path, "drei.pptx", b"stub"), ".pptx").data.getvalue().startswith(b"%PDF")


def test_a_second_powerpoint_waits_for_a_running_one_and_is_refused_after_the_limit(tmp_path, com, monkeypatch):
    """A conversion that is still within its limit is not hung yet: the second waits for its turn and
    is refused with PPT_BUSY when the turn does not come; the first then completes normally."""
    monkeypatch.setattr(converters, "OFFICE_TIMEOUT_S", 20, raising=False)
    com.block = threading.Event()
    first, waiting = {}, threading.Event()
    real_wait = converters._wait_for

    def wait_for(done, timeout):                                 # the first has read its limit (20 s)
        waiting.set()
        return real_wait(done, timeout)

    monkeypatch.setattr(converters, "_wait_for", wait_for)

    def run_first():
        try:
            first["value"] = office_via_com(_write(tmp_path, "eins.pptx", b"stub"), ".pptx")
        except BaseException as e:  # noqa: BLE001
            first["error"] = e

    t = threading.Thread(target=run_first, daemon=True)
    t.start()
    assert waiting.wait(10) and converters._PPT_SERIAL.locked()
    monkeypatch.setattr(converters, "OFFICE_TIMEOUT_S", 0.3, raising=False)
    box = _run_bounded(lambda: office_via_com(_write(tmp_path, "zwei.pptx", b"stub"), ".pptx"), 15)
    assert isinstance(box.get("error"), ValueError) and str(box["error"]) == converters.PPT_BUSY
    assert "POWERPNT.EXE" in converters.PPT_BUSY
    assert not converters._ppt_hung[0]                           # waiting is no hang
    com.block.set()                                              # the first returns (the fake then fails it)
    com.block = None
    t.join(10)
    assert not t.is_alive() and isinstance(first.get("error"), RuntimeError), first   # the fake's RPC error, no time-out
    assert not converters._PPT_SERIAL.locked() and not converters._ppt_hung[0]
    assert office_via_com(_write(tmp_path, "drei.pptx", b"stub"), ".pptx").data.getvalue().startswith(b"%PDF")


def test_an_already_running_powerpoint_is_never_ended(tmp_path, com, monkeypatch):
    """PowerPoint is single-instance: DispatchEx attaches to the user's open PowerPoint. Its process
    (with the user's unsaved presentations) must never be terminated, nor quit."""
    com.running[777] = "powerpnt.exe"
    com.hint = 777                                               # app.HWND = the user's PowerPoint window
    msg = _hang(tmp_path, com, monkeypatch, ".pptx")
    assert com.killed == []
    assert "bereits geöffnete PowerPoint wurde nicht beendet" in msg


def test_an_already_running_powerpoint_is_not_quit_after_a_normal_conversion(tmp_path, com):
    com.running[777] = "powerpnt.exe"
    com.hint = 777
    assert office_via_com(_write(tmp_path, "f.pptx", b"stub"), ".pptx").data.getvalue().startswith(b"%PDF")
    assert ("Quit", "powerpoint") not in com.log
    com.running.pop(777)
    com.hint = None
    office_via_com(_write(tmp_path, "g.pptx", b"stub"), ".pptx")
    assert ("Quit", "powerpoint") in com.log                     # our own instance is still quit


def test_a_running_word_of_the_user_is_not_mistaken_for_ours(tmp_path, com, monkeypatch):
    """Word/Excel: only a pid that was NOT in the list before the call is ours; a window hint that
    names an older process (or several new ones without a hint) ends nothing."""
    com.running[888] = "winword.exe"
    com.hint = 888
    msg = _hang(tmp_path, com, monkeypatch, ".docx")
    assert com.killed == [] and "Task-Manager: WINWORD.EXE" in msg


def test_unidentified_process_is_reported_and_the_temp_dir_removed(tmp_path, com, monkeypatch):
    com.table_ok = False                                         # process list not readable
    msg = _hang(tmp_path, com, monkeypatch, ".docx")
    assert com.killed == []
    assert "läuft eventuell unsichtbar weiter" in msg and "WINWORD.EXE" in msg
    assert com.tmp_dirs and not any(os.path.exists(d) for d in com.tmp_dirs)


def test_a_conversion_finishing_at_the_deadline_is_not_killed(tmp_path, com, monkeypatch):
    """Race: the wait ran out, but the worker finished right then -> its result counts, nothing is ended."""
    def late(done, timeout):
        done.wait(5)
        return False
    monkeypatch.setattr(converters, "_wait_for", late, raising=False)
    assert office_via_com(_write(tmp_path, "knapp.docx", b"stub"), ".docx").data.getvalue().startswith(b"%PDF")
    assert com.killed == []


def test_the_watchdog_does_not_cut_a_normal_conversion(tmp_path, com, monkeypatch):
    monkeypatch.setattr(converters, "OFFICE_TIMEOUT_S", 5.0, raising=False)
    assert office_via_com(_write(tmp_path, "ok.docx", b"stub"), ".docx").data.getvalue().startswith(b"%PDF")
    assert com.killed == []
    assert com.tmp_dirs and not any(os.path.exists(d) for d in com.tmp_dirs)


def test_the_default_limit_leaves_room_for_a_slow_terminal_server():
    assert converters.OFFICE_TIMEOUT_S >= 300
    assert converters._duration(300) == "5 Minuten" and converters._duration(0.5) == "0 Sekunden"


# --- 4. which process is ours (pure rule + the Windows handle) ------------------------------------
def test_started_by_us_rule():
    rule = office_process.started_by_us
    before = {1: "explorer.exe", 2: "winword.exe"}
    assert rule("winword.exe", before, {**before, 3: "winword.exe"}, None) == 3
    assert rule("winword.exe", before, {**before, 3: "winword.exe"}, 3) == 3
    assert rule("winword.exe", before, {**before, 3: "winword.exe"}, 2) is None   # hint = older process
    assert rule("winword.exe", before, {**before, 3: "winword.exe", 4: "winword.exe"}, None) is None
    assert rule("winword.exe", before, {**before, 3: "excel.exe"}, None) is None
    assert rule("winword.exe", None, {3: "winword.exe"}, None) is None
    assert rule("winword.exe", before, None, None) is None
    assert rule("python.exe", {}, {os.getpid(): "python.exe"}, None) is None
    assert office_process.already_running("powerpnt.exe", {7: "powerpnt.exe"})
    assert not office_process.already_running("powerpnt.exe", None)


def test_a_closed_handle_terminates_nothing():
    calls = []
    api = types.SimpleNamespace(TerminateProcess=lambda h, c: calls.append(("T", h)) or 1,
                                CloseHandle=lambda h: calls.append(("C", h)))
    p = office_process.OfficeProcess(42, "h", api)
    p.close()
    assert p.terminate() is False
    assert calls == [("C", "h")]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows process handles")
def test_open_process_checks_the_image_and_holds_the_process(tmp_path):
    import subprocess
    table = office_process.process_table()
    assert table and table.get(os.getpid()) == os.path.basename(sys.executable).lower()
    ping = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "PING.EXE")
    child = subprocess.Popen([ping, "-n", "60", "127.0.0.1"], stdout=subprocess.DEVNULL)
    try:
        assert office_process.open_process(child.pid, "winword.exe") is None    # wrong image: never
        assert office_process.open_process(os.getpid(), table[os.getpid()]) is None  # never ourselves
        proc = office_process.open_process(child.pid, "ping.exe")
        assert proc is not None and proc.terminate()
        assert child.wait(10) is not None
        proc.close()
        assert proc.terminate() is False
    finally:
        if child.poll() is None:
            child.kill()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows window list")
def test_main_window_visible_reads_the_real_window_list():
    """The real (un-faked) check: this test process shows no Word/Excel main window; an unknown app
    kind cannot be answered."""
    assert office_process.main_window_visible(os.getpid(), "word") is False
    assert office_process.main_window_visible(os.getpid(), "excel") is False
    assert office_process.main_window_visible(os.getpid(), "unbekannt") is None
