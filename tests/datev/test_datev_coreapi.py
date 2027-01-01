# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""CoreApi DATEV-mode wiring (the lazy gate + open-capture + save-back + file/export
dispatch) — exercised with a FAKE DatevService injected into CoreApi (no live DATEV,
no curl). The service's own logic is covered in test_datev_inapp.py."""

import os
import threading
import fitz
import pytest

from core.api import CoreApi
from core.bridge import save_belegtool
from core.model import Document, Node

GUID = "0a0a0a01-0000-4000-8000-000000000001"


def _pdf(n=1):
    d = fitz.open()
    for i in range(n):
        d.new_page(width=595, height=842).insert_text((50, 80), f"P{i}")
    b = d.tobytes()
    d.close()
    return b


def _belegtool(tmp_path, name="doc"):
    doc = Document(Node(name="root", is_folder=True,
                        children=(Node(name="leaf", original_data=_pdf(2), pdf_length=2),)))
    path = str(tmp_path / f"{name}.belegtool")
    save_belegtool(doc, path)
    return path


class FakeService:
    def __init__(self, *, prov=None, baseline=None, writeback_result=None,
                 file_result=None, client_guid="same-client", fail_file_calls=()):
        self.prov = prov
        self.baseline = baseline or {"open_change_dt": "t0", "was_checked_out_at_open": False,
                                     "opened_sha256": "h0"}
        self.writeback_result = writeback_result
        self.file_result = file_result
        self.client_guid = client_guid
        self.fail_file_calls = set(fail_file_calls)  # 0-based file_document call indices that fail
        self.filed = []

    def status(self):
        return {"ok": True, "connected": True, "feature": "DokAb", "keeps_revisions": False}

    def capture_provenance(self, path, opened):
        return (self.prov, self.baseline) if self.prov else (None, None)

    def writeback(self, prov, baseline, edited, *, user_confirmed=True, comment=None, backup_dir=None):
        self.writeback_bytes = edited          # what would be uploaded to DATEV
        return self.writeback_result

    def file_document(self, data, *, client_guid, description, domain_id=1, folder_id=None,
                      register_id=None, structure_name="beleg.pdf", document_date=None,
                      fiscal_year=None, fiscal_month=None):
        idx = len(self.filed)
        self.filed.append({"data": data, "client_guid": client_guid, "description": description,
                           "structure_name": structure_name, "document_date": document_date,
                           "fiscal_year": fiscal_year, "fiscal_month": fiscal_month})
        if idx in self.fail_file_calls:
            return {"ok": False, "error": "boom"}
        return self.file_result or {"ok": True,
                                    "provenance": {"doc_guid": "new-guid", "file_id": 1,
                                                   "structure_item_id": 2,
                                                   "correspondence_partner_guid": client_guid}}

    def resolve_client(self, number):
        return {"guid": self.client_guid, "name": "Muster", "number": number}

    def list_clients(self):
        return [{"guid": self.client_guid, "number": "10001", "name": "Muster GmbH"}]

    def list_placements(self, domain_id=1):
        return [{"id": 177, "name": "Stammakte", "registers": [{"id": 461, "name": "Korrespondenz"}]}]


def _core_with_service(svc):
    core = CoreApi()
    core._datev_mode = True
    core._datev_service = svc
    return core


def _wait_connect(core, timeout=10.0):
    """Wait for the background connect thread to settle (it builds the service off the
    bridge thread now, so set_datev_mode/__init__ return before it finishes)."""
    import time as _t
    deadline = _t.monotonic() + timeout
    while _t.monotonic() < deadline:
        with core._datev_lock:
            if not core._datev_connecting and core._datev_attempted:
                return
        _t.sleep(0.02)


# --- mode gate -------------------------------------------------------------
def test_datev_mode_off_status_does_not_import_datev(monkeypatch):
    monkeypatch.setattr(CoreApi, "_datev_get_service",
                        lambda self: (_ for _ in ()).throw(AssertionError("should not connect")))
    core = CoreApi()
    core._datev_mode = False
    assert core.datev_status() == {"ok": True, "datev_mode": False, "connected": False}


