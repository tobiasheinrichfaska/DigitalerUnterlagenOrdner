# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
# Datei: tests/conftest.py
import os
import shutil
import tempfile
from pathlib import Path

import pytest

# R9-T4: die Suite darf das echte Benutzerprofil nicht beschreiben (diag-Log, datev_backups, settings).
# MUSS auf Modulebene VOR jedem App-Import stehen: infra.log_config berechnet sein Log-Verzeichnis beim
# Import - eine Funktions-Fixture kaeme zu spaet. Tests, die Pfade brauchen, setzen sie weiter selbst
# per monkeypatch. Office-Golden-Tests (Marker `office`) brauchen das Profil nicht (nur die installierte
# Office-App; COM-Server laufen im eigenen Prozess unter dem echten Profil) - Ausnahme daher unnoetig.
_ISOLATED_HOME = tempfile.mkdtemp(prefix="beleg_testhome_")
for _var, _sub in (("HOME", ""), ("USERPROFILE", ""), ("APPDATA", "AppData/Roaming"), ("LOCALAPPDATA", "AppData/Local")):
    _p = os.path.join(_ISOLATED_HOME, _sub) if _sub else _ISOLATED_HOME
    os.makedirs(_p, exist_ok=True)
    os.environ[_var] = _p

OUTPUT_DIR = Path(__file__).parent / "data" / "output"


@pytest.fixture(autouse=True, scope="session")
def clean_output_dir():
    if OUTPUT_DIR.exists():
        shutil.rmtree(OUTPUT_DIR)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
