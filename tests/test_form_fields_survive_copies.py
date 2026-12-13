# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Filled form fields stay visible on every page-copying path (audit 2026-12: /AcroForm lost).

"Visible" = pdfium (the app preview, Chrome/Edge) draws the value: the field rectangle holds
as many dark pixels as in the source. Every path runs with and without appearance streams."""
import base64
import io

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name, String

from belegtool_compress import raster
from core.api import CoreApi
from core.engine import RealEngine
from formats import toc_export
from formats.pdf_forms import concat_pages
from formats.pdf_node import PDFNode
from formats.pdf_storage import PDFStorage
from infra import tools

AP = pytest.mark.parametrize("ap", [True, False], ids=["ap", "no-ap"])
WIDE, NARROW = "WWWWWWWW 4711", "iii 1"  # clearly different amounts of ink


def _appearance(pdf, font, font_name, value):
    st = pikepdf.Stream(pdf, f"/Tx BMC BT {font_name} 24 Tf 0 g 4 10 Td ({value}) Tj ET EMC".encode())
    st.Type, st.Subtype, st.BBox = Name.XObject, Name.Form, Array([0, 0, 300, 40])
    st.Resources = Dictionary(Font=Dictionary({font_name: font}))
    return st


def form(ap, *values, name="Name", font_name="/Helv", base="Helvetica"):
    """One page per value, each with its own text field (``name``, ``name1``, …)."""
    pdf = pikepdf.new()
    font = pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name("/" + base)))
    fields = []
    for i, value in enumerate(values or (WIDE,)):
        pdf.add_blank_page(page_size=(400, 400))
        page = pdf.pages[i]
        field = pdf.make_indirect(Dictionary(
            Type=Name.Annot, Subtype=Name.Widget, FT=Name.Tx, T=String(name + (str(i) if i else "")),
            V=String(value), Rect=Array([50, 200, 350, 240]), F=4, P=page.obj,
            DA=String(f"{font_name} 24 Tf 0 g")))
        if ap:
            field.AP = Dictionary(N=_appearance(pdf, font, font_name, value))
        page.obj.Annots = Array([field])
        fields.append(field)
    pdf.Root.AcroForm = Dictionary(Fields=Array(fields), DR=Dictionary(Font=Dictionary({font_name: font})),
                                   DA=String(f"{font_name} 0 Tf 0 g"), NeedAppearances=not ap)
    return _bytes(pdf)


def spanning_form(ap):
    """A field group: ``grp.span`` has a widget on page 1 AND 2, ``grp.hidden`` only on page 2."""
    pdf = pikepdf.new()
    font = pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))
    for _ in range(2):
        pdf.add_blank_page(page_size=(400, 400))
    group = pdf.make_indirect(Dictionary(T=String("grp")))
    span = pdf.make_indirect(Dictionary(FT=Name.Tx, T=String("span"), V=String(WIDE), Parent=group,
                                        DA=String("/Helv 24 Tf 0 g")))
    hidden = pdf.make_indirect(Dictionary(FT=Name.Tx, T=String("hidden"), V=String("GEHEIM"), Parent=group,
                                          DA=String("/Helv 24 Tf 0 g")))

    def widget(page, field, rect):
        w = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, Parent=field,
                                         Rect=Array(rect), F=4, P=page.obj))
        if ap:
            w.AP = Dictionary(N=_appearance(pdf, font, "/Helv", str(field.V)))
        return w

    first, second = pdf.pages[0], pdf.pages[1]
    a, b = widget(first, span, [50, 200, 350, 240]), widget(second, span, [50, 200, 350, 240])
    c = widget(second, hidden, [50, 100, 350, 140])
    first.obj.Annots, second.obj.Annots = Array([a]), Array([b, c])
    span.Kids, hidden.Kids, group.Kids = Array([a, b]), Array([c]), Array([span, hidden])
    pdf.Root.AcroForm = Dictionary(Fields=Array([group]), DR=Dictionary(Font=Dictionary(Helv=font)),
                                   NeedAppearances=not ap)
    return _bytes(pdf)


def _bytes(pdf):
    out = io.BytesIO()
    pdf.save(out)
    return out.getvalue()


def ink(data, page=0):
    """Dark pixels pdfium draws inside the field rectangle of ``page``."""
    with raster.open_pdf(data) as doc:
        image = doc.render(page, 72, True)
    return sum(1 for v in image.crop((55, 162, 345, 198)).tobytes() if v < 100)


def expected(ap, value=WIDE, **kw):
    n = ink(form(ap, value, **kw))
    assert n > 30  # the reference itself must show something
    return n


def values(data):
    """field name -> value, as reachable through /AcroForm."""
    found = {}

    def walk(field, prefix):
        title = str(field.T) if "/T" in field else None
        full = ".".join(p for p in (prefix, title) if p)
        if "/V" in field:
            found[full] = str(field.V)
        for kid in field.get("/Kids", []):
            walk(kid, full)

    with pikepdf.open(io.BytesIO(data)) as pdf:
        for field in pdf.Root.AcroForm.Fields:
            walk(field, "")
    return found


def _leaf(name, data, pages=1):
    node = PDFNode(name=name, pdf_data=data)
    node.pdf_length = pages
    return node


def _api_with(tmp_path, *datas):
    paths = []
    for i, data in enumerate(datas):
        path = tmp_path / f"form{i}.pdf"
        path.write_bytes(data)
        paths.append(str(path))
    api = CoreApi()
    sid = api.hello()["session"]
    assert api.import_paths(sid, paths)["ok"]
    return api, sid


# ── engine: split / split into / merge / rotate ──────────────────────────────

@AP
def test_split_keeps_each_field(ap):
    parts = RealEngine().split(form(ap, WIDE, NARROW))
    assert [ink(p) for p in parts] == [expected(ap), expected(ap, NARROW)]
    assert [values(p) for p in parts] == [{"Name": WIDE}, {"Name1": NARROW}]


@AP
def test_split_into_chunks_keeps_fields(ap):
    chunks = RealEngine().split_chunks(form(ap, WIDE, NARROW, WIDE), 2)
    assert [n for _, n in chunks] == [2, 1]
    assert [ink(chunks[0][0], 0), ink(chunks[0][0], 1), ink(chunks[1][0])] == [
        expected(ap), expected(ap, NARROW), expected(ap)]


@AP
def test_merge_keeps_colliding_fields_apart(ap):
    merged = RealEngine().merge([form(ap, WIDE), form(ap, NARROW), form(ap, WIDE)])
    assert values(merged) == {"Name": WIDE, "Name_2": NARROW, "Name_3": WIDE}
    assert [ink(merged, i) for i in range(3)] == [expected(ap), expected(ap, NARROW), expected(ap)]


@AP
def test_merge_keeps_each_sources_font(ap):
    """Same resource name for another font, and a font name only the second source has."""
    merged = RealEngine().merge([form(ap), form(ap, base="Courier"), form(ap, font_name="/F7", base="Times-Roman")])
    assert [ink(merged, i) for i in range(3)] == [
        expected(ap), expected(ap, base="Courier"), expected(ap, font_name="/F7", base="Times-Roman")]


def test_merge_with_a_formless_source():
    plain = _bytes(_blank(1))
    merged = RealEngine().merge([plain, form(False)])
    assert ink(merged, 1) == expected(False)


def _blank(n):
    pdf = pikepdf.new()
    for _ in range(n):
        pdf.add_blank_page(page_size=(400, 400))
    return pdf


@AP
def test_field_spanning_pages_survives_split_without_hidden_values(ap):
    source = spanning_form(ap)
    first, second = RealEngine().split(source)
    assert ink(first) == ink(second) == ink(source)
    assert values(first) == {"grp.span": WIDE}  # grp.hidden is on page 2 only
    assert values(second) == {"grp.span": WIDE, "grp.hidden": "GEHEIM"}
    assert b"GEHEIM" not in first
    merged = RealEngine().merge([first, second])
    assert ink(merged, 0) == ink(merged, 1) == ink(source)


@AP
def test_rotate_keeps_the_value(ap):
    turned = RealEngine().rotate(RealEngine().rotate(form(ap), 180), 180)
    assert ink(turned) == expected(ap)


# ── folder data / DATEV bytes ────────────────────────────────────────────────

def test_lone_sheet_passes_through_unchanged():
    data = form(False)
    root = PDFNode(name="r", is_folder=True)
    root.add_child(_leaf("a", data))
    assert root.current_pdf_data == data


def test_lone_sheet_with_document_action_is_copied():
    with pikepdf.open(io.BytesIO(form(False))) as pdf:
        pdf.Root.OpenAction = Dictionary(S=Name.JavaScript, JS=String("app.alert(1)"))
        data = _bytes(pdf)
    out = concat_pages([(data, None)], passthrough=True)
    with pikepdf.open(io.BytesIO(out)) as pdf:
        assert "/OpenAction" not in pdf.Root
    assert ink(out) == expected(False)


@AP
def test_folder_data_keeps_all_fields_and_is_stable(ap):
    root = PDFNode(name="r", is_folder=True)
    folder = PDFNode(name="f", is_folder=True)
    folder.add_child(_leaf("a", form(ap, WIDE)))
    root.add_child(folder)
    root.add_child(_leaf("b", form(ap, NARROW)))
    data = root.current_pdf_data
    assert [ink(data, 0), ink(data, 1)] == [expected(ap), expected(ap, NARROW)]
    assert data == root.current_pdf_data  # the preview cache keys on the bytes


class _Service:
    sent = None

    def capture_provenance(self, path, data):
        return None, None

    def writeback(self, prov, baseline, edited, **kw):
        self.sent = edited
        return {"ok": True, "verdict": "ok", "new_change_dt": "x"}


@AP
def test_pdftool_write_back_sends_and_stores_the_values(ap, tmp_path):
    checkout = tmp_path / "22222222-2222-2222-2222-222222222222" / "99"
    checkout.parent.mkdir()
    checkout.write_bytes(form(ap, NARROW))
    api, service = CoreApi(), _Service()
    api._datev_mode, api._datev_service = True, service
    sid = api.open(None, str(checkout))["session"]
    api._datev_set_provenance(sid, {"doc_guid": checkout.parent.name, "file_id": 99, "structure_item_id": 7,
                                    "correspondence_partner_guid": None, "source_name": "99"})
    api._datev_baseline[sid] = {"open_change_dt": "t", "opened_sha256": "h", "was_checked_out_at_open": False}
    assert api.update_pdf_bytes(sid, base64.b64encode(form(ap, WIDE)).decode())["ok"]
    assert api.datev_save_back(sid)["ok"]
    assert ink(service.sent) == ink(checkout.read_bytes()) == expected(ap)


# ── export ───────────────────────────────────────────────────────────────────

@AP
@pytest.mark.parametrize("options", [{"toc": False}, {"toc": True}], ids=["plain", "toc"])
def test_export_keeps_fields(ap, options, tmp_path):
    api, sid = _api_with(tmp_path, form(ap, WIDE), form(ap, NARROW))
    out = tmp_path / "export.pdf"
    assert api.export(sid, str(out), options=options)["ok"]
    data = out.read_bytes()
    front = api._engine.page_count(data) - 2
    assert [ink(data, front), ink(data, front + 1)] == [expected(ap), expected(ap, NARROW)]
    assert sorted(values(data).values()) == sorted([WIDE, NARROW])


@AP
@pytest.mark.parametrize("level", ["top", "page"])
def test_split_export_keeps_fields(ap, level, tmp_path):
    nodes = [_leaf("two", form(ap, WIDE, NARROW), 2), _leaf("one", form(ap, NARROW), 1)]
    paths = toc_export.export_pdf_split_with_toc(nodes, str(tmp_path / "s.pdf"), 1, level)
    seen = []
    for path in paths:
        data = open(path, "rb").read()
        with raster.open_pdf(data) as doc:
            count = doc.page_count
        seen += [n for n in (ink(data, i) for i in range(1, count)) if n]  # page 0 = TOC
    assert seen == [expected(ap), expected(ap, NARROW), expected(ap, NARROW)]


# ── .belegtool, view in new window, compression, repair ──────────────────────

@AP
def test_belegtool_roundtrip_keeps_each_font_and_value(ap, tmp_path):
    kinds = [{}, {"base": "Courier"}, {"font_name": "/F7", "base": "Times-Roman"}]
    root = PDFNode(name="r", is_folder=True)
    for i, kw in enumerate(kinds):
        root.add_child(_leaf(f"n{i}", form(ap, **kw)))
    storage = PDFStorage()
    storage.root = root
    path = tmp_path / "m.belegtool"
    path.write_bytes(storage.to_bytes())
    saved = path.read_bytes()
    assert [ink(saved, i) for i in range(3)] == [expected(ap, **kw) for kw in kinds]
    api = CoreApi()
    sid = api.open(None, str(path))["session"]
    leaves = api._sessions[sid].document.root.children
    assert [ink(n.current_data or n.original_data) for n in leaves] == [expected(ap, **kw) for kw in kinds]


@AP
def test_view_subset_file_keeps_fields(ap, tmp_path):
    api, sid = _api_with(tmp_path, form(ap, WIDE), form(ap, NARROW))
    ids = [c["id"] for c in api.get_state(sid)["tree"]["children"]]
    res = api.materialize_subset(sid, ids[1:], "view")
    with open(res["path"], "rb") as f:
        assert ink(f.read()) == expected(ap, NARROW)


@AP
def test_compression_after_merge_keeps_the_values_visible(ap):
    engine = RealEngine()
    merged = engine.merge([_scan_form(ap), _scan_form(ap)])
    compressed = engine.compress(merged, 100, "jpg")
    assert compressed is not None
    for page in range(2):
        assert ink(compressed, page) > expected(ap) // 2


def _scan_form(ap):
    """A form over a noisy 'scan' so that rasterising makes it smaller."""
    import random
    with pikepdf.open(io.BytesIO(form(ap))) as pdf:
        rng = random.Random(1)
        noise = pikepdf.Stream(pdf, bytes(200 + rng.randrange(56) for _ in range(1500 * 600)))
        noise.Type, noise.Subtype, noise.Width, noise.Height = Name.XObject, Name.Image, 600, 250
        noise.ColorSpace, noise.BitsPerComponent = Name.DeviceGray, 8
        page = pdf.pages[0]
        page.obj.Resources = Dictionary(XObject=Dictionary(Im0=noise))
        page.obj.Contents = pikepdf.Stream(pdf, b"q 360 0 0 140 20 20 cm /Im0 Do Q")
        return _bytes(pdf)


@AP
def test_tolerant_repair_copy_keeps_the_form(ap):
    assert ink(tools._rewrite_tolerant(form(ap))) == expected(ap)
