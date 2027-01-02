# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Filled form fields stay visible on every page-copying path (audit 2026-12: /AcroForm lost).

"Visible" = pdfium (the app preview, Chrome/Edge) draws the value: the field rectangle holds
as many dark pixels as in the source. Every path runs with and without appearance streams."""
import os
import base64
import io

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name, String

from belegtool_compress import raster
from core.api import CoreApi
from core.engine import RealEngine
from formats import toc_export
from formats.pdf_forms import concat_pages, split_every
from formats.redact_content import spelled
from formats.pdf_node import PDFNode
from formats.pdf_storage import PDFStorage
from infra import tools
from pdf_support import changed_pdf, counted_leaf, form_with_looks, layered_pdf, node_folder, saved_bytes
from pypdf import PdfReader
from services.render import render_pdf_to_images
import formats.pdf_storage as pdf_storage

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
@pytest.mark.parametrize("titles", [("name", "name_2"), ("name_2", "name")])
def test_a_new_field_name_is_not_one_the_same_source_uses(ap, titles):
    """Audit round 71: merged forms hold ``name`` and ``name_2``. Behind another ``name`` the first became
    ``name_2`` as well, and viewers showed one value in both."""
    def titled(names, values):
        with pikepdf.open(io.BytesIO(form(ap, *values))) as pdf:
            for field, title in zip(pdf.Root.AcroForm.Fields, names):
                field.T = String(title)
            return _bytes(pdf)
    first, second = titled(["name"], ["ANNA"]), titled(titles, [WIDE, NARROW])
    both = RealEngine().merge([first, second])
    assert sorted(values(both).values()) == sorted(["ANNA", WIDE, NARROW])
    assert [ink(both, 1), ink(both, 2)] == [expected(ap), expected(ap, NARROW)]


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


@pytest.mark.parametrize("where", ["/OpenAction", "/AA", "/Names"])
def test_lone_sheet_with_document_action_is_copied(where):
    script = Dictionary(S=Name.JavaScript, JS=String("app.alert(1)"))
    with pikepdf.open(io.BytesIO(form(False))) as pdf:
        pdf.Root[where] = {"/OpenAction": script, "/AA": Dictionary(WC=script),
                           "/Names": Dictionary(JavaScript=Dictionary(Names=Array([String("a"), script])))}[where]
        data = _bytes(pdf)
    out = concat_pages([(data, None)], passthrough=True)
    with pikepdf.open(io.BytesIO(out)) as pdf:
        assert where not in pdf.Root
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


# --- audit round 49
@pytest.mark.parametrize("special", [lambda: form(False, "Wert"), lambda: layered_pdf(1)], ids=["form", "layers"])
def test_an_empty_folder_at_the_end_keeps_the_way_that_preserves_forms(tmp_path, monkeypatch, special):
    def fallback(*_a, **_k):
        raise AssertionError("pypdf way: fonts of the second form get lost")
    monkeypatch.setattr(pdf_storage, "append_document", fallback)
    data = saved_bytes(tmp_path / "m.belegtool", counted_leaf("F", special()), node_folder("leer", node_folder("auch leer")))
    with pikepdf.open(io.BytesIO(data)) as pdf, pdf.open_outline() as outline:
        assert [i.title for i in outline.root] == ["F", "leer"]
        assert outline.root[1].children[0].title == "auch leer"


# --- audit round 50
def _pixels(data):
    return [im.convert("L").tobytes() for im in render_pdf_to_images(data, 72)]


@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
def test_a_form_without_appearances_leaves_the_other_forms_as_they_are(order):
    sources = [form_with_looks(False, "1234.5"), form_with_looks(True)]
    want = [_pixels(s)[0] for s in sources]
    merged = RealEngine().merge([sources[i] for i in order])
    assert _pixels(merged) == [want[i] for i in order]
    # a viewer that draws nothing by itself has something to show, too
    with pikepdf.open(io.BytesIO(merged)) as pdf:
        assert not pdf.Root.AcroForm.get("/NeedAppearances", False)
        assert all("/AP" in p.Annots[0] for p in pdf.pages)


def _filled_by_a_program(pdf, field):  # new value next to the old look
    look = pdf.make_stream(b"/Tx BMC BT /Helv 16 Tf 0 g 4 8 Td (alt) Tj ET EMC")
    look.Type, look.Subtype, look.BBox = Name.XObject, Name.Form, Array([0, 0, 360, 30])
    look.Resources = pdf.Root.AcroForm.DR
    field.AP = Dictionary(N=look)


def _polish(_pdf, field):
    field.V = String("Łódź Şahin")


def _choice(_pdf, field):
    field.FT, field.Ff, field.V = Name.Ch, 1 << 17, String("1")
    field.Opt = Array([Array([String("1"), String("Österreich")]), Array([String("2"), String("Schweiz")])])


def _checkbox(_pdf, field):  # audit round 52: no state said which of the drawn looks counts
    field.FT, field.V, field.Rect = Name.Btn, Name.Yes, Array([20, 130, 40, 150])
    field.MK = Dictionary(BC=Array([0, 0, 0]), BG=Array([0.5, 1, 0.5]))


@pytest.mark.parametrize("change", [_filled_by_a_program, _polish, _choice, _checkbox])
def test_the_saved_look_is_the_one_the_preview_shows(change):
    """Audit round 51: pdfium's plain annotation drawing keeps an old look and drops letters."""
    asks, other = changed_pdf(form_with_looks(True), change), form_with_looks(False)
    assert _pixels(RealEngine().merge([asks, other])) == _pixels(asks) + _pixels(other)


