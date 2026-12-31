# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""R20 mutation audit: DocumentSession / CoreApi branches that survived mutation."""
import os
import sys
sys.path.insert(0, os.path.dirname(__file__))

import pytest

import core.api as capi
from core.api import CoreApi
from core.commands import Rename, SetDatev, command_from_dict
from core.model import Document, Node
from core.session import DocumentSession
from core.bridge import save_belegtool
from helpers import create_valid_pdf


def _doc():
    a = Node(name="a", id="a", original_data=b"DATA-LONG-ENOUGH")
    return Document(Node(name="root", id="root", is_folder=True, children=(a,)))


def _no_gain():
    return command_from_dict({"type": "SetNoGain", "node_ids": ["a"]})


class _Eng:
    def compress(self, b, dpi, method=None):
        return None


def test_t01_mark_saved_sees_through_a_chain_of_silent_facts():
    a = Node(name="a", id="a", original_data=b"DATA-LONG-ENOUGH")
    b = Node(name="b", id="b", original_data=b"OTHER-LONG-ENOUGH")
    s = DocumentSession(Document(Node(name="root", id="root", is_folder=True, children=(a, b))), _Eng())
    snap = s.document
    s.apply_silent(command_from_dict({"type": "SetNoGain", "node_ids": ["a"]}))
    s.apply_silent(command_from_dict({"type": "SetNoGain", "node_ids": ["b"]}))   # two derived hops
    s.mark_saved(snap)
    assert s.dirty is False


@pytest.mark.parametrize("cmd", [SetDatev(None), Rename("root", "X")])
def test_t01b_snapshot_before_a_carrying_silent_fact_is_still_clean(cmd):
    s = DocumentSession(_doc(), _Eng())
    snap = s.document
    s.apply_silent(cmd)                  # e.g. Save-As of a clean DATEV doc: SetDatev(None) after the snapshot
    s.mark_saved(snap)
    assert s.dirty is False


def test_t02_mark_saved_keeps_dirty_when_a_real_edit_happened_in_flight():
    s = DocumentSession(_doc(), _Eng())
    snap = s.document
    s.dispatch(Rename("a", "b"))                       # edit while the write was running
    s.mark_saved(snap)
    assert s.dirty is True


def test_t04_silent_root_rename_survives_undo_and_redo_and_stays_clean():
    s = DocumentSession(_doc(), _Eng())
    s.apply_silent(Rename("root", "Adopted"))
    assert s.dirty is False
    s.dispatch(Rename("a", "b"))
    assert s.undo().root.name == "Adopted"
    assert s.dirty is False
    assert s.redo().root.name == "Adopted"
    s.undo()
    assert s.document.root.name == "Adopted" and s.document.find("a").name == "a"


def test_a01_degraded_session_save_does_not_adopt_the_file_name(tmp_path):
    api = CoreApi()
    sid = api.open()["session"]
    before = api.document_name(sid)
    api._degraded.add(sid)                             # as after a degraded (corrupt) open
    r = api.save(sid, str(tmp_path / "Wiederhergestellt.belegtool"))
    assert r["ok"] and "name" not in r
    assert api.document_name(sid) == before


def test_a02_untitled_save_to_same_stem_reports_no_rename(tmp_path):
    api = CoreApi()
    sid = api.open()["session"]
    name = api.document_name(sid)
    r = api.save(sid, str(tmp_path / f"{name}.belegtool"))
    assert r["ok"] and "name" not in r


def test_a13_boolean_split_pages_is_not_a_threshold(tmp_path):
    """JSON true must not become 'split every 1 page' (bool is an int subclass)."""
    src = Document(Node(name="root", is_folder=True, children=tuple(
        Node(name=f"N{i}", pdf_length=1, original_data=create_valid_pdf(1)) for i in range(4))))
    p = tmp_path / "s.belegtool"
    save_belegtool(src, p)
    api = CoreApi()
    sid = api.open(path=str(p))["session"]
    out = tmp_path / "E.pdf"
    r = api.export(sid, str(out), options={"split_pages": True, "split_level": "top"})
    assert r["ok"] is True and r["paths"] == [str(out)]


def test_a12_export_with_exactly_max_parts_is_allowed(tmp_path, monkeypatch):
    src = Document(Node(name="root", is_folder=True, children=tuple(
        Node(name=f"N{i}", pdf_length=1, original_data=create_valid_pdf(1)) for i in range(6))))
    p = tmp_path / "s.belegtool"
    save_belegtool(src, p)
    api = CoreApi()
    sid = api.open(path=str(p))["session"]
    opts = {"split_pages": 1, "split_level": "top"}
    r0 = api.export(sid, str(tmp_path / "D.pdf"), options=opts)
    n = len(r0["paths"])
    assert r0["ok"] and n >= 2
    monkeypatch.setattr(capi, "MAX_EXPORT_PARTS", n)
    r = api.export(sid, str(tmp_path / "E.pdf"), options={"split_pages": 1, "split_level": "top"})
    assert r["ok"] is True and len(r["paths"]) == n
    monkeypatch.setattr(capi, "MAX_EXPORT_PARTS", n - 1)
    r2 = api.export(sid, str(tmp_path / "F.pdf"), options={"split_pages": 1, "split_level": "top"})
    assert r2["ok"] is False and "Teile" in r2["error"]


class _ClientsSvc:
    def __init__(self, name):
        self.clients = [{"guid": name, "number": "1", "name": name}]
        self.calls = 0

    def list_clients(self):
        self.calls += 1
        return self.clients

    def status(self):
        return {"ok": True, "connected": True}


def test_a17_clients_cache_is_per_service_object():
    """A new service object (reconnect) must never be served the OLD service's Mandanten,
    even within the TTL and without an epoch bump."""
    a, b = _ClientsSvc("A"), _ClientsSvc("B")
    core = CoreApi()
    core._datev_mode = True
    core._datev_service = a
    assert core.datev_clients()["clients"][0]["guid"] == "A"
    core._datev_service = b
    assert core.datev_clients()["clients"][0]["guid"] == "B" and b.calls == 1


def test_a20_close_pdftool_frees_its_session_lock():
    from tests.core.test_node_lock import _api_with_leaf
    api, sid = _api_with_leaf()
    pt = api.open_node_in_pdftool(sid, "L")["session"]
    api._slock(pt)                                      # any call on the tool session creates it
    assert pt in api._slocks
    api.close_pdftool(pt)
    assert pt not in api._slocks and pt not in api._sessions
