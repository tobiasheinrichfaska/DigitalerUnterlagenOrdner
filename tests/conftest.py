# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
# Datei: tests/conftest.py
import logging
import os
import shutil
import sys
import tempfile
import types

import pytest

# R9-T4: die Suite darf das echte Benutzerprofil nicht beschreiben (diag-Log, datev_backups, settings).
# MUSS auf Modulebene VOR jedem App-Import stehen: infra.log_config berechnet sein Log-Verzeichnis beim
# Import - eine Funktions-Fixture kaeme zu spaet. Tests, die Pfade brauchen, setzen sie weiter selbst
# per monkeypatch. Office-Golden-Tests (Marker `office`) brauchen das Profil nicht (nur die installierte
# Office-App; COM-Server laufen im eigenen Prozess unter dem echten Profil) - Ausnahme daher unnoetig.
# Der Ordner fuer pytest (tmp_path) bleibt im System-Temp; bei pytest-xdist erben die Prozesse die Variable.
_TEMP_ROOT = os.environ.setdefault("PYTEST_DEBUG_TEMPROOT", tempfile.gettempdir())
_ISOLATED_HOME = tempfile.mkdtemp(prefix="beleg_testhome_", dir=_TEMP_ROOT)
for _var, _sub in (("HOME", ""), ("USERPROFILE", ""), ("APPDATA", "AppData/Roaming"), ("LOCALAPPDATA", "AppData/Local")):
    _p = os.path.join(_ISOLATED_HOME, _sub) if _sub else _ISOLATED_HOME
    os.makedirs(_p, exist_ok=True)
    os.environ[_var] = _p

# Eigener Temp-Ordner je Prozess: test_core_api raeumt beleg_*-Ordner jeden Alters ab und traf bei mehreren
# Prozessen den Export eines anderen Tests ("Zielordner nicht gefunden"). Verschwindet am Ende mit dem Profil.
_ISOLATED_TMP = os.path.join(_ISOLATED_HOME, "tmp")
os.makedirs(_ISOLATED_TMP, exist_ok=True)
for _var in ("TMPDIR", "TEMP", "TMP"):
    os.environ[_var] = _ISOLATED_TMP
tempfile.tempdir = _ISOLATED_TMP


def pytest_unconfigure():
    logging.shutdown()  # Windows loescht keine offene Protokolldatei
    shutil.rmtree(_ISOLATED_HOME, ignore_errors=True)


_SETTINGS = os.path.join(os.environ["APPDATA"], "DigitalerUnterlagenOrdner", "settings.json")


@pytest.fixture(autouse=True)
def _settings_of_a_test_end_with_it():
    """DATEV mode left on made the CoreApi of a later test connect in the background: under load the answer came
    after the test had put its own service in, and replaced it (audit 87)."""
    yield
    if os.path.exists(_SETTINGS):
        os.remove(_SETTINGS)


# Ohne pywin32 (Linux, Cloud-Sitzung) sind die COM-Module nicht importierbar, universal_importer.converters
# importiert sie aber auf Modulebene. Platzhalter hier zentral, damit die ganze Suite sammelt und nicht von
# der Reihenfolge der Testdateien abhaengt. Unter Windows (pywin32 vorhanden) passiert nichts. win32file wird
# absichtlich NICHT ersetzt: Named Pipe und Datei-Lock sind ohne Windows nicht pruefbar und ueberspringen sich.
try:
    import pythoncom  # noqa: F401
    import win32com.client  # noqa: F401
except ImportError:
    def _no_com(*_a, **_k):
        raise RuntimeError("COM is not available on this platform")

    _pythoncom = types.ModuleType("pythoncom")
    _pythoncom.com_error = type("com_error", (Exception,), {})
    _pythoncom.CoInitialize = _pythoncom.CoUninitialize = lambda *_a, **_k: None
    _win32com = types.ModuleType("win32com")
    _win32com.client = types.ModuleType("win32com.client")
    _win32com.client.Dispatch = _win32com.client.DispatchEx = _no_com
    sys.modules.update({"pythoncom": _pythoncom, "win32com": _win32com, "win32com.client": _win32com.client})


def _pdfium_only_under_its_lock():
    """pdfium is not thread safe, and the preview threads of an earlier test may still run: opening or
    counting a document outside the lock crashed the whole suite now and then (audit 38). Every such
    call fails here instead, in the tests and in the app."""
    import pypdfium2
    from belegtool_compress import raster

    def guarded(call):
        def under_lock(*args, **kwargs):
            assert raster._LOCK.locked(), "pdfium call outside raster._pdfium_call"
            return call(*args, **kwargs)
        return under_lock

    for name in ("__init__", "__len__", "get_page"):
        setattr(pypdfium2.PdfDocument, name, guarded(getattr(pypdfium2.PdfDocument, name)))


_pdfium_only_under_its_lock()
