# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""The link between a document and its DATEV origin: when saving keeps it, when it is dropped, which ids are valid."""
import pytest
from datev.writeback import valid_provenance

from core.api import CoreApi
from core.bridge import save_belegtool
from core.commands import Rename, SetDatev
from core.model import Document, Node
from core.session import DocumentSession
from doc_support import api_with_children, api_with_named_entry, leaf_with_id
from pdf_support import repaired_copy
from test_datev_coreapi import _pdf


# --- audit round 38
def _filed(api, session, tmp_path):
    api._datev_set_provenance(session, {"doc_guid": "g", "file_id": 1})
    api._datev_created_unlinked[session] = 1
    assert api.save(session, str(tmp_path / "neu.belegtool"))["ok"]
    return api._datev_provenance(session), session in api._datev_created_unlinked


def test_the_first_save_keeps_the_datev_link(tmp_path):
    # filed before it was ever saved: this save writes the filed document, it is no copy
    api, session, _leaf = api_with_named_entry()
    link, blocked = _filed(api, session, tmp_path)
    assert link["doc_guid"] == "g" and blocked
    reopened = CoreApi()
    assert reopened._datev_provenance(reopened.open(None, str(tmp_path / "neu.belegtool"))["session"])


def test_saving_a_view_or_a_rescued_file_still_drops_the_link(tmp_path):
    for mark in (lambda a, s: a._view_dirs.update({s: str(tmp_path)}), lambda a, s: a._degraded.add(s)):
        api, session, _leaf = api_with_named_entry()
        mark(api, session)
        assert _filed(api, session, tmp_path) == (None, False)


# --- audit round 49
def test_a_view_in_a_new_window_has_no_datev_link(tmp_path):
    leaves = [Node(name=n, original_data=_pdf(1), pdf_length=1) for n in ("a", "b")]
    root = Node(name="root", is_folder=True, children=tuple(leaves), datev={"doc_guid": "g", "file_id": "1"})
    source = tmp_path / "m.belegtool"
    save_belegtool(Document(root), str(source))
    api = CoreApi()
    sid = api.open(None, str(source))["session"]
    document = api.session_token(sid).document
    assert document.root.datev
    view = api.materialize_subset(sid, [document.root.children[0].id], "Tag")
    opened = api.open(None, view["path"])
    assert not api.session_token(opened["session"]).document.root.datev


# --- mutation audit x3
# MU-13  core/api.py:928/930/932  Save-As detection when a file lock is held (lock.path vs. bound path)
def _datev_api(tmp_path, monkeypatch, bound, lock_path):
    from core.api import CoreApi
    from core.commands import SetDatev
    from core.model import Document, Node
    from core.session import DocumentSession
    from infra import file_lock
    api = CoreApi()
    sid = api.open()["session"]
    leaf = Node(name="n", id="L", pdf_length=0, original_data=b"x")
    doc = Document(Node(name="root", id="r", is_folder=True, children=(leaf,)))
    s = DocumentSession(doc, engine=api._engine)
    s.apply_silent(SetDatev({"doc_guid": "g", "file_id": 1}))
    api._sessions[sid] = s
    if bound is not None:
        api._paths[sid] = bound

    class _Lock:
        path = lock_path

        def release(self):
            pass

    api._locks[sid] = _Lock()
    seen = []
    monkeypatch.setattr(file_lock, "write_through_lock", lambda lk, p, data: seen.append(p))
    monkeypatch.setattr(api, "_save_through_lock", lambda lk, p, d, a: seen.append((p, d.root.datev)))
    return api, sid, seen


def test_save_onto_the_locked_file_keeps_datev_provenance(tmp_path, monkeypatch):
    target = str(tmp_path / "a.belegtool")
    # degraded/unbound session: _paths is None, only the lock knows the file
    api, sid, seen = _datev_api(tmp_path, monkeypatch, bound=None, lock_path=target)
    assert api.save(sid, target)["ok"]
    # written through the lock, in place, WITH the provenance in the saved bytes
    assert seen == [(target, {"doc_guid": "g", "file_id": 1})]
    assert api._sessions[sid].document.root.datev == {"doc_guid": "g", "file_id": 1}


