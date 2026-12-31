# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""CC-1/2/3 (t3 audit): per-session bookkeeping must not leak past the node/session lifetime."""
from unittest import mock
import json
import shutil
import tempfile
import uuid
import os
import threading

import pytest

from pdf_synth import make_pdf
from core.api import CoreApi
from core.bridge import save_belegtool
from core.model import Document, Node
from core.session import DocumentSession
from doc_support import leaf_with_id
from helpers import create_valid_pdf
from pdf_support import lines_pdf
from pypdf import PdfWriter
from services.render_service import RenderService
import host


@pytest.fixture
def pdf(tmp_path):
    p = tmp_path / "a.pdf"
    p.write_bytes(make_pdf(pages=3, payload=30000))
    return str(p)


def test_cc1_removed_nodes_free_pcount_and_tokens_before_close(pdf):
    api = CoreApi()
    sid = api.open()["session"]
    r = api.import_paths(sid, [pdf])
    nid = r["tree"]["children"][0]["id"]
    api.render_window(sid, nid, 0, 1, 50)
    api._cancel_token(nid)
    assert any(k[0] == nid for k in api._pcount)
    assert api.dispatch(sid, {"type": "Delete", "node_id": nid})["ok"]
    assert not any(k[0] == nid for k in api._pcount)
    # undo brings the node back and it is compressible again (fresh token)
    assert api.undo(sid)["ok"]
    assert not api._cancel_token(nid).is_set()  # revived by _after_mutate
    api.close_session(sid)
    assert not api._pcount and not api._cancel_tokens


def test_cc1_close_frees_ids_removed_earlier(pdf):
    api = CoreApi()
    sid = api.open()["session"]
    nid = api.import_paths(sid, [pdf])["tree"]["children"][0]["id"]
    api.render_window(sid, nid, 0, 1, 50)
    api._cancel_token(nid)
    api.dispatch(sid, {"type": "Delete", "node_id": nid})
    api.close_session(sid)
    assert api._pcount == {} and api._cancel_tokens == {}


def test_cc2_save_racing_close_does_not_rebind_paths(pdf, tmp_path, monkeypatch):
    import core.bridge as br
    api = CoreApi()
    sid = api.open()["session"]
    api.import_paths(sid, [pdf])
    orig = br.save_belegtool
    started, go = threading.Event(), threading.Event()

    def slow(doc, path):
        started.set()
        go.wait()
        return orig(doc, path)
    monkeypatch.setattr(br, "save_belegtool", slow)
    t = threading.Thread(target=lambda: api.save(sid, str(tmp_path / "x.belegtool")))
    t.start()
    started.wait()
    api.close_session(sid)
    go.set()
    t.join()
    assert api._paths == {} and not api._sessions


def test_cc3_inplace_open_prunes_replaced_documents_variants(pdf, tmp_path):
    api = CoreApi()
    e = api._engine
    sid = api.open()["session"]
    nid = api.import_paths(sid, [pdf])["tree"]["children"][0]["id"]
    api.compress_options(sid, nid, 150)
    bp = str(tmp_path / "v.belegtool")
    assert api.save(sid, bp)["ok"]
    api.close_session(sid)
    before = len(e._persisted)
    sid = api.open(path=bp)["session"]
    assert len(e._persisted) > before
    api.open(session=sid)  # in-place: new empty document
    assert len(e._persisted) == before
    api.close_session(sid)


# --- audit R1
def test_c6_reopen_in_same_session_clears_datev_baseline(tmp_path):
    path = tmp_path / "s.belegtool"
    save_belegtool(Document(Node(name="x", is_folder=True, children=(leaf_with_id("a"),))), path)
    api = CoreApi()
    sid = api.open()["session"]
    api._datev_baseline[sid] = {"opened_sha256": "x"}
    assert api.open(session=sid, path=str(path))["ok"]
    assert sid not in api._datev_baseline


