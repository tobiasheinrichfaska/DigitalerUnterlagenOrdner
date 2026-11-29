# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit round 1 regressions (core): C1 duplicate ids on re-import, C2 folder delete under a
PDF-Tool lock, C3 stale no-gain verdict, C4 atomic bare-.pdf persist, C5 split export with a
single part honours options, C6 reopen clears per-doc state, C7 duplicate ids in MoveMany/Merge,
R1-06 render_window clamp."""
import os

import pytest

from core.api import CoreApi, _write_file_atomic
from core.bridge import save_belegtool
from core.model import Document, Node
from core.session import DocumentSession
from helpers import create_valid_pdf


def _api(children, root_id="r"):
    api = CoreApi()
    sid = api.open()["session"]
    doc = Document(Node(name="root", id=root_id, is_folder=True, children=tuple(children)))
    api._sessions[sid] = DocumentSession(doc, engine=api._engine)
    return api, sid


def _leaf(i, pages=1):
    return Node(name=i, id=i, pdf_length=pages, original_data=create_valid_pdf(pages=pages))


def _ids(api, sid):
    return [n.id for n in api._sessions[sid].document.root.iter()]


def test_c1_importing_a_belegtool_twice_keeps_ids_unique(tmp_path):
    src = Document(Node(name="x", id="rx", is_folder=True, children=(
        _leaf("a"), Node(name="F", id="fo", is_folder=True, children=(_leaf("b"),)))))
    path = tmp_path / "s.belegtool"
    save_belegtool(src, path)
    api, sid = _api([])
    assert api.import_paths(sid, [str(path)])["ok"]
    assert api.import_paths(sid, [str(path), str(path)])["ok"]
    ids = _ids(api, sid)
    assert len(ids) == len(set(ids)) and len(ids) == 1 + 3 * 3
    # deleting one import must leave the others
    first = api._sessions[sid].document.root.children[-1].id
    assert api.dispatch(sid, {"type": "Delete", "node_id": first})["ok"]
    assert len(_ids(api, sid)) == 1 + 3 * 3 - 2  # exactly that folder + its child


def test_c2_deleting_a_folder_above_a_locked_leaf_is_blocked():
    folder = Node(name="F", id="F", is_folder=True, children=(_leaf("L"),))
    api, sid = _api([folder])
    assert api.open_node_in_pdftool(sid, "L")["ok"]
    r = api.dispatch(sid, {"type": "Delete", "node_id": "F"})
    assert not r["ok"] and r["code"] == "node_locked"


def test_c3_no_gain_verdict_for_replaced_bytes_is_dropped():
    api, sid = _api([_leaf("L")])
    api._mark_no_gain(sid, "L", b"stale bytes")
    assert not api._sessions[sid].document.find("L").compression_no_gain
    api._mark_no_gain(sid, "L", api._sessions[sid].document.find("L").original_data)
    assert api._sessions[sid].document.find("L").compression_no_gain


def test_c4_atomic_write_keeps_original_on_failure(tmp_path, monkeypatch):
    p = tmp_path / "a.pdf"
    p.write_bytes(b"ORIGINAL")

    def boom(*a, **k):
        raise OSError("disk full")
    # merge 2026-11-29: the shared writer falls back to a GUARDED in-place write when only
    # os.replace is refused (IO-5); a failure while writing the temp itself must still
    # leave the original untouched and no temp behind.
    monkeypatch.setattr(os, "fsync", boom)
    with pytest.raises(OSError):
        _write_file_atomic(str(p), b"NEW")
    monkeypatch.undo()
    assert p.read_bytes() == b"ORIGINAL"
    assert [x.name for x in tmp_path.iterdir()] == ["a.pdf"]  # no temp left behind
    _write_file_atomic(str(p), b"NEW")
    assert p.read_bytes() == b"NEW"


def test_c5_single_part_split_export_honours_options(tmp_path):
    import pikepdf
    node = Node(name="big", id="big", pdf_length=3, original_data=create_valid_pdf(pages=3))
    api, sid = _api([node])
    out = tmp_path / "o.pdf"
    r = api.export(sid, str(out), None, {"toc": False, "index": False, "bookmarks": False,
                                         "split_pages": 2, "split_level": "top"})
    assert r["ok"], r
    with pikepdf.open(out) as pdf:
        assert len(pdf.pages) == 3  # no TOC page prepended
    assert r["paths"] == [str(out)]


def test_c6_reopen_in_same_session_clears_datev_baseline(tmp_path):
    path = tmp_path / "s.belegtool"
    save_belegtool(Document(Node(name="x", is_folder=True, children=(_leaf("a"),))), path)
    api = CoreApi()
    sid = api.open()["session"]
    api._datev_baseline[sid] = {"opened_sha256": "x"}
    assert api.open(session=sid, path=str(path))["ok"]
    assert sid not in api._datev_baseline


def test_c7_duplicate_ids_in_movemany_and_merge():
    f = Node(name="F", id="F", is_folder=True, children=())
    api, sid = _api([_leaf("a", 2), _leaf("b", 1), f])
    assert api.dispatch(sid, {"type": "MoveMany", "node_ids": ["a", "a"],
                              "new_parent_id": "F", "index": None})["ok"]
    ids = _ids(api, sid)
    assert len(ids) == len(set(ids)) == 4
    r = api.dispatch(sid, {"type": "Merge", "node_ids": ["b", "b"]})
    assert not r["ok"]  # one distinct node: nothing to merge, never a self-merge


def test_r106_render_window_is_clamped():
    api, sid = _api([_leaf("a", 3)])
    calls = []
    svc = api._renderer()
    orig = svc.render_window
    svc.render_window = lambda nid, ver, data, first, count, dpi: (
        calls.append((first, count)) or orig(nid, ver, data, first, count, dpi))
    r = api.render_window(sid, "a", first=0, count=10 ** 6, dpi=72)
    assert r["ok"] and len(r["pages"]) == 3 and calls == [(0, 3)]
    r = api.render_window(sid, "a", first=50, count=10 ** 6, dpi=72)
    assert r["ok"] and r["pages"] == []


# ---------------------------------------------------------------------------
# Test-effectiveness additions (audit-r1b): each of these fails when its fix is reverted.
# ---------------------------------------------------------------------------
def test_c4_local_persist_call_site_is_atomic(tmp_path, monkeypatch):
    """The CALL SITE in _datev_local_persist must go through the atomic writer: a failing
    os.replace leaves the on-disk checkout .pdf untouched (open('wb') would have clobbered it)."""
    p = tmp_path / "chk.pdf"
    p.write_bytes(b"ORIGINAL")
    api = CoreApi()
    sid = api.open()["session"]
    api._paths[sid] = str(p)

    def boom(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(os, "fsync", boom)  # merge: see test_c4_atomic_write_keeps_original_on_failure
    try:
        api._datev_local_persist(sid, b"NEW")
    except OSError:
        pass
    monkeypatch.undo()
    assert p.read_bytes() == b"ORIGINAL"
    assert [x.name for x in tmp_path.iterdir()] == ["chk.pdf"]


def test_c5_single_part_split_export_ignores_overwrite_guard(tmp_path):
    """will_split=False for a single part: an existing target must NOT trigger the
    split-part overwrite guard (the native save dialog already confirmed it)."""
    node = Node(name="big", id="big", pdf_length=3, original_data=create_valid_pdf(pages=3))
    api, sid = _api([node])
    out = tmp_path / "o.pdf"
    out.write_bytes(b"old")
    r = api.export(sid, str(out), None, {"toc": False, "split_pages": 2, "split_level": "top"})
    assert r["ok"] and r.get("code") != "exists", r
    assert out.read_bytes() != b"old"


def test_n2_plan_split_paths_runs_once_and_bad_level_is_a_result(tmp_path, monkeypatch):
    import formats.toc_export as te
    node = Node(name="big", id="big", pdf_length=3, original_data=create_valid_pdf(pages=3))
    api, sid = _api([node])
    calls = []
    orig = te.plan_split_paths
    monkeypatch.setattr(te, "plan_split_paths", lambda *a, **k: calls.append(1) or orig(*a, **k))
    out = tmp_path / "o.pdf"
    out.write_bytes(b"old")
    r = api.export(sid, str(out), None, {"split_pages": 2, "split_level": "top"})
    assert r["ok"] and len(calls) == 1
    r = api.export(sid, str(tmp_path / "p.pdf"), None, {"split_pages": 2, "split_level": "bogus"})
    assert r["ok"] is False and "error" in r  # no exception through the bridge


def test_c6_reopen_drops_locks_and_bindings_of_vanished_nodes(tmp_path):
    path = tmp_path / "s.belegtool"
    save_belegtool(Document(Node(name="x", id="rx", is_folder=True, children=(_leaf("keep"),))), path)
    api, sid = _api([_leaf("gone")])
    pt = api.open_node_in_pdftool(sid, "gone")["session"]
    assert (sid, "gone") in api._node_locks and pt in api._pdftool_bindings
    assert api.open(session=sid, path=str(path))["ok"]
    assert (sid, "gone") not in api._node_locks
    assert pt not in api._pdftool_bindings  # N-5


def test_r106_window_cap_and_compressed_window_clamp():
    import fitz
    d = fitz.open()
    for _ in range(100):
        d.new_page(width=50, height=50)
    big = Node(name="a", id="a", pdf_length=100, original_data=d.tobytes())
    api, sid = _api([big])
    calls = []
    svc = api._renderer()
    svc.render_window = lambda nid, ver, data, first, count, dpi: calls.append((first, count)) or []
    api.render_window(sid, "a", first=0, count=10 ** 9, dpi=72)
    assert calls == [(0, 32)]  # 32-page cap, not 100
    calls.clear()
    api.render_compressed_window(sid, "a", method=None, first=90, count=10 ** 9)
    assert calls == [(90, 10)]  # clamped to the page count
    calls.clear()
    api.render_compressed_window(sid, "a", method=None, first=0, count=10 ** 9)
    assert calls == [(0, 32)]


def test_d2_redo_keeps_provenance_changed_after_undo_and_dirty_marker():
    from core.commands import SetDatev, Rename
    doc = Document(Node(name="r", id="r", is_folder=True, children=(_leaf("a"),)))
    s = DocumentSession(doc)
    s.dispatch(Rename("a", "b"))
    s.undo()
    s.apply_silent(SetDatev({"doc_guid": "g"}))          # provenance changes AFTER the undo
    assert s.redo().root.datev == {"doc_guid": "g"}      # redo snapshot must not resurrect None
    s.undo()
    assert s.document.root.datev == {"doc_guid": "g"}
    # saved-state marker follows the provenance: back at the start = clean
    s2 = DocumentSession(doc)
    s2.dispatch(Rename("a", "b"))
    s2.apply_silent(SetDatev({"doc_guid": "h"}))
    assert s2.dirty
    s2.undo()
    assert s2.document.root.datev == {"doc_guid": "h"} and not s2.dirty


def test_n4_save_to_same_file_with_different_spelling_keeps_datev_link(tmp_path):
    path = tmp_path / "s.belegtool"
    api, sid = _api([_leaf("a")])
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