@pytest.mark.parametrize("change", [lambda pdf, _f: pdf.Root.AcroForm.__setitem__("/Fields", Array()),
                                    lambda pdf, _f: pdf.Root.__delitem__("/AcroForm")])
def test_fields_nobody_lists_keep_their_look_too(change):
    """Audit round 51: pages taken out by other tools bring widgets without a field list."""
    other = changed_pdf(form_with_looks(False), change)
    # what the page itself brings, never the value of an equally named field of the other form
    assert _pixels(RealEngine().merge([other, form_with_looks(True)]))[0] == _pixels(form_with_looks(False))[0]


def test_forms_that_all_ask_for_it_keep_the_flag():
    merged = RealEngine().merge([form_with_looks(True), form_with_looks(True)])
    with pikepdf.open(io.BytesIO(merged)) as pdf:
        assert bool(pdf.Root.AcroForm.NeedAppearances)


# --- audit m3 (Y-4, Y-6), Z-1, L-1
FORM = os.path.join(os.path.dirname(__file__), "..", "..", "webui", "public", "spike-form.pdf")


def _blank_bytes(n=1):
    p = pikepdf.Pdf.new()
    for _ in range(n):
        p.add_blank_page(page_size=(200, 300))
    b = io.BytesIO()
    p.save(b)
    return b.getvalue()


def test_acroform_survives_belegtool_roundtrip(tmp_path):
    data = open(FORM, "rb").read()
    with pikepdf.open(io.BytesIO(data)) as src:
        nfields = len(src.Root.AcroForm.Fields)
    assert nfields >= 1
    from core.model import Document, Node
    from core.bridge import load_belegtool, save_belegtool
    form = Node(name="form", original_data=data, pdf_length=1)
    plain = Node(name="plain", original_data=_blank_bytes(2), pdf_length=2)
    doc = Document(Node(name="root", is_folder=True, children=(plain, form)))
    out = str(tmp_path / "f.belegtool")
    save_belegtool(doc, out)
    back = load_belegtool(out)
    nodes = {c.name: c for c in back.root.children}
    for name, expect in (("form", True), ("plain", False)):
        n = nodes[name]
        with pikepdf.open(io.BytesIO(n.current_data or n.original_data)) as q:
            assert ("/AcroForm" in q.Root) == expect
            if expect:
                assert len(q.Root.AcroForm.Fields) == nfields


def _text_form(name, value):
    from reportlab.pdfgen import canvas
    b = io.BytesIO()
    c = canvas.Canvas(b)
    c.acroForm.textfield(name=name, x=50, y=700, width=100, height=20, value=value)
    c.showPage()
    c.save()
    return b.getvalue()