# --- audit R3
def _tagged_leaf(tag, extra=b""):
    return Node(name="d" + tag, is_folder=False, pdf_length=1,
                original_data=create_valid_pdf(pages=1) + b"\n%" + tag.encode() * 10 + extra)


def _doc(tag):
    n = _tagged_leaf(tag)
    return Document(Node(name="root" + tag, is_folder=True, children=(n,))), n


# --- R3-C2 -------------------------------------------------------------------
def test_r3_c2_reopen_in_same_session_frees_old_document_state(tmp_path):
    api = CoreApi()
    eng = api._engine
    docA, nA = _doc("A")
    docB, _nB = _doc("B")
    pB = str(tmp_path / "B.belegtool")
    save_belegtool(docB, pB)
    sid = "s"
    api._sessions[sid] = DocumentSession(docA, engine=eng)
    eng.seed_variants(nA.original_data, {150: {"jpg": b"v" * 1000}})
    api._pcount[(nA.id, 1)] = 1
    api._cancel_token(nA.id)
    api.open(sid, pB)
    api.close_session(sid)
    assert len(eng._persisted) == 0
    assert not api._pcount
    assert not api._cancel_tokens


def test_r3_c2_close_after_delete_frees_state_of_nodes_only_in_history():
    api = CoreApi()
    eng = api._engine
    docC, nC = _doc("C")
    sid = "t"
    api._sessions[sid] = DocumentSession(docC, engine=eng)
    eng.seed_variants(nC.original_data, {150: {"jpg": b"v" * 1000}})
    api._pcount[(nC.id, 1)] = 1
    api._cancel_token(nC.id)
    assert api.dispatch(sid, {"type": "Delete", "node_id": nC.id})["ok"]
    api.close_session(sid)
    assert len(eng._persisted) == 0
    assert not api._pcount
    assert not api._cancel_tokens


def test_r3_c2_reopen_keeps_state_shared_with_live_session(tmp_path):
    api = CoreApi()
    eng = api._engine
    docA, nA = _doc("A")
    docB, _ = _doc("B")
    pB = str(tmp_path / "B.belegtool")
    save_belegtool(docB, pB)
    api._sessions["s1"] = DocumentSession(docA, engine=eng)
    api._sessions["s2"] = DocumentSession(docA, engine=eng)  # same document open twice
    eng.seed_variants(nA.original_data, {150: {"jpg": b"v" * 1000}})
    api._pcount[(nA.id, 1)] = 1
    api.open("s1", pB)
    assert len(eng._persisted) == 1 and (nA.id, 1) in api._pcount  # s2 still uses it


# --- R3-C3 -------------------------------------------------------------------
def test_r3_c3_close_session_releases_vcache_bytes():
    api = CoreApi()
    doc, n = _doc("V")
    api._sessions["s"] = DocumentSession(doc, engine=api._engine)
    api._version_of(n.original_data)
    assert any(e[0] is n.original_data for e in api._vcache.values())
    api.close_session("s")
    assert not any(e[0] is n.original_data for e in api._vcache.values())


# --- R3-C9 -------------------------------------------------------------------
def test_r3_c9_prune_drops_access_history_of_gone_nodes():
    from services.render_service import RenderService
    svc = RenderService(lambda d, p, dpi: b"png", cpu_load=lambda: 0.0)
    svc.note_access("gone", 1)
    svc.note_access("live", 1)
    svc.prune({"live"})
    assert "gone" not in svc._hist and "live" in svc._hist


