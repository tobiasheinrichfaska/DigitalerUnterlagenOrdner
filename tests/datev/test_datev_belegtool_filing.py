# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""A BelegTool working document goes to DATEV as the full .belegtool file (tree +
variant attachments, ``.belegtool`` name), a plain PDF stays a PDF (fake DatevService)."""

import io

import fitz
import pikepdf
import pytest

from core.api import CoreApi
from core.bridge import save_belegtool
from core.model import Document, Node
from test_datev_coreapi import GUID, FakeService, _core_with_service, _pdf


def _scan():
    """One page holding a noisy colour image: compression finds smaller variants for it."""
    import os
    pix = fitz.Pixmap(fitz.csRGB, 600, 800, os.urandom(600 * 800 * 3), False)
    d = fitz.open()
    d.new_page(width=595, height=842).insert_image(fitz.Rect(0, 0, 595, 842), pixmap=pix)
    data = d.tobytes()
    d.close()
    return data


def _nested_doc():
    return Document(Node(name="root", is_folder=True, children=(
        Node(name="a", original_data=_scan(), pdf_length=1),
        Node(name="sub", is_folder=True, children=(
            Node(name="b", original_data=_pdf(2), pdf_length=2),
        )),
    )))


def _shape(node):
    return (node["name"], node["is_folder"], node["status"], tuple(node.get("tags") or ()),
            tuple(_shape(c) for c in node["children"]))


def _reopen(tmp_path, data):
    path = tmp_path / "from_datev.belegtool"
    path.write_bytes(data)
    resp = CoreApi().open(path=str(path))
    assert resp["ok"] and "warning" not in resp, resp
    return resp["tree"]


def _structured_session(tmp_path, filename, svc):
    """Open a nested structured file, make an UNSAVED change, compute variants for one leaf."""
    path = tmp_path / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    save_belegtool(_nested_doc(), str(path))
    core = _core_with_service(svc)
    resp = core.open(path=str(path))
    sid = resp["session"]
    leaf = resp["tree"]["children"][0]["id"]
    assert core.dispatch(sid, {"type": "Rename", "node_id": leaf, "name": "neu benannt"})["ok"]
    assert core.compress_options(sid, leaf, 72)["ok"]
    return core, sid


def _assert_full_belegtool(core, sid, tmp_path, data):
    assert b"/JSONStructure" in data
    with pikepdf.open(io.BytesIO(data)) as pdf:
        assert any(n.startswith("variant_") for n in pdf.attachments)
    current = core.doc_state(sid)["tree"]
    reopened = _reopen(tmp_path, data)
    assert [_shape(c) for c in reopened["children"]] == [_shape(c) for c in current["children"]]
    assert reopened["children"][0]["name"] == "neu benannt"  # the unsaved change is in it


def test_a_working_document_without_pages_is_not_filed(tmp_path):  # audit round 86
    path = tmp_path / "leer.belegtool"
    save_belegtool(Document(Node(name="root", is_folder=True, children=(Node(name="Leer", is_folder=True),))), str(path))
    svc = FakeService(prov=None)
    core = _core_with_service(svc)
    res = core.datev_file(core.open(path=str(path))["session"], client_guid="c", description="Ablage")
    assert not res["ok"] and res["error"] and not svc.filed


@pytest.mark.parametrize("filename", ["Mappe.belegtool", "Mappe.pdf"])
def test_datev_file_hands_over_the_full_belegtool_file(tmp_path, filename):
    svc = FakeService(prov=None)
    core, sid = _structured_session(tmp_path, filename, svc)
    res = core.datev_file(sid, client_guid="c", description="Ablage")
    assert res["ok"], res
    assert svc.filed[0]["structure_name"] == "Mappe.belegtool"
    _assert_full_belegtool(core, sid, tmp_path, svc.filed[0]["data"])


@pytest.mark.parametrize("filename", ["Mappe.belegtool", "Mappe.pdf", f"{GUID}/9085411"])
def test_datev_save_back_hands_over_the_full_belegtool_file(tmp_path, filename):
    prov = {"doc_guid": GUID, "file_id": 9085411, "structure_item_id": 9085409}
    svc = FakeService(prov=prov, writeback_result={
        "ok": True, "verdict": "ok", "new_file_id": 2, "new_change_dt": "t1", "new_sha256": "h",
        "provenance": {**prov, "file_id": 2}})
    core, sid = _structured_session(tmp_path, filename, svc)
    res = core.datev_save_back(sid, confirmed=True)
    assert res["ok"], res
    _assert_full_belegtool(core, sid, tmp_path, svc.writeback_bytes)
    with open(res["local_saved"], "rb") as f:
        assert b"/JSONStructure" in f.read()  # the local copy keeps the tree


def _plain(tmp_path):
    pdf = tmp_path / "Rechnung.pdf"
    pdf.write_bytes(_pdf(1))
    return str(pdf)


def _assert_plain_pdf(svc, name):
    assert svc.filed[0]["structure_name"] == name
    assert b"/JSONStructure" not in svc.filed[0]["data"]


def test_datev_file_plain_pdf_stays_a_pdf(tmp_path):
    svc = FakeService(prov=None)
    core = _core_with_service(svc)
    sid = core.open(path=_plain(tmp_path))["session"]
    assert core.datev_file(sid, client_guid="c")["ok"]
    _assert_plain_pdf(svc, "Rechnung.pdf")


def test_datev_file_reused_session_forgets_the_belegtool_origin(tmp_path):
    path = str(tmp_path / "Mappe.belegtool")
    save_belegtool(_nested_doc(), path)
    svc = FakeService(prov=None)
    core = _core_with_service(svc)
    sid = core.open(path=path)["session"]
    assert core.open(path=_plain(tmp_path), session=sid)["ok"]
    assert core.datev_file(sid, client_guid="c")["ok"]
    _assert_plain_pdf(svc, "Rechnung.pdf")


def test_datev_file_unsaved_session_without_belegtool_source_is_unchanged(tmp_path):
    svc = FakeService(prov=None)
    core = _core_with_service(svc)
    sid = core.open()["session"]
    assert core.import_paths(sid, [_plain(tmp_path)])["ok"]
    assert core.datev_file(sid, client_guid="c")["ok"]
    assert svc.filed[0]["structure_name"].endswith(".pdf")
    assert b"/JSONStructure" not in svc.filed[0]["data"]


def test_datev_file_after_the_first_save_is_a_belegtool_file(tmp_path):
    svc = FakeService(prov=None)
    core = _core_with_service(svc)
    sid = core.open()["session"]
    assert core.import_paths(sid, [_plain(tmp_path)])["ok"]
    assert core.save(sid, str(tmp_path / "Ordner.belegtool"))["ok"]
    assert core.datev_file(sid, client_guid="c")["ok"]
    assert svc.filed[0]["structure_name"] == "Ordner.belegtool"
    assert b"/JSONStructure" in svc.filed[0]["data"]


@pytest.mark.parametrize("name", ["Mappe.belegtool", ""])
def test_checkout_write_back_twice_then_a_foreign_change(tmp_path, name):
    """The .belegtool bytes differ between serialisations: the guard must compare the raw
    checkout / the stored upload (no false conflict) and still see a foreign change."""
    from datev.inapp import DatevService
    folder = tmp_path / GUID
    checkout = folder / "9085411" / name if name else folder / "9085411"
    checkout.parent.mkdir(parents=True)
    save_belegtool(_nested_doc(), str(checkout))

    class _Client:
        def __init__(self):
            self.files = {9085411: checkout.read_bytes()}
            self.current = 9085411

        def get_document(self, g):
            return {"change_date_time": "t0", "checked_out": False}

        def get_document_file(self, f):
            return self.files[f]

        def list_structure_items(self, g):
            return [{"id": 9085409, "document_file_id": self.current}]

        def upload_document_file(self, data):
            new_id = 9001 + len(self.files)
            self.files[new_id] = bytes(data)
            return new_id

        def update_structure_item(self, g, sid, f, revision_comment=None):
            self.current = f
            return {"http_status": 204}

    client = _Client()
    core = _core_with_service(DatevService(client))
    core._datev_backup_dir = lambda: str(tmp_path / "backup")
    resp = core.open(path=str(checkout))
    sid, leaf = resp["session"], resp["tree"]["children"][0]["id"]

    for new_name in ("erste", "zweite"):
        assert core.dispatch(sid, {"type": "Rename", "node_id": leaf, "name": new_name})["ok"]
        res = core.datev_save_back(sid, confirmed=True)
        assert res["ok"] and res["verdict"] == "ok", res
        assert _reopen(tmp_path, client.files[client.current])["children"][0]["name"] == new_name

    client.files[client.current] += b"\n% foreign change"
    stored = client.current
    assert core.datev_save_back(sid, confirmed=True)["verdict"] == "conflict_content"
    assert client.current == stored


def test_datev_export_of_a_belegtool_file_stays_a_flat_pdf(tmp_path):
    path = str(tmp_path / "Mappe.belegtool")
    save_belegtool(_nested_doc(), path)
    svc = FakeService(prov=None)
    core = _core_with_service(svc)
    sid = core.open(path=path)["session"]
    assert core.datev_export(sid, client_guid="c")["ok"]
    assert svc.filed[0]["structure_name"].endswith(".pdf")
    assert b"/JSONStructure" not in svc.filed[0]["data"]


@pytest.mark.parametrize("form", [False, True])
@pytest.mark.parametrize("way", ["file", "save_back"])
def test_nothing_is_sent_when_pages_would_be_missing(tmp_path, monkeypatch, way, form):
    """Audit round 33: an entry whose pages cannot be copied was only logged; DATEV got the rest."""
    import formats.pdf_node as pdf_node
    prov = {"doc_guid": GUID, "file_id": 9085411, "structure_item_id": 9085409}
    svc = FakeService(prov=None if way == "file" else prov,
                      writeback_result={"ok": True, "verdict": "ok", "provenance": prov})
    core = _core_with_service(svc)
    sid = core.open(path=_plain(tmp_path))["session"]
    extra = tmp_path / "zwei.pdf"
    extra.write_bytes(_pdf(2))
    assert core.import_paths(sid, [str(extra)])["ok"]
    if way == "save_back":
        core._datev_set_provenance(sid, prov)
    if form:
        monkeypatch.setattr(pdf_node, "any_form", lambda _data: True)

        def concat(_parts, passthrough, on_error):
            on_error(1, RecursionError("x"))
            return _pdf(1)
        monkeypatch.setattr(pdf_node, "concat_pages", concat)
    else:
        real = pdf_node.append_document

        def copy(writer, data):
            if data == extra.read_bytes():
                raise RecursionError("x")
            return real(writer, data)
        monkeypatch.setattr(pdf_node, "append_document", copy)
    res = core.datev_file(sid, client_guid="c") if way == "file" else core.datev_save_back(sid, confirmed=True)
    assert res == {"ok": False,
                   "error": "Nicht alle Seiten konnten übernommen werden – nichts nach DATEV gesendet."}
    assert not svc.filed and not getattr(svc, "writeback_bytes", None)