def test_z1_colliding_field_names_are_made_unique():
    from formats.pdf_storage import PDFStorage
    root = PDFNode(name="r", is_folder=True)
    for nm, v in (("n1", "AAA"), ("n2", "BBB"), ("n3", "CCC")):
        n = PDFNode(name=nm, parent=root, pdf_data=_text_form("name", v))
        root.children.append(n)
    st = PDFStorage()
    st.root = root
    r = PdfReader(io.BytesIO(st.to_bytes()))
    tops = [f.get_object() for f in r.trailer["/Root"]["/AcroForm"]["/Fields"]]
    names = [str(f["/T"]) for f in tops]
    assert names[0] == "name" and len(set(names)) == 3
    assert {str(f["/V"]) for f in tops} == {"AAA", "BBB", "CCC"}
    assert {k: v.get("/V") for k, v in r.get_fields().items()}.__len__() == 3


def _same_name_two_widgets_pdf():
    """ONE source PDF, 2 pages, two separate top-level fields both named "Name"
    (copied widget; viewers treat it as ONE field)."""
    from pikepdf import Pdf, Dictionary, Name, Array, String
    pdf = Pdf.new()
    for _ in range(2):
        pdf.add_blank_page(page_size=(200, 200))
    ws = []
    for p in pdf.pages:
        w = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, FT=Name.Tx,
                                         T=String("Name"), Rect=[10, 10, 100, 30], P=p.obj))
        p.obj.Annots = Array([w])
        ws.append(w)
    pdf.Root.AcroForm = Dictionary(Fields=Array(ws))
    b = io.BytesIO()
    pdf.save(b)
    return b.getvalue()


def test_l1_same_name_fields_within_one_node_keep_their_names():
    from formats.pdf_storage import PDFStorage
    root = PDFNode(name="r", is_folder=True)
    root.children.append(PDFNode(name="n1", parent=root, pdf_data=_same_name_two_widgets_pdf()))
    st = PDFStorage()
    st.root = root
    r = pikepdf.open(io.BytesIO(st.to_bytes()))
    assert [str(f.T) for f in r.Root.AcroForm.Fields] == ["Name", "Name"]


def _embedded_form(pages, look=b"one", default="/Arial 12 Tf 0 g", name="feld", composite=False, key="/Arial"):
    """A form that brings its letters along, as Acrobat and LibreOffice write it. ``look``: two fonts
    of the same name with other letters."""
    pdf = pikepdf.new()
    letters = pdf.make_stream(look * 20_000)

    def font(title):
        if composite:
            return pdf.make_indirect(Dictionary(
                Type=Name.Font, Subtype=Name.Type0, BaseFont=Name("/" + title), Encoding=Name("/Identity-H"), DescendantFonts=Array([
                    Dictionary(Type=Name.Font, Subtype=Name.CIDFontType2, BaseFont=Name("/" + title), FontDescriptor=Dictionary(
                        Type=Name.FontDescriptor, FontName=Name("/" + title), FontFile2=letters))])))
        return pdf.make_indirect(Dictionary(
            Type=Name.Font, Subtype=Name.TrueType, BaseFont=Name("/" + title), FirstChar=32, LastChar=126,
            Widths=Array([600] * 95), Encoding=Name.WinAnsiEncoding, FontDescriptor=pdf.make_indirect(Dictionary(
                Type=Name.FontDescriptor, FontName=Name("/" + title), Flags=32, FontFile2=letters))))
    fields = []
    for i in range(pages):
        pdf.add_blank_page(page_size=(400, 400))
        fields.append(pdf.make_indirect(Dictionary(
            Type=Name.Annot, Subtype=Name.Widget, FT=Name.Tx, T=String(f"{name}{i}"), V=String(f"Wert{i}"),
            Rect=Array([50, 200, 350, 240]), F=4)))
        if default:
            fields[i].DA = String(default)
        pdf.pages[i].obj.Annots = Array([fields[i]])
    pdf.Root.AcroForm = Dictionary(Fields=Array(fields), DA=String("/Helv 0 Tf 0 g" if default else "/Arial 0 Tf 0 g"), NeedAppearances=True, DR=Dictionary(Font=Dictionary(
        Unused=font("Unused"), Helv=Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))))
    pdf.Root.AcroForm.DR.Font[key] = font("Arial")
    return _bytes(pdf)


def _form_fonts(data):
    """(names in /DR, number of embedded letter files in the whole PDF)."""
    with pikepdf.open(io.BytesIO(data)) as pdf:
        files = {o.FontFile2.objgen for o in pdf.objects if isinstance(o, Dictionary) and "/FontFile2" in o}
        return sorted(pdf.Root.AcroForm.DR.Font.keys()), len(files)


