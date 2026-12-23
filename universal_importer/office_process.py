# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Which Office process did OUR COM call start — and only that one may the watchdog end.

Rule (audit 2026-12-21 #4, follow-up): never end a process we did not start. ``DispatchEx`` starts a
private Word/Excel, but PowerPoint is single-instance and attaches to a PowerPoint the user already has
open. So a process counts as ours only if its image name matches, it runs in THIS Windows session, it
did not exist right before the call, and (where Office tells us its window) it is that window's
process. The decision is the pure ``started_by_us``; the Windows parts (process list, handle) are
thin ctypes wrappers. Holding the handle from identification to termination pins the process
object, so a reused pid can never be hit.
"""

import os
import sys
import threading
from typing import Optional

from infra.log_config import logger

IMAGES = {"word": "winword.exe", "excel": "excel.exe", "powerpoint": "powerpnt.exe"}


def started_by_us(image: str, before: Optional[dict], after: Optional[dict], hinted: Optional[int]) -> Optional[int]:
    """Pid of the ``image`` process that appeared between the ``before`` and ``after`` snapshots
    (``{pid: exe name in lower case}`` of this session), or None when that is not provable: no
    snapshot, nothing new, several new ones without a window hint, or a hint that names a process
    that already ran (PowerPoint attached to the user's instance)."""
    if before is None or after is None:
        return None
    fresh = {pid for pid, exe in after.items()
             if exe == image and pid not in before and pid != os.getpid()}
    if hinted is not None:
        return hinted if hinted in fresh else None
    return next(iter(fresh)) if len(fresh) == 1 else None


def already_running(image: str, before: Optional[dict]) -> bool:
    return before is not None and image in before.values()


class OfficeProcess:
    """An open handle on a process we started. ``terminate`` and ``close`` are serialised: after
    ``close`` (conversion finished) a late ``terminate`` does nothing."""

    def __init__(self, pid: int, handle, api):
        self.pid, self._handle, self._api = pid, handle, api
        self._lock = threading.Lock()

    def terminate(self) -> bool:
        with self._lock:
            if self._handle is None:
                return False
            ok = bool(self._api.TerminateProcess(self._handle, 1))
        if not ok:
            logger.warning("Office-Prozess %s konnte nicht beendet werden", self.pid)
        return ok

    def close(self) -> None:
        with self._lock:
            if self._handle is not None:
                self._api.CloseHandle(self._handle)
                self._handle = None


def _kernel32():
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.ProcessIdToSessionId.argtypes = [wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    k32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                               ctypes.POINTER(wintypes.DWORD)]
    return k32


def process_table() -> Optional[dict]:
    """``{pid: exe name in lower case}`` of the processes in this Windows session, None elsewhere or
    when the list cannot be read (then nothing is ever ended)."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class PROCESSENTRY32W(ctypes.Structure):
            _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                        ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_size_t),
                        ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                        ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long),
                        ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_wchar * 260)]

        k32 = _kernel32()
        k32.Process32FirstW.argtypes = k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
        session = wintypes.DWORD()
        if not k32.ProcessIdToSessionId(os.getpid(), ctypes.byref(session)):
            return None
        snap = k32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
        if not snap or snap == wintypes.HANDLE(-1).value:
            return None
        out = {}
        try:
            entry = PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
            more = k32.Process32FirstW(snap, ctypes.byref(entry))
            while more:
                theirs = wintypes.DWORD()
                if (k32.ProcessIdToSessionId(entry.th32ProcessID, ctypes.byref(theirs))
                        and theirs.value == session.value):
                    out[int(entry.th32ProcessID)] = entry.szExeFile.lower()
                more = k32.Process32NextW(snap, ctypes.byref(entry))
        finally:
            k32.CloseHandle(snap)
        return out
    except Exception:
        logger.warning("Prozessliste nicht lesbar", exc_info=True)
        return None


_PROCESS_TERMINATE, _PROCESS_QUERY_LIMITED_INFORMATION = 0x0001, 0x1000


def open_process(pid: int, image: str) -> Optional[OfficeProcess]:
    """Handle on ``pid`` if it still is an ``image`` process (checked through the handle itself)."""
    if sys.platform != "win32" or not pid or pid == os.getpid():
        return None
    try:
        import ctypes
        from ctypes import wintypes
        k32 = _kernel32()
        handle = k32.OpenProcess(_PROCESS_TERMINATE | _PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return None
        try:
            buf, size = ctypes.create_unicode_buffer(32768), wintypes.DWORD(32768)
            ok = (k32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size))
                  and os.path.basename(buf.value).lower() == image)
        except BaseException:
            k32.CloseHandle(handle)
            raise
        if not ok:
            k32.CloseHandle(handle)
            return None
        return OfficeProcess(pid, handle, k32)
    except Exception:
        logger.warning("Office-Prozess %s nicht greifbar", pid, exc_info=True)
        return None


# Main window class of each app: our hidden instance keeps it invisible, so a VISIBLE one means the
# user works in that instance (a file opened from Explorer can land in our automation instance).
MAIN_WINDOW_CLASSES = {"word": "OpusApp", "excel": "XLMAIN", "powerpoint": "PPTFrameClass"}


def main_window_visible(pid: int, kind: str) -> Optional[bool]:
    """True if process ``pid`` shows a visible main window of ``kind`` (no COM call: works while the
    app hangs); None if that cannot be determined."""
    cls = MAIN_WINDOW_CLASSES.get(kind)
    if sys.platform != "win32" or not cls:
        return None
    try:
        import win32gui
        import win32process
        found = []

        def visit(hwnd, _):
            if (win32gui.IsWindowVisible(hwnd) and win32gui.GetClassName(hwnd) == cls
                    and win32process.GetWindowThreadProcessId(hwnd)[1] == pid):
                found.append(hwnd)
            return True

        win32gui.EnumWindows(visit, None)
        return bool(found)
    except Exception:
        logger.warning("Fenster des Office-Prozesses %s nicht prüfbar", pid, exc_info=True)
        return None
