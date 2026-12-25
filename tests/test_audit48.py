# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit round 48: layers with usage rules (/AS), in long linked documents, and with equal names."""
import io

import pikepdf
import pytest

import formats.pdf_storage as pdf_storage
from core.engine import RealEngine
from tests.test_audit45 import _file, _import
from tests.test_audit47 import _dark, _layered


def _saved(api, sid, path):
    assert api.save(sid, str(path))["ok"]
    return path.read_bytes()


def _automatic(data):
    with pikepdf.open(io.BytesIO(data)) as pdf:
        rules = list(pdf.Root.OCProperties.D.AS)
        assert all(o.objgen in {g.objgen for g in pdf.Root.OCProperties.OCGs} for r in rules for o in r.OCGs)
        return [(str(r.Event), [str(c) for c in r.Category], len(r.OCGs)) for r in rules]


def test_usage_rules_of_layers_survive_save_export_split_and_merge(tmp_path):
    data = _layered(3, automatic=True)
    rule = [("/Print", ["/Print"], 1)]
    api, sid, _resp = _import(_file(tmp_path, data))
    saved = _saved(api, sid, tmp_path / "m.belegtool")
    assert _dark(saved) == [False] * 3 and _automatic(saved) == rule
    for options in ({"toc": False}, {"toc": True}):
        resp = api.export(sid, str(tmp_path / "e.pdf"), None, options)
        assert resp["ok"] and not resp.get("warning"), resp
        exported = (tmp_path / "e.pdf").read_bytes()
        assert _dark(exported)[-3:] == [False] * 3 and _automatic(exported) == rule
    engine = RealEngine()
    parts = engine.split(data)
    assert [_automatic(p) for p in parts] == [rule] * 3
    assert _automatic(engine.merge(parts)) == rule * 3
    opened = api.open(None, str(tmp_path / "m.belegtool"))["session"]
    leaf = next(n for n in api.session_token(opened).document.root.iter() if not n.is_folder)
    assert _automatic(leaf.current_data or leaf.original_data) == rule


def test_layers_stay_hidden_in_a_long_linked_document(tmp_path):
    long = tmp_path / "lang.pdf"
    long.write_bytes(_layered(200, linked=True))
    api, sid, _resp = _import(long, _file(tmp_path, _layered(1)))
    saved = _saved(api, sid, tmp_path / "m.belegtool")
    assert not any(_dark(saved))
    with pikepdf.open(io.BytesIO(saved)) as pdf, pdf.open_outline() as outline:
        assert [i.title for i in outline.root] == ["b", "lang"]  # the last import stands on top
        assert outline.root[1].destination[0].objgen == pdf.pages[1].obj.objgen


def test_layers_stay_hidden_when_the_form_copy_fails(tmp_path, monkeypatch):
    def broken(*_a, **_k):
        raise RuntimeError("x")
    api, sid, _resp = _import(_file(tmp_path, _layered(2)))
    monkeypatch.setattr(pdf_storage, "concat_pages", broken)
    assert _dark(_saved(api, sid, tmp_path / "m.belegtool")) == [False, False]


@pytest.mark.parametrize("way", ["merge", "save"])
def test_layers_with_equal_names_keep_their_own_state(tmp_path, way):
    data = _layered(1, base_off=True, twins=2)
    assert _dark(data) == [False]
    if way == "merge":
        assert _dark(RealEngine().merge([data, data])) == [False, False]
    else:
        api, sid, _resp = _import(_file(tmp_path, data))
        assert _dark(_saved(api, sid, tmp_path / "m.belegtool")) == [False]