def test_many_forms_stay_the_same_size_however_often_they_are_saved(tmp_path):
    """Audit round 84: every entry got the letters of all entries on opening, and kept them all."""
    api, sid = _api_with(tmp_path, *(_embedded_form(1, name=f"f{i}-") for i in range(8)))
    sizes = []
    for turn in range(3):
        path = tmp_path / f"{turn}.belegtool"
        assert api.save(sid, str(path))["ok"]
        sizes.append(len(path.read_bytes()))
        api = CoreApi()
        opened = api.open(path=str(path))
        sid = opened["session"]
        leaves = api._sessions[sid].document.root.children
        assert not opened.get("warning") and len(leaves) == 8
        assert {str(_form_fonts(leaf.original_data)) for leaf in leaves} == {"(['/Arial', '/Helv'], 1)"}
    assert max(sizes) < 1.1 * sizes[0]


def test_the_parts_of_a_form_share_its_letters_again_when_saved_together():
    parts = RealEngine().split(_embedded_form(6))
    assert {str(_form_fonts(part)) for part in parts} == {"(['/Arial', '/Helv'], 1)"}
    assert _form_fonts(concat_pages([(part, None) for part in parts])) == (["/Arial", "/Helv"], 1)


@pytest.mark.parametrize("default", ["/Arial 12 Tf 0 g", "/Ar#69al 12 Tf 0 g"])
@pytest.mark.parametrize("composite", [False, True])
@pytest.mark.parametrize("key", ["/Arial", "/Gr\u00f6\u00dfe", "/Gr\udcf6\udcdfe"], ids=["ascii", "utf8", "latin1"])
def test_fonts_of_one_name_with_other_letters_stay_apart(composite, default, key):
    """Also where the new name of one font is the old name of another."""
    if key != "/Arial":  # audit round 87
        default = key.encode("utf-8", "surrogateescape") + b" 12 Tf 0 g"
    first, second, third = (_embedded_form(1, look, default, name=name, composite=composite, key=key)
                            for look, name in ((b"one", "a"), (b"two", "b"), (b"six", "c")))
    both = concat_pages([(first, None), (second, None)])
    with pikepdf.open(io.BytesIO(concat_pages([(third, None), (both, None)]))) as pdf:
        fonts = pdf.Root.AcroForm.DR.Font
        letters = []
        for field in pdf.Root.AcroForm.Fields:
            font = fonts[spelled(bytes(field.DA).split()[0][1:])]
            font = font.DescendantFonts[0] if composite else font
            letters.append(font.FontDescriptor.FontFile2.read_bytes()[:3])
    assert letters == [b"six", b"one", b"two"]


@pytest.mark.parametrize("default", ["/Ar#69al 12 Tf 0 g", "0 g /Arial 0 Tf", None])
def test_a_font_is_found_however_the_field_names_it(default, tmp_path):
    _font_survives(_embedded_form(1, default=default), tmp_path)


def test_a_font_named_by_the_field_above_is_found(tmp_path):
    """Audit round 85: a field with several boxes names its font once, above them."""
    with pikepdf.open(io.BytesIO(_embedded_form(1))) as pdf:
        box = pdf.pages[0].obj.Annots[0]
        above = pdf.make_indirect(Dictionary(FT=box.FT, T=box.T, V=box.V, DA=box.DA, Kids=Array([box])))
        for key in ("/FT", "/T", "/V", "/DA"):
            del box[key]
        box.Parent = above
        pdf.Root.AcroForm.Fields = Array([above])
        _font_survives(_bytes(pdf), tmp_path)


def test_a_number_among_the_fonts_costs_no_form(tmp_path):
    with pikepdf.open(io.BytesIO(_embedded_form(1))) as pdf:
        pdf.Root.AcroForm.DR.Font["/Broken"] = 7
        data = _bytes(pdf)
    api, sid = _api_with(tmp_path, data)
    assert api.save(sid, str(tmp_path / "x.belegtool"))["ok"]
    opened = CoreApi()
    leaf, = opened._sessions[opened.open(path=str(tmp_path / "x.belegtool"))["session"]].document.root.children
    with pikepdf.open(io.BytesIO(leaf.original_data)) as pdf:
        assert "/Arial" in pdf.Root.AcroForm.DR.Font and len(pdf.Root.AcroForm.Fields) == 1