def test_set_datev_mode_persists_and_rebuilds(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from datev import inapp
    monkeypatch.setattr(inapp.DatevService, "connect",
                        classmethod(lambda cls, *a, **k: FakeService(prov=None)))
    core = CoreApi()
    st = core.set_datev_mode(True)
    assert st["datev_mode"] is True  # returns immediately (connect runs in the background)
    _wait_connect(core)
    assert core.datev_status()["connected"] is True
    from infra.settings import load_settings
    assert load_settings()["datev_mode"] is True
    off = core.set_datev_mode(False)
    assert off == {"ok": True, "datev_mode": False, "connected": False}


def test_datev_connect_worker_discards_superseded_epoch(monkeypatch, tmp_path):
    """A background connect from a SUPERSEDED epoch (an off→on toggle started a fresh connect
    while it was still in flight) must DISCARD its result — never adopt its now-stale service
    nor clear the current epoch's in-flight flag. Regression for the stale-worker race: before
    the epoch guard the worker adopted any result as long as mode was still on, so a connect
    built with pre-toggle settings could win over the fresh one."""
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from datev import inapp
    fake = FakeService(prov=None)
    monkeypatch.setattr(inapp.DatevService, "connect",
                        classmethod(lambda cls, *a, **k: fake))
    core = CoreApi()
    core._datev_mode = True
    core._datev_connect_epoch = 5   # a fresh (epoch-5) connect is the current one…
    core._datev_connecting = True   # …and it is in flight

    # a worker started in an EARLIER epoch (3) finishes now → must not touch current state
    core._datev_connect_worker(3)
    assert core._datev_service is None
    assert core._datev_connecting is True   # left for the current-epoch worker to clear

    # the current-epoch worker adopts its result and clears the in-flight flag
    core._datev_connect_worker(5)
    assert core._datev_service is fake
    assert core._datev_connecting is False


# --- open capture ----------------------------------------------------------
def test_open_in_datev_mode_captures_provenance(tmp_path):
    prov = {"doc_guid": GUID, "file_id": 9085411, "structure_item_id": 9085409,
            "correspondence_partner_guid": "client-x", "source_name": "Rechnung.pdf"}
    core = _core_with_service(FakeService(prov=prov))
    resp = core.open(path=_belegtool(tmp_path))
    assert resp["ok"]
    assert resp["datev"]["connected"] is True
    assert resp["datev"]["source_name"] == "Rechnung.pdf"
    assert resp["tree"]["datev"]["doc_guid"] == GUID         # tree carries provenance for the badge
    sid = resp["session"]
    assert core._datev_provenance(sid)["structure_item_id"] == 9085409
    assert sid in core._datev_baseline


def test_open_without_provenance_has_no_datev_block(tmp_path):
    core = _core_with_service(FakeService(prov=None))
    resp = core.open(path=_belegtool(tmp_path))
    assert "datev" not in resp
    assert resp["tree"]["datev"] is None


def test_open_normal_mode_off_never_touches_datev(tmp_path):
    core = CoreApi()  # datev_mode default False
    resp = core.open(path=_belegtool(tmp_path))
    assert "datev" not in resp and resp["tree"]["datev"] is None


# --- PDF-Tool bridge save (a directly-opened .pdf, no node binding) ---------
def test_save_node_back_rejects_a_bridge_pdf_session(tmp_path):
    # a directly-opened .pdf has NO pdftool binding → save_node_back refuses it. This is exactly
    # the Critical bug the PDF-Tool tripped on; save_pdf_bytes is the bridge-session save.
    import base64
    pdf = tmp_path / "x.pdf"
    pdf.write_bytes(_pdf(1))
    core = CoreApi()
    sid = core.open(path=str(pdf))["session"]
    res = core.save_node_back(sid, base64.b64encode(_pdf(2)).decode())
    assert not res["ok"] and "gebundenes" in res["error"]


def test_save_pdf_bytes_updates_bridge_session_and_writes_pdf(tmp_path):
    # the plain 💾 Speichern: bakes the edit into the session AND writes the .pdf on disk.
    import base64
    pdf = tmp_path / "beleg.pdf"
    pdf.write_bytes(_pdf(1))
    core = CoreApi()
    sid = core.open(path=str(pdf))["session"]
    edited = _pdf(3)                                   # stand-in for the edited bytes
    assert core.confirm_overwrite(sid, str(pdf))       # a plain PDF is only replaced after the user's consent
    res = core.save_pdf_bytes(sid, base64.b64encode(edited).decode())
    assert res["ok"] and res["local_kind"] == "pdf" and res["local_saved"] == str(pdf)
    # the session leaf now holds the edited bytes (what get_pdf_bytes serves / DATEV uploads)
    assert base64.b64decode(core.get_pdf_bytes(sid)["data_b64"]) == edited
    assert pdf.read_bytes() == edited                 # and the on-disk .pdf was overwritten


def test_update_pdf_bytes_bakes_session_only_no_disk_write(tmp_path):
    # the DATEV bake: updates the session leaf but does NOT touch the on-disk .pdf (the disk
    # write is deferred to the guarded DATEV op, so a refused write-back can't clobber the file).
    import base64
    pdf = tmp_path / "beleg.pdf"
    pdf.write_bytes(_pdf(1))
    original = pdf.read_bytes()
    core = CoreApi()
    sid = core.open(path=str(pdf))["session"]
    edited = _pdf(3)
    res = core.update_pdf_bytes(sid, base64.b64encode(edited).decode())
    assert res["ok"] and "local_saved" not in res     # session-only: no local persist
    assert base64.b64decode(core.get_pdf_bytes(sid)["data_b64"]) == edited  # session updated
    assert pdf.read_bytes() == original               # ON-DISK .pdf untouched


def test_update_pdf_bytes_guards(tmp_path):
    import base64
    pdf = tmp_path / "x.pdf"
    pdf.write_bytes(_pdf(1))
    core = CoreApi()
    sid = core.open(path=str(pdf))["session"]
    assert core.update_pdf_bytes(sid, "")["error"] == "keine Daten zum Speichern"
    assert core.update_pdf_bytes(sid, "@@not-base64@@")["error"] == "ungültige Daten"
    assert core.update_pdf_bytes("nope", base64.b64encode(_pdf(1)).decode())["error"] \
        == "unbekannte Sitzung"


def test_dispatch_pdf_bytes_rejects_a_folder_only_document():
    # a session whose document has no leaf (folders only) has no PDF to write into:
    # _dispatch_pdf_bytes must refuse rather than IndexError on leaves[0].
    import base64
    from core.session import DocumentSession
    core = CoreApi()
    doc = Document(Node(name="root", is_folder=True,
                        children=(Node(name="sub", is_folder=True, children=()),)))
    core._sessions["folderonly"] = DocumentSession(doc, engine=core._engine)
    res = core.update_pdf_bytes("folderonly", base64.b64encode(_pdf(1)).decode())
    assert res == {"ok": False, "error": "kein PDF im Dokument"}
    # save_pdf_bytes shares the guard → same refusal, and nothing is persisted
    assert core.save_pdf_bytes("folderonly", base64.b64encode(_pdf(1)).decode()) \
        == {"ok": False, "error": "kein PDF im Dokument"}


def test_safe_filename_neutralizes_reserved_and_separators():
    f = CoreApi._safe_filename
    assert f("Rechnung 2024", "Export") == "Rechnung 2024"
    for reserved in ("NUL", "nul", "CON", "PRN", "COM1", "LPT9", "NUL.pdf", "COM1.foo"):
        assert f(reserved, "Export") == "Export"             # reserved (even with an extension)
    for hostile in ("../../evil", "a/b\\c", 'x:y*z?"<>'):
        assert not any(ch in f(hostile, "Export") for ch in '<>:"/\\|?*')  # no illegal char survives
    assert f("", "X") == "X" and f(None, "X") == "X"


def test_datev_local_persist_dispatches_on_extension(tmp_path):
    core = CoreApi()
    bt = core.open(path=_belegtool(tmp_path))["session"]     # .belegtool path → save() format
    r1 = core._datev_local_persist(bt, b"%PDF ignored on the belegtool branch")
    assert r1["local_kind"] == "belegtool" and r1["local_saved"].endswith(".belegtool")
    pdf = tmp_path / "x.pdf"                                  # .pdf path → raw bytes written
    pdf.write_bytes(_pdf(1))
    pd = core.open(path=str(pdf))["session"]
    assert core.confirm_overwrite(pd, str(pdf))       # a plain PDF is only replaced after the user's consent
    r2 = core._datev_local_persist(pd, b"%PDF-1.4 edited")
    assert r2["local_kind"] == "pdf" and pdf.read_bytes() == b"%PDF-1.4 edited"
    new = core.open()["session"]                             # untitled, no bound path
    r3 = core._datev_local_persist(new, b"x")
    assert r3["local_saved"] is None and "Speicherort" in r3["local_error"]


def test_pdf_tool_edit_reaches_datev_writeback(tmp_path):
    # the full PDF-Tool DATEV path: open a checkout .pdf (bridge), bake an edit via the
    # session-only update_pdf_bytes, then write back — the UPLOADED bytes must reflect the edit.
    from datev.inapp import DatevService
    import base64
    import fitz
    raw = _pdf(1)
    fid = 9085411
    checkout = tmp_path / GUID / f"{fid}.pdf"
    checkout.parent.mkdir(parents=True)
    checkout.write_bytes(raw)

    class _Client:
        def __init__(self):
            self.uploaded = []

        def get_document(self, g):
            return {"change_date_time": "t0", "checked_out": False,
                    "correspondence_partner_guid": "c"}

        def get_document_file(self, f):
            return raw

        def list_structure_items(self, g):
            return [{"id": 9085409, "document_file_id": fid}]

        def upload_document_file(self, data):
            self.uploaded.append(data)
            return 9001

        def update_structure_item(self, g, sid, f, revision_comment=None):
            return {"http_status": 204}

    core = CoreApi()
    core._datev_mode = True
    svc = DatevService(_Client())
    core._datev_service = svc
    sid = core.open(path=str(checkout))["session"]
    core.update_pdf_bytes(sid, base64.b64encode(_pdf(4)).decode())   # edit: now 4 pages (session)
    res = core.datev_save_back(sid, confirmed=True)
    assert res["ok"] and res["verdict"] == "ok", res
    uploaded = svc._client.uploaded[0]
    assert uploaded != raw                                          # the edit reached DATEV
    assert fitz.open(stream=uploaded, filetype="pdf").page_count == 4


def test_datev_writeback_refused_does_not_clobber_local_checkout(tmp_path):
    # REGRESSION (round-7 audit, Medium): the PDF-Tool DATEV bake is SESSION-ONLY, so a refused
    # write-back (here conflict_content: the server changed since open) must leave the on-disk
    # checkout .pdf UNTOUCHED — never silently overwrite it while telling the user "save locally".
    from datev.inapp import DatevService
    import base64
    raw = _pdf(1)
    fid = 9085411
    checkout = tmp_path / GUID / f"{fid}.pdf"
    checkout.parent.mkdir(parents=True)
    checkout.write_bytes(raw)

    class _Client:
        def get_document(self, g):
            return {"change_date_time": "t0", "checked_out": False,
                    "correspondence_partner_guid": "c"}

        def get_document_file(self, f):
            return b"%PDF-1.4 DIFFERENT server bytes"     # server changed → conflict_content

        def list_structure_items(self, g):
            return [{"id": 9085409, "document_file_id": fid}]

        def upload_document_file(self, data):
            raise AssertionError("must not upload on a refused write-back")

        def update_structure_item(self, *a, **k):
            raise AssertionError("must not PUT on a refused write-back")

    core = CoreApi()
    core._datev_mode = True
    core._datev_service = DatevService(_Client())
    sid = core.open(path=str(checkout))["session"]
    core.update_pdf_bytes(sid, base64.b64encode(_pdf(4)).decode())   # bake edit (session only)
    assert checkout.read_bytes() == raw                             # bake did NOT touch disk
    res = core.datev_save_back(sid, confirmed=True)
    assert not res["ok"] and res["verdict"] == "conflict_content"
    assert checkout.read_bytes() == raw                             # refused → file left untouched


def test_datev_file_to_pdf_path_overwrites_with_filed_bytes(tmp_path):
    # filing a not-connected .pdf (PDF-Tool file-anew) writes the filed effective bytes back to
    # the .pdf on disk (local_kind 'pdf'), keeping the file consistent.
    pdf = tmp_path / "beleg.pdf"
    pdf.write_bytes(_pdf(1))
    svc = FakeService(prov=None)
    core = _core_with_service(svc)
    sid = core.open(path=str(pdf))["session"]
    assert core.confirm_overwrite(sid, str(pdf))       # a plain PDF is only replaced after the user's consent
    res = core.datev_file(sid, mandant_number=10001)
    assert res["ok"] and res["local_kind"] == "pdf" and res["local_saved"] == str(pdf)
    assert pdf.read_bytes().startswith(b"%PDF") and pdf.read_bytes() == svc.filed[0]["data"]


def test_save_back_belegtool_preserves_local_structure(tmp_path):
    # ANALYSIS (2026-06-30): "writing back a NON-checkout .belegtool to DATEV loses the structure —
    # only pdf-pages survive." DATEV holds a single flat PDF (expected on the server side), but the
    # LOCAL .belegtool must KEEP its tree (root folder + 2 leaves) — _datev_local_persist saves it
    # via self.save(). If this fails (1 flat leaf), computing the effective bytes is mutating the
    # session document in place before the save.
    from core.bridge import document_from_storage, load_belegtool
    from formats.pdf_storage import PDFStorage
    # root -> [ leaf "a", folder "sub" -> [ leaf "b", leaf "c" ] ] : a nested tree, not flat pages
    doc = Document(Node(name="root", is_folder=True, children=(
        Node(name="a", original_data=_pdf(1), pdf_length=1),
        Node(name="sub", is_folder=True, children=(
            Node(name="b", original_data=_pdf(1), pdf_length=1),
            Node(name="c", original_data=_pdf(1), pdf_length=1),
        )),
    )))
    path = str(tmp_path / "structured.belegtool")
    save_belegtool(doc, path)
    prov = {"doc_guid": GUID, "file_id": 1, "structure_item_id": 2}
    wb = {"ok": True, "verdict": "ok", "new_file_id": 9001, "new_change_dt": "t1",
          "new_sha256": "h", "provenance": {**prov, "file_id": 9001}}
    core = _core_with_service(FakeService(prov=prov, writeback_result=wb))
    sid = core.open(path=path)["session"]
    core._datev_set_provenance(sid, prov)
    res = core.datev_save_back(sid, confirmed=True)
    assert res["ok"] and res.get("local_kind") == "belegtool"
    # (a) the LOCAL .belegtool keeps its tree
    reloaded = load_belegtool(path)
    folders = sorted(n.name for n in reloaded.root.iter() if n.is_folder)
    leaves = sorted(n.name for n in reloaded.root.iter() if not n.is_folder)
    assert leaves == ["a", "b", "c"] and "sub" in folders, \
        f"local .belegtool structure lost: folders={folders} leaves={leaves}"
    # (b) the bytes UPLOADED to DATEV carry the structure (a .belegtool PDF, not the flat PDF), so
    #     the structure survives in DATEV and round-trips when re-opened — DATEV does NOT flatten.
    uploaded = core._datev_service.writeback_bytes
    assert b"/JSONStructure" in uploaded, "DATEV upload is a flat PDF — structure stripped"
    from_datev = document_from_storage(PDFStorage(uploaded))  # re-open the bytes DATEV would store
    assert sorted(n.name for n in from_datev.root.iter() if not n.is_folder) == ["a", "b", "c"]
    assert "sub" in sorted(n.name for n in from_datev.root.iter() if n.is_folder)


def test_save_back_checked_out_self_saves_local_working_copy(tmp_path, monkeypatch):
    # Confirmed live 2026-06-30: DATEV refuses an API write to a checked-out doc → writeback returns
    # verdict CHECKED_OUT_SELF. The CoreApi must persist the edit to the LOCAL working copy (the user
    # checks it in via DATEV) and report ok with that verdict — NOT an error.
    prov = {"doc_guid": GUID, "file_id": 1, "structure_item_id": 2}
    core = _core_with_service(FakeService(
        prov=prov, writeback_result={"ok": False, "verdict": "checked_out_self"}))
    sid = core.open(path=_belegtool(tmp_path))["session"]
    working = tmp_path / "checkout.pdf"
    working.write_bytes(b"%PDF-old")
    monkeypatch.setattr(core, "document_path", lambda s: str(working))
    lines = []
    monkeypatch.setattr("core.api.diag", lines.append)
    res = core.datev_save_back(sid, confirmed=True)
    assert res["ok"] and res["verdict"] == "checked_out_self"
    assert res["local_saved"] == str(working)
    assert any("checkout.pdf" in line for line in lines)  # file names only: the folder holds the login name (audit 78)
    assert not any(str(tmp_path) in line for line in lines), lines
    assert working.read_bytes().startswith(b"%PDF")   # working copy overwritten with the edit


@pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0, reason="root ignores read-only chmod, so the file cannot be locked")
def test_save_back_checked_out_self_locked_working_copy_reports_error(tmp_path, monkeypatch):
    # If the local working copy can't be written (locked), the checked-out save has nowhere to go →
    # ok False, verdict CHECKED_OUT_SELF, error set (no silent loss).
    import os
    import stat
    prov = {"doc_guid": GUID, "file_id": 1, "structure_item_id": 2}
    core = _core_with_service(FakeService(
        prov=prov, writeback_result={"ok": False, "verdict": "checked_out_self"}))
    sid = core.open(path=_belegtool(tmp_path))["session"]
    locked = tmp_path / "checkout.pdf"
    locked.write_bytes(b"%PDF-old")
    os.chmod(locked, stat.S_IREAD)
    monkeypatch.setattr(core, "document_path", lambda s: str(locked))
    try:
        res = core.datev_save_back(sid, confirmed=True)
    finally:
        os.chmod(locked, stat.S_IWRITE)
    assert not res["ok"] and res["verdict"] == "checked_out_self" and res["error"]