# --- audit v3 (S)
def test_s7_open_file_remembers_session_for_close(monkeypatch):
    class Core:
        def __init__(self):
            self.calls = []

        def open(self, session, path):
            return {"ok": True, "session": "S1"}

        def release(self, s):
            self.calls.append(("release", s))
            raise RuntimeError("boom")

        def close_session(self, s):
            self.calls.append(("close", s))

        def has_open_pdftool(self, s):  # the real CoreApi has it (close guard R2-08)
            return False

    class Win:
        uid = "w"

        def create_file_dialog(self, *a, **k):
            return ["x.belegtool"]

    core = Core()
    api = host.HostApi(core, uid="w")
    monkeypatch.setattr(host.webview, "windows", [Win()])
    assert api.open_file(None)["ok"]
    assert api._session == "S1"
    captured = []

    class _C:
        def __iadd__(self, fn):
            captured.append(fn)
            return self

    class _W:
        uid = "w"
        events = type("E", (), {"closing": _C()})()

    host._bind_close(_W(), api)
    assert captured[0]() is True
    assert ("close", "S1") in core.calls  # close_session runs even though release raised


# --- audit s3 (SV)
def test_sv6_inflight_render_does_not_reinsert_dead_node():
    started, go = threading.Event(), threading.Event()

    def slow(d, p, dpi):
        started.set()
        go.wait()
        return b"y" * 100

    rs = RenderService(slow, budget_bytes=10 ** 6, cpu_load=lambda: 0.0, max_workers=2)
    t = threading.Thread(target=lambda: rs.fill_until_idle(
        [("dead", 1, 3)], "dead", 0, lambda x: b"", 150))
    t.start()
    started.wait()
    rs.invalidate("dead")
    rs.prune([])
    go.set()
    t.join()
    assert list(rs.cache._store) == []


# --- backend round 2026-11-28
# --- SK-1 -------------------------------------------------------------------
def test_last_close_frees_byte_pinning_caches(tmp_path):
    api = CoreApi()
    a = api.open()["session"]
    b = api.open()["session"]
    p = tmp_path / "x.pdf"
    p.write_bytes(lines_pdf(2))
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


# --- review round 9
# --- R9-4 ---------------------------------------------------------------
def _stored_leaf(name="a", n=1):
    return dict(uid=uuid.uuid4().hex, name=name, is_folder=False, status="", position=0,
                vz_start=None, vz_end=None, pdf_length=n, is_compressed=False, dpi_original=None,
                dpi_current=None, no_compression=False, compression_no_gain=False,
                collapsed=False, compression_method=None, tags=[], datev=None, children=[])


def _make(path, name="a"):
    root = dict(_stored_leaf("root", 0), is_folder=True, children=[_stored_leaf(name)])
    w = PdfWriter()
    w.add_blank_page(200, 300)
    w.add_metadata({"/JSONStructure": json.dumps(root)})
    with open(path, "wb") as f:
        w.write(f)


def test_r9_4_failed_replacing_open_keeps_cancel_tokens_of_surviving_doc(tmp_path):
    import threading
    api = CoreApi()
    a, b = tmp_path / "a.belegtool", tmp_path / "b.belegtool"
    _make(a, "a")
    _make(b, "b")
    sid = api.open(None, str(a))["session"]
    leaf = [n for n in api._sessions[sid].document.root.iter() if not n.is_folder][0]
    tok = api._cancel_tokens.setdefault(leaf.id, threading.Event())
    with mock.patch.object(CoreApi, "_doc_response_locked", side_effect=[RuntimeError("boom")]):
        r = api.open(sid, str(b))
    assert r["ok"] is False
    assert not tok.is_set()
    assert api._cancel_tokens.get(leaf.id) is tok


def test_r9_4_failed_open_of_view_session_cleans_view_dir(tmp_path):
    api = CoreApi()
    d = tempfile.mkdtemp(prefix="beleg_view_")
    try:
        vf = os.path.join(d, "v.belegtool")
        _make(vf)
        api._pending_view_dirs.add(d)
        with mock.patch.object(CoreApi, "_doc_response_locked", side_effect=[RuntimeError("boom")]):
            r = api.open(None, vf)
        assert r["ok"] is False
        assert api._view_dirs == {}
        assert d not in api._pending_view_dirs
        assert not os.path.isdir(d)
    finally:
        shutil.rmtree(d, ignore_errors=True)
