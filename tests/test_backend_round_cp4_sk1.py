# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Backend round 2026-11-28: CP-4 (text-only compress early exit), 5b (encrypted import
notice), AC-3 (Save-As names an untitled document), SK-1 (idle memory), R12-6 (client cache)."""

import io
import time

import pikepdf
import pytest

from core.api import CoreApi
from core.engine import RealEngine, is_text_only_pdf
from helpers import create_valid_pdf


def _text_pdf(pages: int, compressed: bool = False) -> bytes:
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pageCompression=1 if compressed else 0)
    for i in range(pages):
        for ln in range(40):
            c.drawString(40, 800 - ln * 18, f"Seite {i} Zeile {ln} lorem ipsum dolor sit amet")
        c.showPage()
    c.save()
    return buf.getvalue()


def _image_pdf() -> bytes:
    import fitz
    doc = fitz.open()
    page = doc.new_page()
    pm = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 200, 200), False)
    pm.set_rect(pm.irect, (200, 30, 30))
    page.insert_image(page.rect, pixmap=pm)
    data = doc.tobytes()
    doc.close()
    return data


# --- CP-4 -------------------------------------------------------------------
def test_text_only_detection():
    assert is_text_only_pdf(_text_pdf(3)) is True
    assert is_text_only_pdf(_image_pdf()) is False
    assert is_text_only_pdf(b"not a pdf") is False


def _api_with(data: bytes):
    from core.model import Document, Node
    api = CoreApi()
    sid = api.open()["session"]
    leaf = Node(name="t", pdf_length=1, original_data=data)
    with api._lock:
        api._sessions[sid]._doc = Document(
            Document.empty("x").root.__class__(name="root", is_folder=True, children=(leaf,),
                                               id=api._sessions[sid].document.root.id))
    return api, sid, leaf.id


def test_compress_options_text_pdf_is_fast_and_marks_no_gain():
    from formats.compress_pdf_bytes import recompress_with_pikepdf
    data = recompress_with_pikepdf(_text_pdf(320, compressed=True))  # already structurally minimal
    api, sid, nid = _api_with(data)
    t0 = time.monotonic()
    r = api.compress_options(sid, nid, 150)
    dt = time.monotonic() - t0
    assert r["ok"] and r["options"] == []
    assert dt < 20, f"text-only evaluation took {dt:.1f}s"
    node = api._sessions[sid].document.find(nid)
    assert node.compression_no_gain is True


def test_compress_options_text_pdf_only_offers_structural_method():
    api, sid, nid = _api_with(_text_pdf(320))  # uncompressed streams: pikepdf wins
    t0 = time.monotonic()
    r = api.compress_options(sid, nid, 150)
    assert time.monotonic() - t0 < 20
    assert [o["method"] for o in r["options"]] == ["pikepdf"]


def test_compress_failure_does_not_mark_no_gain():
    api, sid, nid = _api_with(_text_pdf(2))

    def boom(*a, **k):
        raise RuntimeError("kaputt")
    api._engine.compress_methods = boom
    r = api.compress_options(sid, nid, 150)
    assert r["ok"] is False and r["error"] == "Komprimierung fehlgeschlagen."
    assert api._sessions[sid].document.find(nid).compression_no_gain is False


def test_compress_cancelled_does_not_mark_no_gain():
    api, sid, nid = _api_with(_text_pdf(2))
    api._engine.compress_methods = lambda *a, **k: {}
    api._cancel_token(nid).set()
    api.compress_options(sid, nid, 150)
    assert api._sessions[sid].document.find(nid).compression_no_gain is False


# --- 5b ---------------------------------------------------------------------
def _encrypted_pdf(tmp_path):
    p = tmp_path / "geschuetzt.pdf"
    with pikepdf.open(io.BytesIO(create_valid_pdf(pages=1))) as pdf:
        pdf.save(str(p), encryption=pikepdf.Encryption(user="", owner="own", allow=pikepdf.Permissions(print_lowres=False, extract=False)))
    return p


def test_import_empty_password_encrypted_pdf_warns(tmp_path):
    p = _encrypted_pdf(tmp_path)
    api = CoreApi()
    sid = api.open()["session"]
    r = api.import_paths(sid, [str(p)])
    assert r["ok"] and len(r["tree"]["children"]) == 1
    assert r["warning"] == ("geschuetzt.pdf: verschlüsseltes PDF – Einschränkungen des Eigentümers "
                            "(Drucken/Kopieren) gehen beim Bearbeiten verloren")


def test_import_plain_pdf_has_no_warning(tmp_path):
    p = tmp_path / "plain.pdf"
    p.write_bytes(create_valid_pdf(pages=1))
    api = CoreApi()
    sid = api.open()["session"]
    assert "warning" not in api.import_paths(sid, [str(p)])


# --- AC-3 -------------------------------------------------------------------
def test_save_as_names_untitled_document_after_the_file(tmp_path):
    api = CoreApi()
    sid = api.open()["session"]
    assert api.document_name(sid).startswith("Dokument")
    r = api.save(sid, str(tmp_path / "Steuer 2024.belegtool"))
    assert r["ok"] and r["name"] == "Steuer 2024" and r["tree"]["name"] == "Steuer 2024"
    assert api.document_name(sid) == "Steuer 2024"
    assert r["dirty"] is False  # the derived rename is not an edit
    # a second (in-place) save leaves the name alone
    r2 = api.save(sid, str(tmp_path / "Steuer 2024.belegtool"))
    assert r2["ok"] and "name" not in r2


def test_save_as_of_bound_document_keeps_its_name(tmp_path):
    api = CoreApi()
    sid = api.open()["session"]
    api.save(sid, str(tmp_path / "a.belegtool"))
    api.save(sid, str(tmp_path / "b.belegtool"))
    assert api.document_name(sid) == "a"


# --- SK-1 -------------------------------------------------------------------
def test_last_close_frees_byte_pinning_caches(tmp_path):
    api = CoreApi()
    a = api.open()["session"]
    b = api.open()["session"]
    p = tmp_path / "x.pdf"
    p.write_bytes(_text_pdf(2))
    r = api.import_paths(a, [str(p)])
    nid = r["tree"]["children"][0]["id"]
    api.compress_options(a, nid, 100)           # fills the engine memos
    api.page_count(a, nid)                      # fills _pcount / _vcache
    eng = api._engine
    assert eng._dlive or eng._dcache or eng._mcache
    api.close_session(a)
    assert eng._dlive or eng._dcache or eng._mcache  # b still open: nothing freed yet
    api.close_session(b)
    assert not eng._mcache and not eng._persisted and not eng._pidx
    assert not eng._dcache and not eng._dlive and eng._dcache_bytes == 0 and eng._dlive_bytes == 0
    assert not api._vcache and not api._pcount and not api._cancel_tokens
    if api._render_service is not None:
        assert api._render_service.cache.size == 0


def test_close_with_other_window_open_keeps_caches():
    api = CoreApi()
    a = api.open()["session"]
    b = api.open()["session"]
    api._vcache["k"] = (b"x", 1)
    api.close_session(a)
    assert "k" in api._vcache
    api.close_session(b)
    assert not api._vcache


# --- R12-6 ------------------------------------------------------------------
class _ClientsSvc:
    def __init__(self, clients=None, fail=False):
        self.calls = 0
        self.clients = clients if clients is not None else [{"guid": "g", "number": "1", "name": "M"}]
        self.fail = fail

    def list_clients(self):
        self.calls += 1
        if self.fail:
            raise RuntimeError("down")
        return self.clients

    def status(self):
        return {"ok": True, "connected": True}


def _datev_core(svc):
    core = CoreApi()
    core._datev_mode = True
    core._datev_service = svc
    return core


def test_list_clients_is_cached_within_ttl():
    svc = _ClientsSvc()
    core = _datev_core(svc)
    assert core.datev_clients()["clients"] == svc.clients
    assert core._datev_require_clients(svc) is None
    core.datev_clients()
    assert svc.calls == 1


def test_list_clients_cache_expires(monkeypatch):
    svc = _ClientsSvc()
    core = _datev_core(svc)
    core.datev_clients()
    core._datev_clients_ttl = 0.0
    core.datev_clients()
    assert svc.calls == 2


def test_list_clients_cache_invalidated_by_mode_toggle_and_epoch(monkeypatch):
    svc = _ClientsSvc()
    core = _datev_core(svc)
    core.datev_clients()
    core._datev_connect_epoch += 1               # reconnect / toggle supersedes the epoch
    core.datev_clients()
    assert svc.calls == 2
    monkeypatch.setattr("infra.settings.update_settings", lambda **k: None)
    core.set_datev_mode(False)
    assert core._datev_clients_cache is None


def test_list_clients_failure_and_empty_are_not_cached():
    svc = _ClientsSvc(fail=True)
    core = _datev_core(svc)
    assert core.datev_clients()["ok"] is False
    svc.fail = False
    assert core.datev_clients()["ok"] is True
    svc2 = _ClientsSvc(clients=[])
    core2 = _datev_core(svc2)
    core2.datev_clients(); core2.datev_clients()
    assert svc2.calls == 2