def test_save_back_checkout_pdf_local_write_failure_reports_error(tmp_path, monkeypatch):
    # DATEV ok but the on-disk checkout .pdf can't be written (read-only / removed) → ok stays,
    # local_error names it, local_kind 'pdf'.
    prov = {"doc_guid": GUID, "file_id": 1, "structure_item_id": 2}
    wb = {"ok": True, "verdict": "ok", "new_file_id": 9001, "new_change_dt": "t1",
          "new_sha256": "h", "provenance": {**prov, "file_id": 9001}}
    core = _core_with_service(FakeService(prov=prov, writeback_result=wb))
    sid = core.open(path=_belegtool(tmp_path))["session"]
    monkeypatch.setattr(core, "document_path", lambda s: str(tmp_path / "gone" / "x.pdf"))
    res = core.datev_save_back(sid, confirmed=True)
    assert res["ok"] and res["verdict"] == "ok"
    assert res["local_kind"] == "pdf" and res["local_saved"] is None and res["local_error"]


@pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0, reason="root ignores read-only chmod, so the file cannot be locked")
def test_save_back_checkout_pdf_locked_local_file_is_nonfatal(tmp_path, monkeypatch):
    # REGRESSION (2026-06-29): a DokOrg-Pro checkout .pdf is held LOCKED by DATEV, so after a
    # SUCCESSFUL write-back the in-sync local overwrite fails with PermissionError ([Errno 13]).
    # DATEV is authoritative (it re-materializes on next checkout) → this must NOT surface as an
    # error: ok stays, local_locked flags it, and local_error is dropped. Previously the PDF-Tool
    # showed "Nach DATEV zurückgeschrieben ✓ — lokal: [Errno 13] Permission denied".
    import os
    import stat
    prov = {"doc_guid": GUID, "file_id": 1, "structure_item_id": 2}
    wb = {"ok": True, "verdict": "ok", "new_file_id": 9001, "new_change_dt": "t1",
          "new_sha256": "h", "provenance": {**prov, "file_id": 9001}}
    core = _core_with_service(FakeService(prov=prov, writeback_result=wb))
    sid = core.open(path=_belegtool(tmp_path))["session"]
    locked = tmp_path / "checkout.pdf"
    locked.write_bytes(b"%PDF-old")
    os.chmod(locked, stat.S_IREAD)  # read-only → open(...,'wb') raises PermissionError on Windows
    monkeypatch.setattr(core, "document_path", lambda s: str(locked))
    try:
        res = core.datev_save_back(sid, confirmed=True)
    finally:
        os.chmod(locked, stat.S_IWRITE)  # restore so pytest can clean up tmp_path
    assert res["ok"] and res["verdict"] == "ok" and res["local_kind"] == "pdf"
    assert res["local_locked"] is True and res["local_saved"] is None
    assert res["local_error"] is None  # suppressed — DATEV already has the edit


# --- save-back -------------------------------------------------------------
def test_open_unedited_checkout_writeback_is_ok_not_false_conflict(tmp_path):
    # REGRESSION (round-4 audit, HIGH): the open-time content baseline must hash the RAW
    # checkout file (== the server file), NOT the re-serialised effective bytes. With the real
    # DatevService over a fake client, opening an UNEDITED checkout .pdf and writing it straight
    # back must return OK — never a false conflict_content (server bytes == the raw checkout).
    from datev.inapp import DatevService
    raw = _pdf(2)
    fid = 9085411
    checkout_dir = tmp_path / GUID
    checkout_dir.mkdir(parents=True)
    checkout = checkout_dir / f"{fid}.pdf"
    checkout.write_bytes(raw)

    class _Client:
        def __init__(self):
            self.uploaded, self.puts = [], []

        def get_document(self, g):
            return {"change_date_time": "t0", "checked_out": False,
                    "correspondence_partner_guid": "client-x"}

        def get_document_file(self, f):
            return raw                              # the server still holds the raw checkout

        def list_structure_items(self, g):
            return [{"id": 9085409, "document_file_id": fid}]

        def upload_document_file(self, data):
            self.uploaded.append(data)
            return 9001

        def update_structure_item(self, g, sid, f, revision_comment=None):
            self.puts.append((g, sid, f))
            return {"http_status": 204}

    core = CoreApi()
    core._datev_mode = True
    svc = DatevService(_Client())
    core._datev_service = svc
    resp = core.open(path=str(checkout))
    assert resp.get("datev", {}).get("connected") is True       # captured as a checkout
    res = core.datev_save_back(resp["session"], confirmed=True)
    assert res["ok"] and res["verdict"] == "ok", res            # NOT conflict_content
    # PDF-Tool path: the on-disk checkout .pdf is overwritten with the SAME clean effective
    # bytes that went to DATEV (a plain PDF, not .belegtool format) so the file stays consistent.
    assert res["local_kind"] == "pdf" and res["local_saved"] == str(checkout)
    uploaded = svc._client.uploaded[0]
    assert checkout.read_bytes() == uploaded and checkout.read_bytes().startswith(b"%PDF")


def test_open_checkout_does_not_block_on_connecting_service(tmp_path):
    # REGRESSION (v3.11.0 "startup 12-20 s" / PDF-Tool checkout open freeze): opening a DATEV
    # checkout while the SSO connect is still IN FLIGHT must NOT wait on it. With no service ready
    # the open captures only the cheap, service-free content baseline (badge + opened_sha256) and
    # returns immediately; the server half is deferred (pending_server) and filled at write-back.
    from datev.inapp import DatevService
    raw = _pdf(1)
    fid = 9085411
    checkout = tmp_path / GUID / f"{fid}.pdf"
    checkout.parent.mkdir(parents=True)
    checkout.write_bytes(raw)

    class _Client:
        def get_document(self, g):
            return {"change_date_time": "t0", "checked_out": False,
                    "correspondence_partner_guid": "client-x"}

        def get_document_file(self, f):
            return raw

        def list_structure_items(self, g):
            return [{"id": 9085409, "document_file_id": fid}]

        def upload_document_file(self, data):
            return 9001

        def update_structure_item(self, g, sid, f, revision_comment=None):
            return {"http_status": 204}

    core = CoreApi()
    core._datev_mode = True
    core._datev_connecting = True   # simulate "connect in flight" → _datev_get_service(block=False)
    core._datev_service = None      # returns None, so capture takes the cheap path (no real curl)
    resp = core.open(path=str(checkout))
    sid = resp["session"]
    assert resp["datev"]["connected"] is True                       # badge shows immediately
    base = core._datev_baseline[sid]
    assert base["pending_server"] is True                           # server half deferred
    assert base["opened_sha256"]                                    # content guard from the local file
    assert core._datev_provenance(sid)["structure_item_id"] is None  # not yet known (no server call)
    # the connect "finishes": inject the live service. write-back completes the deferred baseline.
    core._datev_connecting = False
    core._datev_service = DatevService(_Client())
    res = core.datev_save_back(sid, confirmed=True)
    assert res["ok"] and res["verdict"] == "ok", res
    # the deferred server half was completed before the guard ran (the durable PUT handle is now
    # known) — proof the lazy completion worked. (After a successful write-back the baseline is
    # reset to the fresh post-write server state, so it no longer carries the pending flag.)
    assert core._datev_provenance(sid)["structure_item_id"] == 9085409
    assert "pending_server" not in core._datev_baseline[sid]


def test_datev_file_from_pdftool_node_binding_pushes_to_owner(tmp_path):
    # REGRESSION (v3.11.0 "opening in pdf-tool lacks all DATEV capability"): a node opened "in
    # PDF-Tool" (a node binding, not a bridge .pdf) must be fileable to DATEV — file its (baked)
    # bytes as a NEW document AND push them back to the OWNER node so the organizer reflects it,
    # with the user's Bezeichnung carried as the DATEV description.
    import base64
    core = _core_with_service(FakeService(prov=None))
    owner = core.open(path=_belegtool(tmp_path))["session"]
    leaf_id = [n for n in core._sessions[owner].document.root.iter() if not n.is_folder][0].id
    pt = core.open_node_in_pdftool(owner, leaf_id)["session"]
    core.update_pdf_bytes(pt, base64.b64encode(_pdf(3)).decode())   # bake a 3-page edit (session only)
    res = core.datev_file(pt, client_guid="cli", description="Eingangsrechnung")
    assert res["ok"], res
    assert res["local_kind"] == "node" and res["local_error"] is None   # persisted to the owner node
    owner_leaf = core._sessions[owner].document.find(leaf_id)
    # SetNodeBytes installs the edit as the node's NEW SOURCE (original_data, current_data reset),
    # so check the EFFECTIVE bytes — the organizer now reflects the 3-page edit filed to DATEV.
    effective = owner_leaf.current_data or owner_leaf.original_data
    assert fitz.open(stream=effective, filetype="pdf").page_count == 3
    assert core._datev_service.filed[-1]["description"] == "Eingangsrechnung"  # Bezeichnung reached DATEV


def test_datev_file_of_an_unedited_compressed_node_keeps_its_source(tmp_path):
    """Audit round 27: filing without an edit wrote the compressed bytes back as the new source."""
    core = _core_with_service(FakeService(prov=None))
    owner = core.open(path=_belegtool(tmp_path))["session"]
    session = core._sessions[owner]
    leaf_id = [n for n in session.document.root.iter() if not n.is_folder][0].id
    source, small = _pdf(2), _pdf(2) + b"\n"
    session._doc = session._doc.update_node(leaf_id, original_data=source, current_data=small,
                                            is_compressed=True, compression_method="jpg", dpi_current=150)
    pt = core.open_node_in_pdftool(owner, leaf_id)["session"]
    core.update_pdf_bytes(pt, core.get_pdf_bytes(pt)["data_b64"])  # what the PDF-Tool sends when nothing was edited
    res = core.datev_file(pt, client_guid="cli", description="x")
    assert res["ok"] and res["local_kind"] == "node" and res["local_error"] is None
    node = session.document.find(leaf_id)
    assert node.is_compressed and node.compression_method == "jpg"
    assert node.original_data == source and node.current_data == small


