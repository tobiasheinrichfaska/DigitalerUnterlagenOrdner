# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit round 49: saving a document with form fields or layers (pages copied with pikepdf)."""
import io

import pikepdf
import pytest
from PIL import Image

import formats.pdf_storage as pdf_storage
from core.api import CoreApi
from core.bridge import save_belegtool
from core.model import Document, Node
from tests.test_audit47 import _dark, _layered
from tests.export.test_form_fields_survive_copies import form
from tests.datev.test_datev_coreapi import _pdf


def _leaf(name, data):
    with pikepdf.open(io.BytesIO(data)) as pdf:
        return Node(name=name, original_data=data, pdf_length=len(pdf.pages))


def _folder(name, *children):
    return Node(name=name, is_folder=True, children=tuple(children))


def _saved(path, *children):
    save_belegtool(Document(_folder("root", *children)), str(path))
    return path.read_bytes()


def _scan(seed):
    out = io.BytesIO()
    Image.effect_noise((60, 80), 60).save(out, "PDF")
    return out.getvalue()


@pytest.mark.parametrize("special", [lambda: form(False, "Wert"), lambda: _layered(1)], ids=["form", "layers"])
def test_a_cut_off_file_can_still_be_repaired(tmp_path, special):
    data = _saved(tmp_path / "m.belegtool", _leaf("F", special()), *[_leaf(f"b{i}", _scan(i)) for i in range(60)])
    for cut in (60, len(data) // 10):
        broken = tmp_path / "ab.belegtool"
        broken.write_bytes(data[:-cut])
        api = CoreApi()
        refused = api.open(None, str(broken))
        assert not refused["ok"]
        repaired = api.repair(refused["repair"][0]["token"])
        assert repaired["ok"], repaired
        sid = api.open(None, repaired["path"])["session"]
        assert sum(n.pdf_length for n in api.session_token(sid).document.root.iter() if not n.is_folder) == 61


@pytest.mark.parametrize("special", [lambda: form(False, "Wert"), lambda: _layered(1)], ids=["form", "layers"])
def test_an_empty_folder_at_the_end_keeps_the_way_that_preserves_forms(tmp_path, monkeypatch, special):
    def fallback(*_a, **_k):
        raise AssertionError("pypdf way: fonts of the second form get lost")
    monkeypatch.setattr(pdf_storage, "append_document", fallback)
    data = _saved(tmp_path / "m.belegtool", _leaf("F", special()), _folder("leer", _folder("auch leer")))
    with pikepdf.open(io.BytesIO(data)) as pdf, pdf.open_outline() as outline:
        assert [i.title for i in outline.root] == ["F", "leer"]
        assert outline.root[1].children[0].title == "auch leer"


def test_bookmarks_of_deep_folders_are_written(tmp_path):
    node = _leaf("tief", _layered(1))
    for level in range(40, 0, -1):
        node = _folder(f"o{level}", node)
    data = _saved(tmp_path / "m.belegtool", node)
    assert _dark(data) == [False]
    api = CoreApi()
    sid = api.open(None, str(tmp_path / "m.belegtool"))["session"]
    assert api.export(sid, str(tmp_path / "e.pdf"), None, {"toc": False, "bookmarks": True})["ok"]
    for written in (data, (tmp_path / "e.pdf").read_bytes()):
        with pikepdf.open(io.BytesIO(written)) as pdf:
            entry, titles = pdf.Root.Outlines, []
            while "/First" in entry:
                entry = entry.First
                titles.append(str(entry.Title))
        assert len(titles) == 41 and titles[-1] == "tief"


def test_a_view_in_a_new_window_has_no_datev_link(tmp_path):
    leaves = [Node(name=n, original_data=_pdf(1), pdf_length=1) for n in ("a", "b")]
    root = Node(name="root", is_folder=True, children=tuple(leaves), datev={"doc_guid": "g", "file_id": "1"})
    source = tmp_path / "m.belegtool"
    save_belegtool(Document(root), str(source))
    api = CoreApi()
    sid = api.open(None, str(source))["session"]
    document = api.session_token(sid).document
    assert document.root.datev
    view = api.materialize_subset(sid, [document.root.children[0].id], "Tag")
    opened = api.open(None, view["path"])
    assert not api.session_token(opened["session"]).document.root.datev
