# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""PDF-Tool node binding: lock a node while it's edited in the PDF-Tool, block
content changes from the organizer (allow reposition/rename), save edited bytes back
into the node, and break/close the binding. See docs/pdf-tool.md."""

import base64

import fitz

from core.api import CoreApi
from core.commands import SetNodeBytes
from core.model import Document, Node
from core.session import DocumentSession
from core.bridge import save_belegtool
from doc_support import api_with_children, api_with_doc, leaf_with_id
from helpers import create_valid_pdf
import pytest


def _pdf(tag="A"):
    doc = fitz.open()
    doc.new_page(width=200, height=200).insert_text((20, 20), f"pdf-{tag}")
    data = doc.tobytes()
    doc.close()
    return data


def _api_with_leaf():
    leaf = Node(name="scan", id="L", pdf_length=1, original_data=_pdf("A"))
    doc = Document(Node(name="root", id="r", is_folder=True, children=(leaf,)))
    api = CoreApi()
    sid = api.open()["session"]
    api._sessions[sid] = DocumentSession(doc, engine=api._engine)
    return api, sid


def test_open_node_locks_and_serves_bytes():
    api, sid = _api_with_leaf()
    res = api.open_node_in_pdftool(sid, "L")
    assert res["ok"]
    assert api.node_locked(sid, "L")
    b = api.get_pdf_bytes(res["session"])
    assert b["ok"] and base64.b64decode(b["data_b64"]).startswith(b"%PDF")


def test_double_open_is_rejected():
    api, sid = _api_with_leaf()
    api.open_node_in_pdftool(sid, "L")
    res2 = api.open_node_in_pdftool(sid, "L")
    assert not res2["ok"] and res2["code"] == "node_locked"


def test_folder_cannot_be_opened():
    folder = Node(name="f", id="F", is_folder=True, children=())
    doc = Document(Node(name="root", id="r", is_folder=True, children=(folder,)))
    api = CoreApi()
    sid = api.open()["session"]
    api._sessions[sid] = DocumentSession(doc, engine=api._engine)
    assert not api.open_node_in_pdftool(sid, "F")["ok"]


def test_content_change_on_locked_node_is_blocked():
    api, sid = _api_with_leaf()
    api.open_node_in_pdftool(sid, "L")
    r = api.dispatch(sid, {"type": "Rotate", "node_id": "L", "direction": "right"})
    assert not r["ok"] and r["code"] == "node_locked" and r["node_id"] == "L"


def test_reposition_and_rename_allowed_on_locked_node():
    api, sid = _api_with_leaf()
    api.dispatch(sid, {"type": "AddFolder", "parent_id": "r", "name": "F", "new_id": "F"})
    api.open_node_in_pdftool(sid, "L")
    assert api.dispatch(sid, {"type": "Move", "node_id": "L", "new_parent_id": "F"})["ok"]
    assert api.dispatch(sid, {"type": "Rename", "node_id": "L", "name": "neu"})["ok"]
    assert api.dispatch(sid, {"type": "SetStatus", "node_id": "L", "status": "erfasst"})["ok"]


def test_save_node_back_writes_bytes_and_dirties_owner():
    api, sid = _api_with_leaf()
    pt = api.open_node_in_pdftool(sid, "L")["session"]
    # simulate an edit in the pdf-tool session (e.g. a filled form)
    edited = _pdf("EDITED")
    pt_leaf = next(n for n in api._sessions[pt].document.root.iter() if not n.is_folder)
    api._sessions[pt].dispatch(SetNodeBytes(pt_leaf.id, edited))

    res = api.save_node_back(pt)
    assert res["ok"]
    owner_leaf = api._sessions[sid].document.find("L")
    assert owner_leaf.original_data == edited        # new bytes landed in the node
    assert owner_leaf.is_compressed is False         # compression reset (new source)
    assert api._sessions[sid].dirty                  # organizer marked unsaved


def test_save_node_back_accepts_edited_bytes_from_pdfjs():
    # PDF.js saveDocument() output arrives as base64 over the bridge; save_node_back
    # writes exactly those bytes (no need to pre-dispatch into the tool session).
    api, sid = _api_with_leaf()
    pt = api.open_node_in_pdftool(sid, "L")["session"]
    edited = _pdf("FREETEXT")
    res = api.save_node_back(pt, base64.b64encode(edited).decode())
    assert res["ok"]
    assert api._sessions[sid].document.find("L").original_data == edited
    assert api._sessions[sid].dirty


def test_self_authored_text_survives_save_and_reopen():
    # The cross-session promise: text the user adds in the PDF-Tool (a FreeText
    # annotation, as PDF.js saveDocument() writes it) is still there — and still a
    # FreeText object, i.e. re-editable — when the node is reopened in a later session.
    api, sid = _api_with_leaf()
    pt = api.open_node_in_pdftool(sid, "L")["session"]

    served = base64.b64decode(api.get_pdf_bytes(pt)["data_b64"])
    doc = fitz.open(stream=served, filetype="pdf")
    doc[0].add_freetext_annot(fitz.Rect(20, 60, 180, 90), "Meine Notiz")
    edited = doc.tobytes()
    doc.close()

    assert api.save_node_back(pt, base64.b64encode(edited).decode())["ok"]
    api.close_pdftool(pt)

    pt2 = api.open_node_in_pdftool(sid, "L")["session"]   # reopen the SAME node, fresh session
    reopened = base64.b64decode(api.get_pdf_bytes(pt2)["data_b64"])
    doc2 = fitz.open(stream=reopened, filetype="pdf")
    kinds = [a.type[1] for a in doc2[0].annots()]
    doc2.close()
    assert "FreeText" in kinds   # the self-authored text persisted and is still an editable object


def test_break_binding_unblocks_the_organizer_op():
    api, sid = _api_with_leaf()
    api.open_node_in_pdftool(sid, "L")
    assert not api.dispatch(sid, {"type": "Rotate", "node_id": "L", "direction": "right"})["ok"]
    api.break_node_binding(sid, "L")
    assert not api.node_locked(sid, "L")
    assert api.dispatch(sid, {"type": "Rotate", "node_id": "L", "direction": "right"})["ok"]


def test_close_pdftool_releases_lock_and_frees_session():
    api, sid = _api_with_leaf()
    pt = api.open_node_in_pdftool(sid, "L")["session"]
    api.close_pdftool(pt)
    assert not api.node_locked(sid, "L")
    assert pt not in api._sessions


# --- API audit v2 (A-2 ... A-9)
def _tree():
    leaf = Node(name="scan", id="L", pdf_length=1, original_data=create_valid_pdf(pages=1))
    folder = Node(name="F", id="F", is_folder=True, children=(leaf,))
    return Document(Node(name="root", id="r", is_folder=True, children=(folder,)))


# --- A-2 -------------------------------------------------------------------
def test_a2_deleting_ancestor_folder_of_locked_node_is_blocked():
    api, sid = api_with_doc(_tree())
    assert api.open_node_in_pdftool(sid, "L")["ok"]
    r = api.dispatch(sid, {"type": "Delete", "node_id": "F"})
    assert not r["ok"] and r["code"] == "node_locked"


def test_a2_undo_redo_refused_while_a_node_is_locked():
    api, sid = api_with_doc(_tree())
    assert api.dispatch(sid, {"type": "Rename", "node_id": "L", "name": "x"})["ok"]
    assert api.open_node_in_pdftool(sid, "L")["ok"]
    for op in (api.undo, api.redo):
        r = op(sid)
        assert not r["ok"] and r["code"] == "node_locked"


# --- audit R1
def test_c2_deleting_a_folder_above_a_locked_leaf_is_blocked():
    folder = Node(name="F", id="F", is_folder=True, children=(leaf_with_id("L"),))
    api, sid = api_with_children([folder])
    assert api.open_node_in_pdftool(sid, "L")["ok"]
    r = api.dispatch(sid, {"type": "Delete", "node_id": "F"})
    assert not r["ok"] and r["code"] == "node_locked"


def test_c6_reopen_drops_locks_and_bindings_of_vanished_nodes(tmp_path):
    path = tmp_path / "s.belegtool"
    save_belegtool(Document(Node(name="x", id="rx", is_folder=True, children=(leaf_with_id("keep"),))), path)
    api, sid = api_with_children([leaf_with_id("gone")])
    pt = api.open_node_in_pdftool(sid, "gone")["session"]
    assert (sid, "gone") in api._node_locks and pt in api._pdftool_bindings
    assert api.open(session=sid, path=str(path))["ok"]
    assert (sid, "gone") not in api._node_locks
    assert pt not in api._pdftool_bindings  # N-5


# --- audit R4
# --- PT3 ------------------------------------------------------------------
def test_pt3_undo_and_redo_respect_the_pdftool_lock():
    api, sid = api_with_children([leaf_with_id("L")])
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
        Document(Node(name="root", id="r", is_folder=True, children=(leaf_with_id("L"),))), engine=core._engine)

    def boom(*a, **k):
        raise RuntimeError("no window")
    monkeypatch.setattr(host, "_open_window", boom)
    assert not api.open_node_in_pdftool(sid, "L")["ok"]
    assert not core.node_locked(sid, "L") and not core.has_open_pdftool(sid)