def _font_survives(data, tmp_path, key="/Arial"):
    api, sid = _api_with(tmp_path, data)
    assert api.save(sid, str(tmp_path / "x.belegtool"))["ok"]
    opened = CoreApi()
    leaf, = opened._sessions[opened.open(path=str(tmp_path / "x.belegtool"))["session"]].document.root.children
    assert _form_fonts(leaf.original_data)[0] == sorted([key, "/Helv"])
    assert _form_fonts(concat_pages([(leaf.original_data, None)]))[0] == sorted([key, "/Helv"])


ODD = ("/Gr\u00f6\u00dfe", "/Gr\udcf6\udcdfe", "/A B", "/\udc9f")


@pytest.mark.parametrize("escaped", [False, True], ids=["bytes", "escaped"])
@pytest.mark.parametrize("key", ODD, ids=ascii)
def test_a_font_whose_name_is_no_plain_word_is_found(key, escaped, tmp_path):
    """Audit round 87: its name was compared as text, where "\u00df" is two other letters or unreadable."""
    raw = key[1:].encode("utf-8", "surrogateescape")
    if escaped or b" " in raw:
        raw = b"".join(b"#%02X" % c for c in raw)
    _font_survives(_embedded_form(1, default=b"/" + raw + b" 12 Tf 0 g", key=key), tmp_path, key)


# ------------------------------------------------------------------ audit round 90: nested fields, radio groups

def _nested_form(font):
    """One page with a field below another one; its look is drawn from the font of the form."""
    pdf = pikepdf.new()
    pdf.add_blank_page(page_size=(300, 100))
    face = pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name(font)))
    widget = pdf.make_indirect(Dictionary(
        Type=Name.Annot, Subtype=Name.Widget, Rect=Array([20, 20, 280, 80]), FT=Name.Tx, F=4,
        T=String("betrag"), V=String("Betrag iiWW"), DA=String("/F1 30 Tf 0 g"), P=pdf.pages[0].obj))
    top = pdf.make_indirect(Dictionary(T=String(font[1:]), Kids=Array([widget])))
    widget.Parent = top
    pdf.pages[0].obj.Annots = Array([widget])
    pdf.Root.AcroForm = Dictionary(Fields=Array([top]), DR=Dictionary(Font=Dictionary(F1=face)),
                                   NeedAppearances=True)
    return _bytes(pdf)


def test_a_field_below_another_keeps_its_font_when_forms_are_joined():
    first, second = _nested_form("/Helvetica"), _nested_form("/Courier")
    alone = _pixels(first) + _pixels(second)
    assert alone[0] != alone[1]
    assert _pixels(concat_pages([(first, None), (second, None)])) == alone


def test_a_radio_group_keeps_its_buttons_when_the_file_is_split():
    pdf = pikepdf.new()
    groups = []
    for n in range(2):
        pdf.add_blank_page(page_size=(300, 100))
        group = pdf.make_indirect(Dictionary(T=String(f"wahl{n}"), FT=Name.Btn, Ff=1 << 15, V=Name("/b")))
        buttons = [pdf.make_indirect(Dictionary(
            Type=Name.Annot, Subtype=Name.Widget, Rect=Array([20 + 40 * i, 20, 40 + 40 * i, 40]), F=4,
            AS=Name("/b" if i else "/Off"), Parent=group, P=pdf.pages[n].obj)) for i in range(2)]
        group.Kids = Array(buttons)
        pdf.pages[n].obj.Annots = Array(buttons)
        groups.append(group)
    pdf.Root.AcroForm = Dictionary(Fields=Array(groups))
    parts = split_every(_bytes(pdf), 1)
    assert len(parts) == 2
    for n, part in enumerate(parts):
        with pikepdf.open(io.BytesIO(part[0])) as got:
            (group,) = got.Root.AcroForm.Fields
            assert str(group["/T"]) == f"wahl{n}"
            assert [k.objgen for k in group.Kids] == [a.objgen for a in got.pages[0].obj.Annots]
            assert len(group.Kids) == 2