@pytest.mark.parametrize("edited", [True, False])
def test_datev_file_from_the_pdf_tool_tells_the_organizer_window(tmp_path, monkeypatch, edited):
    """Audit round 30: the filing wrote the edit into the organizer's entry, but its window kept the
    old preview and did not know about the unsaved change (close guard) until it was focused."""
    import base64
    import host
    core = _core_with_service(FakeService(prov=None))
    owner = core.open(path=_belegtool(tmp_path))["session"]
    leaf_id = [n for n in core._sessions[owner].document.root.iter() if not n.is_folder][0].id
    told, hygiene = [], []
    monkeypatch.setattr(host, "_notify_owner_refresh", told.append)
    real = core._after_mutate
    monkeypatch.setattr(core, "_after_mutate", lambda sid, resp: (hygiene.append(sid), real(sid, resp))[1])
    pt = core.open_node_in_pdftool(owner, leaf_id)["session"]
    if edited:
        core.update_pdf_bytes(pt, base64.b64encode(_pdf(3)).decode())
        hygiene.clear()
    tool = host.HostApi(core, uid="tool")
    res = tool.datev_file(pt, client_guid="cli", description="x")
    assert res["ok"] and res["local_kind"] == "node"
    assert told == ([owner] if edited else [])
    assert (owner in hygiene) is edited
    assert bool(core.get_state(owner)["dirty"]) is edited


def test_save_back_ok_updates_provenance_and_marks_saved(tmp_path):
    prov = {"doc_guid": GUID, "file_id": 9085411, "structure_item_id": 9085409}
    wb = {"ok": True, "verdict": "ok", "new_file_id": 9001, "new_change_dt": "t1",
          "provenance": {**prov, "file_id": 9001}}
    core = _core_with_service(FakeService(prov=prov, writeback_result=wb))
    resp = core.open(path=_belegtool(tmp_path))
    sid = resp["session"]
    path = core.document_path(sid)
    res = core.datev_save_back(sid, confirmed=True)
    assert res["ok"] and res["verdict"] == "ok"
    assert core._datev_provenance(sid)["file_id"] == 9001       # advanced; sid stable
    assert core._datev_baseline[sid]["open_change_dt"] == "t1"
    # parallel local save: the bound .belegtool is written in sync (no Save As prompt)
    assert res["local_saved"] == path and res["local_kind"] == "belegtool"
    import os
    assert os.path.exists(path)


def test_save_back_ok_but_local_save_fails_reports_local_error(tmp_path, monkeypatch):
    # DATEV write-back succeeds but the parallel local .belegtool save fails: ok stays True
    # (DATEV DID land), but local_error must surface so the divergence isn't silent, and the
    # baseline must adopt the SERVER-stored hash supplied by the service (new_sha256).
    prov = {"doc_guid": GUID, "file_id": 9085411, "structure_item_id": 9085409}
    wb = {"ok": True, "verdict": "ok", "new_file_id": 9001, "new_change_dt": "t1",
          "new_sha256": "server-hash", "provenance": {**prov, "file_id": 9001}}
    core = _core_with_service(FakeService(prov=prov, writeback_result=wb))
    sid = core.open(path=_belegtool(tmp_path))["session"]
    monkeypatch.setattr(core, "save", lambda *a, **k: {"ok": False, "error": "Datenträger voll"})
    res = core.datev_save_back(sid, confirmed=True)
    assert res["ok"] and res["verdict"] == "ok"
    assert res["local_saved"] is None
    assert res["local_error"] == "Datenträger voll"
    assert core._datev_baseline[sid]["opened_sha256"] == "server-hash"   # server bytes, not uploaded


def test_save_back_ok_no_local_path_reports_unbound(tmp_path, monkeypatch):
    prov = {"doc_guid": GUID, "file_id": 1, "structure_item_id": 2}
    wb = {"ok": True, "verdict": "ok", "new_file_id": 9001, "new_change_dt": "t1",
          "provenance": {**prov, "file_id": 9001}}
    core = _core_with_service(FakeService(prov=prov, writeback_result=wb))
    sid = core.open(path=_belegtool(tmp_path))["session"]
    monkeypatch.setattr(core, "document_path", lambda s: None)
    res = core.datev_save_back(sid, confirmed=True)
    assert res["ok"]
    assert res["local_error"] == "Kein lokaler Speicherort gebunden."
    assert res["local_unbound"] is True  # audit 79: the page calls this a success, not a failed save


def test_save_back_reestablishes_baseline_for_reopened_file(tmp_path):
    # a reopened .belegtool has persisted provenance but NO live baseline → datev_save_back
    # must re-establish it from the server (and here safely report conflict_content), not crash.
    prov = {"doc_guid": GUID, "file_id": 1, "structure_item_id": 2}
    svc = FakeService(prov=prov, writeback_result={"ok": False, "verdict": "conflict_content"})
    core = _core_with_service(svc)
    sid = core.open(path=_belegtool(tmp_path))["session"]
    core._datev_baseline.pop(sid, None)        # simulate the reopened-file state
    res = core.datev_save_back(sid, confirmed=True)
    assert not res["ok"] and res["verdict"] == "conflict_content"


