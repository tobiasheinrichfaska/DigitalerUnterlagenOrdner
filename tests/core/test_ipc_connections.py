# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""The core service without a real pipe (fake connections): broken, oversized and unreadable frames get an error frame, a
closed connection frees its sessions, remote clients are refused."""
import importlib
import os
import sys
import types
from unittest import mock

import pytest

from core.ipc import protocol


# --- audit R3
# --- IPC (win32 stubbed) -------------------------------------------------------
class _WinErr(Exception):
    def __init__(self, winerror=0, func="", strerror=""):
        super().__init__(winerror, func, strerror)
        self.winerror = winerror


@pytest.fixture
def ipc(monkeypatch):
    names = ("win32file", "pywintypes", "win32pipe", "winerror", "ntsecuritycon",
             "win32api", "win32security")
    saved = {n: sys.modules.get(n) for n in names}
    saved.update({n: sys.modules.get(n) for n in ("core.ipc.server", "core.ipc.pipe",
                                                   "core.ipc.client", "core.cli")})
    for n in list(saved):
        sys.modules.pop(n, None)
    for n in names:
        sys.modules[n] = types.ModuleType(n)
    sys.modules["pywintypes"].error = _WinErr
    sys.modules["winerror"].__dict__.update(
        ERROR_BROKEN_PIPE=109, ERROR_PIPE_NOT_CONNECTED=233, ERROR_NO_DATA=232,
        ERROR_INVALID_HANDLE=6, ERROR_FILE_NOT_FOUND=2, ERROR_PIPE_BUSY=231,
        ERROR_PIPE_CONNECTED=535)
    sys.modules["win32pipe"].__dict__.update(
        PIPE_ACCESS_DUPLEX=3, PIPE_TYPE_BYTE=0, PIPE_READMODE_BYTE=0, PIPE_WAIT=0,
        PIPE_UNLIMITED_INSTANCES=255, PIPE_REJECT_REMOTE_CLIENTS=8)
    import importlib
    server = importlib.import_module("core.ipc.server")
    yield server
    for n, m in saved.items():
        if m is None:
            sys.modules.pop(n, None)
        else:
            sys.modules[n] = m


class _FakeConn:
    def __init__(self, requests):
        self._req = list(requests)
        self.sent = []
        self.closed = False

    def recv(self):
        return self._req.pop(0) if self._req else None

    def send(self, obj):
        self.sent.append(obj)

    def close(self):
        self.closed = True


def test_r3_c5_dispatch_errors_become_error_frames(ipc):
    s = ipc.CoreServer("x")
    r = s._dispatch({"op": "open", "path": "/nonexistent/none.belegtool"})
    assert r["ok"] is False and r["error"]
    r = s._dispatch([1, 2])
    assert r["ok"] is False and r["error"]


def test_r3_c5_cli_survives_failed_open(ipc, monkeypatch, capsys):
    import importlib
    cli = importlib.import_module("core.cli")

    class _C:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *e):
            pass

        def hello(self):
            return {"ok": True, "session": "x"}

        def open(self, **k):
            return None

    monkeypatch.setattr(cli, "CoreClient", _C)
    monkeypatch.setattr(sys, "argv", ["cli", "--file", "rel.belegtool"])
    cli.main()
    assert "FAIL" in capsys.readouterr().out


def test_r3_c6_connection_close_frees_its_sessions(ipc):
    s = ipc.CoreServer("x")
    conn = _FakeConn([{"op": "hello"}, {"op": "hello"}, {"op": "open"}])
    s._running = True
    s._serve_connection(conn)
    assert len(conn.sent) == 3 and all(r["ok"] for r in conn.sent)
    assert s.api.session_count() == 0
    assert conn.closed


def test_r3_c6_stop_closes_open_connections(ipc):
    s = ipc.CoreServer("x")
    conn = _FakeConn([])
    s._conns.add(conn)
    s.stop()
    assert conn.closed


def test_r3_c7_frame_is_read_in_bounded_chunks():
    import struct
    from core.ipc import protocol
    asked = []
    header = struct.pack(">I", 200 * 1024 * 1024)

    def rd(n):
        asked.append(n)
        return header if n == 4 and len(asked) == 1 else b""

    assert protocol.read_message(rd) is None
    assert max(asked) <= 1024 * 1024
    with pytest.raises(ValueError):
        protocol.read_message(lambda n: struct.pack(">I", 20 * 1024 * 1024),
                              max_bytes=16 * 1024 * 1024)


def test_r3_c8_pipe_connected_race_is_served(ipc, monkeypatch):
    served = []
    created = []

    def create(name):
        created.append(1)
        if len(created) > 1:
            raise _WinErr(5, "CreateNamedPipe", "stop")
        return "h1"

    def connect_race(handle):
        raise _WinErr(535, "ConnectNamedPipe", "pipe connected")  # client was faster

    monkeypatch.setattr(ipc, "create_server_instance", create)
    monkeypatch.setattr(ipc, "win32pipe_connect", connect_race)
    monkeypatch.setattr(ipc, "PipeConnection", lambda h, **k: ("conn", h))
    s = ipc.CoreServer("x")
    monkeypatch.setattr(s, "_serve_connection", lambda conn: served.append(conn))
    s._running = True
    s._accept_loop()
    for _ in range(100):
        if served:
            break
        import time
        time.sleep(0.01)
    assert served == [("conn", "h1")]


def test_r3_c8_pipe_rejects_remote_clients(ipc, monkeypatch):
    import importlib
    pipe = importlib.import_module("core.ipc.pipe")
    got = {}
    monkeypatch.setattr(pipe, "_owner_only_sa", lambda: None)
    sys.modules["win32pipe"].CreateNamedPipe = lambda *a: got.setdefault("a", a)
    pipe.create_server_instance("n")
    assert got["a"][2] & 8


# --- audit R4
_MODS = ("win32file", "win32pipe", "pywintypes", "winerror", "win32api", "win32security")


@pytest.fixture
def ipc_and_cli(monkeypatch):
    """core.ipc.server / client / cli importable without pywin32 (stubs only if absent)."""
    try:
        import win32file  # noqa: F401
    except ImportError:
        for m in _MODS:
            mod = mock.MagicMock()
            if m == "pywintypes":
                mod.error = type("error", (Exception,), {})
            monkeypatch.setitem(sys.modules, m, mod)
    for m in ("core.ipc.pipe", "core.ipc.server", "core.ipc.client", "core.cli"):
        monkeypatch.delitem(sys.modules, m, raising=False)
    server = importlib.import_module("core.ipc.server")
    cli = importlib.import_module("core.cli")
    yield server, cli
    for m in ("core.ipc.pipe", "core.ipc.server", "core.ipc.client", "core.cli"):
        sys.modules.pop(m, None)


class FakeConn:
    def __init__(self, frames):
        self._frames = list(frames)
        self.sent = []
        self.closed = False

    def recv(self):
        f = self._frames.pop(0)
        if isinstance(f, Exception):
            raise f
        return f

    def send(self, obj):
        self.sent.append(obj)

    def close(self):
        self.closed = True


def _serve(server_mod, frames):
    srv = server_mod.CoreServer(pipe_name="x")
    srv._running = True
    conn = FakeConn(frames)
    srv._serve_connection(conn)
    return conn


def test_r3n_7_oversized_frame_gets_an_error_frame_then_closes(ipc_and_cli):
    server, _ = ipc_and_cli
    conn = _serve(server, [protocol.FrameTooLarge("message too large: 99 bytes"), {"op": "hello"}])
    assert len(conn.sent) == 1 and conn.sent[0]["ok"] is False and "too large" in conn.sent[0]["error"]
    assert conn.closed  # the unread payload makes the stream unusable -> close after the error


def test_r3n_7_invalid_json_gets_an_error_frame_and_the_connection_survives(ipc_and_cli):
    server, _ = ipc_and_cli
    conn = _serve(server, [ValueError("Expecting value"), {"op": "bogus"}, None])
    assert conn.sent[0]["ok"] is False
    assert conn.sent[1]["ok"] is False and "unknown op" in conn.sent[1]["error"]  # served on


def test_r3n_7_read_message_raises_typed_errors():
    big = protocol.encode({"a": "x" * 100})
    with pytest.raises(protocol.FrameTooLarge):
        protocol.read_message(protocol.reader_for_bytes(big), max_bytes=10)
    bad = len(b"{nope").to_bytes(4, "big") + b"{nope"
    with pytest.raises(ValueError) as ei:
        protocol.read_message(protocol.reader_for_bytes(bad))
    assert not isinstance(ei.value, protocol.FrameTooLarge)


def test_max_request_bytes_is_what_the_server_connection_enforces(ipc_and_cli):
    server, _ = ipc_and_cli
    assert protocol.MAX_REQUEST_BYTES < protocol.MAX_MESSAGE_BYTES
    seen = {}

    def spy(handle, max_message=None):
        seen["max"] = max_message
        srv._running = False
        return FakeConn([None])

    srv = server.CoreServer(pipe_name="x")
    srv._running = True
    with mock.patch.object(server, "create_server_instance", lambda name: object()), \
            mock.patch.object(server, "win32pipe_connect", lambda h: None), \
            mock.patch.object(server, "PipeConnection", spy):
        srv._accept_loop()
        for t in list(__import__("threading").enumerate()):
            if t is not __import__("threading").current_thread() and t.daemon:
                t.join(timeout=1)
    assert seen["max"] == protocol.MAX_REQUEST_BYTES


def test_cli_sends_an_absolute_path(ipc_and_cli, monkeypatch, tmp_path):
    _, cli = ipc_and_cli
    sent = {}

    class FakeClient:
        def __init__(self, name):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def hello(self):
            return {"ok": True, "session": "s1"}

        def open(self, path=None, session=None):
            sent["path"] = path
            return {"ok": True}

    monkeypatch.setattr(cli, "CoreClient", FakeClient)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["core.cli", "--file", "rel/doc.belegtool"])
    cli.main()
    assert os.path.isabs(sent["path"]) and sent["path"].endswith("doc.belegtool")


# --- API audit v2 (A-2 ... A-9)
# --- A-9 -------------------------------------------------------------------
def test_a9_server_dispatch_returns_error_reply_and_cleans_up(monkeypatch):
    import importlib
    import sys
    import types as _t
    for name in ("win32file", "pywintypes", "win32pipe", "win32event", "win32security", "win32con",
                 "winerror", "win32api"):
        try:
            importlib.import_module(name)
        except Exception:
            monkeypatch.setitem(sys.modules, name, _t.ModuleType(name))
    if not hasattr(sys.modules["pywintypes"], "error"):
        monkeypatch.setattr(sys.modules["pywintypes"], "error", Exception, raising=False)
    monkeypatch.delitem(sys.modules, "core.ipc.server", raising=False)
    monkeypatch.delitem(sys.modules, "core.ipc.pipe", raising=False)
    try:
        from core.ipc.server import CoreServer
    except Exception:
        import pytest
        pytest.skip("pipe transport not importable here")
    srv = CoreServer("x")
    base = srv.api.session_count()

    def boom(*a, **k):
        raise RuntimeError("kaputt")
    srv.api.open = boom
    r = srv._safe_dispatch({"op": "open"}, set())
    assert r["ok"] is False and "kaputt" in r["error"]

    owned = set()
    r = srv._safe_dispatch({"op": "hello"}, owned)
    assert r["ok"] and owned == {r["session"]}
    srv._cleanup_sessions(owned)
    assert srv.api.session_count() == base
