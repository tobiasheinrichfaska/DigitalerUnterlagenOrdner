# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Node ids stay unique and of the right type: importing the same file twice, duplicate ids in a stored tree, in a command
or from the wire. A duplicate must never hang, corrupt or crash the tree."""
import json
import threading

import pikepdf
import pytest

from core import commands as C
from core.api import CoreApi
from core.bridge import load_belegtool, save_belegtool
from core.commands import (
    AddFolder, apply, command_from_dict, CommandError, Delete, DeleteMany, GroupIntoFolder, InsertNodes, Merge,
    MoveMany, Rename,
)
from core.model import Document, Node
from core.session import DocumentSession
from doc_support import api_with_children, doc_abf, doc_of_two_sheets, file_with_structure, leaf_with_id
from formats.pdf_storage import PDFStorage
from helpers import create_valid_pdf
from tests.storage.test_load_node_types import _parse


# --- audit R1
def _ids(api, sid):
    return [n.id for n in api._sessions[sid].document.root.iter()]


def test_c1_importing_a_belegtool_twice_keeps_ids_unique(tmp_path):
    src = Document(Node(name="x", id="rx", is_folder=True, children=(
        leaf_with_id("a"), Node(name="F", id="fo", is_folder=True, children=(leaf_with_id("b"),)))))
    path = tmp_path / "s.belegtool"
    save_belegtool(src, path)
    api, sid = api_with_children([])
    assert api.import_paths(sid, [str(path)])["ok"]
    assert api.import_paths(sid, [str(path), str(path)])["ok"]
    ids = _ids(api, sid)
    assert len(ids) == len(set(ids)) and len(ids) == 1 + 3 * 3
    # deleting one import must leave the others
    first = api._sessions[sid].document.root.children[-1].id
    assert api.dispatch(sid, {"type": "Delete", "node_id": first})["ok"]
    assert len(_ids(api, sid)) == 1 + 3 * 3 - 2  # exactly that folder + its child


def test_c7_duplicate_ids_in_movemany_and_merge():
    f = Node(name="F", id="F", is_folder=True, children=())
    api, sid = api_with_children([leaf_with_id("a", 2), leaf_with_id("b", 1), f])
    assert api.dispatch(sid, {"type": "MoveMany", "node_ids": ["a", "a"],
                              "new_parent_id": "F", "index": None})["ok"]
    ids = _ids(api, sid)
    assert len(ids) == len(set(ids)) == 4
    r = api.dispatch(sid, {"type": "Merge", "node_ids": ["b", "b"]})
    assert not r["ok"]  # one distinct node: nothing to merge, never a self-merge


# --- audit R6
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


# --- audit R5
# --- R5-F2 -------------------------------------------------------------------
def test_r5f2_addfolder_duplicate_new_id_rejected():
    doc = doc_of_two_sheets()
    doc = apply(doc, AddFolder(doc.root.id, new_id="dup"))
    with pytest.raises(CommandError, match="Knoten-ID bereits vergeben"):
        apply(doc, AddFolder(doc.root.id, new_id="dup"))


def test_r5f2_addfolder_existing_node_id_rejected():
    doc = doc_of_two_sheets()
    with pytest.raises(CommandError, match="Knoten-ID bereits vergeben"):
        apply(doc, AddFolder(doc.root.id, new_id=doc.root.children[0].id))


def test_r5f2_group_duplicate_new_id_rejected():
    doc = doc_of_two_sheets()
    ids = tuple(c.id for c in doc.root.children)
    with pytest.raises(CommandError, match="Knoten-ID bereits vergeben"):
        apply(doc, GroupIntoFolder(node_ids=ids[:1], parent_id=doc.root.id, new_id=ids[1]))


@pytest.mark.parametrize("bad", [["x"], {"a": 1}, 5])
def test_r5f3_root_uid_wrong_type_degrades(tmp_path, bad):
    out = file_with_structure(tmp_path, lambda s: s.update(uid=bad))
    st = PDFStorage(str(out))
    assert isinstance(st.root.uid, str)
    assert any("Knoten-ID ungültig" in w for w in st.load_warnings)
    r = CoreApi().open(path=str(out))
    assert r["ok"] is True and "Knoten-ID ungültig" in r["warning"]


# --- R5-S2: one-pass remove_nodes == sequential remove_node -------------------
def test_r5s2_remove_nodes_equals_sequential_on_random_trees():
    import random
    from core.model import remove_node, remove_nodes

    def build(rng, depth=0):
        n = rng.randint(0, 4) if depth < 4 else 0
        kids = tuple(build(rng, depth + 1) for _ in range(n))
        return Node(name="n", is_folder=bool(kids) or rng.random() < 0.3, children=kids)

    rng = random.Random(5)
    for _ in range(200):
        root = Node(name="r", is_folder=True, children=tuple(build(rng) for _ in range(rng.randint(0, 5))))
        allids = [n.id for n in root.iter() if n.id != root.id]
        pick = [i for i in allids if rng.random() < 0.3]
        # overlap-free like the DeleteMany handler guarantees (no id with a picked ancestor)
        seq = root
        for i in pick:
            seq = remove_node(seq, i)
        assert remove_nodes(root, pick) == seq
    with pytest.raises(ValueError):
        remove_nodes(root, [root.id])


# --- audit R2, follow-up
def test_r2n_3_non_string_uid_is_dropped_with_warning():
    st, n = _parse({"name": "x", "pdf_length": 1, "uid": ["a"]})
    assert isinstance(n.uid, str) and n.uid and st.load_warnings
    hash(n.uid)
    st, f = _parse({"name": "f", "is_folder": True, "uid": {"a": 1}, "children": []})
    assert isinstance(f.uid, str) and st.load_warnings


def test_r2n_3_valid_uid_kept():
    st, n = _parse({"name": "x", "pdf_length": 1, "uid": "abc123"})
    assert n.uid == "abc123" and not st.load_warnings


# --- core audit 2026-11
def _doc_ids(doc):
    return [n.id for n in doc.root.iter()]


def test_insert_nodes_reids_colliding_subtree():
    d = doc_abf()
    imp = Node(name="imp", id="f", is_folder=True,
               children=(Node(name="c", id="a", original_data=b"Z" * 20),))
    d2 = apply(d, InsertNodes("root", (imp,)))
    ids = _doc_ids(d2)
    assert len(ids) == len(set(ids)) == 6
    new_leaf = d2.root.children[-1].children[0]
    assert new_leaf.id != "a" and new_leaf.original_data == b"Z" * 20
    # deleting the imported copy leaves the original
    d3 = apply(d2, Delete(d2.root.children[-1].id))
    assert d3.find("a").original_data == b"X" * 20


def test_insert_nodes_keeps_noncolliding_ids():
    d = doc_abf()
    imp = Node(name="n", id="fresh", is_folder=True)
    d2 = apply(d, InsertNodes("root", (imp,)))
    assert d2.find("fresh") is not None


def test_insert_nodes_dupes_within_batch():
    d = doc_abf()
    n1 = Node(name="n1", id="q"); n2 = Node(name="n2", id="q")
    d2 = apply(d, InsertNodes("root", (n1, n2)))
    ids = _doc_ids(d2)
    assert len(ids) == len(set(ids))


def test_move_many_duplicate_ids_moves_once():
    d2 = apply(doc_abf(), MoveMany(("a", "a"), "f"))
    assert [c.id for c in d2.find("f").children] == ["a"]


class _E:
    def merge(self, parts):
        return b"".join(parts)

    def page_count(self, b):
        return 1


def test_merge_duplicate_ids_rejected():
    with pytest.raises(CommandError):
        apply(doc_abf(), Merge(("a", "a")), _E())


# --- audit R3/R4 (engine)
def test_insert_nodes_collision_reid_is_replayable():
    a = Node(name="a", id="A", pdf_length=1, original_data=create_valid_pdf(pages=1))
    root = Node(name="root", id="r", is_folder=True, children=(a,))
    s = DocumentSession(Document(root))
    dup = Node(name="dup", id="A", pdf_length=1, original_data=create_valid_pdf(pages=1))
    s.dispatch(InsertNodes("r", (dup,)))
    new = [n.id for n in s.document.root.iter() if n.name == "dup"][0]
    assert new != "A"
    s.dispatch(Rename(new, "renamed"))
    d = s.initial
    for c in s.log:
        d = apply(d, c)
    assert d == s.document


# --- security audit R20
# S-3 ------------------------------------------------------------------------
def _doc_and_leaf():
    leaf = Node(name="a")
    return Document(root=Node(name="root", is_folder=True, children=(leaf,))), leaf


@pytest.mark.parametrize("kind", ["AddFolder", "Group"])
@pytest.mark.parametrize("which", ["root", "leaf", 5])
def test_s3_new_id_must_be_fresh_str(kind, which):
    doc, leaf = _doc_and_leaf()
    nid = {"root": doc.root.id, "leaf": leaf.id, 5: 5}[which]
    d = ({"type": "AddFolder", "parent_id": doc.root.id, "name": "F", "new_id": nid} if kind == "AddFolder"
         else {"type": "GroupIntoFolder", "node_ids": [leaf.id], "parent_id": doc.root.id, "new_id": nid})
    with pytest.raises(CommandError):
        C.apply(doc, command_from_dict(d))


def test_s3_fresh_new_id_still_works():
    doc, leaf = _doc_and_leaf()
    out = C.apply(doc, command_from_dict(
        {"type": "AddFolder", "parent_id": doc.root.id, "name": "F", "new_id": "fresh"}))
    assert any(n.id == "fresh" for n in out.root.iter())
