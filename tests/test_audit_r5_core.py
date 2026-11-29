# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit r5 regressions: R5-F1 (unhashable wire ids), R5-F2 (duplicate new_id),
R5-F3 (non-string root uid), open() of unreadable/too-deep files returns {ok:false}."""
import json

import pikepdf
import pytest

from core.api import CoreApi
from core.bridge import save_belegtool
from core.commands import AddFolder, CommandError, GroupIntoFolder, apply
from core.model import Document, Node
from formats.pdf_storage import PDFStorage
from helpers import create_valid_pdf


def _doc():
    return Document(Node(name="root", is_folder=True, children=(
        Node(name="a", pdf_length=1, original_data=create_valid_pdf(pages=1)),
        Node(name="b", pdf_length=1, original_data=create_valid_pdf(pages=1)),
    )))


# --- R5-F1 -------------------------------------------------------------------
@pytest.mark.parametrize("cmd", [
    {"type": "Reset", "node_id": ["x"]},
    {"type": "Delete", "node_id": {"a": 1}},
    {"type": "DeleteMany", "node_ids": [["a"]]},
])
def test_r5f1_dispatch_unhashable_ids_are_error_response(cmd):
    api = CoreApi()
    sid = api.open()["session"]
    r = api.dispatch(sid, cmd)
    assert r["ok"] is False and r["error"]


def test_r5f1_dispatch_unhashable_session_is_error_response():
    api = CoreApi()
    r = api.dispatch(["s"], {"type": "Reset", "node_id": "x"})
    assert r["ok"] is False


# --- R5-F2 -------------------------------------------------------------------
def test_r5f2_addfolder_duplicate_new_id_rejected():
    doc = _doc()
    doc = apply(doc, AddFolder(doc.root.id, new_id="dup"))
    with pytest.raises(CommandError, match="Knoten-ID bereits vergeben"):
        apply(doc, AddFolder(doc.root.id, new_id="dup"))


def test_r5f2_addfolder_existing_node_id_rejected():
    doc = _doc()
    with pytest.raises(CommandError, match="Knoten-ID bereits vergeben"):
        apply(doc, AddFolder(doc.root.id, new_id=doc.root.children[0].id))


def test_r5f2_group_duplicate_new_id_rejected():
    doc = _doc()
    ids = tuple(c.id for c in doc.root.children)
    with pytest.raises(CommandError, match="Knoten-ID bereits vergeben"):
        apply(doc, GroupIntoFolder(node_ids=ids[:1], parent_id=doc.root.id, new_id=ids[1]))


# --- R5-F3 + open() ----------------------------------------------------------
def _file_with_structure(tmp_path, mutate):
    p = tmp_path / "a.belegtool"
    save_belegtool(_doc(), p)
    with pikepdf.open(p, allow_overwriting_input=True) as pdf:
        s = json.loads(str(pdf.docinfo["/JSONStructure"]))
        s = mutate(s) or s
        pdf.docinfo["/JSONStructure"] = json.dumps(s) if not isinstance(s, str) else s
        out = tmp_path / "bad.belegtool"
        pdf.save(out)
    return out


@pytest.mark.parametrize("bad", [["x"], {"a": 1}, 5])
def test_r5f3_root_uid_wrong_type_degrades(tmp_path, bad):
    out = _file_with_structure(tmp_path, lambda s: s.update(uid=bad))
    st = PDFStorage(str(out))
    assert isinstance(st.root.uid, str)
    assert any("Knoten-ID ungültig" in w for w in st.load_warnings)
    r = CoreApi().open(path=str(out))
    assert r["ok"] is True and "Knoten-ID ungültig" in r["warning"]


def test_open_too_deep_returns_error_not_raise(tmp_path):
    deep = ('{"name":"root","is_folder":true,"children":['
            + '{"name":"d","is_folder":true,"children":[' * 250 + ']}' * 250 + ']}')
    out = _file_with_structure(tmp_path, lambda s: deep)
    r = CoreApi().open(path=str(out))
    assert r["ok"] is False and "Baumtiefe" in r["error"]


def test_open_garbage_returns_error_not_raise(tmp_path):
    p = tmp_path / "junk.belegtool"
    p.write_bytes(b"not a pdf at all")
    r = CoreApi().open(path=str(p))
    assert r["ok"] is False and r["error"]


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
