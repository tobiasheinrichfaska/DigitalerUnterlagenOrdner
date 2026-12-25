# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit round 4 regressions (PDF-Tool): R4-PT1 a multi-sheet/structured document is never
reduced to its first sheet by a PDF-Tool save (+ host routing), R4-PT2 the organizer learns of a
save-back, R4-PT3 undo/redo respect the PDF-Tool lock, R4-PT4 a failed window open releases the
lock, R4-PT5 invalid base64 / failing dispatch is an error, not ok:True."""
import base64

import pytest

from core.api import CoreApi
from core.bridge import save_belegtool
from core.model import Document, Node
from core.session import DocumentSession
from helpers import create_valid_pdf


def _b64(pages=1):
    return base64.b64encode(create_valid_pdf(pages=pages)).decode()


def _leaf(i, pages=1):
    return Node(name=i, id=i, pdf_length=pages, original_data=create_valid_pdf(pages=pages))


def _api(children):
    api = CoreApi()
    sid = api.open()["session"]
    doc = Document(Node(name="root", id="r", is_folder=True, children=tuple(children)))
    api._sessions[sid] = DocumentSession(doc, engine=api._engine)
    return api, sid


def _structured(tmp_path, name):
    doc = Document(Node(name="root", id="r", is_folder=True, children=(_leaf("a"), _leaf("b", 2))))
    p = tmp_path / name
    save_belegtool(doc, p)
    return p


# --- PT1 ------------------------------------------------------------------
@pytest.mark.parametrize("name", ["x.pdf", "12345"])
def test_pt1_pdftool_never_reduces_a_structured_document_to_sheet_one(tmp_path, name):
    p = _structured(tmp_path, name)
    before = p.read_bytes()
    api = CoreApi()
    sid = api.open(path=str(p))["session"]
    g = api.get_pdf_bytes(sid)
    assert not g["ok"] and "Organizer" in g["error"]
    for fn in (api.save_pdf_bytes, api.update_pdf_bytes):
        res = fn(sid, _b64())
        assert not res["ok"] and "Organizer" in res["error"]
    assert p.read_bytes() == before  # file untouched


def test_pt1_single_pdf_still_works(tmp_path):
    p = tmp_path / "ok.pdf"
    p.write_bytes(create_valid_pdf(pages=1))  # more pages open without a path: the save asks for a name
    before = p.read_bytes()
    api = CoreApi()
    sid = api.open(path=str(p))["session"]
    assert api.get_pdf_bytes(sid)["ok"]
    assert api.confirm_overwrite(sid, str(p))  # a plain PDF is only replaced after the user's consent
    assert api.save_pdf_bytes(sid, _b64(3))["ok"]
    assert p.read_bytes() != before  # it really reached the file


def test_pt1_host_routes_a_structured_pdf_to_the_organizer(tmp_path):
    pytest.importorskip("webview")
    import host
    p = _structured(tmp_path, "x.pdf")
    assert host._startup_target_from_argv(["host.py", str(p)])["kind"] == "belegtool"
    q = tmp_path / "plain.pdf"
    q.write_bytes(create_valid_pdf(pages=1))  # multi-page plain PDFs: test_open_multipage_pdf.py
    assert host._startup_target_from_argv(["host.py", str(q)])["kind"] == "pdf"


# --- PT2 ------------------------------------------------------------------
def test_pt2_save_node_back_marks_owner_dirty_and_doc_state_shows_new_bytes():
    api, sid = _api([_leaf("L")])
    assert not api._sessions[sid].dirty
    pt = api.open_node_in_pdftool(sid, "L")["session"]
    assert api.save_node_back(pt, _b64(3))["ok"]
    assert api._sessions[sid].dirty
    st = api.doc_state(sid)
    assert st["ok"] and st["dirty"] and st["tree"]["children"][0]["pdf_length"] == 3


def test_pt2_host_tells_the_owner_window_to_refresh(monkeypatch):
    pytest.importorskip("webview")
    import host
    core = CoreApi()
    owner = host.HostApi(core, uid="w-owner")
    owner._session, _ = (lambda r: (r["session"], r))(owner.open())
    core._sessions[owner._session] = DocumentSession(
        Document(Node(name="root", id="r", is_folder=True, children=(_leaf("L"),))), engine=core._engine)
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


# --- PT3 ------------------------------------------------------------------
def test_pt3_undo_and_redo_respect_the_pdftool_lock():
    api, sid = _api([_leaf("L")])
    assert api.dispatch(sid, {"type": "Rotate", "node_id": "L", "direction": "right"})["ok"]
    pt = api.open_node_in_pdftool(sid, "L")["session"]
    r = api.undo(sid)
    assert not r["ok"] and r["code"] == "node_locked"
    api.close_pdftool(pt)
    assert api.undo(sid)["ok"]
    api.open_node_in_pdftool(sid, "L")
    r = api.redo(sid)
    assert not r["ok"] and r["code"] == "node_locked"


# --- PT4 ------------------------------------------------------------------
def test_pt4_failed_window_open_releases_the_lock(monkeypatch):
    pytest.importorskip("webview")
    import host
    core = CoreApi()
    api = host.HostApi(core)
    sid = api.open()["session"]
    core._sessions[sid] = DocumentSession(
        Document(Node(name="root", id="r", is_folder=True, children=(_leaf("L"),))), engine=core._engine)

    def boom(*a, **k):
        raise RuntimeError("no window")
    monkeypatch.setattr(host, "_open_window", boom)
    assert not api.open_node_in_pdftool(sid, "L")["ok"]
    assert not core.node_locked(sid, "L") and not core.has_open_pdftool(sid)


# --- PT5 ------------------------------------------------------------------
@pytest.mark.parametrize("payload", ["", "!!not base64!!", "abc"])
def test_pt5_save_node_back_rejects_invalid_payload(payload):
    api, sid = _api([_leaf("L")])
    pt = api.open_node_in_pdftool(sid, "L")["session"]
    res = api.save_node_back(pt, payload)
    assert not res["ok"]
    assert not api._sessions[sid].dirty


def test_pt5_save_node_back_dispatch_error_is_a_result(monkeypatch):
    from core.commands import CommandError
    api, sid = _api([_leaf("L")])
    pt = api.open_node_in_pdftool(sid, "L")["session"]

    def bad(cmd):
        raise CommandError("kaputt")
    monkeypatch.setattr(api._sessions[sid], "dispatch", bad)
    res = api.save_node_back(pt, _b64(2))
    assert not res["ok"] and "kaputt" in res["error"]
