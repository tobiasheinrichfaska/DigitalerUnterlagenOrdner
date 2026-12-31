# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""HostApi around windows and dialogs with fake windows: nothing leaks when a window or a dialog fails, texts match the buttons."""
import base64
import json
import os
import threading
import time

import pytest

import host
from core.api import CoreApi
from core.bridge import save_belegtool
from core.model import Document, Node
from core.session import DocumentSession
from doc_support import leaf_with_id, structured_file
from helpers import create_valid_pdf


# --- audit aa4 (HA)
class _Ev:
    def __iadd__(self, f):
        return self


class _Win:
    def __init__(self, uid="w1"):
        self.uid = uid
        self.events = type("E", (), {"closing": _Ev(), "loaded": _Ev()})()
        self.file_dialog = lambda *a, **k: None
        self.confirm = lambda *a, **k: True

    def expose(self, *fns):
        pass

    def create_file_dialog(self, *a, **k):
        return self.file_dialog(*a, **k)

    def create_confirmation_dialog(self, *a, **k):
        return self.confirm(*a, **k)


def _belegtool(tmp_path, name="d.belegtool"):
    p = str(tmp_path / name)
    save_belegtool(Document(Node(name="root", is_folder=True, children=(
        Node(name="a", pdf_length=1, original_data=create_valid_pdf(1)),))), p)
    return p


def _api(monkeypatch, win=None):
    win = win or _Win()
    monkeypatch.setattr(host.webview, "windows", [win])
    return host.HostApi(CoreApi(), uid=win.uid), win


def test_second_open_none_replaces_the_session_instead_of_leaking(monkeypatch):  # HA-2
    api, _ = _api(monkeypatch)
    s1 = api.open()["session"]
    s2 = api.open()["session"]
    assert s1 == s2
    assert len(api._core._sessions) == 1


