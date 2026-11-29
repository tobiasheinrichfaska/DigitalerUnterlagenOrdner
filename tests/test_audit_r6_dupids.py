# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit r6 R5N-1: duplicate node ids in a loaded tree must not hang DeleteMany/Move-group
commands (endless ancestor walk under the CoreApi lock)."""
import json
import threading

import pikepdf
import pytest

from core.api import CoreApi
from core.bridge import load_belegtool, save_belegtool
from core.commands import CommandError, DeleteMany, MoveMany, apply
from core.model import Document, Node
from helpers import create_valid_pdf


def _dup_doc():
    a = Node(name="A", id="a")
    h = Node(name="H", is_folder=True, id="y", children=(a,))
    g = Node(name="G", is_folder=True, id="z", children=(h,))
    f = Node(name="F", is_folder=True, id="y", children=(g,))
    return Document(Node(name="r", is_folder=True, children=(f,)))


def _run_with_timeout(fn, seconds=5):
    out = {}

    def target():
        try:
            out["v"] = fn()
        except BaseException as e:  # noqa: BLE001
            out["e"] = e
    t = threading.Thread(target=target, daemon=True)
    t.start()
    t.join(seconds)
    assert not t.is_alive(), "command hangs (endless ancestor walk)"
    return out


def test_deletemany_on_duplicate_ids_terminates():
    out = _run_with_timeout(lambda: apply(_dup_doc(), DeleteMany(("a",))))
    assert "v" in out or isinstance(out["e"], CommandError)


def test_move_group_on_duplicate_ids_terminates():
    d = _dup_doc()
    out = _run_with_timeout(lambda: apply(d, MoveMany(node_ids=("a",), new_parent_id=d.root.id, index=0)))
    assert "v" in out or isinstance(out["e"], CommandError)


def test_wire_dispatch_on_duplicate_doc_terminates_with_error_or_ok():
    api = CoreApi()
    sid = api.open()["session"]
    from core.session import DocumentSession
    api._sessions[sid] = DocumentSession(_dup_doc(), engine=api._engine)
    out = _run_with_timeout(lambda: api.dispatch(sid, {"type": "DeleteMany", "node_ids": ["a"]}))
    assert "v" in out
    assert out["v"]["ok"] in (True, False)


def _file_with_dups(tmp_path):
    p = tmp_path / "a.belegtool"
    doc = Document(Node(name="root", is_folder=True, children=(
        Node(name="a", pdf_length=1, original_data=create_valid_pdf(pages=1)),
        Node(name="b", pdf_length=1, original_data=create_valid_pdf(pages=1)),
        Node(name="c", is_folder=True, children=(
            Node(name="d", pdf_length=1, original_data=create_valid_pdf(pages=1)),)),
    )))
    save_belegtool(doc, p)
    with pikepdf.open(p, allow_overwriting_input=True) as pdf:
        s = json.loads(str(pdf.docinfo["/JSONStructure"]))
        s["children"][1]["uid"] = s["children"][0]["uid"]
        s["children"][2]["children"][0]["uid"] = s["children"][0]["uid"]
        pdf.docinfo["/JSONStructure"] = json.dumps(s)
        out = tmp_path / "dup.belegtool"
        pdf.save(out)
    return out


def test_load_reassigns_duplicate_uids_with_warning(tmp_path):
    out = _file_with_dups(tmp_path)
    warnings = []
    doc = load_belegtool(out, collect_warnings=warnings)
    ids = [n.id for n in doc.root.iter()]
    assert len(ids) == len(set(ids)) == 5
    assert any("Knoten-ID doppelt" in w for w in warnings)


def test_open_duplicate_file_warns_and_deletemany_terminates(tmp_path):
    out = _file_with_dups(tmp_path)
    api = CoreApi()
    r = api.open(path=str(out))
    assert r["ok"] is True and "Knoten-ID doppelt" in r["warning"]
    sid = r["session"]
    leaf = r["tree"]["children"][2]["children"][0]["id"]
    res = _run_with_timeout(lambda: api.dispatch(sid, {"type": "DeleteMany", "node_ids": [leaf]}))
    assert res["v"]["ok"] is True
