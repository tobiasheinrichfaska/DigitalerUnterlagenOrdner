# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""The PDF-Tool on the core side: it never reduces a structured document to one sheet, its saves reach the owner entry or are
refused with a reason, bindings and page counts are freed on close."""
import base64

import pikepdf
import pytest

from core.api import CoreApi
from core.model import Document, Node
from doc_support import api_with_children, api_with_doc, api_with_named_entry, leaf_with_id, structured_file
from helpers import create_valid_pdf
from pdf_support import first_entry, pages_pdf, pdf_file, without_page


# --- API audit v2 (A-2 ... A-9)
def _tree():
    leaf = Node(name="scan", id="L", pdf_length=1, original_data=create_valid_pdf(pages=1))
    folder = Node(name="F", id="F", is_folder=True, children=(leaf,))
    return Document(Node(name="root", id="r", is_folder=True, children=(folder,)))


# --- A-7 -------------------------------------------------------------------
def test_a7_close_session_cleans_pdftool_bindings_and_tool_sessions():
    api, sid = api_with_doc(_tree())
    pt = api.open_node_in_pdftool(sid, "L")["session"]
    api.close_session(sid)
    assert not api._node_locks and not api._pdftool_bindings
    assert pt not in api._sessions


# --- A-8 -------------------------------------------------------------------
def test_a8_save_node_back_with_missing_target_leaves_tool_bytes_unchanged():
    api, sid = api_with_doc(_tree())
    pt = api.open_node_in_pdftool(sid, "L")["session"]
    before = base64.b64decode(api.get_pdf_bytes(pt)["data_b64"])
    # target vanishes from the owner (bypassing the lock guard)
    api._sessions[sid].dispatch(__import__("core.commands", fromlist=["Delete"]).Delete("L"))
    edited = create_valid_pdf(pages=3)
    r = api.save_node_back(pt, base64.b64encode(edited).decode())
    assert not r["ok"]
    assert base64.b64decode(api.get_pdf_bytes(pt)["data_b64"]) == before


# --- T-4: PDF-Tool save payload validation ---------------------------------
@pytest.mark.parametrize("payload", ["!!!!", "a", "", base64.b64encode(b"garbage").decode()])
def test_t4_save_node_back_rejects_bad_payload_and_changes_nothing(payload):
    api, sid = api_with_doc(_tree())
    pt = api.open_node_in_pdftool(sid, "L")["session"]
    owner_before = api._sessions[sid].document.find("L").original_data
    tool_before = base64.b64decode(api.get_pdf_bytes(pt)["data_b64"])
    r = api.save_node_back(pt, payload)
    assert r["ok"] is False and r["error"]
    assert api._sessions[sid].document.find("L").original_data == owner_before
    assert base64.b64decode(api.get_pdf_bytes(pt)["data_b64"]) == tool_before


def test_t4_save_node_back_valid_payload_updates_bytes_and_pdf_length():
    api, sid = api_with_doc(_tree())
    pt = api.open_node_in_pdftool(sid, "L")["session"]
    edited = create_valid_pdf(pages=3)
    assert api.save_node_back(pt, base64.b64encode(edited).decode())["ok"]
    n = api._sessions[sid].document.find("L")
    assert n.original_data == edited and n.pdf_length == 3


def test_t4_save_pdf_bytes_rejects_garbage_without_disk_write(tmp_path):
    pdf = tmp_path / "x.pdf"
    good = create_valid_pdf(pages=1)
    pdf.write_bytes(good)
    api = CoreApi()
    sid = api.open(path=str(pdf))["session"]
    for payload in (base64.b64encode(b"garbage").decode(), "!!!!"):
        assert api.save_pdf_bytes(sid, payload)["ok"] is False
        assert api.update_pdf_bytes(sid, payload)["ok"] is False
    assert pdf.read_bytes() == good


# --- audit R4
def _b64(pages=1):
    return base64.b64encode(create_valid_pdf(pages=pages)).decode()


# --- PT1 ------------------------------------------------------------------
@pytest.mark.parametrize("name", ["x.pdf", "12345"])
def test_pt1_pdftool_never_reduces_a_structured_document_to_sheet_one(tmp_path, name):
    p = structured_file(tmp_path, name)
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


# --- PT2 ------------------------------------------------------------------
def test_pt2_save_node_back_marks_owner_dirty_and_doc_state_shows_new_bytes():
    api, sid = api_with_children([leaf_with_id("L")])
    assert not api._sessions[sid].dirty
    pt = api.open_node_in_pdftool(sid, "L")["session"]
    assert api.save_node_back(pt, _b64(3))["ok"]
    assert api._sessions[sid].dirty
    st = api.doc_state(sid)
    assert st["ok"] and st["dirty"] and st["tree"]["children"][0]["pdf_length"] == 3


# --- PT5 ------------------------------------------------------------------
@pytest.mark.parametrize("payload", ["", "!!not base64!!", "abc"])
def test_pt5_save_node_back_rejects_invalid_payload(payload):
    api, sid = api_with_children([leaf_with_id("L")])
    pt = api.open_node_in_pdftool(sid, "L")["session"]
    res = api.save_node_back(pt, payload)
    assert not res["ok"]
    assert not api._sessions[sid].dirty


def test_pt5_save_node_back_dispatch_error_is_a_result(monkeypatch):
    from core.commands import CommandError
    api, sid = api_with_children([leaf_with_id("L")])
    pt = api.open_node_in_pdftool(sid, "L")["session"]

    def bad(cmd):
        raise CommandError("kaputt")
    monkeypatch.setattr(api._sessions[sid], "dispatch", bad)
    res = api.save_node_back(pt, _b64(2))
    assert not res["ok"] and "kaputt" in res["error"]


# --- audit round 38
def test_the_pdf_tool_learns_the_name_of_the_entry():
    api, session, leaf = api_with_named_entry()
    tool = api.open_node_in_pdftool(session, leaf.id)["session"]
    assert api.get_pdf_bytes(tool)["name"] == "Rechnung 7"


# --- audit round 47
def test_the_pdf_tool_is_told_to_ask_for_a_name(tmp_path):
    path = pdf_file(tmp_path, without_page(pages_pdf(2), 2))
    api = CoreApi()
    sid = api.open(None, str(path))["session"]
    before = first_entry(api, sid).current_data
    resp = api.save_pdf_bytes(sid, base64.b64encode(pages_pdf(1)).decode())
    assert not resp["ok"] and resp["code"] == "no_path", resp
    assert first_entry(api, sid).current_data == before
    assert api.save_pdf_as(sid, base64.b64encode(pages_pdf(1)).decode(), str(tmp_path / "neu.pdf"))["ok"]


# --- audit R15/R16
def _api_with_doc(n=(3, 5)):
    import base64
    import io
    api = CoreApi()
    r = api.open(None, None)
    sid, rid = r["session"], r["tree"]["id"]
    for k in n:
        b = io.BytesIO()
        pdf = pikepdf.new()
        for _ in range(k):
            pdf.add_blank_page()
        pdf.save(b)
        api.import_bytes(sid, f"a{k}.pdf", base64.b64encode(b.getvalue()).decode(), rid, None)
    return api, sid


def test_r16_close_pdftool_prunes_page_counts():
    # Compare by the PDF-Tool leaf ids, not by the total: the organizer's own background
    # prefetch may legitimately add its node's count at any moment (flaky on CI otherwise).
    api, sid = _api_with_doc((3,))
    nid = api.get_state(sid)["tree"]["children"][0]["id"]
    tool_leaves = set()
    for _ in range(4):
        ps = api.open_node_in_pdftool(sid, nid)["session"]
        leaf = api._sessions[ps].document.root.children[0].id
        tool_leaves.add(leaf)
        api.page_count(ps, leaf)
        api.close_pdftool(ps)
    with api._lock:
        left = {k[0] for k in api._pcount} & tool_leaves
    assert not left, f"page counts of closed PDF-Tool leaves linger: {left}"


# --- mutation audit R20
def test_a20_close_pdftool_frees_its_session_lock():
    from tests.core.test_node_lock import _api_with_leaf
    api, sid = _api_with_leaf()
    pt = api.open_node_in_pdftool(sid, "L")["session"]
    api._slock(pt)                                      # any call on the tool session creates it
    assert pt in api._slocks
    api.close_pdftool(pt)
    assert pt not in api._slocks and pt not in api._sessions
