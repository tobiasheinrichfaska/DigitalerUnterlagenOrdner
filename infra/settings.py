# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Persisted app settings — a small JSON store next to ``window.json``
(``%APPDATA%\\DigitalerUnterlagenOrdner\\settings.json``).

Data-driven: the known keys + their defaults live in ``DEFAULTS``; load/save only
ever touch those (an unknown key in the file is ignored, never written back). The
file path is injectable so the logic is unit-tested without touching the real
``%APPDATA%``.

Currently holds the **DATEV-mode** gate (off by default → the heavy ``datev`` package
is never imported on a normal launch) and an optional override of the DMS base URL.

⚠️ **Terminal-server safe — strictly per-user.** ``%APPDATA%`` (Roaming) is the user's
own profile, NOT a shared/machine location, so on an RDS box every clerk gets their own
``settings.json`` (same per-user location as ``window.json``). This is required for DATEV:
the connection authenticates via **Windows SSO as the logged-in user**, so each user
toggling DATEV mode / their DMS host independently is the correct, isolated behaviour.
Never move this to a machine-wide / ``%PROGRAMDATA%`` path.
"""

from __future__ import annotations

import json
import os

from infra.log_config import logger
from version_info import APP_NAME

# Known settings + their defaults. Adding a setting = adding a row here (data-driven);
# load/save never persist a key that isn't in this map.
DEFAULTS = {
    "datev_mode": False,        # gate the in-app DATEV integration (lazy-loaded when on)
    "dms_base_url": None,       # optional override; None ⇒ derive the default at connect time
}

_FILE_NAME = "settings.json"


def settings_path() -> str:
    """The on-disk settings file (sibling of ``window.json``)."""
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, APP_NAME, _FILE_NAME)


def guard_dir() -> str:
    """Private per-user directory (``<settings dir>/guard``, mode 0700) for save-guard
    backups when the target's own directory takes no new files (bb3 SE-3/SE-5) — never a
    shared temp dir. POSIX: refuses a directory not owned by us / open to others.
    (Windows: the per-user %APPDATA% profile ACL applies; no explicit ACL handling.)"""
    d = os.path.join(os.path.dirname(settings_path()), "guard")
    os.makedirs(d, mode=0o700, exist_ok=True)
    if hasattr(os, "geteuid"):
        st = os.lstat(d)
        import stat as _stat
        if not _stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid():
            raise PermissionError(f"guard directory not trustworthy: {d}")
        if st.st_mode & 0o077:
            os.chmod(d, 0o700)
    return d


def _coerce(values: dict) -> dict:
    """Defaults overlaid with only the KNOWN keys from ``values`` (unknown keys dropped,
    each coerced to its default's type where that is unambiguous)."""
    out = dict(DEFAULTS)
    for key, default in DEFAULTS.items():
        if key not in (values or {}):
            continue
        val = values[key]
        if isinstance(default, bool):
            # S-4: only a real JSON bool counts ("false" string must not become True; 0/1 still accepted)
            out[key] = bool(val) if isinstance(val, (bool, int)) else default
        elif key == "dms_base_url":
            out[key] = val.strip() if isinstance(val, str) and val.strip().lower().startswith("https://") else None
        else:
            out[key] = val
    return out


def load_settings(path: str = None) -> dict:
    """Settings from disk, merged over ``DEFAULTS`` (a missing/corrupt file ⇒ defaults)."""
    p = path or settings_path()
    try:
        with open(p, encoding="utf-8-sig") as f:  # an editor may put a mark at the start
            data = json.load(f)
        if not isinstance(data, dict):
            return dict(DEFAULTS)
        return _coerce(data)
    except (FileNotFoundError, ValueError, RecursionError):  # ValueError ⊇ JSONDecodeError/UnicodeDecodeError (S-3)
        return dict(DEFAULTS)
    except OSError:
        logger.debug("settings load skipped", exc_info=True)
        return dict(DEFAULTS)


def save_settings(values: dict, path: str = None) -> dict:
    """Persist only the known keys (atomically enough for this tiny file). Returns the
    coerced dict that was written. A write error is logged, the temp file removed and the
    OSError re-raised (IO-6: callers must not claim a value that was not persisted)."""
    p = path or settings_path()
    coerced = _coerce(values)
    tmp = f"{p}.tmp-{os.getpid()}"
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(coerced, f, indent=2)
        os.replace(tmp, p)
    except OSError:
        logger.warning("settings save failed", exc_info=True)
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    return coerced


def update_settings(path: str = None, **changes) -> dict:
    """Load, apply ``changes`` (known keys only), save, and return the new settings."""
    current = load_settings(path)
    current.update({k: v for k, v in changes.items() if k in DEFAULTS})
    return save_settings(current, path)
