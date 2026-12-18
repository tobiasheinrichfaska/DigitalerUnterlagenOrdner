# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Policy for overwriting an opened plain PDF (owner decision 2026-12-13).

A PDF that someone opened that BelegTool did not write is only replaced after the user
confirmed it (once per session and file) and after its bytes were copied to a backup that
never replaces an earlier one. BelegTool files and DATEV checkouts are not affected.
Pure apart from the backup copy; no UI, no datev import."""
from __future__ import annotations

import os
import re
import threading

# Not "<file>.bak": infra/file_lock restores from and deletes that name.
_SUFFIX = ".original"

_GUID_RE = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


def is_datev_checkout_path(path) -> bool:
    """DATEV DokOrg checkout shape …\\<document-guid>\\<document-file-id>[\\<name>]; mirrors
    datev/provenance.parse_checkout_path without importing the datev package."""
    parts = [p for p in re.split(r"[\\/]", str(path)) if p]
    for gi in (len(parts) - 2, len(parts) - 3):
        if gi >= 0 and _GUID_RE.fullmatch(parts[gi]) \
                and os.path.splitext(parts[gi + 1])[0].isdigit():
            return True
    return False


def is_plain_original(path: str, structured: bool) -> bool:
    return not (structured or str(path).lower().endswith(".belegtool") or is_datev_checkout_path(path))


def next_backup_path(path: str) -> str:
    n = 1
    while True:
        candidate = f"{path}{_SUFFIX}{'' if n == 1 else f'-{n}'}.bak"
        if not os.path.lexists(candidate):
            return candidate
        n += 1


def create_backup(path: str):
    """Copy ``path`` to the next free backup name. Returns that name, or ``None`` when there is
    no file (any more) that could be lost. Raises ``OSError`` and leaves nothing behind."""
    try:
        with open(path, "rb") as src:
            data = src.read()
    except FileNotFoundError:
        return None
    while True:
        target = next_backup_path(path)
        try:
            out = open(target, "xb")  # exclusive: an existing backup is never overwritten
        except FileExistsError:
            continue
        break
    try:
        with out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
    except BaseException:
        try:
            os.remove(target)
        except OSError:
            pass
        raise
    return target


def _provably_absent(path: str) -> bool:
    """True only when the folder can be read and does not list the file. A share that is gone
    answers "not found" as well, and that proves nothing."""
    try:
        names = os.listdir(os.path.dirname(os.path.abspath(path)))
    except OSError:
        return False
    wanted = os.path.normcase(os.path.basename(path))
    return all(os.path.normcase(name) != wanted for name in names)


class OverwriteGuard:
    """Per session: which opened files are plain originals, which of them the user agreed to
    replace, and which already have their backup."""

    def __init__(self):
        self._lock = threading.Lock()
        self._files = {}  # session -> {path as opened: {"confirmed": bool, "backed_up": bool}}

    @staticmethod
    def _same(a, b) -> bool:
        if os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b)):
            return True
        try:
            return os.path.samefile(a, b)
        except OSError:
            return False

    def _entry(self, session, path):
        if not path:
            return None
        for known, state in self._files.get(session, {}).items():
            if self._same(known, path):
                return state
        return None

    def register(self, session, path) -> None:
        with self._lock:
            if self._entry(session, path) is None:
                self._files.setdefault(session, {})[path] = {"confirmed": False, "backed_up": False, "forgo": False, "redacted": False}

    def reopen(self, session, path=None) -> None:
        """The session opened something (again): no earlier consent or backup still counts,
        because the file may have changed. ``path`` = the plain original now open, if any."""
        with self._lock:
            self._files.pop(session, None)
        if path:
            self.register(session, path)

    def needs_confirmation(self, session, target) -> bool:
        with self._lock:
            state = self._entry(session, target)
            return bool(state and not state["confirmed"])

    def confirm(self, session, path) -> bool:
        """False when ``path`` is not a plain original this session opened."""
        with self._lock:
            state = self._entry(session, path)
            if state is None:
                return False
            state["confirmed"] = True
            return True

    def will_backup(self, session, target) -> bool:
        """The next ``secure`` for ``target`` would create a backup copy of the file as it is now."""
        with self._lock:
            state = self._entry(session, target)
            return bool(state and not state["backed_up"] and not state["forgo"])

    def mark_redacted(self, session) -> None:
        """An irreversible redaction was applied in this session: ``forgo`` becomes possible."""
        with self._lock:
            for state in self._files.get(session, {}).values():
                state["redacted"] = True

    def paths(self, session) -> list:
        """The plain originals this session opened (also those it holds unbound, e.g. a multi-page PDF)."""
        with self._lock:
            return list(self._files.get(session, {}))

    def forgo_all(self, session) -> bool:
        """``forgo`` for every plain original of the session; False when it has none or nothing was redacted."""
        with self._lock:
            states = list(self._files.get(session, {}).values())
            if not states or not all(st["redacted"] for st in states):
                return False
            for st in states:
                st["forgo"] = True
            return True

    def forgo(self, session, target) -> bool:
        """After an irreversible redaction: no backup of this file in this session (the backup would keep
        the unredacted version). False when ``target`` is not a plain original of this session."""
        with self._lock:
            state = self._entry(session, target)
            if state is None or not state["redacted"]:
                return False
            state["forgo"] = True
            return True

    def secure(self, session, target) -> None:
        """Call right before writing ``target``: takes the backup once. Raises ``OSError`` when
        the write must not happen."""
        with self._lock:
            state = self._entry(session, target)
            if state is None or state["backed_up"] or state["forgo"]:
                return
            if not state["confirmed"]:
                raise PermissionError("nicht bestätigt")
            if create_backup(target) is not None:
                state["backed_up"] = True
            elif not _provably_absent(target):
                raise OSError("Die Originaldatei ist nicht erreichbar")

    def forget(self, session) -> None:
        with self._lock:
            self._files.pop(session, None)
