# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""What the server must still hold for a write-back: known after a filing, after switching DATEV off and on, after a failed read,
and dropped when another file is opened."""
import hashlib
import os

import pytest
from datev.writeback import decide_save_back

from core.api import CoreApi
from core.commands import Rename
from test_datev_coreapi import _belegtool, _core_with_service, FakeService, GUID


# --- audit round 52
class Server(FakeService):
    """Holds one document: its bytes and its change stamp."""
    stamp_unread = False  # the package's last read after a successful write failed

    def __init__(self, content=None):
        super().__init__(prov={"doc_guid": GUID, "file_id": 1, "structure_item_id": 2})
        self.content, self.stamp, self.down = content, "t1", False

    def capture_provenance(self, path, opened):
        if GUID not in str(path):
            return None, None
        if self.down:  # like the package: the link from the path, nothing from the server
            return ({"doc_guid": GUID, "file_id": 1, "structure_item_id": None},
                    {"open_change_dt": None, "was_checked_out_at_open": False,
                     "opened_sha256": hashlib.sha256(opened).hexdigest()})
        return self.prov, {"open_change_dt": self.stamp, "was_checked_out_at_open": False,
                           "opened_sha256": hashlib.sha256(opened).hexdigest()}

    def file_document(self, data, **kw):
        self.content = data
        return {"ok": True, "provenance": dict(self.prov)}

    def writeback(self, prov, baseline, edited, *, user_confirmed=True, comment=None, backup_dir=None):
        verdict = decide_save_back(
            user_confirmed=user_confirmed, checked_out_by_other_now=False,
            open_change_dt=baseline["open_change_dt"], remote_change_dt=self.stamp,
            opened_sha256=baseline["opened_sha256"], remote_sha256=hashlib.sha256(self.content).hexdigest())
        if verdict != "ok":
            return {"ok": False, "verdict": verdict}
        self.content, self.stamp = edited, self.stamp + "+"
        return {"ok": True, "verdict": "ok", "provenance": prov,
                "new_change_dt": None if self.stamp_unread else self.stamp}


def _filed(tmp_path):
    server = Server()
    core = _core_with_service(server)
    sid = core.open(path=_belegtool(tmp_path))["session"]
    assert core.datev_file(sid, client_guid="c")["ok"]
    return server, core, sid


def _checkout(tmp_path):
    folder = tmp_path / GUID
    folder.mkdir()
    checkout = folder / "1.belegtool"
    os.replace(_belegtool(tmp_path), checkout)
    return checkout


def _edit(core, sid, name):
    child = core.session_token(sid).document.root.children[0]
    core.session_token(sid).dispatch(Rename(node_id=child.id, name=name))


def test_a_filed_document_can_be_written_back(tmp_path):
    server, core, sid = _filed(tmp_path)
    for name in ("eins", "zwei"):
        _edit(core, sid, name)
        before = server.content
        res = core.datev_save_back(sid, confirmed=True)
        assert res["ok"], res
        assert server.content != before


def test_a_filed_document_changed_by_someone_else_is_not_overwritten(tmp_path):
    server, core, sid = _filed(tmp_path)
    _edit(core, sid, "eins")
    server.content, server.stamp = b"%PDF-fremd", "t2"
    res = core.datev_save_back(sid, confirmed=True)
    assert not res["ok"] and res["verdict"] == "conflict_content"
    assert server.content == b"%PDF-fremd"


@pytest.mark.parametrize("foreign", [False, True])
def test_a_stamp_that_could_not_be_read_after_writing_is_read_next_time(tmp_path, foreign):
    server, core, sid = _filed(tmp_path)
    server.stamp_unread = True
    _edit(core, sid, "eins")
    assert core.datev_save_back(sid, confirmed=True)["ok"]
    _edit(core, sid, "zwei")
    if foreign:
        server.content = b"%PDF-fremd"
    res = core.datev_save_back(sid, confirmed=True)
    assert res["verdict"] == ("conflict_content" if foreign else "ok"), res


@pytest.mark.parametrize("foreign", [False, True])
def test_switching_datev_off_and_on_keeps_what_was_opened(tmp_path, monkeypatch, foreign):
    monkeypatch.setenv("APPDATA", str(tmp_path / "profil"))
    checkout = _checkout(tmp_path)
    server = Server(checkout.read_bytes())
    core = _core_with_service(server)
    sid = core.open(path=str(checkout))["session"]
    assert core._datev_provenance(sid)
    monkeypatch.setattr(core, "_datev_start_connect", lambda **_kw: None)
    core.set_datev_mode(False)
    _edit(core, sid, "neu")
    if foreign:  # a change made meanwhile is still noticed, even one that left the bytes alone
        server.stamp = "t2"
    core.set_datev_mode(True)
    core._datev_service = server
    res = core.datev_save_back(sid, confirmed=True)
    assert res["verdict"] == ("conflict_changed" if foreign else "ok"), res


def test_a_checkout_opened_before_datev_was_switched_on_is_linked(tmp_path, monkeypatch):
    """Audit round 54: only filing was offered, and it made a second document in DATEV."""
    monkeypatch.setenv("APPDATA", str(tmp_path / "profil"))
    checkout = _checkout(tmp_path)
    server = Server(checkout.read_bytes())
    core = _core_with_service(server)
    core._datev_mode = False
    resp = core.open(path=str(checkout))
    sid = resp["session"]
    assert resp["tree"]["datev"]["doc_guid"] == GUID
    monkeypatch.setattr(core, "_datev_start_connect", lambda **_kw: None)
    core.set_datev_mode(True)
    core._datev_service = server
    assert not core.datev_file(sid, client_guid="c")["ok"]
    _edit(core, sid, "neu")
    assert core.datev_save_back(sid, confirmed=True)["verdict"] == "ok"
    core.save(sid, str(tmp_path / "Kopie.belegtool"))
    assert core._datev_provenance(sid) is None  # Save As ends the link as ever


def test_a_server_error_while_opening_does_not_block_every_write_back(tmp_path):
    checkout = _checkout(tmp_path)
    server = Server(checkout.read_bytes())
    core = _core_with_service(server)
    server.down = True
    sid = core.open(path=str(checkout))["session"]
    server.down = False
    _edit(core, sid, "neu")
    assert core.datev_save_back(sid, confirmed=True)["verdict"] == "ok"


@pytest.mark.parametrize("mode", [False, True])
def test_a_checkout_shows_the_same_notices_as_any_other_file(tmp_path, mode):
    """Audit round 55: the link was added to a fresh answer, and the notice got lost."""
    import pikepdf
    folder = tmp_path / GUID
    folder.mkdir()
    checkout = folder / "1.pdf"
    pdf = pikepdf.new()
    pdf.add_blank_page()
    pdf.attachments["factur-x.xml"] = b"<a/>"
    pdf.save(checkout)
    core = _core_with_service(Server(checkout.read_bytes()))
    core._datev_mode = mode
    resp = core.open(path=str(checkout))
    assert resp["tree"]["datev"]["doc_guid"] == GUID
    assert "factur-x.xml" in resp["notice"]


# --- API audit v2 (A-2 ... A-9)
# --- A-5 -------------------------------------------------------------------
def test_a5_reopening_in_same_session_drops_old_datev_baseline(tmp_path):
    api = CoreApi()
    sid = api.open()["session"]
    api._datev_baseline[sid] = {"opened_sha256": "abc"}
    api.open(session=sid)
    assert sid not in api._datev_baseline
