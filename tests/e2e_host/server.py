# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""TEST-ONLY HTTP shim: Playwright drives the webui against the REAL Python host API.

It stands in for pywebview's JS bridge and native window, nothing else: the first
window is made by ``host._open_window``, so the page gets exactly the functions
``host._expose_api`` hands to WebView2 (incl. the JSON guard and the close guard).

Never part of the product: it lives under ``tests/`` (not collected by
``belegtool.spec``; guard ``tests/host/test_e2e_host.py``). It listens on 127.0.0.1 only,
wants a random token, works in its own temp directory (also used as the user
profile) and refuses every DATEV call.

Protocol: one JSON line on stdout when ready; the process ends and removes its
directory when stdin closes. Driven by ``webui/e2e-host/fixture.js``.
"""

import argparse
import hmac
import itertools
import json
import mimetypes
import os
import secrets
import shutil
import sys
import tempfile
import threading
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "webui" / "dist"
LOOPBACK = "127.0.0.1"
MAX_BODY = 64 * 1024 * 1024
BLOCKED_METHODS = frozenset({  # datev_status stays: with the mode off it imports nothing
    "set_datev_mode", "save_to_datev", "datev_clients", "datev_placements", "datev_file", "datev_export",
})
MIME = {".html": "text/html; charset=utf-8", ".js": "text/javascript", ".mjs": "text/javascript",
        ".css": "text/css", ".wasm": "application/wasm", ".svg": "image/svg+xml", ".pdf": "application/pdf"}


def isolate_environment(work: Path) -> None:
    """Point profile and temp at ``work``. MUST run before any app import
    (infra.log_config resolves its directory at import time)."""
    for var, sub in (("HOME", "home"), ("USERPROFILE", "home"), ("APPDATA", "home/AppData/Roaming"),
                     ("LOCALAPPDATA", "home/AppData/Local"), ("TEMP", "tmp"), ("TMP", "tmp"), ("TMPDIR", "tmp")):
        path = work / sub
        path.mkdir(parents=True, exist_ok=True)
        os.environ[var] = str(path)
    tempfile.tempdir = None
    for var in [v for v in os.environ if v.startswith(("BELEG_", "DATEV_"))]:
        del os.environ[var]
    sys.modules["datev"] = None  # a DATEV import raises instead of reaching a server


def stub_office_modules() -> None:
    """Off Windows there is no pywin32; the importer imports it at module level."""
    if sys.platform == "win32":
        return
    for name in ("pythoncom", "win32com", "win32com.client"):
        sys.modules.setdefault(name, types.ModuleType(name))
    sys.modules["win32com"].client = sys.modules["win32com.client"]


class _Event:
    def __init__(self):
        self.handlers = []

    def __iadd__(self, handler):
        self.handlers.append(handler)
        return self


class Desktop:
    """The fake windows plus the answers a test has queued for their native dialogs."""

    def __init__(self, files: Path):
        self.files = files
        self.windows = []  # stands in for webview.windows
        self.answers = {"file": [], "confirm": []}
        self.log = []
        self.lock = threading.Lock()
        self._ids = itertools.count(1)

    def path_of(self, name) -> str:
        """A test names files, never paths: everything stays in the work directory."""
        if not isinstance(name, str) or name in ("", ".", "..") or os.path.basename(name) != name \
                or "\\" in name or ":" in name:
            raise ValueError(f"not a plain file name: {name!r}")
        return str(self.files / name)

    def answer(self, kind: str, entry: dict):
        with self.lock:
            queue = self.answers[kind]
            value = queue.pop(0) if queue else None
            self.log.append({**entry, "kind": kind, "answer": value, "unanswered": value is None})
        return value

    def create_window(self, title, url, js_api=None, **_kwargs):
        window = FakeWindow(self, f"w{next(self._ids)}", url)
        self.windows.append(window)
        return window


class FakeWindow:
    def __init__(self, desktop: Desktop, uid: str, url: str):
        self.desktop = desktop
        self.uid = uid
        self.page = os.path.basename(url)  # index.html | pdf-tool.html
        self.functions = {}
        self.scripts = []  # evaluate_js calls, fetched and run by the Playwright side
        self.events = types.SimpleNamespace(closing=_Event(), loaded=_Event())

    def expose(self, *functions):
        self.functions.update({f.__name__: f for f in functions})

    def create_file_dialog(self, dialog_type, allow_multiple=False, save_filename="", file_types=()):
        names = self.desktop.answer("file", {"uid": self.uid, "dialog": int(dialog_type),
                                             "save_filename": save_filename})
        if not names:
            return None
        return tuple(self.desktop.path_of(n) for n in names)

    def create_confirmation_dialog(self, title, message):
        return bool(self.desktop.answer("confirm", {"uid": self.uid, "title": title, "message": message}))

    def evaluate_js(self, script):
        with self.desktop.lock:
            self.scripts.append(script)

    def destroy(self):
        if self in self.desktop.windows:
            self.desktop.windows.remove(self)

    def close(self) -> bool:
        """The window's X button: every closing handler may veto."""
        for handler in list(self.events.closing.handlers):
            if handler() is False:
                return False
        self.destroy()
        return True


