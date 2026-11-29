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
    real_replace = os.replace

    def boom(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        _write_file_atomic(str(p), b"NEW")
    monkeypatch.setattr(os, "replace", real_replace)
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
