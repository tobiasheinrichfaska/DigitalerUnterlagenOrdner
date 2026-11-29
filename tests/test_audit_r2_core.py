# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit round 2 regressions (core): R2-01 tag-view window unbound from its temp file,
R2-08 organizer close vs. open PDF-Tool windows, R2-C1 no-gain verdict only at the reference
DPI, R2-C2 compress with a method that yields nothing is an error."""
import os

import pytest

from core.api import CoreApi
from core.bridge import save_belegtool
from core.model import Document, Node
from core.session import DocumentSession
from helpers import create_valid_pdf


def _api(children):
    api = CoreApi()
    sid = api.open()["session"]
    doc = Document(Node(name="root", id="r", is_folder=True, children=tuple(children)))
    api._sessions[sid] = DocumentSession(doc, engine=api._engine)
    return api, sid


def _leaf(i):
    return Node(name=i, id=i, pdf_length=1, original_data=create_valid_pdf(pages=1))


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


def test_r2_08_has_open_pdftool_and_message():
    api, sid = _api([_leaf("L")])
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
        Document(Node(name="root", id="r", is_folder=True, children=(_leaf("L"),))), engine=core._engine)
    core.open_node_in_pdftool(api._session, "L")
    w = _W()
    host._bind_close(w, api)
    assert captured[0]() is False  # user declined → window stays open
    assert w.asked and api._session in core._sessions


def test_r2_c1_no_gain_only_from_reference_dpi(monkeypatch):
    api, sid = _api([_leaf("L")])
    monkeypatch.setattr(api._engine, "compress_methods", lambda data, dpi, cancel=None: {})
    flag = lambda: api._sessions[sid].document.find("L").compression_no_gain
    assert api.compress_options(sid, "L", 300)["options"] == []
    assert not flag()
    # saving after a 300-only evaluation must not bake the verdict either. R2N-1: the
    # monkeypatch above bypasses the engine memo, so record the 300-only evaluation the
    # way the real engine does — otherwise _bake_no_gain is a no-op for another reason.
    data = api._sessions[sid].document.find("L").original_data
    api._engine._mcache[(api._engine._digest(data), 300)] = {}
    assert api._engine.evaluated(data)
    baked = api._bake_no_gain(api._sessions[sid].document)
    assert not baked.find("L").compression_no_gain
    api.compress_options(sid, "L", 150)
    assert flag()


def test_r2_c2_compress_with_unoffered_method_is_an_error():
    api, sid = _api([_leaf("L")])
    r = api.dispatch(sid, {"type": "Compress", "node_id": "L", "dpi": 300, "method": "jpg"})
    assert not r["ok"] and "keine kleinere Fassung" in r["error"]
    assert not api._sessions[sid].can_undo()