def test_failed_window_creation_releases_the_pdftool_binding(monkeypatch, tmp_path):  # HA-3
    api, _ = _api(monkeypatch)
    core = api._core
    sid = core.open(None, _belegtool(tmp_path))["session"]
    leaf = core.get_state(sid)["tree"]["children"][0]["id"]
    monkeypatch.setattr(host, "_open_window", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    r = api.open_node_in_pdftool(sid, leaf)
    assert r["ok"] is False
    assert not core._node_locks and not core._pdftool_bindings
    monkeypatch.setattr(host, "_open_window", lambda *a, **k: {"ok": True})
    assert api.open_node_in_pdftool(sid, leaf)["ok"] is True  # retry is not node_locked


def test_failed_view_window_removes_the_temp_view_dir(monkeypatch, tmp_path):  # HA-3
    api, _ = _api(monkeypatch)
    core = api._core
    sid = core.open(None, _belegtool(tmp_path))["session"]
    leaf = core.get_state(sid)["tree"]["children"][0]["id"]
    monkeypatch.setattr(host, "_open_window", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    r = api.open_view_in_new_window(sid, [leaf], "v")
    assert r["ok"] is False
    assert not core._pending_view_dirs


def test_open_view_in_new_window_returns_the_node_count(monkeypatch, tmp_path):  # HA-4
    api, _ = _api(monkeypatch)
    core = api._core
    sid = core.open(None, _belegtool(tmp_path))["session"]
    leaf = core.get_state(sid)["tree"]["children"][0]["id"]
    monkeypatch.setattr(host, "_open_window", lambda *a, **k: {"ok": True})
    r = api.open_view_in_new_window(sid, [leaf], "v")
    assert r["ok"] is True and r["count"] == 1


def test_open_file_does_not_create_a_session_when_the_window_vanished(monkeypatch, tmp_path):  # HA-6
    api, win = _api(monkeypatch)
    p = _belegtool(tmp_path)

    def dlg(*a, **k):
        host.webview.windows.clear()  # window closed while the dialog was up
        return (p,)
    win.file_dialog = dlg
    r = api.open_file(None)
    assert r["ok"] is False
    assert not api._core._sessions


@pytest.mark.parametrize("meth", ["open_file", "save_file_as", "export_dialog", "import_dialog"])
def test_file_dialog_exceptions_become_error_dicts(monkeypatch, meth):  # HA-7
    api, win = _api(monkeypatch)
    sid = api._core.open()["session"]

    def boom(*a, **k):
        raise OSError("secret C:\\internal path")
    win.file_dialog = boom
    r = getattr(api, meth)(sid)
    assert r["ok"] is False
    assert "secret" not in r["error"] and "internal" not in r["error"]


def test_confirmation_dialog_exception_becomes_error_dict(monkeypatch):  # HA-7
    api, win = _api(monkeypatch)
    sid = api._core.open()["session"]

    def boom(*a, **k):
        raise OSError("secret")
    win.confirm = boom
    r = api.save_to_datev(sid)
    assert r["ok"] is False and "secret" not in r["error"]


# --- audit R9
class _ConfirmWin:
    def __init__(self):
        self.uid = "w1"
        self.msg = None

    def create_confirmation_dialog(self, title, message):
        self.msg = message
        return False


def test_w7_dialog_text_matches_ok_cancel(monkeypatch):
    core = type("Core", (), {"session_token": lambda self, session: None})()
    api = host.HostApi(core, uid="w1")
    win = _ConfirmWin()
    monkeypatch.setattr(host.webview, "windows", [win])
    api.save_to_datev("s")
    assert "Ja:" not in win.msg and "Nein:" not in win.msg
    assert "OK" in win.msg and "Abbrechen" in win.msg


def test_w8_notify_owner_refresh_does_not_block(monkeypatch):
    release = threading.Event()

    class W:
        def evaluate_js(self, js):
            release.wait(5)

    class A:
        _session = "S"

        def _win(self):
            return W()

    a = A()
    monkeypatch.setattr(host, "_HOST_APIS", [a])
    t0 = time.time()
    host._notify_owner_refresh("S")
    assert time.time() - t0 < 1
    release.set()


# --- audit bb3 (SE), R14
@pytest.fixture(autouse=True)
def _guard_dir(tmp_path, monkeypatch):
    import infra.settings as st
    monkeypatch.setattr(st, "guard_dir", lambda: _mk(tmp_path / "guarddir"))


def _mk(p):
    os.makedirs(p, mode=0o700, exist_ok=True)
    return str(p)


def test_r14_2_dialog_error_is_static_german_with_detail():
    import host
    r = host._dialog_error(OSError("C:\\secret\\path"))
    assert r["ok"] is False
    assert r["error"] == "Dialog konnte nicht geöffnet werden."
    assert r["detail"] == "OSError" and "secret" not in json.dumps(r)


# --- audit R2
def test_r2_01_view_window_is_not_bound_to_its_temp_file(tmp_path):
    src = Document(Node(name="root", is_folder=True, children=(
        Node(name="a", id="a", pdf_length=1, no_compression=True, original_data=create_valid_pdf(1)),)))
    path = tmp_path / "s.belegtool"
    save_belegtool(src, path)
    api = CoreApi()
    sid = api.open(path=str(path))["session"]
    res = api.materialize_subset(sid, ["a"], name="Ansicht")
    new_sid = api.open(path=res["path"])["session"]
    assert api.document_path(new_sid) is None  # Ctrl+S falls back to Speichern-unter
    assert api.document_path(sid) == str(path)
    api.close_session(new_sid)


# --- audit R4
def _b64(pages=1):
    return base64.b64encode(create_valid_pdf(pages=pages)).decode()


def test_pt1_host_routes_a_structured_pdf_to_the_organizer(tmp_path):
    pytest.importorskip("webview")
    import host
    p = structured_file(tmp_path, "x.pdf")
    assert host._startup_target_from_argv(["host.py", str(p)])["kind"] == "belegtool"
    q = tmp_path / "plain.pdf"
    q.write_bytes(create_valid_pdf(pages=1))  # multi-page plain PDFs: test_open_multipage_pdf.py
    assert host._startup_target_from_argv(["host.py", str(q)])["kind"] == "pdf"


def test_pt2_host_tells_the_owner_window_to_refresh(monkeypatch):
    pytest.importorskip("webview")
    import host
    core = CoreApi()
    owner = host.HostApi(core, uid="w-owner")
    owner._session, _ = (lambda r: (r["session"], r))(owner.open())
    core._sessions[owner._session] = DocumentSession(
        Document(Node(name="root", id="r", is_folder=True, children=(leaf_with_id("L"),))), engine=core._engine)
    calls = []

    class _W:
        uid = "w-owner"

        def evaluate_js(self, js):
            calls.append(js)

    monkeypatch.setattr(host.webview, "windows", [_W()])
    pt = core.open_node_in_pdftool(owner._session, "L")["session"]
    tool = host.HostApi(core, uid="w-tool")
    assert tool.save_node_back(pt, _b64(2))["ok"]
    assert calls and "__belegRefresh" in calls[0]