def test_save_to_a_different_file_drops_datev_provenance(tmp_path, monkeypatch):
    locked = str(tmp_path / "a.belegtool")
    other = str(tmp_path / "b.belegtool")
    api, sid, seen = _datev_api(tmp_path, monkeypatch, bound=locked, lock_path=locked)
    monkeypatch.setattr("core.bridge.save_belegtool", lambda doc, p: seen.append(("save", p, doc.root.datev)))
    monkeypatch.setattr("services.variant_store.embed_variants", lambda *a, **k: None)
    assert api.save(sid, other)["ok"]
    # not written through the old lock; the file written to disk carries NO provenance
    assert seen == [("save", other, None)]
    assert api._sessions[sid].document.root.datev is None      # Save As breaks the DATEV link


# --- audit R1
def test_n4_save_to_same_file_with_different_spelling_keeps_datev_link(tmp_path):
    path = tmp_path / "s.belegtool"
    api, sid = api_with_children([leaf_with_id("a")])
    assert api.save(sid, str(path))["ok"]
    from core.commands import SetDatev
    api._sessions[sid].apply_silent(SetDatev({"doc_guid": "g"}))
    api._datev_baseline[sid] = {"x": 1}
    (tmp_path / "sub").mkdir()
    other = str(tmp_path / "sub" / ".." / "s.belegtool")
    assert api.save(sid, other)["ok"]
    assert api._sessions[sid].document.root.datev == {"doc_guid": "g"}
    assert sid in api._datev_baseline
    assert api.save(sid, str(tmp_path / "t.belegtool"))["ok"]  # real Save As still breaks it
    assert api._sessions[sid].document.root.datev is None


# --- mutation audit x3
GUID = "12345678-1234-1234-1234-123456789abc"


def prov(**kw):
    base = {"doc_guid": GUID, "file_id": 7, "structure_item_id": 9085416}
    base.update(kw)
    return base


@pytest.mark.parametrize("sid", [9085416, "9085416", None])
def test_valid_structure_item_id_forms_are_accepted(sid):
    assert valid_provenance(prov(structure_item_id=sid)) is True


@pytest.mark.parametrize("sid", ["abc", "12a", "", "1.5", True, False, 1.5, [], {}, "-3"])
def test_crafted_structure_item_id_is_rejected(sid):
    assert valid_provenance(prov(structure_item_id=sid)) is False


@pytest.mark.parametrize("p", [
    prov(doc_guid="not-a-guid"),
    prov(doc_guid=""),
    prov(file_id=True),
    prov(file_id="7"),
    prov(file_id=None),
    {}, None,
])
def test_other_malformed_provenance_is_strictly_false(p):
    assert valid_provenance(p) is False


# --- audit 2026-12-13
PROV = {"doc_guid": "g", "file_id": 1}


# --- 1: silent facts on a repaired copy (no saved snapshot yet) ----------------
@pytest.mark.parametrize("command", ["datev", "rename"])
def test_silent_command_works_while_nothing_was_saved_yet(command):
    session = DocumentSession(Document.empty("Dokument 1"))
    session.mark_unsaved()
    cmd = SetDatev(dict(PROV)) if command == "datev" else Rename(session.document.root.id, "Neu")
    session.apply_silent(cmd)
    assert session.dirty


def test_provenance_can_be_set_on_a_repaired_copy(tmp_path):
    api, sid, _path, _ = repaired_copy(tmp_path)
    api._datev_set_provenance(sid, dict(PROV))
    assert api._datev_provenance(sid) == PROV


def test_saving_a_repaired_datev_linked_copy(tmp_path):
    api, sid, _path, _ = repaired_copy(tmp_path)
    api._datev_set_provenance(sid, dict(PROV))
    res = api.save(sid, str(tmp_path / "rettung.belegtool"))
    assert res["ok"] is True


# --- audit z4 (WP)
@pytest.mark.parametrize("stem", ["²", "٣٤٥", "１２３", "①"])
def test_open_tolerates_non_ascii_digit_checkout_names(tmp_path, stem):
    guid = "0a0a0a02-1111-2222-3333-444444444444"
    d = tmp_path / guid
    d.mkdir()
    # any readable file will do; the name decides the checkout routing
    from tests.datev.test_datev_coreapi import _pdf
    f = d / f"{stem}.pdf"
    f.write_bytes(_pdf(1))
    api = CoreApi()
    api._datev_mode = True
    r = api.open(path=str(f))
    assert r.get("ok") is not False
