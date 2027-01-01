# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""PDF-Tool audit x4: PT-2 (dirty close guard), PT-4 (unedited save is a no-op),
PT-5 (organizer close vs. its open tool windows)."""

import host
from core.api import CoreApi
from core.model import Document, Node
from core.session import DocumentSession
from helpers import create_valid_pdf
from doc_support import api_with_children, leaf_with_id
import pytest


class _Closing:
    def __init__(self):
        self.fns = []

    def __iadd__(self, fn):
        self.fns.append(fn)
        return self


class _W:
    def __init__(self, uid, answer=True):
        self.uid = uid
        self.answer = answer
        self.asked = []
        self.destroyed = False
        self.events = type("E", (), {"closing": _Closing()})()

    def create_confirmation_dialog(self, title, msg):
        self.asked.append(msg)
        return self.answer

    def destroy(self):
        self.destroyed = True


def _api_with_node():
    api = CoreApi()
    sid = api.open()["session"]
    leaf = Node(name="scan", id="L", pdf_length=1, is_compressed=True,
                original_data=create_valid_pdf(pages=1))
    api._sessions[sid] = DocumentSession(
        Document(Node(name="root", id="r", is_folder=True, children=(leaf,))), engine=api._engine)
    return api, sid


def test_pt4_unedited_save_back_does_not_replace_the_source():
    api, sid = _api_with_node()
    pt = api.open_node_in_pdftool(sid, "L")["session"]
    data = api.get_pdf_bytes(pt)["data_b64"]
    res = api.save_node_back(pt, data)
    assert res["ok"]
    node = api._sessions[sid].document.find("L")
    assert node.is_compressed is True, "identical bytes must not issue SetNodeBytes"
    assert not api._sessions[sid].can_undo()


def _bind(core, win, api):
    host._bind_close(win, api)
    return win.events.closing.fns[0]


def test_pt2_dirty_tool_window_asks_before_close_and_clean_does_not():
    core = CoreApi()
    api = host.HostApi(core)
    w = _W("t1", answer=False)
    close = _bind(core, w, api)
    assert close() is True and not w.asked          # clean → no prompt
    api.set_dirty(True)
    assert close() is False and w.asked              # dirty + "Nein" → stays open
    w.answer = True
    assert close() is True


def _owner_and_tool(core):
    owner = host.HostApi(core)
    owner._session = owner.open()["session"]
    leaf = Node(name="scan", id="L", pdf_length=1, original_data=create_valid_pdf(pages=1))
    core._sessions[owner._session] = DocumentSession(
        Document(Node(name="root", id="r", is_folder=True, children=(leaf,))), engine=core._engine)
    pt = core.open_node_in_pdftool(owner._session, "L")["session"]
    tool = host.HostApi(core)
    tool._pdftool_session = pt
    return owner, tool, pt


def test_closing_the_tool_window_frees_the_entry():  # audit round 78: no test noticed when it stayed locked
    core = CoreApi()
    owner, tool, _pt = _owner_and_tool(core)
    delete = {"type": "Delete", "node_id": "L"}
    assert core.dispatch(owner._session, delete)["code"] == "node_locked"
    assert _bind(core, _W("t"), tool)() is True
    assert core.dispatch(owner._session, delete)["ok"]


def test_pt5_organizer_close_asks_when_a_tool_window_is_dirty(monkeypatch):
    core = CoreApi()
    owner, tool, pt = _owner_and_tool(core)
    ow, tw = _W("o"), _W("t")
    monkeypatch.setattr(host.webview, "windows", [ow, tw], raising=False)
    close_o = _bind(core, ow, owner)
    _bind(core, tw, tool)
    tool.set_dirty(True)
    ow.answer = False
    assert close_o() is False                        # user declines → everything stays
    assert pt in core._pdftool_bindings and not tw.destroyed
    ow.answer = True
    assert close_o() is True
    assert pt not in core._pdftool_bindings and tw.destroyed


def test_pt5_organizer_close_closes_clean_tool_windows_silently(monkeypatch):
    core = CoreApi()
    owner, tool, pt = _owner_and_tool(core)
    ow, tw = _W("o"), _W("t")
    monkeypatch.setattr(host.webview, "windows", [ow, tw], raising=False)
    close_o = _bind(core, ow, owner)
    _bind(core, tw, tool)
    assert close_o() is True and not ow.asked
    assert pt not in core._pdftool_bindings and tw.destroyed


# --- audit R2
def test_r2_08_has_open_pdftool_and_message():
    api, sid = api_with_children([leaf_with_id("L")])
    assert not api.has_open_pdftool(sid)
    pt = api.open_node_in_pdftool(sid, "L")["session"]
    assert api.has_open_pdftool(sid)
    api.close_session(sid)
    r = api.save_node_back(pt)
    assert not r["ok"] and "als Datei speichern" in r["error"]


def test_r2_08_close_guard_asks_when_pdftool_open():
    pytest.importorskip("webview")  # host imports pywebview (absent on headless CI boxes)
    import host
    captured = []

    class _Closing:
        def __iadd__(self, fn):
            captured.append(fn)
            return self

    class _W:
        uid = "w"
        asked = []

        def __init__(self):
            self.events = type("E", (), {"closing": _Closing()})()

        def create_confirmation_dialog(self, title, msg):
            self.asked.append(title)
            return False

    core = CoreApi()
    api = host.HostApi(core)
    api._session = api.open()["session"]
    core._sessions[api._session] = DocumentSession(
        Document(Node(name="root", id="r", is_folder=True, children=(leaf_with_id("L"),))), engine=core._engine)
    core.open_node_in_pdftool(api._session, "L")
    w = _W()
    host._bind_close(w, api)
    assert captured[0]() is False  # user declined → window stays open
    assert w.asked and api._session in core._sessions


# --- audit R2, follow-up
def test_r2n_4_close_guard_stays_open_when_pdftool_question_breaks():
    pytest.importorskip("webview")
    import host
    captured = []

    class _Closing:
        def __iadd__(self, fn):
            captured.append(fn)
            return self

    class _W:
        uid = "w"

        def __init__(self):
            self.events = type("E", (), {"closing": _Closing()})()

        def create_confirmation_dialog(self, title, msg):
            raise RuntimeError("dialog broke")

    core = CoreApi()
    api = host.HostApi(core)
    api._session = api.open()["session"]
    core._sessions[api._session] = DocumentSession(
        Document(Node(name="root", id="r", is_folder=True, children=(
            Node(name="L", id="L", pdf_length=1, original_data=create_valid_pdf(pages=1)),))),
        engine=core._engine)
    core.open_node_in_pdftool(api._session, "L")
    host._bind_close(_W(), api)
    assert captured[0]() is False  # fail safe: window stays open, binding intact
    assert api._session in core._sessions and core.has_open_pdftool(api._session)