def test_set_datev_mode_off_keeps_baselines_until_the_session_closes(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    prov = {"doc_guid": GUID, "file_id": 1, "structure_item_id": 2}
    core = _core_with_service(FakeService(prov=prov))
    sid = core.open(path=_belegtool(tmp_path))["session"]
    assert sid in core._datev_baseline
    core.set_datev_mode(False)
    assert sid in core._datev_baseline         # what was opened stays true (audit round 52)
    core.close_session(sid)
    assert core._datev_baseline == {}


def test_datev_status_does_not_block_on_a_slow_connect(monkeypatch):
    # REGRESSION (v3.10.0 "startup takes 20-30 s"): datev_status() ran on the organizer's
    # mount and BLOCKED the bridge thread for the whole curl SSO handshake. It must now return
    # immediately with connecting:True while the connect runs in the background.
    from datev import inapp
    answered = threading.Event()

    def _slow_connect(cls, *a, **k):
        answered.wait(60)  # stand-in for the 20-30 s SSO handshake
        return FakeService(prov=None)
    monkeypatch.setattr(inapp.DatevService, "connect", classmethod(_slow_connect))

    core = CoreApi()
    core._datev_mode = True
    st = core.datev_status()                      # must NOT wait for the connect
    answered.set()
    assert st == {"ok": True, "datev_mode": True, "connected": False, "connecting": True}
    _wait_connect(core)
    assert core.datev_status()["connected"] is True   # background connect eventually lands


def test_only_one_connect_runs_at_a_time(monkeypatch):
    """Audit round 86: the page asks for the state again and again while a slow connect runs."""
    import threading
    from datev import inapp
    started, go = [], threading.Event()

    def slow(cls, *a, **k):
        started.append(1)
        go.wait(10)
        return FakeService()

    monkeypatch.setattr(inapp.DatevService, "connect", classmethod(slow))
    core = CoreApi()
    core._datev_mode = True
    try:
        for _ in range(5):
            assert core.datev_status()["connecting"] is True
    finally:
        go.set()
    _wait_connect(core)
    assert len(started) == 1 and core.datev_status()["connected"] is True


def test_write_back_uses_the_file_number_of_the_server(tmp_path):
    """Audit round 86: the number in a checkout path can be a working copy's („document_file not found“)."""
    checkout = tmp_path / GUID / "101.pdf"
    checkout.parent.mkdir(parents=True)
    checkout.write_bytes(_pdf(1))
    core = CoreApi()
    core._datev_mode, core._datev_connecting = True, True  # opened before the connection stands
    sid = core.open(path=str(checkout))["session"]
    assert core._datev_provenance(sid)["file_id"] == 101
    used = []

    class Service(FakeService):
        def writeback(self, prov, *a, **k):
            used.append(prov["file_id"])
            return {"ok": False, "verdict": "locked"}

    core._datev_connecting = False
    core._datev_service = Service(prov={"doc_guid": GUID, "file_id": 999, "structure_item_id": 5})
    core.datev_save_back(sid, confirmed=True)
    assert used == [999]


def test_open_normal_pdf_does_not_block_on_a_slow_connect(monkeypatch, tmp_path):
    # REGRESSION (v3.10.0 "start with pdf is slow"): a normal .pdf is NOT a DATEV checkout, so
    # opening it must never wait on (or even trigger) the connect — the checkout-path test gates
    # it. Open must return promptly even while a slow connect is in flight.
    from datev import inapp
    opened = threading.Event()
    waited = []
    monkeypatch.setattr(inapp.DatevService, "connect", classmethod(
        lambda cls, *a, **k: (waited.append(not opened.wait(60)), FakeService(prov=None))[1]))
    pdf = tmp_path / "normal.pdf"
    pdf.write_bytes(_pdf(1))
    core = CoreApi()
    core._datev_mode = True
    core.datev_status()                                # the connect is under way
    resp = core.open(path=str(pdf))
    with core._datev_lock:
        connecting = core._datev_connecting
    opened.set()
    assert resp["ok"] and connecting and not waited    # answered while the connect still ran
    assert "datev" not in resp                         # not a checkout → no provenance block


def test_failed_connect_does_not_retry_forever_and_reports_error(monkeypatch):
    # REGRESSION (audit): a failed background connect must SETTLE to the error state, not leave
    # datev_status() returning connecting:true forever while re-arming a fresh 20-30s SSO handshake
    # on every poll. After a failure, status reports the error and further polls start NO new connect.
    from datev import inapp
    calls = {"n": 0}

    def _fail(cls, *a, **k):
        calls["n"] += 1
        raise RuntimeError("DATEV host unreachable")
    monkeypatch.setattr(inapp.DatevService, "connect", classmethod(_fail))

    core = CoreApi()
    core._datev_mode = True
    core.datev_status()           # kicks off the (failing) background connect
    _wait_connect(core)
    st = core.datev_status()      # settled: error branch, not connecting-forever
    assert st["connected"] is False and "unreachable" in st.get("error", "")  # R2-1: the connect failure reason is surfaced
    assert st.get("connecting") is not True
    n = calls["n"]
    core.datev_status(); core.datev_status()   # further polls must NOT re-arm a connect
    _wait_connect(core)
    assert calls["n"] == n        # gated — no retry storm


def test_explicit_op_forces_one_retry_after_a_failure(monkeypatch):
    # A user-initiated op (block=True) MAY retry once after a failure (status polls do not).
    from datev import inapp
    calls = {"n": 0}

    def _fail(cls, *a, **k):
        calls["n"] += 1
        raise RuntimeError("unreachable")
    monkeypatch.setattr(inapp.DatevService, "connect", classmethod(_fail))
    core = CoreApi()
    core._datev_mode = True
    core.datev_status(); _wait_connect(core)   # first attempt fails → gated
    assert calls["n"] == 1
    core.datev_clients()                       # block=True op → forces a fresh attempt
    _wait_connect(core)
    assert calls["n"] == 2


def test_set_datev_mode_resets_connect_flags(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from datev import inapp
    monkeypatch.setattr(inapp.DatevService, "connect",
                        classmethod(lambda cls, *a, **k: FakeService(prov=None)))
    core = CoreApi()
    core._datev_failed = True
    core._datev_connecting = True   # simulate a stale in-flight flag
    core.set_datev_mode(True)
    with core._datev_lock:
        assert core._datev_failed is False
    _wait_connect(core)
    assert core.datev_status()["connected"] is True


def test_datev_status_connect_failed_reports_error(monkeypatch):
    core = CoreApi()
    core._datev_mode = True
    monkeypatch.setattr(core, "_datev_get_service", lambda: None)
    st = core.datev_status()
    assert st["datev_mode"] is True and st["connected"] is False
    assert "Verbindung" in st["error"]


def test_open_mode_off_never_calls_datev_service(tmp_path, monkeypatch):
    # the lazy gate: with DATEV mode off, open() must NEVER reach the service (which would
    # import the datev package). Stub it to raise — a clean open proves the gate holds.
    core = CoreApi()  # datev_mode default False
    monkeypatch.setattr(core, "_datev_get_service",
                        lambda: (_ for _ in ()).throw(AssertionError("must not connect")))
    resp = core.open(path=_belegtool(tmp_path))
    assert resp["ok"] and "datev" not in resp


def test_open_mode_off_does_not_import_datev_package(tmp_path):
    # STRUCTURAL lazy-gate proof: a mode-off launch must not leave the datev package in
    # sys.modules — a regressed top-level `import datev` would fail THIS even if behaviour looks
    # fine. Drop any datev.* imported by sibling test modules first so we measure the gate, then
    # RESTORE them in finally so this test can't pollute the (randomly-ordered) suite.
    import sys
    saved = {k: v for k, v in sys.modules.items() if k == "datev" or k.startswith("datev.")}
    for m in saved:
        del sys.modules[m]
    try:
        core = CoreApi()  # mode off
        core.open(path=_belegtool(tmp_path))
        assert "datev" not in sys.modules and "datev.inapp" not in sys.modules
    finally:
        sys.modules.update(saved)


def test_save_back_reestablished_baseline_ok_path_caches_baseline(tmp_path):
    # the OK-after-reopen branch: a reopened .belegtool (no live baseline) whose re-established
    # baseline matches → write-back succeeds and a baseline is cached for the session.
    prov = {"doc_guid": GUID, "file_id": 1, "structure_item_id": 2}
    wb = {"ok": True, "verdict": "ok", "new_file_id": 9001, "new_change_dt": "t1",
          "new_sha256": "h", "provenance": {**prov, "file_id": 9001}}
    core = _core_with_service(FakeService(prov=prov, writeback_result=wb))
    sid = core.open(path=_belegtool(tmp_path))["session"]
    core._datev_baseline.pop(sid, None)        # reopened-file state (no live baseline)
    res = core.datev_save_back(sid, confirmed=True)
    assert res["ok"] and res["verdict"] == "ok"
    assert sid in core._datev_baseline         # re-established + cached


def test_a_reestablished_baseline_is_kept_after_a_refusal(tmp_path):
    """Audit round 77: asked anew at every attempt, a change made in DATEV since would count as ours."""
    prov = {"doc_guid": GUID, "file_id": 1, "structure_item_id": 2}
    core = _core_with_service(FakeService(prov=prov, writeback_result={"ok": False, "verdict": "conflict_content"}))
    sid = core.open(path=_belegtool(tmp_path))["session"]
    core._datev_baseline.pop(sid, None)
    asked = []
    core._datev_reestablish_baseline = lambda *a: asked.append(1) or {
        "open_change_dt": "t0", "was_checked_out_at_open": False, "opened_sha256": "h"}
    for _ in range(2):
        assert core.datev_save_back(sid, confirmed=True)["verdict"] == "conflict_content"
    assert asked == [1] and core._datev_baseline[sid]["open_change_dt"] == "t0"


def test_set_datev_mode_true_drops_old_service_and_rebuilds(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from datev import inapp
    fresh = FakeService(prov=None)
    monkeypatch.setattr(inapp.DatevService, "connect", classmethod(lambda cls, *a, **k: fresh))
    core = CoreApi()
    core._datev_service = object()             # a stale "already built" instance
    core.set_datev_mode(True)                  # drops the stale one, connects in the background
    _wait_connect(core)
    assert core._datev_service is fresh         # old dropped, rebuilt


def test_datev_export_errors_when_export_yields_no_path(tmp_path, monkeypatch):
    prov = {"doc_guid": GUID, "file_id": 1, "structure_item_id": 2,
            "correspondence_partner_guid": "client-x"}
    svc = FakeService(prov=prov)
    core = _core_with_service(svc)
    sid = core.open(path=_belegtool(tmp_path))["session"]
    monkeypatch.setattr(core, "export", lambda *a, **k: {"ok": True})  # ok but no paths/path
    res = core.datev_export(sid)
    assert not res["ok"] and "Datei" in res["error"]
    assert svc.filed == []                     # nothing opened/filed (no open(None))


def test_save_back_conflict_returns_verdict_without_writing(tmp_path):
    prov = {"doc_guid": GUID, "file_id": 1, "structure_item_id": 2}
    core = _core_with_service(FakeService(
        prov=prov, writeback_result={"ok": False, "verdict": "conflict_changed"}))
    sid = core.open(path=_belegtool(tmp_path))["session"]
    res = core.datev_save_back(sid, confirmed=True)
    assert not res["ok"] and res["verdict"] == "conflict_changed"


def test_save_back_backup_failed_returns_verdict_for_local_fallback(tmp_path):
    # the package refuses to overwrite when its undo backup cannot be written (verdict backup_failed);
    # the host passes it through unchanged (non-ok -> UI offers the filesystem save), nothing marked saved.
    prov = {"doc_guid": GUID, "file_id": 1, "structure_item_id": 2}
    core = _core_with_service(FakeService(
        prov=prov, writeback_result={"ok": False, "verdict": "backup_failed", "error": "disk full"}))
    sid = core.open(path=_belegtool(tmp_path))["session"]
    res = core.datev_save_back(sid, confirmed=True)
    assert not res["ok"] and res["verdict"] == "backup_failed"
    assert core._datev_provenance(sid) == prov           # provenance/baseline untouched


def test_save_back_maybe_written_passes_through_adopts_nothing_and_is_not_guarded(tmp_path):
    # package verdict maybe_written (PUT failed with status None/>=500: DATEV may hold the edit).
    # The host passes it through unchanged (non-ok -> UI saves locally + shows the message), adopts
    # nothing, and a repeat is NOT blocked by a guard (the message is returned every time).
    prov = {"doc_guid": GUID, "file_id": 1, "structure_item_id": 2}
    svc = FakeService(prov=prov, writeback_result={"ok": False, "verdict": "maybe_written"})
    core = _core_with_service(svc)
    sid = core.open(path=_belegtool(tmp_path))["session"]
    for _ in range(2):
        res = core.datev_save_back(sid, confirmed=True)
        assert not res["ok"] and res["verdict"] == "maybe_written"
        assert "local_saved" not in res                      # local save is the UI's fallback step
        assert core._datev_provenance(sid) == prov           # nothing adopted
        assert core._datev_baseline[sid]["opened_sha256"] == "h0"  # baseline untouched


def test_datev_file_plain_error_before_sending_does_not_set_refile_guard(tmp_path):
    # DatevNotSent contract: a failure BEFORE anything was sent is a plain error (no created /
    # maybe_created) -> no refile guard; a second attempt must reach the service again.
    svc = FakeService(prov=None, file_result={"ok": False, "error": "x"})
    core = _core_with_service(svc)
    sid = core.open(path=_belegtool(tmp_path))["session"]
    res = core.datev_file(sid, mandant_number=10001, description="Beleg")
    assert not res["ok"] and res["error"] == "x" and not res.get("created_unlinked")
    again = core.datev_file(sid, mandant_number=10001, description="Beleg")
    assert again["error"] == "x" and len(svc.filed) == 2    # not refused by the guard


def test_save_back_not_connected_errors(tmp_path):
    core = _core_with_service(FakeService(prov=None))
    sid = core.open(path=_belegtool(tmp_path))["session"]
    res = core.datev_save_back(sid)
    assert not res["ok"] and "DATEV" in res["error"]


def test_save_back_rejects_crafted_provenance_before_any_server_call(tmp_path):
    # an untrusted .belegtool with a hostile datev dict (non-GUID / non-int) is refused
    # up front — the fake service's writeback is never reached.
    svc = FakeService(prov=None, writeback_result={"ok": True, "verdict": "ok"})
    core = _core_with_service(svc)
    sid = core.open(path=_belegtool(tmp_path))["session"]
    core._datev_set_provenance(sid, {"doc_guid": "not-a-guid", "file_id": "x"})
    res = core.datev_save_back(sid, confirmed=True)
    assert not res["ok"] and "gültig" in res["error"]


def test_close_session_frees_datev_baseline(tmp_path):
    prov = {"doc_guid": GUID, "file_id": 9085411, "structure_item_id": 9085409}
    core = _core_with_service(FakeService(prov=prov))
    sid = core.open(path=_belegtool(tmp_path))["session"]
    assert sid in core._datev_baseline           # captured on open
    core.close_session(sid)
    assert sid not in core._datev_baseline        # freed on close (no leak)


# --- file + export ---------------------------------------------------------
def test_datev_status_connected_merges_mode(tmp_path):
    core = _core_with_service(FakeService(prov=None))
    st = core.datev_status()
    assert st["datev_mode"] is True and st["connected"] is True
    assert st["feature"] == "DokAb" and st["keeps_revisions"] is False   # from svc.status()


def test_datev_file_persists_link_locally(tmp_path):
    # filing a not-connected doc must save the new DATEV link into the bound .belegtool, so
    # closing the window can't lose it (the doc is no longer at a re-derivable checkout path).
    svc = FakeService(prov=None)
    core = _core_with_service(svc)
    sid = core.open(path=_belegtool(tmp_path))["session"]
    path = core.document_path(sid)
    res = core.datev_file(sid, mandant_number=10001, description="Beleg")
    assert res["ok"] and res["local_saved"] == path
    reopened = CoreApi().open(path=path)            # the adopted link survived to disk
    assert reopened["tree"]["datev"]["doc_guid"] == "new-guid"


def test_datev_file_resolve_failure_returns_error(tmp_path):
    class Boom(FakeService):
        def resolve_client(self, number):
            raise RuntimeError("Mandant 999 unbekannt")
    core = _core_with_service(Boom(prov=None))
    sid = core.open(path=_belegtool(tmp_path))["session"]
    res = core.datev_file(sid, mandant_number=999)
    assert not res["ok"] and "unbekannt" in res["error"]


def test_datev_file_service_raise_returns_error_not_propagated(tmp_path):
    # Regression (round 9): svc.file_document() raising (DatevAuthError / network down / license)
    # must be caught and returned as {ok: False, verdict: 'error', ...} — NOT propagate uncaught
    # across the pywebview bridge as a raw rejection. Mirrors datev_save_back / datev_export guards.
    class Boom(FakeService):
        def file_document(self, *a, **k):
            raise RuntimeError("network down")
    core = _core_with_service(Boom(prov=None))
    sid = core.open(path=_belegtool(tmp_path))["session"]
    res = core.datev_file(sid, mandant_number=10001)
    assert not res["ok"] and res["verdict"] == "error" and "network down" in res["error"]


def test_datev_file_no_mandant_errors(tmp_path):
    core = _core_with_service(FakeService(prov=None))
    sid = core.open(path=_belegtool(tmp_path))["session"]
    res = core.datev_file(sid)                       # neither client_guid nor mandant_number
    assert not res["ok"] and "Mandant" in res["error"]


def test_datev_file_explicit_client_guid_skips_resolve(tmp_path):
    class NoResolve(FakeService):
        def resolve_client(self, number):
            raise AssertionError("resolve_client must not be called for an explicit guid")
    core = _core_with_service(NoResolve(prov=None))
    sid = core.open(path=_belegtool(tmp_path))["session"]
    res = core.datev_file(sid, client_guid="explicit-guid")
    assert res["ok"]
    assert core._datev_service.filed[0]["client_guid"] == "explicit-guid"


def test_datev_file_ok_but_local_save_fails_reports_local_error(tmp_path, monkeypatch):
    core = _core_with_service(FakeService(prov=None))
    sid = core.open(path=_belegtool(tmp_path))["session"]
    monkeypatch.setattr(core, "save", lambda *a, **k: {"ok": False, "error": "Datenträger voll"})
    res = core.datev_file(sid, mandant_number=10001)
    assert res["ok"]                                  # DATEV filing succeeded
    assert res.get("local_saved") is None and res["local_error"] == "Datenträger voll"


def test_datev_export_no_mandant_no_provenance_errors(tmp_path):
    core = _core_with_service(FakeService(prov=None))   # not connected → no same-client guid
    sid = core.open(path=_belegtool(tmp_path))["session"]
    res = core.datev_export(sid)                     # no mandant, nothing connected
    assert not res["ok"] and "Mandant" in res["error"]


def test_datev_export_resolve_failure_returns_error(tmp_path):
    class Boom(FakeService):
        def resolve_client(self, number):
            raise RuntimeError("resolve down")
    core = _core_with_service(Boom(prov=None))
    sid = core.open(path=_belegtool(tmp_path))["session"]
    res = core.datev_export(sid, mandant_number=999)
    assert not res["ok"] and "resolve down" in res["error"]


def test_datev_clients_lists_for_the_dropdown(tmp_path):
    core = _core_with_service(FakeService(prov=None))
    res = core.datev_clients()
    assert res["ok"] and res["clients"][0]["number"] == "10001"


def test_datev_clients_no_connection_disables_filing(monkeypatch):
    core = CoreApi()
    core._datev_mode = True
    monkeypatch.setattr(core, "_datev_get_service", lambda block=False, timeout=45.0: None)
    res = core.datev_clients()
    assert not res["ok"] and "Verbindung" in res["error"]   # no client data → UI disables filing


def test_datev_placements_lists_folders(tmp_path):
    core = _core_with_service(FakeService(prov=None))
    res = core.datev_placements()
    assert res["ok"] and res["folders"][0]["registers"][0]["id"] == 461


def test_datev_file_forwards_date_and_veranlagung(tmp_path):
    svc = FakeService(prov=None)
    core = _core_with_service(svc)
    sid = core.open(path=_belegtool(tmp_path))["session"]
    res = core.datev_file(sid, mandant_number=10001, document_date="2025-03-14T00:00:00",
                          fiscal_year=2025, fiscal_month=3)
    assert res["ok"]
    assert svc.filed[0]["document_date"] == "2025-03-14T00:00:00"
    assert svc.filed[0]["fiscal_year"] == 2025 and svc.filed[0]["fiscal_month"] == 3


def test_datev_file_creates_and_adopts_provenance(tmp_path):
    svc = FakeService(prov=None)
    core = _core_with_service(svc)
    sid = core.open(path=_belegtool(tmp_path))["session"]
    res = core.datev_file(sid, mandant_number=10001, description="Beleg")
    assert res["ok"]
    assert svc.filed[0]["client_guid"] == "same-client"        # resolved from the Mandant number
    assert core._datev_provenance(sid)["doc_guid"] == "new-guid"  # now connected


def test_datev_export_names_the_reason_when_nothing_was_filed(tmp_path):
    """Audit round 62: "Nur 0 von 1 Teil(en) … die bereits abgelegten bleiben in DATEV", without a reason."""
    svc = FakeService(prov={"doc_guid": GUID, "file_id": 1, "structure_item_id": 2,
                            "correspondence_partner_guid": "client-x"})

    def refused(*_a, **_k):
        raise OSError("Verbindung getrennt")
    svc.file_document = refused
    core = _core_with_service(svc)
    sid = core.open(path=_belegtool(tmp_path))["session"]
    assert core.datev_export(sid)["error"] == "Nichts nach DATEV abgelegt: Verbindung getrennt"


def test_datev_export_files_each_split_part(tmp_path):
    # a document with two top folders + a low split threshold → two part PDFs, each filed.
    big = Document(Node(name="root", is_folder=True, children=(
        Node(name="A", is_folder=True, children=(Node(name="a", original_data=_pdf(60), pdf_length=60),)),
        Node(name="B", is_folder=True, children=(Node(name="b", original_data=_pdf(60), pdf_length=60),)),
    )))
    path = str(tmp_path / "big.belegtool")
    save_belegtool(big, path)
    svc = FakeService(prov={"doc_guid": GUID, "file_id": 1, "structure_item_id": 2,
                            "correspondence_partner_guid": "client-x"})
    core = _core_with_service(svc)
    sid = core.open(path=path)["session"]
    res = core.datev_export(sid, options={"split_pages": 100, "split_level": "top"})
    assert res["ok"] and res["parts"] >= 2                     # split into >=2 parts
    assert len(svc.filed) == res["parts"]
    assert all(f["client_guid"] == "client-x" for f in svc.filed)  # same client, no Mandant given
    # each split part is its own document with a DISTINCT structure name + description
    assert len({f["structure_name"] for f in svc.filed}) == res["parts"]
    assert len({f["description"] for f in svc.filed}) == res["parts"]


def test_datev_export_split_descriptions_suffix_the_given_one(tmp_path):
    # with an explicit description each split part gets "<desc> — <label>" (distinct + traceable).
    big = Document(Node(name="root", is_folder=True, children=(
        Node(name="A", is_folder=True, children=(Node(name="a", original_data=_pdf(60), pdf_length=60),)),
        Node(name="B", is_folder=True, children=(Node(name="b", original_data=_pdf(60), pdf_length=60),)),
    )))
    path = str(tmp_path / "big.belegtool")
    save_belegtool(big, path)
    svc = FakeService(prov={"doc_guid": GUID, "file_id": 1, "structure_item_id": 2,
                            "correspondence_partner_guid": "client-x"})
    core = _core_with_service(svc)
    sid = core.open(path=path)["session"]
    res = core.datev_export(sid, options={"split_pages": 100, "split_level": "top"},
                            description="Gesamt")
    assert res["ok"] and res["parts"] >= 2
    descs = [f["description"] for f in svc.filed]
    assert all(d.startswith("Gesamt — ") for d in descs)       # suffixed with the part label
    assert len(set(descs)) == len(descs)                       # distinct


def test_datev_export_single_keeps_plain_description(tmp_path):
    # a single (non-split) export keeps the given description verbatim — no part suffix.
    svc = FakeService(prov={"doc_guid": GUID, "file_id": 1, "structure_item_id": 2,
                            "correspondence_partner_guid": "client-x"})
    core = _core_with_service(svc)
    sid = core.open(path=_belegtool(tmp_path))["session"]
    res = core.datev_export(sid, description="Rechnung 2024")
    assert res["ok"] and res["parts"] == 1
    assert svc.filed[0]["description"] == "Rechnung 2024"


def test_datev_export_short_circuits_when_pdf_export_fails(tmp_path, monkeypatch):
    # if the underlying PDF export fails, datev_export returns that error and files NOTHING.
    prov = {"doc_guid": GUID, "file_id": 1, "structure_item_id": 2,
            "correspondence_partner_guid": "client-x"}
    svc = FakeService(prov=prov)
    core = _core_with_service(svc)
    sid = core.open(path=_belegtool(tmp_path))["session"]
    monkeypatch.setattr(core, "export",
                        lambda *a, **k: {"ok": False, "error": "nichts zu exportieren"})
    res = core.datev_export(sid)
    assert not res["ok"] and res["error"] == "nichts zu exportieren"
    assert svc.filed == []


def test_datev_export_sanitizes_hostile_document_name(tmp_path):
    # a document name with path separators / traversal must not write outside the temp dir
    # (datev_export builds a real temp path from the name — no native dialog to vet it).
    prov = {"doc_guid": GUID, "file_id": 1, "structure_item_id": 2,
            "correspondence_partner_guid": "client-x"}
    svc = FakeService(prov=prov)
    core = _core_with_service(svc)
    resp = core.open(path=_belegtool(tmp_path))
    sid = resp["session"]
    root_id = resp["tree"]["id"]
    core.dispatch(sid, {"type": "Rename", "node_id": root_id, "name": "../../evil/name"})
    res = core.datev_export(sid)  # single PDF (no split) — must not raise or escape
    assert res["ok"] and len(svc.filed) == 1


def test_datev_export_sanitizes_reserved_device_name(tmp_path):
    # a Windows reserved device name ("NUL") as the document name must not become the temp file
    # base — _safe_filename falls back to the default (datev_export is a distinct caller of it).
    prov = {"doc_guid": GUID, "file_id": 1, "structure_item_id": 2,
            "correspondence_partner_guid": "client-x"}
    svc = FakeService(prov=prov)
    core = _core_with_service(svc)
    resp = core.open(path=_belegtool(tmp_path))
    sid = resp["session"]
    core.dispatch(sid, {"type": "Rename", "node_id": resp["tree"]["id"], "name": "NUL"})
    res = core.datev_export(sid)
    assert res["ok"] and len(svc.filed) == 1
    assert svc.filed[0]["structure_name"].split(".")[0].upper() != "NUL"   # not a device name


def test_datev_export_partial_failure_reports_how_many_landed(tmp_path):
    # one split part fails to file → ok:false WITH detail (the OK parts already landed in
    # DokAb, no rollback), not a silent generic failure.
    big = Document(Node(name="root", is_folder=True, children=(
        Node(name="A", is_folder=True, children=(Node(name="a", original_data=_pdf(60), pdf_length=60),)),
        Node(name="B", is_folder=True, children=(Node(name="b", original_data=_pdf(60), pdf_length=60),)),
    )))
    path = str(tmp_path / "big.belegtool")
    save_belegtool(big, path)
    svc = FakeService(prov={"doc_guid": GUID, "file_id": 1, "structure_item_id": 2,
                            "correspondence_partner_guid": "client-x"},
                      fail_file_calls={1})  # second part fails
    core = _core_with_service(svc)
    sid = core.open(path=path)["session"]
    res = core.datev_export(sid, options={"split_pages": 100, "split_level": "top"})
    assert not res["ok"]
    assert res.get("filed_ok") == res.get("parts", 0) - 1, res     # all but one landed
    assert "von" in res["error"]                               # "Nur X von Y …"
    assert any(f["ok"] for f in res["filed"]) and any(not f["ok"] for f in res["filed"])


# --- audit r1: D1 (Save As breaks the link), D2 (provenance survives undo), D6 (export warning) ---
def _linked_core(tmp_path):
    prov = {"doc_guid": GUID, "file_id": 1, "structure_item_id": 2,
            "correspondence_partner_guid": "client-x", "source_name": "R.pdf"}
    core = _core_with_service(FakeService(prov=prov))
    sid = core.open(path=_belegtool(tmp_path))["session"]
    assert core._datev_provenance(sid) is not None
    return core, sid


def test_save_as_clears_datev_link_and_copy_carries_none(tmp_path):
    from core.bridge import load_belegtool
    core, sid = _linked_core(tmp_path)
    other = str(tmp_path / "copy.belegtool")
    assert core.save(sid, other)["ok"]
    assert core._datev_provenance(sid) is None
    assert sid not in core._datev_baseline
    assert load_belegtool(other).root.datev is None          # the copy is not linked either
    res = core.datev_save_back(sid)
    assert not res["ok"] and "verkn" in res["error"]


def test_save_in_place_keeps_datev_link(tmp_path):
    core, sid = _linked_core(tmp_path)
    assert core.save(sid, core.document_path(sid))["ok"]
    assert core._datev_provenance(sid) is not None
    assert sid in core._datev_baseline


def test_provenance_survives_undo_redo(tmp_path):
    core, sid = _linked_core(tmp_path)
    leaf = core._sessions[sid].document.root.children[0].id
    assert core.dispatch(sid, {"type": "Rename", "node_id": leaf, "name": "neu"})["ok"]
    core._datev_set_provenance(sid, dict(core._datev_provenance(sid), file_id=9001))
    core.undo(sid)
    assert core._datev_provenance(sid)["file_id"] == 9001
    core.redo(sid)
    assert core._datev_provenance(sid)["file_id"] == 9001


def test_datev_export_passes_the_export_warning_through(tmp_path, monkeypatch):
    # D6 (export warning must not vanish) + DV-2 (merge decision 2026-11-29: an incomplete
    # export is never filed into the revision-less DokAb): the warning reaches the caller
    # and NOTHING is filed.
    core, sid = _linked_core(tmp_path)
    out = tmp_path / "p.pdf"
    out.write_bytes(_pdf())
    monkeypatch.setattr(core, "export", lambda *a, **k: {
        "ok": True, "paths": [str(out)], "warning": "Seitenausschnitt fehlgeschlagen"})
    res = core.datev_export(sid)
    assert res["ok"] is False and res["warning"] == "Seitenausschnitt fehlgeschlagen"


# --- audit r7 (D1/D2/D3) ----------------------------------------------------
def _slow_service(gate, entered):
    class Slow(FakeService):
        def file_document(self, *a, **k):
            entered.set()
            gate.wait(10)
            return super().file_document(*a, **k)
    return Slow(prov=None)


def test_r7_d1_datev_file_does_not_adopt_into_a_replaced_session(tmp_path):
    # While A is filed (slow upload) the user opens B in the same window: A's provenance
    # must NOT land in B (tree, disk) -- the result is flagged stale instead.
    import threading
    gate, entered = threading.Event(), threading.Event()
    core = _core_with_service(_slow_service(gate, entered))
    a, b = _belegtool(tmp_path, "A"), _belegtool(tmp_path, "B")
    sid = core.open(path=a)["session"]
    res = {}
    th = threading.Thread(target=lambda: res.update(core.datev_file(sid, mandant_number=10001)))
    th.start()
    assert entered.wait(30)
    core.open(sid, b)
    gate.set()
    th.join(10)
    assert res.get("ok") and res.get("stale") is True and res.get("local_saved") is None
    assert not core.doc_state(sid)["tree"].get("datev")
    assert not CoreApi().open(path=b)["tree"].get("datev")


def test_r7_d1_stale_filing_never_overwrites_a_plain_pdf(tmp_path):
    import threading
    gate, entered = threading.Event(), threading.Event()
    core = _core_with_service(_slow_service(gate, entered))
    sid = core.open(path=_belegtool(tmp_path, "A"))["session"]
    pdf_b = tmp_path / "B.pdf"
    pdf_b.write_bytes(_pdf(1))
    before = pdf_b.read_bytes()
    th = threading.Thread(target=lambda: core.datev_file(sid, mandant_number=10001))
    th.start()
    assert entered.wait(30)
    core.open(sid, str(pdf_b))
    gate.set()
    th.join(30)
    assert pdf_b.read_bytes() == before


def test_r7_d2_datev_file_refuses_an_already_linked_document(tmp_path):
    prov = {"doc_guid": "g", "file_id": 1, "structure_item_id": 2,
            "correspondence_partner_guid": "c"}
    svc = FakeService(prov=prov)
    core = _core_with_service(svc)
    sid = core.open(path=_belegtool(tmp_path))["session"]
    core._datev_set_provenance(sid, prov)
    res = core.datev_file(sid, mandant_number=10001, description="x")
    assert res["ok"] is False and "verknüpft" in res["error"]
    assert svc.filed == []


def test_r7_d3_second_filing_while_one_runs_is_refused(tmp_path):
    import threading
    gate, entered = threading.Event(), threading.Event()
    svc = _slow_service(gate, entered)
    core = _core_with_service(svc)
    sid = core.open(path=_belegtool(tmp_path))["session"]
    th = threading.Thread(target=lambda: core.datev_export(sid, mandant_number=10001))
    th.start()
    assert entered.wait(30)
    r2 = core.datev_export(sid, mandant_number=10001)
    r3 = core.datev_file(sid, mandant_number=10001)
    gate.set()
    th.join(10)
    assert r2["ok"] is False and "läuft bereits" in r2["error"]
    assert r3["ok"] is False and "läuft bereits" in r3["error"]
    assert len(svc.filed) == 1
    # the guard is released afterwards
    assert core.datev_export(sid, mandant_number=10001)["ok"] is True


def test_r7n1_datev_file_releases_busy_even_when_it_raises(tmp_path):
    core = _core_with_service(FakeService())
    sid = core.open(path=_belegtool(tmp_path))["session"]

    def boom(*a, **k):
        raise RuntimeError("upload exploded")
    orig = core._datev_file_locked
    core._datev_file_locked = boom
    with pytest.raises(RuntimeError):
        core.datev_file(sid, mandant_number=10001, description="x")
    assert sid not in core._datev_busy
    core._datev_file_locked = orig
    res = core.datev_file(sid, mandant_number=10001, description="x")
    assert "läuft bereits" not in (res.get("error") or "")


def test_r7n1_datev_file_releases_busy_after_a_normal_run(tmp_path):
    core = _core_with_service(FakeService())
    sid = core.open(path=_belegtool(tmp_path))["session"]
    core.datev_file(sid, mandant_number=10001, description="x")
    assert sid not in core._datev_busy


# --- DV-1: Save As breaks the DATEV link; in-place Save keeps it -------------
_PROV = {"doc_guid": GUID, "file_id": 1, "structure_item_id": 2,
         "correspondence_partner_guid": "client-x"}


def test_save_as_clears_datev_provenance_and_baseline(tmp_path):
    from core.bridge import load_belegtool
    svc = FakeService(prov=_PROV)
    core = _core_with_service(svc)
    orig = _belegtool(tmp_path, "orig")
    sid = core.open(path=orig)["session"]
    assert core._datev_provenance(sid) is not None and sid in core._datev_baseline
    copy = str(tmp_path / "copy.belegtool")
    assert core.save(sid, copy)["ok"]
    assert core._datev_provenance(sid) is None
    assert sid not in core._datev_baseline
    assert load_belegtool(copy).root.datev is None          # the copy carries no link
    assert core.datev_save_back(sid).get("ok") is not True   # no write-back to the original doc


def test_in_place_save_keeps_datev_provenance(tmp_path):
    from core.bridge import load_belegtool
    svc = FakeService(prov=_PROV)
    core = _core_with_service(svc)
    orig = _belegtool(tmp_path, "orig")
    sid = core.open(path=orig)["session"]
    assert core.save(sid, orig)["ok"]
    assert core._datev_provenance(sid) is not None
    assert sid in core._datev_baseline
    assert load_belegtool(orig).root.datev is not None


# --- DV-2: an export warning (incomplete pages) must stop the DATEV filing ---
def test_datev_export_refuses_to_file_when_export_warns(tmp_path, monkeypatch):
    svc = FakeService(prov=_PROV)
    core = _core_with_service(svc)
    sid = core.open(path=_belegtool(tmp_path))["session"]

    def fake_export(session, path, node_ids=None, options=None):
        with open(path, "wb") as f:
            f.write(_pdf(1))
        return {"ok": True, "path": path, "paths": [path],
                "warning": "bad: Seiten fehlen im Export"}
    monkeypatch.setattr(core, "export", fake_export)
    res = core.datev_export(sid)
    assert res["ok"] is False
    assert "Seiten fehlen" in res["error"]
    assert svc.filed == []


# --- R2-2 host side: "created but unlinked" must never be silently re-filed ---------------
CREATED_UNLINKED = {"ok": False, "created": True, "linked": False, "file_id": 7,
                    "error": "NICHT erneut ablegen, in DATEV prüfen"}


def test_datev_file_created_unlinked_sets_host_warning_and_no_provenance(tmp_path):
    svc = FakeService(prov=None, file_result=dict(CREATED_UNLINKED))
    core = _core_with_service(svc)
    sid = core.open(path=_belegtool(tmp_path))["session"]
    res = core.datev_file(sid, mandant_number=10001, description="Beleg")
    assert not res["ok"] and res["created_unlinked"] is True
    assert res["error"] == "In DATEV angelegt, aber nicht verknüpft — NICHT erneut ablegen, bitte zuerst in DATEV prüfen."
    assert core.open(path=core.document_path(sid))["tree"].get("datev") is None  # nothing adopted


def test_datev_file_repeat_after_created_unlinked_is_refused_unless_forced(tmp_path):
    svc = FakeService(prov=None, file_result=dict(CREATED_UNLINKED))
    core = _core_with_service(svc)
    sid = core.open(path=_belegtool(tmp_path))["session"]
    core.datev_file(sid, mandant_number=10001)
    assert len(svc.filed) == 1
    res = core.datev_file(sid, mandant_number=10001)
    assert not res["ok"] and res["created_unlinked"] is True and len(svc.filed) == 1  # no 2nd POST
    assert "bereits" in res["error"]
    core.datev_file(sid, mandant_number=10001, force_refile=True)  # explicit confirmation
    assert len(svc.filed) == 2


def test_switching_datev_off_and_on_does_not_allow_a_second_filing(tmp_path, monkeypatch):
    """Audit round 83: that is how one connects anew after an error, right after an uncertain filing."""
    svc = FakeService(prov=None, file_result=dict(CREATED_UNLINKED))
    core = _core_with_service(svc)
    sid = core.open(path=_belegtool(tmp_path))["session"]
    core.datev_file(sid, mandant_number=10001)
    monkeypatch.setattr(core, "_datev_start_connect", lambda force=False: None)
    assert core.set_datev_mode(False)["ok"] and core.set_datev_mode(True)["ok"]
    core._datev_service = svc
    res = core.datev_file(sid, mandant_number=10001)
    assert not res["ok"] and res["created_unlinked"] is True and len(svc.filed) == 1


def test_datev_file_created_unlinked_state_cleared_on_close_and_reopen(tmp_path):
    svc = FakeService(prov=None, file_result=dict(CREATED_UNLINKED))
    core = _core_with_service(svc)
    p = _belegtool(tmp_path)
    sid = core.open(path=p)["session"]
    core.datev_file(sid, mandant_number=10001)
    core.open(session=sid, path=p)                       # open clears
    core.datev_file(sid, mandant_number=10001)
    assert len(svc.filed) == 2
    core.close_session(sid)
    assert sid not in core._datev_created_unlinked


def test_datev_file_old_package_without_created_is_unchanged(tmp_path):
    svc = FakeService(prov=None, file_result={"ok": False, "error": "boom"})
    core = _core_with_service(svc)
    sid = core.open(path=_belegtool(tmp_path))["session"]
    r1 = core.datev_file(sid, mandant_number=10001)
    r2 = core.datev_file(sid, mandant_number=10001)
    assert r1["error"] == "boom" and r2["error"] == "boom" and len(svc.filed) == 2


def test_datev_export_counts_created_unlinked_separately_and_blocks_reexport(tmp_path):
    big = Document(Node(name="root", is_folder=True, children=(
        Node(name="A", is_folder=True, children=(Node(name="a", original_data=_pdf(60), pdf_length=60),)),
        Node(name="B", is_folder=True, children=(Node(name="b", original_data=_pdf(60), pdf_length=60),)),
    )))
    path = str(tmp_path / "big.belegtool")
    save_belegtool(big, path)

    class Svc(FakeService):
        def file_document(self, data, **k):
            super().file_document(data, **k)
            return dict(CREATED_UNLINKED) if len(self.filed) == 2 else {
                "ok": True, "provenance": {"doc_guid": "g1", "file_id": 1, "structure_item_id": 2}}
    svc = Svc(prov={"doc_guid": GUID, "file_id": 1, "structure_item_id": 2,
                    "correspondence_partner_guid": "client-x"})
    core = _core_with_service(svc)
    sid = core.open(path=path)["session"]
    opts = {"split_pages": 100, "split_level": "top"}
    res = core.datev_export(sid, options=opts)
    assert not res["ok"] and res.get("filed_ok") == 1 and res["created_unlinked"] == 1, res
    assert res["filed"][1]["created"] is True and res["filed"][1]["doc_guid"] is None
    assert "NICHT erneut exportieren" in res["error"] and "1 von 2" in res["error"]
    n = len(svc.filed)
    again = core.datev_export(sid, options=opts)
    assert not again["ok"] and again["created_unlinked"] and len(svc.filed) == n
    res = core.datev_export(sid, options=opts, force_refile=True)
    assert len(svc.filed) > n, res


# --- maybe_created (datev-dokab PR #2): a create that timed out / 5xx — the document MAY exist -------
MAYBE_CREATED = {"ok": False, "maybe_created": True, "error": "timeout"}
MAYBE_MSG = "In DATEV möglicherweise angelegt — NICHT erneut ablegen, bitte zuerst in DATEV prüfen."


def test_datev_file_maybe_created_warns_and_blocks_repeat(tmp_path):
    svc = FakeService(prov=None, file_result=dict(MAYBE_CREATED))
    core = _core_with_service(svc)
    sid = core.open(path=_belegtool(tmp_path))["session"]
    res = core.datev_file(sid, mandant_number=10001, description="Beleg")
    assert not res["ok"] and res["created_unlinked"] is True and res["error"] == MAYBE_MSG
    again = core.datev_file(sid, mandant_number=10001)
    assert not again["ok"] and again["created_unlinked"] and len(svc.filed) == 1
    core.datev_file(sid, mandant_number=10001, force_refile=True)
    assert len(svc.filed) == 2


def test_datev_export_counts_maybe_created_separately(tmp_path):
    big = Document(Node(name="root", is_folder=True, children=(
        Node(name="A", is_folder=True, children=(Node(name="a", original_data=_pdf(60), pdf_length=60),)),
        Node(name="B", is_folder=True, children=(Node(name="b", original_data=_pdf(60), pdf_length=60),)),
    )))
    path = str(tmp_path / "big.belegtool")
    save_belegtool(big, path)

    class Svc(FakeService):
        def file_document(self, data, **k):
            super().file_document(data, **k)
            return dict(MAYBE_CREATED) if len(self.filed) == 2 else {
                "ok": True, "provenance": {"doc_guid": "g1", "file_id": 1, "structure_item_id": 2}}
    svc = Svc(prov={"doc_guid": GUID, "file_id": 1, "structure_item_id": 2,
                    "correspondence_partner_guid": "client-x"})
    core = _core_with_service(svc)
    sid = core.open(path=path)["session"]
    opts = {"split_pages": 100, "split_level": "top"}
    res = core.datev_export(sid, options=opts)
    assert not res["ok"] and res.get("filed_ok") == 1 and res["maybe_created"] == 1, res
    assert "möglicherweise in DATEV angelegt" in res["error"] and "NICHT erneut exportieren" in res["error"]
    n = len(svc.filed)
    again = core.datev_export(sid, options=opts)
    assert not again["ok"] and again["created_unlinked"] and len(svc.filed) == n


def test_datev_status_returns_stored_connect_error(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from datev import inapp
    def boom(cls, *a, **k):
        raise RuntimeError("datev.config.json kaputt")
    monkeypatch.setattr(inapp.DatevService, "connect", classmethod(boom))
    core = CoreApi()
    core._datev_mode = True
    core._datev_start_connect()
    _wait_connect(core)
    st = core.datev_status()
    assert st["connected"] is False and "kaputt" in st["error"]
    core2 = CoreApi()
    core2._datev_mode = True
    core2._datev_failed = True
    assert core2.datev_status()["error"] == "Keine Verbindung zur DATEV-Schnittstelle."


# --- a transient server error while (re)building a baseline must not stick --------------------------
class _FlakyClient:
    """DATEVconnect fake whose named read fails exactly once."""

    def __init__(self, raw, fail):
        self.raw, self.fail = raw, fail

    def _once(self, name):
        if self.fail == name:
            self.fail = None
            raise RuntimeError("transient")

    def get_document(self, g):
        self._once("get_document")
        return {"change_date_time": "t0", "checked_out": False, "correspondence_partner_guid": "client-x"}

    def get_document_file(self, f):
        return self.raw

    def list_structure_items(self, g):
        self._once("list_structure_items")
        return [{"id": 9085409, "document_file_id": 9085411}]

    def upload_document_file(self, data):
        return 9001

    def update_structure_item(self, g, sid, f, revision_comment=None):
        return {"http_status": 204}


@pytest.mark.parametrize("fail", ["get_document", "list_structure_items"])
def test_deferred_baseline_is_retried_after_a_transient_server_error(tmp_path, fail):
    from datev.inapp import DatevService
    raw = _pdf(1)
    checkout = tmp_path / GUID / "9085411.pdf"
    checkout.parent.mkdir(parents=True)
    checkout.write_bytes(raw)
    core = CoreApi()
    core._datev_mode = True
    core._datev_connecting = True
    core._datev_service = None
    sid = core.open(path=str(checkout))["session"]
    core._datev_connecting = False
    core._datev_service = DatevService(_FlakyClient(raw, fail))
    assert core.datev_save_back(sid, confirmed=True)["ok"] is False
    res = core.datev_save_back(sid, confirmed=True)
    assert res["ok"] and res["verdict"] == "ok", res


def test_reestablished_baseline_without_server_stamp_is_not_cached(tmp_path, monkeypatch):
    from datev.inapp import DatevService
    core = CoreApi()
    core._datev_mode = True
    sid = core.open(path=_belegtool(tmp_path))["session"]
    core._datev_set_provenance(sid, {"doc_guid": GUID, "file_id": 9085411, "structure_item_id": 9085409})
    raw = core._datev_effective_bytes(sid)
    monkeypatch.setattr(core, "_datev_effective_bytes", lambda s: raw)  # server file == opened bytes
    core._datev_service = DatevService(_FlakyClient(raw, "get_document"))
    assert core.datev_save_back(sid, confirmed=True)["ok"] is False
    res = core.datev_save_back(sid, confirmed=True)
    assert res["ok"] and res["verdict"] == "ok", res


@pytest.mark.parametrize("early", ["connecting", "mode off"])
def test_export_for_the_same_client_after_a_checkout_opened_before_the_connection(tmp_path, early):
    """Audit round 58: the client is read from DATEV only when the connection stands; the export did
    not ask again and refused with "Kein Mandant angegeben." for good."""
    checkout = tmp_path / GUID / "900.pdf"
    checkout.parent.mkdir(parents=True)
    checkout.write_bytes(_pdf(1))
    core = CoreApi()
    core._datev_mode = early == "connecting"
    core._datev_connecting = core._datev_mode
    core._datev_service = None
    sid = core.open(path=str(checkout))["session"]
    svc = FakeService(prov={"doc_guid": GUID, "file_id": 901, "structure_item_id": 5,
                            "correspondence_partner_guid": "client-x"})
    core._datev_mode, core._datev_connecting, core._datev_service = True, False, svc
    res = core.datev_export(sid)
    assert res["ok"], res
    assert [f["client_guid"] for f in svc.filed] == ["client-x"]
