# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""The window's document is replaced (open/new, same session id) or edited while a DATEV
write-back / filing, an import or a save is still running."""

import os

import fitz
import pytest

import formats.pdf_storage as pdf_storage
import host
from core.api import CoreApi
from core.bridge import save_belegtool
from core.model import Document, Node

GUID = "0a0a0a01-0000-4000-8000-000000000001"
OTHER_GUID = "0b0b0b02-0000-4000-8000-000000000002"
PROV = {"doc_guid": GUID, "file_id": 5, "structure_item_id": 7,
        "correspondence_partner_guid": "client-a", "source_name": "A"}


def _pdf(text):
    d = fitz.open()
    d.new_page(width=595, height=842).insert_text((50, 80), text)
    b = d.tobytes()
    d.close()
    return b


def _belegtool(path, text, datev=None):
    save_belegtool(Document(Node(name="root", is_folder=True, datev=datev, children=(
        Node(name=text, original_data=_pdf(text), pdf_length=1),))), str(path))
    return str(path)


def _checkout(tmp_path, text="B"):
    folder = tmp_path / OTHER_GUID
    folder.mkdir()
    (folder / "99").write_bytes(_pdf(text))
    return str(folder / "99")


class Svc:
    """Fake DatevService; ``during`` maps a method name to what the user does meanwhile."""

    def __init__(self, during=None, verdict=None):
        self.during = dict(during or {})
        self.verdict = verdict or {"ok": True, "verdict": "ok", "new_change_dt": "t1"}
        self.written, self.filed = [], []

    def _meanwhile(self, name):
        action = self.during.pop(name, None)
        if action:
            action()

    def capture_provenance(self, path, data):
        self._meanwhile("capture_provenance")
        if not str(path).startswith("x/"):
            return None, None
        return dict(PROV), {"open_change_dt": "t0", "was_checked_out_at_open": False, "opened_sha256": "h"}

    def writeback(self, prov, baseline, edited, **kw):
        self.written.append(edited)
        self._meanwhile("writeback")
        return dict(self.verdict)

    def list_clients(self):
        self._meanwhile("list_clients")
        return [{"guid": "client-a", "number": "1", "name": "A"}]

    def file_document(self, data, **kw):
        self.filed.append(data)
        self._meanwhile("file_document")
        return {"ok": True, "provenance": dict(PROV)}


def _datev_core(svc):
    core = CoreApi()
    core._datev_mode, core._datev_service = True, svc
    return core


def _open_a(core, tmp_path, datev=PROV, baseline=True):
    sid = core.open(path=_belegtool(tmp_path / "A.belegtool", "A", datev))["session"]
    if baseline:
        core._datev_baseline[sid] = {"open_change_dt": "t0", "opened_sha256": "h",
                                     "was_checked_out_at_open": False}
    return sid


def _assert_untouched(core, sid, path, before):
    with open(path, "rb") as f:
        assert f.read() == before
    assert core._sessions[sid].document.root.datev is None
    assert sid not in core._datev_baseline


# --- 1: DATEV write-back / filing ------------------------------------------------------

@pytest.mark.parametrize("verdict", [
    {"ok": True, "verdict": "ok", "new_change_dt": "t1"},
    {"ok": False, "verdict": "checked_out_self"},
])
@pytest.mark.parametrize("kind", ["belegtool", "plain"])
def test_write_back_never_writes_into_the_document_opened_meanwhile(tmp_path, kind, verdict):
    other = tmp_path / "B.belegtool" if kind == "belegtool" else tmp_path / "B.pdf"
    if kind == "belegtool":
        _belegtool(other, "B")
    else:
        other.write_bytes(_pdf("B"))
    before = other.read_bytes()
    svc = Svc(verdict=verdict)
    core = _datev_core(svc)
    sid = _open_a(core, tmp_path)
    svc.during["writeback"] = lambda: core.open(sid, str(other))
    res = core.datev_save_back(sid)
    _assert_untouched(core, sid, other, before)
    assert res["stale"] is True and not res.get("local_saved")
    assert res["ok"] is verdict["ok"]
    assert "gewechselt" in (res.get("local_error") or res.get("error"))


def test_write_back_keeps_a_checkout_opened_meanwhile(tmp_path):
    other = _checkout(tmp_path)
    before = _pdf_bytes(other)
    svc = Svc()
    core = _datev_core(svc)
    sid = _open_a(core, tmp_path)
    svc.during["writeback"] = lambda: core.open(sid, other)
    core.datev_save_back(sid)
    assert _pdf_bytes(other) == before
    assert (core._datev_baseline.get(sid) or {}).get("open_change_dt") != "t1"


def _pdf_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def test_document_swapped_before_the_upload_sends_nothing(tmp_path):
    # the deferred (non-blocking open) baseline is completed by a slow server read
    other = _belegtool(tmp_path / "B.belegtool", "B", dict(PROV, doc_guid=OTHER_GUID, file_id=42))
    before = _pdf_bytes(other)
    svc = Svc()
    core = _datev_core(svc)
    sid = _open_a(core, tmp_path)
    core._datev_baseline[sid]["pending_server"] = True
    svc.during["capture_provenance"] = lambda: core.open(sid, other)
    res = core.datev_save_back(sid)
    assert res["ok"] is False and res["stale"] is True and svc.written == []
    assert _pdf_bytes(other) == before
    assert core._sessions[sid].document.root.datev["file_id"] == 42  # not A's server ids


@pytest.mark.parametrize("op", ["datev_file", "datev_export"])
def test_document_swapped_before_filing_files_nothing(tmp_path, op):
    other = _belegtool(tmp_path / "B.belegtool", "B")
    svc = Svc()
    core = _datev_core(svc)
    sid = _open_a(core, tmp_path, datev=None, baseline=False)
    svc.during["list_clients"] = lambda: core.open(sid, other)
    res = getattr(core, op)(sid, client_guid="client-a")
    assert res["ok"] is False and res["stale"] is True and svc.filed == []


def test_document_swapped_while_filing_uploads_gets_no_link(tmp_path):
    other = _belegtool(tmp_path / "B.belegtool", "B")
    before = _pdf_bytes(other)
    svc = Svc()
    core = _datev_core(svc)
    sid = _open_a(core, tmp_path, datev=None, baseline=False)
    svc.during["file_document"] = lambda: core.open(sid, other)
    res = core.datev_file(sid, client_guid="client-a")
    assert res["ok"] and res["stale"] and not res["local_saved"]
    _assert_untouched(core, sid, other, before)


def test_document_swapped_while_the_confirm_dialog_is_up_writes_nothing(tmp_path, monkeypatch):
    other = _belegtool(tmp_path / "B.belegtool", "B", PROV)
    svc = Svc()
    core = _datev_core(svc)
    sid = _open_a(core, tmp_path)

    class Win:
        uid = "w1"

        def create_confirmation_dialog(self, *a):
            core.open(sid, other)  # the message box does not block the app window
            return True

    monkeypatch.setattr(host.webview, "windows", [Win()])
    res = host.HostApi(core, uid="w1").save_to_datev(sid)
    assert res["ok"] is False and res["stale"] and svc.written == []


# --- 4: import -------------------------------------------------------------------------

def _files(tmp_path, *names):
    out = []
    for n in names:
        p = tmp_path / n
        p.write_bytes(_pdf(n))
        out.append(str(p))
    return out


def _swap_during_conversion(core, sid, other):
    real, converted = core._import_path, []

    def slow(path, *args):
        nodes = real(path, *args)
        converted.append(path)
        if len(converted) == 1:
            core.open(sid, other)
        return nodes

    core._import_path = slow
    return converted


def test_import_does_not_land_in_the_document_opened_meanwhile(tmp_path):
    other = _belegtool(tmp_path / "B.belegtool", "B")
    core = CoreApi()
    sid = core.open()["session"]
    converted = _swap_during_conversion(core, sid, other)
    res = core.import_paths(sid, _files(tmp_path, "eins.pdf", "zwei.pdf"))
    assert [c.name for c in core._sessions[sid].document.root.children] == ["B"]
    assert core._sessions[sid].dirty is False
    assert len(converted) == 1  # the remaining files are not even converted
    assert res["ok"] is False and res["stale"] is True
    assert "eins.pdf" in res["error"] and "zwei.pdf" in res["error"]


def test_dropped_file_does_not_land_in_the_document_opened_meanwhile(tmp_path):
    import base64
    other = _belegtool(tmp_path / "B.belegtool", "B")
    core = CoreApi()
    sid = core.open()["session"]
    _swap_during_conversion(core, sid, other)
    res = core.import_bytes(sid, "drop.pdf", base64.b64encode(_pdf("drop")).decode())
    assert [c.name for c in core._sessions[sid].document.root.children] == ["B"]
    assert res["stale"] is True and "drop.pdf" in res["error"]


def test_import_dialog_keeps_the_document_it_was_opened_for(tmp_path, monkeypatch):
    other = _belegtool(tmp_path / "B.belegtool", "B")
    picked = _files(tmp_path, "eins.pdf")
    core = CoreApi()
    sid = core.open()["session"]

    class Win:
        uid = "w1"

        def create_file_dialog(self, *a, **k):
            core.open(sid, other)
            return picked

    monkeypatch.setattr(host.webview, "windows", [Win()])
    res = host.HostApi(core, uid="w1").import_dialog(sid)
    assert res["stale"] is True
    assert [c.name for c in core._sessions[sid].document.root.children] == ["B"]


# --- 5: edit during a save -------------------------------------------------------------

def _leaf(core, sid):
    return core._sessions[sid].document.root.children[0].id


def test_save_response_reports_an_edit_made_during_the_write(tmp_path, monkeypatch):
    path = _belegtool(tmp_path / "A.belegtool", "A")
    core = CoreApi()
    sid = core.open(path=path)["session"]
    assert core.save(sid, path)["dirty"] is False
    real = pdf_storage.write_file_atomic

    def slow(target, data):
        real(target, data)
        core.dispatch(sid, {"type": "Rename", "node_id": _leaf(core, sid), "name": "neu"})

    monkeypatch.setattr(pdf_storage, "write_file_atomic", slow)
    assert core.save(sid, path)["dirty"] is True


# --- 6: flat write-back must not claim the tree is saved -------------------------------

@pytest.mark.parametrize("name", ["Neu.belegtool", "root.belegtool"])  # adopted as the document's name / already it
def test_an_edit_while_the_first_save_takes_the_file_name_is_reported(tmp_path, monkeypatch, name):
    """Audit round 77: „dirty“ was read before the wait for a running edit, so the answer called it saved."""
    core = CoreApi()
    opened = core.open(None)
    sid, root = opened["session"], opened["tree"]["id"]
    core.dispatch(sid, {"type": "Rename", "node_id": root, "name": "root"})
    slock, edited = core._slock, []

    def busy(session):  # another thread finishes its edit before the save gets this lock
        if not edited and os.path.exists(tmp_path / name):
            edited.append(1)
            edited.append(core.dispatch(sid, {"type": "AddFolder", "parent_id": root, "name": "neu", "new_id": "n1"}))
        return slock(session)

    monkeypatch.setattr(core, "_slock", busy)
    resp = core.save(sid, str(tmp_path / name))
    assert resp["ok"] and edited[1]["ok"] and edited[1]["dirty"]
    assert resp["dirty"] is True
    assert resp["rev"] > edited[1]["rev"]


def test_every_answer_about_the_saved_state_is_numbered(tmp_path):
    """Audit round 77: without the number the page cannot tell that an edit has overtaken the answer."""
    core = CoreApi()
    opened = core.open(None)
    sid, root = opened["session"], opened["tree"]["id"]
    path = str(tmp_path / "a.belegtool")
    revs = [opened["rev"]]
    for _ in range(2):  # the first save, then an ordinary one
        revs.append(core.dispatch(sid, {"type": "AddFolder", "parent_id": root, "name": "x"})["rev"])
        answer = core.save(sid, path)
        assert answer["dirty"] is False and answer["tree"]["children"][-1]["name"] == "x"
        revs.append(answer["rev"])
    assert revs == sorted(set(revs))


def _flat(core, tmp_path):
    path = _checkout(tmp_path, "flat")
    sid = core.open(path=path)["session"]
    core._datev_set_provenance(sid, dict(PROV))
    core._datev_baseline[sid] = {"open_change_dt": "t0", "opened_sha256": "h",
                                 "was_checked_out_at_open": False}
    return sid, path


@pytest.mark.parametrize("edit", [
    lambda leaf: {"type": "Rename", "node_id": leaf, "name": "MEIN NAME"},
    lambda leaf: {"type": "SetTags", "node_id": leaf, "tags": ["x"]},
    lambda leaf: {"type": "SetStatus", "node_id": leaf, "status": "erfasst"},
])
def test_flat_write_back_keeps_tree_changes_unsaved(tmp_path, edit):
    core = _datev_core(Svc())
    sid, _path = _flat(core, tmp_path)
    assert core.dispatch(sid, edit(_leaf(core, sid)))["ok"]
    res = core.datev_save_back(sid)
    assert res["ok"] and res["local_saved"]
    assert res["dirty"] is True and core._sessions[sid].dirty is True


def test_flat_write_back_of_a_page_edit_is_saved(tmp_path):
    core = _datev_core(Svc())
    sid, _path = _flat(core, tmp_path)
    assert core.dispatch(sid, {"type": "Rotate", "node_id": _leaf(core, sid), "direction": "right"})["ok"]
    res = core.datev_save_back(sid)
    assert res["ok"] and res["dirty"] is False


def test_locked_checkout_file_counts_as_saved_only_if_datev_got_everything(tmp_path, monkeypatch):
    core = _datev_core(Svc())
    sid, _path = _flat(core, tmp_path)
    core.dispatch(sid, {"type": "Rotate", "node_id": _leaf(core, sid), "direction": "right"})

    def locked(*a):
        raise PermissionError(13, "locked")

    monkeypatch.setattr(pdf_storage, "write_file_atomic", locked)
    res = core.datev_save_back(sid)
    assert res["ok"] and res["local_locked"] and res["dirty"] is False


def test_belegtool_write_back_keeps_an_edit_made_during_the_upload_dirty(tmp_path):
    # a BelegTool document under a checkout path (no .belegtool suffix)
    folder = tmp_path / OTHER_GUID
    folder.mkdir()
    path = _belegtool(folder / "99", "A", PROV)
    svc = Svc()
    core = _datev_core(svc)
    sid = core.open(path=path)["session"]
    core._sessions[sid].belegtool_file = True
    core._datev_baseline[sid] = {"open_change_dt": "t0", "opened_sha256": "h",
                                 "was_checked_out_at_open": False}
    svc.during["writeback"] = lambda: core.dispatch(
        sid, {"type": "Rename", "node_id": _leaf(core, sid), "name": "neu"})
    res = core.datev_save_back(sid)
    assert res["ok"] and res["dirty"] is True


# --- 7: native save / export dialogs ---------------------------------------------------

class _PickWin:
    """A save dialog during which (or during whose confirmation) another document is opened."""
    uid = "w1"

    def __init__(self, chosen, swap, during="dialog"):
        self.chosen, self.swap, self.during = chosen, swap, during

    def create_file_dialog(self, *a, **k):
        if self.during == "dialog":
            self.swap()
        return self.chosen

    def create_confirmation_dialog(self, *a):
        if self.during == "confirm":
            self.swap()
        return True


@pytest.mark.parametrize("call,name", [("save_file_as", "neu.belegtool"), ("export_dialog", "neu.pdf")])
def test_dialog_path_is_not_used_for_the_document_opened_meanwhile(tmp_path, monkeypatch, call, name):
    other = _belegtool(tmp_path / "B.belegtool", "B")
    before = _pdf_bytes(other)
    core = CoreApi()
    sid = _open_a(core, tmp_path, datev=None, baseline=False)
    chosen = tmp_path / name
    monkeypatch.setattr(host.webview, "windows", [_PickWin(str(chosen), lambda: core.open(sid, other))])
    res = getattr(host.HostApi(core, uid="w1"), call)(sid)
    assert not chosen.exists()
    assert res["ok"] is False and res["stale"] is True
    assert core.document_path(sid) == other and _pdf_bytes(other) == before


def test_stale_save_is_refused_before_it_asks_about_the_new_documents_original(tmp_path):
    other = tmp_path / "B.pdf"
    other.write_bytes(_pdf("B"))
    core = CoreApi()
    sid = _open_a(core, tmp_path, datev=None, baseline=False)
    doc = core.session_token(sid)
    core.open(sid, str(other))
    res = core.save(sid, str(other), expect=doc)
    assert res.get("stale") is True and res.get("code") is None


def test_export_consent_is_not_passed_on_to_the_document_opened_meanwhile(tmp_path, monkeypatch):
    original = tmp_path / "A.pdf"
    original.write_bytes(_pdf("A"))
    before = original.read_bytes()
    core = CoreApi()
    sid = core.open(path=str(original))["session"]
    win = _PickWin(str(original), lambda: core.open(sid, str(original)), during="confirm")
    monkeypatch.setattr(host.webview, "windows", [win])
    res = host.HostApi(core, uid="w1").export_dialog(sid)
    assert res["ok"] is False and res["stale"] is True
    assert original.read_bytes() == before
    assert core.save(sid, str(original))["code"] == "confirm_overwrite"  # still has to ask


def test_export_confirmed_for_a_document_no_longer_shown_writes_nothing(tmp_path, monkeypatch):
    other = _belegtool(tmp_path / "B.belegtool", "B")
    core = CoreApi()
    sid = _open_a(core, tmp_path, datev=None, baseline=False)
    assert core.import_paths(sid, _files(tmp_path, "eins.pdf"))["ok"]  # two pages -> two parts
    part = tmp_path / "neu_Teil_1.pdf"
    part.write_bytes(b"vorhanden")
    win = _PickWin(str(tmp_path / "neu.pdf"), lambda: core.open(sid, other), during="confirm")
    monkeypatch.setattr(host.webview, "windows", [win])
    res = host.HostApi(core, uid="w1").export_dialog(sid, options={"split_pages": 1})
    assert res["ok"] is False and res["stale"] is True
    assert part.read_bytes() == b"vorhanden"
