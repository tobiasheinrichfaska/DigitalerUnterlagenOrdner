# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit round 47: hidden layers stay hidden, embedded files are named before they are lost, and a
damaged one-page PDF can be saved from the PDF-Tool."""
import base64
import io

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name, String

from core.api import CoreApi
from core.engine import RealEngine
from services.render import render_pdf_to_images
from tests.test_audit45 import _file, _import, _pdf, _zip
from tests.test_audit46 import _entry, _lose


def _layered(pages=2, base_off=False, shown=False, automatic=False, linked=False, twins=0):
    """A black square on every page in one shared layer (switched off unless ``shown``)."""
    pdf = pikepdf.open(io.BytesIO(_pdf(pages)))
    layer = pdf.make_indirect(Dictionary(Type=Name.OCG, Name=String("Entwurf")))
    state = Dictionary(Order=Array([layer]))
    if base_off:
        state.BaseState = Name.OFF
    elif not shown:
        state.OFF = Array([layer])
    others = [pdf.make_indirect(Dictionary(Type=Name.OCG, Name=String("Entwurf"))) for _ in range(twins)]
    if others:
        state.ON = Array(others)
    if automatic:  # what Acrobat writes for watermarks and headers
        state.AS = Array([Dictionary(Event=Name.Print, Category=Array([Name.Print]), OCGs=Array([layer]))])
    pdf.Root.OCProperties = Dictionary(OCGs=Array([layer, *others]), D=state)
    for page in pdf.pages:
        page.obj.Resources.Properties = Dictionary({f"/MC{i}": o for i, o in enumerate([layer, *others])})
        page.obj.Contents = Array([page.obj.Contents, pdf.make_stream(
            b"/OC /MC0 BDC 0 g 100 100 300 300 re f EMC")])
    if linked:  # "next page" on every page
        all_pages = [p.obj for p in pdf.pages]
        for page, following in zip(all_pages, all_pages[1:]):
            page.Annots = Array([Dictionary(Type=Name.Annot, Subtype=Name.Link, Rect=[0, 0, 9, 9],
                                            Dest=Array([following, Name.Fit]))])
    out = io.BytesIO()
    pdf.save(out)
    return out.getvalue()


def _dark(data):
    """Per page: is the square drawn?"""
    return [sum(im.convert("L").histogram()[:128]) > 20000 for im in render_pdf_to_images(data, 50)]


@pytest.mark.parametrize("base_off", [False, True])
def test_hidden_layers_stay_hidden_through_save_export_and_datev(tmp_path, base_off):
    data = _layered(base_off=base_off)
    assert _dark(data) == [False, False] and _dark(_layered(shown=True)) == [True, True]
    visible = tmp_path / "sichtbar.pdf"
    visible.write_bytes(_layered(1, shown=True))
    api, sid, _resp = _import(_file(tmp_path, data), visible)
    want = [True, False, False]
    target = tmp_path / "m.belegtool"
    for _ in range(2):  # save, open, save again
        assert api.save(sid, str(target))["ok"]
        assert _dark(target.read_bytes()) == want
        sid = api.open(None, str(target))["session"]
        entries = [n for n in api.session_token(sid).document.root.iter() if not n.is_folder]
        assert [d for n in entries for d in _dark(n.current_data or n.original_data)] == want
    with pikepdf.open(target) as pdf:
        assert len(pdf.Root.OCProperties.OCGs) == 2  # no growth from round to round
    for options in ({"toc": False}, {"toc": True}):
        assert api.export(sid, str(tmp_path / "e.pdf"), None, options)["ok"]
        assert _dark((tmp_path / "e.pdf").read_bytes())[-3:] == want
    assert _dark(api._datev_effective_bytes(sid)) == want


def test_hidden_layers_stay_hidden_in_split_and_merge(tmp_path):
    data, shown = _layered(3), _layered(1, shown=True)
    engine = RealEngine()
    parts = engine.split(data)
    assert [_dark(p) for p in parts] == [[False]] * 3
    merged = engine.merge([parts[0], shown, parts[2]])
    assert _dark(merged) == [False, True, False]
    api, sid, _resp = _import(_file(tmp_path, data))
    assert api.export(sid, str(tmp_path / "e.pdf"), None, {"split_pages": 1, "split_level": "page"})["ok"]
    files = sorted(tmp_path.glob("e*.pdf"))
    assert len(files) == 3 and not any(_dark(f.read_bytes())[-1] for f in files)


def _with_attachment():
    pdf = pikepdf.open(io.BytesIO(_pdf(1)))
    pdf.attachments["factur-x.xml"] = pikepdf.AttachedFileSpec(pdf, b"<xml/>", filename="factur-x.xml")
    out = io.BytesIO()
    pdf.save(out)
    return out.getvalue()


@pytest.mark.parametrize("pack", [_file, _zip])
def test_embedded_files_are_named_on_import(tmp_path, pack):
    _api, _sid, resp = _import(pack(tmp_path, _with_attachment()))
    assert resp["ok"] and not resp.get("warning")
    assert "factur-x.xml" in (resp.get("notice") or ""), resp.get("notice")


def test_embedded_files_are_named_on_open(tmp_path):
    api = CoreApi()
    resp = api.open(None, str(_file(tmp_path, _with_attachment())))
    assert "factur-x.xml" in (resp.get("notice") or "") and not resp.get("warning")


@pytest.mark.parametrize("count", [b"1", b"2", b"9"])
def test_a_wrong_page_count_does_not_hide_pages_from_the_preview(tmp_path, count):
    data = _pdf().replace(b"/Count 3", b"/Count " + count)
    api, sid, resp = _import(_file(tmp_path, data))
    entry = _entry(api, sid)
    assert not resp.get("warning") and entry.pdf_length == 3
    assert len(render_pdf_to_images(entry.original_data, 30)) == 3


def test_the_pdf_tool_is_told_to_ask_for_a_name(tmp_path):
    path = _file(tmp_path, _lose(_pdf(2), 2))
    api = CoreApi()
    sid = api.open(None, str(path))["session"]
    before = _entry(api, sid).current_data
    resp = api.save_pdf_bytes(sid, base64.b64encode(_pdf(1)).decode())
    assert not resp["ok"] and resp["code"] == "no_path", resp
    assert _entry(api, sid).current_data == before
    assert api.save_pdf_as(sid, base64.b64encode(_pdf(1)).decode(), str(tmp_path / "neu.pdf"))["ok"]
