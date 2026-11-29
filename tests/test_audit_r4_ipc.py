# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit r4: IPC error frames for bad frames (R3N-7), MAX_REQUEST_BYTES wiring and the
core/cli absolute-path rule. Runs headless: the win32 modules are stubbed ONLY when missing."""
import importlib
import os
import sys
import types
from unittest import mock

import pytest

from core.ipc import protocol

_MODS = ("win32file", "win32pipe", "pywintypes", "winerror", "win32api", "win32security")


@pytest.fixture
def ipc(monkeypatch):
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


def test_r3n_7_oversized_frame_gets_an_error_frame_then_closes(ipc):
    server, _ = ipc
    conn = _serve(server, [protocol.FrameTooLarge("message too large: 99 bytes"), {"op": "hello"}])
    assert len(conn.sent) == 1 and conn.sent[0]["ok"] is False and "too large" in conn.sent[0]["error"]
    assert conn.closed  # the unread payload makes the stream unusable -> close after the error


def test_r3n_7_invalid_json_gets_an_error_frame_and_the_connection_survives(ipc):
    server, _ = ipc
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


def test_max_request_bytes_is_what_the_server_connection_enforces(ipc):
    server, _ = ipc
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


def test_cli_sends_an_absolute_path(ipc, monkeypatch, tmp_path):
    _, cli = ipc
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
