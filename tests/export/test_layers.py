# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Hidden layers (optional content) stay hidden through save, export, split, merge and DATEV."""
import io

import pikepdf
import pytest

import formats.pdf_storage as pdf_storage
from core.engine import RealEngine
from pdf_support import dark_pages, import_files, layered_pdf, pdf_file


# --- audit round 47
@pytest.mark.parametrize("base_off", [False, True])
def test_hidden_layers_stay_hidden_through_save_export_and_datev(tmp_path, base_off):
    data = layered_pdf(base_off=base_off)
    assert dark_pages(data) == [False, False] and dark_pages(layered_pdf(shown=True)) == [True, True]
    visible = tmp_path / "sichtbar.pdf"
    visible.write_bytes(layered_pdf(1, shown=True))
    api, sid, _resp = import_files(pdf_file(tmp_path, data), visible)
    want = [True, False, False]
    target = tmp_path / "m.belegtool"
    for _ in range(2):  # save, open, save again
        assert api.save(sid, str(target))["ok"]
        assert dark_pages(target.read_bytes()) == want
        sid = api.open(None, str(target))["session"]
        entries = [n for n in api.session_token(sid).document.root.iter() if not n.is_folder]
        assert [d for n in entries for d in dark_pages(n.current_data or n.original_data)] == want
    with pikepdf.open(target) as pdf:
        assert len(pdf.Root.OCProperties.OCGs) == 2  # no growth from round to round
    for options in ({"toc": False}, {"toc": True}):
        assert api.export(sid, str(tmp_path / "e.pdf"), None, options)["ok"]
        assert dark_pages((tmp_path / "e.pdf").read_bytes())[-3:] == want
    assert dark_pages(api._datev_effective_bytes(sid)) == want


def test_a_layer_shown_although_the_rest_starts_hidden_stays_shown():
    """Audit round 80: /BaseState /OFF with the layer listed in /ON."""
    with pikepdf.open(io.BytesIO(layered_pdf(2, base_off=True))) as pdf:
        pdf.Root.OCProperties.D.ON = pikepdf.Array([pdf.Root.OCProperties.OCGs[0]])
        out = io.BytesIO()
        pdf.save(out)
    data = out.getvalue()
    assert dark_pages(data) == [True, True]
    assert [dark_pages(part) for part in RealEngine().split(data)] == [[True]] * 2


def test_hidden_layers_stay_hidden_in_split_and_merge(tmp_path):
    data, shown = layered_pdf(3), layered_pdf(1, shown=True)
    engine = RealEngine()
    parts = engine.split(data)
    assert [dark_pages(p) for p in parts] == [[False]] * 3
    merged = engine.merge([parts[0], shown, parts[2]])
    assert dark_pages(merged) == [False, True, False]
    api, sid, _resp = import_files(pdf_file(tmp_path, data))
    assert api.export(sid, str(tmp_path / "e.pdf"), None, {"split_pages": 1, "split_level": "page"})["ok"]
    files = sorted(tmp_path.glob("e*.pdf"))
    assert len(files) == 3 and not any(dark_pages(f.read_bytes())[-1] for f in files)


# --- audit round 48
def _saved(api, sid, path):
    assert api.save(sid, str(path))["ok"]
    return path.read_bytes()


def _automatic(data):
    with pikepdf.open(io.BytesIO(data)) as pdf:
        rules = list(pdf.Root.OCProperties.D.AS)
        assert all(o.objgen in {g.objgen for g in pdf.Root.OCProperties.OCGs} for r in rules for o in r.OCGs)
        return [(str(r.Event), [str(c) for c in r.Category], len(r.OCGs)) for r in rules]


def test_usage_rules_of_layers_survive_save_export_split_and_merge(tmp_path):
    data = layered_pdf(3, automatic=True)
    rule = [("/Print", ["/Print"], 1)]
    api, sid, _resp = import_files(pdf_file(tmp_path, data))
    saved = _saved(api, sid, tmp_path / "m.belegtool")
    assert dark_pages(saved) == [False] * 3 and _automatic(saved) == rule
    for options in ({"toc": False}, {"toc": True}):
        resp = api.export(sid, str(tmp_path / "e.pdf"), None, options)
        assert resp["ok"] and not resp.get("warning"), resp
        exported = (tmp_path / "e.pdf").read_bytes()
        assert dark_pages(exported)[-3:] == [False] * 3 and _automatic(exported) == rule
    engine = RealEngine()
    parts = engine.split(data)
    assert [_automatic(p) for p in parts] == [rule] * 3
    assert _automatic(engine.merge(parts)) == rule * 3
    opened = api.open(None, str(tmp_path / "m.belegtool"))["session"]
    leaf = next(n for n in api.session_token(opened).document.root.iter() if not n.is_folder)
    assert _automatic(leaf.current_data or leaf.original_data) == rule


def test_layers_stay_hidden_in_a_long_linked_document(tmp_path):
    long = tmp_path / "lang.pdf"
    long.write_bytes(layered_pdf(200, linked=True))
    api, sid, _resp = import_files(long, pdf_file(tmp_path, layered_pdf(1)))
    saved = _saved(api, sid, tmp_path / "m.belegtool")
    assert not any(dark_pages(saved))
    with pikepdf.open(io.BytesIO(saved)) as pdf, pdf.open_outline() as outline:
        assert [i.title for i in outline.root] == ["b", "lang"]  # the last import stands on top
        assert outline.root[1].destination[0].objgen == pdf.pages[1].obj.objgen


def test_layers_stay_hidden_when_the_form_copy_fails(tmp_path, monkeypatch):
    def broken(*_a, **_k):
        raise RuntimeError("x")
    api, sid, _resp = import_files(pdf_file(tmp_path, layered_pdf(2)))
    monkeypatch.setattr(pdf_storage, "concat_pages", broken)
    assert dark_pages(_saved(api, sid, tmp_path / "m.belegtool")) == [False, False]


@pytest.mark.parametrize("way", ["merge", "save"])
def test_layers_with_equal_names_keep_their_own_state(tmp_path, way):
    data = layered_pdf(1, base_off=True, twins=2)
    assert dark_pages(data) == [False]
    if way == "merge":
        assert dark_pages(RealEngine().merge([data, data])) == [False, False]
    else:
        api, sid, _resp = import_files(pdf_file(tmp_path, data))
        assert dark_pages(_saved(api, sid, tmp_path / "m.belegtool")) == [False]
