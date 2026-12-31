# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Names of entries: empty and blank names are refused, unpaired surrogates never block a save, names from the wire are checked."""
import pytest

from core import commands as C
from core.bridge import load_belegtool, save_belegtool
from core.commands import AddFolder, apply, command_from_dict, CommandError, Rename
from core.model import Document, Node
from doc_support import doc_of


# --- acceptance findings AC-1/2/4/5, IO-6
# --- AC-1 -------------------------------------------------------------------
@pytest.mark.parametrize("name", ["", "   "])
def test_add_folder_rejects_empty_name(name):
    doc = Document(Node(name="root", is_folder=True))
    with pytest.raises(CommandError, match="Der Name darf nicht leer sein"):
        apply(doc, AddFolder(parent_id=doc.root.id, name=name))


def test_add_folder_default_name_still_works():
    doc = Document(Node(name="root", is_folder=True))
    out = apply(doc, AddFolder(parent_id=doc.root.id))
    assert out.root.children[0].name == "Neuer Ordner"


# --- audit R6
def _blank_pdf():
    from pypdf import PdfWriter
    import io
    w = PdfWriter(); w.add_blank_page(72, 72); b = io.BytesIO(); w.write(b)
    return b.getvalue()


def _doc(name="a"):
    return Document(Node(name="root", id="r", is_folder=True, children=(
        Node(name=name, id="a", pdf_length=1, original_data=_blank_pdf()),)))


# ---- I-4
@pytest.mark.parametrize("bad", ["a\ud800b", "\udfff", "x\udc80"])
def test_unpaired_surrogate_name_never_blocks_save(tmp_path, bad):
    n = Node(name=bad, id="a", pdf_length=1, original_data=_blank_pdf())
    assert "\ud800" not in n.name and "\udfff" not in n.name and "\udc80" not in n.name
    p = str(tmp_path / "d.belegtool")
    save_belegtool(Document(Node(name="root", id="r", is_folder=True, children=(n,))), p)
    assert load_belegtool(p).root.children[0].name == n.name


def test_surrogate_name_in_stored_json_is_normalised_on_load():
    from formats.pdf_storage import PDFStorage
    node = PDFStorage()._parse_node({"name": "q\ud800", "is_folder": True}, None, [0], 0)
    assert node.name == "q\ufffd"


def test_rename_to_surrogate_is_normalised():
    from core.commands import apply, Rename
    d = apply(_doc(), Rename("a", "n\ud800"))
    assert d.find("a").name == "n�"


# --- audit R7
# --- R7-L5: whitespace-only names ---------------------------------------------
def test_rename_rejects_whitespace_only_and_trims():
    d0 = doc_of(Node(name="a", id="a", original_data=b"A"))
    with pytest.raises(CommandError):
        apply(d0, Rename("a", "   "), None)
    assert apply(d0, Rename("a", "  neu  "), None).find("a").name == "neu"


# --- mutation audit x3
# MU-8  core/model.py:86  Node.__post_init__ scrubs lone surrogates from name AND tags
def test_node_scrubs_lone_surrogates_in_name_and_tags():
    n = Node(name="a\ud83db", tags=("t\ud800x", "ok"))
    assert n.name == "a�b"
    assert n.tags == ("t�x", "ok")
    n.name.encode("utf-8")           # would raise before the scrub existed
    for t in n.tags:
        t.encode("utf-8")
    assert Node(name="plain", tags=("x",)).tags == ("x",)


# --- security audit R20
# S-3 ------------------------------------------------------------------------
def _doc_and_leaf():
    leaf = Node(name="a")
    return Document(root=Node(name="root", is_folder=True, children=(leaf,))), leaf


@pytest.mark.parametrize("name", [123, None, ["x"], "x" * 5000])
def test_s3_rename_rejects_bad_names(name):
    doc, leaf = _doc_and_leaf()
    with pytest.raises(CommandError):
        C.apply(doc, command_from_dict({"type": "Rename", "node_id": leaf.id, "name": name}))


def test_s3_rename_ok():
    doc, leaf = _doc_and_leaf()
    out = C.apply(doc, command_from_dict({"type": "Rename", "node_id": leaf.id, "name": "neu"}))
    assert out.root.children[0].name == "neu"