class Shim:
    def __init__(self, work: Path):
        import webview
        import host
        from core.api import CoreApi

        files = work / "files"
        files.mkdir()
        self.host = host
        self.core_class = CoreApi
        self.compressions = self._count_compressions()
        self.desktop = Desktop(files)
        webview.windows = self.desktop.windows
        webview.create_window = self.desktop.create_window
        host._open_window(CoreApi())

    @staticmethod
    def _count_compressions() -> list:
        """Counts the real compression runs: a test can show that a reopened file needs none."""
        import formats.compress_pdf_bytes as module
        runs, real = [], module.compress_all_methods

        def counted(*args, **kwargs):
            runs.append(1)
            return real(*args, **kwargs)

        module.compress_all_methods = counted
        return runs

    def window(self, uid):
        for window in self.desktop.windows:
            if window.uid == uid:
                return window
        raise KeyError(f"no such window: {uid}")

    def windows(self):
        # Like a page in WebView2 a window counts once the host has bound its functions: seen a moment earlier,
        # the test opened it without any.
        apis = self.host._WINDOW_APIS
        return [{"uid": w.uid, "page": w.page, "methods": sorted(w.functions),
                 "dirty": bool(getattr(apis.get(w.uid), "_dirty", False))} for w in list(self.desktop.windows) if w.functions]

    # --- control operations (test side only) ---------------------------------------
    def control(self, op: str, body: dict):
        desktop = self.desktop
        if op == "windows":
            return self.windows()
        if op == "sample":
            from scripts.testkit.samples import SAMPLES
            path = desktop.path_of(body["name"])
            Path(path).write_bytes(SAMPLES[body["name"]].build())
            return path
        if op == "answer":
            kind, value = body["kind"], body["value"]
            if kind == "file":
                for name in value or []:
                    desktop.path_of(name)
            with desktop.lock:
                desktop.answers[kind].append(value)
            return True
        if op == "log":
            with desktop.lock:
                return list(desktop.log)
        if op == "scripts":
            with desktop.lock:
                window = self.window(body["uid"])
                scripts, window.scripts = window.scripts, []
            return scripts
        if op == "close":
            return self.window(body["uid"]).close()
        if op == "restart":  # a second app start: fresh engine and render caches, same files
            self.host._open_window(self.core_class())
            return True
        if op == "compressions":
            return len(self.compressions)
        if op == "files":
            return sorted(p.name for p in desktop.files.iterdir())
        if op == "inspect":
            from tests.e2e_host.inspect_file import inspect_file
            return inspect_file(desktop.path_of(body["name"]))
        raise KeyError(f"unknown control operation: {op}")


def make_handler(shim: Shim, token: str):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, status, data, content_type="application/json"):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _json(self, status, value):
            self._send(status, json.dumps(value).encode("utf-8"))

        def _local(self) -> bool:
            # a foreign Host header means DNS rebinding
            return self.headers.get("Host") == f"{LOOPBACK}:{self.server.server_address[1]}"

        def do_GET(self):
            if not self._local():
                return self._json(403, {"error": "forbidden"})
            name = self.path.split("?", 1)[0].lstrip("/") or "index.html"
            path = (DIST / name).resolve()
            if not path.is_relative_to(DIST.resolve()) or not path.is_file():
                return self._json(404, {"error": "not found"})
            kind = MIME.get(path.suffix) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            self._send(200, path.read_bytes(), kind)

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            # read before any answer: closing with unread data resets the connection, and Windows
            # then drops the answer with it (WinError 10053)
            raw = self.rfile.read(length) if 0 <= length <= MAX_BODY else b""
            given = (self.headers.get("X-Beleg-Token") or "").encode("utf-8", "replace")
            if not self._local() or not hmac.compare_digest(given, token.encode("ascii")):
                return self._json(403, {"error": "forbidden"})
            if not 0 <= length <= MAX_BODY:
                return self._json(413, {"error": "too large"})
            _, group, name = (self.path.split("/", 2) + ["", ""])[:3]
            try:
                body = json.loads(raw or b"{}")
                if group == "control":
                    return self._json(200, {"result": shim.control(name, body)})
                if group != "api":
                    return self._json(404, {"error": "not found"})
                if name in BLOCKED_METHODS:
                    return self._json(403, {"error": f"{name} is not available in the test shim"})
                function = shim.window(body["uid"]).functions[name]
                return self._json(200, {"result": function(*body.get("args", []))})
            except Exception as e:  # pywebview rejects the JS promise in this case
                return self._json(500, {"error": f"{type(e).__name__}: {e}"})

    return Handler


class _Server(ThreadingHTTPServer):
    # The default listen backlog is 5. While a CPU-bound call (compression, rendering) holds the
    # GIL, the accept loop stalls, the page's polling requests pile up and Windows then answers
    # new connections with ECONNREFUSED ("fetch failed" in the fixture) although the shim is alive.
    request_queue_size = 256
    daemon_threads = True


def main() -> int:
    parser = argparse.ArgumentParser(description="TEST-ONLY host shim for Playwright")
    parser.add_argument("--port", type=int, default=0, help="0 = any free port")
    args = parser.parse_args()

    work = Path(tempfile.mkdtemp(prefix="beleg_hosttest_"))
    try:
        isolate_environment(work)
        stub_office_modules()
        sys.path.insert(0, str(ROOT))
        out = sys.stdout
        sys.stdout = sys.stderr  # keep the ready line the only thing on stdout
        shim = Shim(work)
        token = secrets.token_urlsafe(32)
        server = _Server((LOOPBACK, args.port), make_handler(shim, token))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        host, port = server.server_address[:2]
        print(json.dumps({"host": host, "port": port, "token": token, "work": str(work)}), file=out, flush=True)
        sys.stdin.read()
        # if this shows up while a test is still running, stdin ended under the shim
        print("host shim: stdin closed, shutting down", file=sys.stderr, flush=True)
        server.shutdown()
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
