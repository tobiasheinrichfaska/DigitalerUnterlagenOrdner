# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit round 3 regressions (concurrency / lifecycle): R3-C1 prefetch generation check,
R3-C2 reopen/close frees per-document runtime state, R3-C3 _vcache pins, R3-C4 version
hashing outside the lock, R3-C5..C8 IPC server hardening (win32 modules stubbed, so these
run on every platform), R3-C9 render-service history pruning."""
import os
import sys
import threading
import types
import zlib

import pytest

import core.api as api_mod
from core.api import CoreApi
from core.bridge import save_belegtool
from core.model import Document, Node
from core.session import DocumentSession
from helpers import create_valid_pdf


def _leaf(tag, extra=b""):
    return Node(name="d" + tag, is_folder=False, pdf_length=1,
                original_data=create_valid_pdf(pages=1) + b"\n%" + tag.encode() * 10 + extra)


def _doc(tag):
    n = _leaf(tag)
    return Document(Node(name="root" + tag, is_folder=True, children=(n,))), n


# --- R3-C2 -------------------------------------------------------------------
def test_r3_c2_reopen_in_same_session_frees_old_document_state(tmp_path):
    api = CoreApi()
    eng = api._engine
    docA, nA = _doc("A")
    docB, _nB = _doc("B")
    pB = str(tmp_path / "B.belegtool")
    save_belegtool(docB, pB)
    sid = "s"
    api._sessions[sid] = DocumentSession(docA, engine=eng)
    eng.seed_variants(nA.original_data, {150: {"jpg": b"v" * 1000}})
    api._pcount[(nA.id, 1)] = 1
    api._cancel_token(nA.id)
    api.open(sid, pB)
    api.close_session(sid)
    assert len(eng._persisted) == 0
    assert not api._pcount
    assert not api._cancel_tokens


def test_r3_c2_close_after_delete_frees_state_of_nodes_only_in_history():
    api = CoreApi()
    eng = api._engine
    docC, nC = _doc("C")
    sid = "t"
    api._sessions[sid] = DocumentSession(docC, engine=eng)
    eng.seed_variants(nC.original_data, {150: {"jpg": b"v" * 1000}})
    api._pcount[(nC.id, 1)] = 1
    api._cancel_token(nC.id)
    assert api.dispatch(sid, {"type": "Delete", "node_id": nC.id})["ok"]
    api.close_session(sid)
    assert len(eng._persisted) == 0
    assert not api._pcount
    assert not api._cancel_tokens


def test_r3_c2_reopen_keeps_state_shared_with_live_session(tmp_path):
    api = CoreApi()
    eng = api._engine
    docA, nA = _doc("A")
    docB, _ = _doc("B")
    pB = str(tmp_path / "B.belegtool")
    save_belegtool(docB, pB)
    api._sessions["s1"] = DocumentSession(docA, engine=eng)
    api._sessions["s2"] = DocumentSession(docA, engine=eng)  # same document open twice
    eng.seed_variants(nA.original_data, {150: {"jpg": b"v" * 1000}})
    api._pcount[(nA.id, 1)] = 1
    api.open("s1", pB)
    assert len(eng._persisted) == 1 and (nA.id, 1) in api._pcount  # s2 still uses it


# --- R3-C3 -------------------------------------------------------------------
def test_r3_c3_close_session_releases_vcache_bytes():
    api = CoreApi()
    doc, n = _doc("V")
    api._sessions["s"] = DocumentSession(doc, engine=api._engine)
    api._version_of(n.original_data)
    assert any(e[0] is n.original_data for e in api._vcache.values())
    api.close_session("s")
    assert not any(e[0] is n.original_data for e in api._vcache.values())


# --- R3-C4 -------------------------------------------------------------------
def test_r3_c4_render_window_hashes_the_bytes_once(monkeypatch):
    api = CoreApi()
    doc, n = _doc("W")
    api._sessions["s"] = DocumentSession(doc, engine=api._engine)
    api._renderer()._render_page = lambda d, p, dpi: b"png"
    data = n.original_data
    real = zlib.crc32
    seen = []

    def counting(d, *a):
        if d is data:
            seen.append(threading.current_thread().name)
        return real(d, *a)

    monkeypatch.setattr(api_mod.zlib, "crc32", counting)
    api.render_window("s", n.id, 0, 1, 100)
    api.render_window("s", n.id, 0, 1, 100)
    api._renderer()._exec().submit(lambda: None).result(timeout=10)  # drain the prefetch
    assert len(seen) == 1, seen


# --- R3-C1 -------------------------------------------------------------------
def test_r3_c1_stale_prefetch_jobs_do_not_rebuild(monkeypatch):
    N = 70  # > _vcache LRU size (64): a stale job that builds anyway thrashes it
    base = create_valid_pdf(pages=1)
    leaves = [Node(name=f"d{i}", is_folder=False, pdf_length=1,
                   original_data=base + b"\n%" + str(i).encode() + b"x" * 64) for i in range(N)]
    api = CoreApi()
    api._sessions["s"] = DocumentSession(
        Document(Node(name="r", is_folder=True, children=tuple(leaves))), engine=api._engine)
    svc = api._renderer()
    svc._render_page = lambda d, p, dpi: b"png"
    ids = {id(n.original_data) for n in leaves}
    real = zlib.crc32
    calls = [0]

    def counting(d, *a):
        if id(d) in ids:
            calls[0] += 1
        return real(d, *a)

    monkeypatch.setattr(api_mod.zlib, "crc32", counting)
    gate = threading.Event()
    ex = svc._exec()
    ex.submit(gate.wait)  # block the single seed worker so the jobs pile up
    for k in range(30):  # 30 scroll events, each one supersedes the previous prefetch
        api._seed_around("s", leaves[0].id, 0, 100)
        svc.note_access(leaves[0].id, k)
    api._seed_around("s", leaves[0].id, 0, 100)  # the one current job
    gate.set()
    ex.submit(lambda: None).result(timeout=60)
    assert calls[0] <= 2 * N, calls[0]


# --- R3-C9 -------------------------------------------------------------------
def test_r3_c9_prune_drops_access_history_of_gone_nodes():
    from services.render_service import RenderService
    svc = RenderService(lambda d, p, dpi: b"png", cpu_load=lambda: 0.0)
    svc.note_access("gone", 1)
    svc.note_access("live", 1)
    svc.prune({"live"})
    assert "gone" not in svc._hist and "live" in svc._hist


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
