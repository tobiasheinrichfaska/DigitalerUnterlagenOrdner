# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Optional content: hidden layers stay hidden, visible ones visible; a layer only a burned page uses keeps neither its
name nor its usage; visibility expressions keep their groups or refuse."""
import io
import random

import pikepdf
import pypdfium2 as pdfium
import pytest
from pikepdf import Array, Dictionary, Name, Stream, String

from core.redaction import RedactionError
from formats import redact_copy as rc
from formats.redact_pdf import redact_pdf
from helpers import pdfium_locked
from redact_pdf_parts import (
    all_bytes, base_pages, helvetica, PAGE_1, redact_corner, redact_top, save_pdf, SEC, text_pages, TOP,
    two_pages_with_text,
)
from redact_support import leaks, render


# --- audit round 3
# --- F2 --------------------------------------------------------------------------------------
def _ocg_pdf():
    pdf = base_pages()
    hidden = pdf.make_indirect(Dictionary(Type=Name.OCG, Name=String("Hidden")))
    only_burned = pdf.make_indirect(Dictionary(Type=Name.OCG, Name=String("BurnedOnly-" + SEC)))
    pdf.Root.OCProperties = Dictionary(OCGs=Array([hidden, only_burned]),
                                       D=Dictionary(OFF=Array([hidden]), Order=Array([hidden, only_burned])))
    pdf.pages[0].obj.Resources.Properties = Dictionary(MC1=only_burned)
    pdf.pages[0].obj.Contents = pdf.make_stream(b"/OC /MC1 BDC BT /F1 24 Tf 72 700 Td (x) Tj ET EMC")
    pdf.pages[1].obj.Resources.Properties = Dictionary(MC0=hidden)
    pdf.pages[1].obj.Contents = pdf.make_stream(
        b"/OC /MC0 BDC 0 0 0 rg 50 50 400 400 re f EMC BT /F1 24 Tf 72 700 Td (visible) Tj ET")
    return save_pdf(pdf)


def _dark(im):
    g = im.convert("L")
    return sum(1 for v in g.getdata() if v < 128)


def test_hidden_layer_stays_hidden_on_a_kept_page():
    data = _ocg_pdf()
    out = redact_corner(data)
    before, after = render(data, 1, 60), render(out, 1, 60)
    # the layer is OFF in the source: only the text is dark; a revealed 400x400 block would add tens of thousands
    assert _dark(after) < 3000 and abs(_dark(after) - _dark(before)) < 50


def test_ocproperties_carries_only_the_layers_kept_pages_use():
    out = redact_corner(_ocg_pdf())
    assert b"BurnedOnly" not in out
    with pikepdf.open(io.BytesIO(out)) as pdf:
        oc = pdf.Root.OCProperties
        assert len(oc.OCGs) == 1 and str(oc.OCGs[0].Name) == "Hidden"
        assert len(oc.D.OFF) == 1 and oc.D.OFF[0].objgen == oc.OCGs[0].objgen
        assert "/Order" not in oc.D


def test_visible_layer_state_and_base_state_are_kept():
    pdf = base_pages()
    a = pdf.make_indirect(Dictionary(Type=Name.OCG, Name=String("A")))
    b = pdf.make_indirect(Dictionary(Type=Name.OCG, Name=String("B")))
    pdf.Root.OCProperties = Dictionary(OCGs=Array([a, b]), D=Dictionary(BaseState=Name.OFF, ON=Array([a])))
    pdf.pages[1].obj.Resources.Properties = Dictionary(MA=a, MB=b)
    pdf.pages[1].obj.Contents = pdf.make_stream(
        b"/OC /MA BDC 0 0 0 rg 50 50 400 400 re f EMC /OC /MB BDC 1 0 0 rg 100 100 100 100 re f EMC")
    data = save_pdf(pdf)
    out = redact_corner(data)
    with pikepdf.open(io.BytesIO(out)) as o:
        d = o.Root.OCProperties.D
        assert str(d.BaseState) == "/OFF" and len(d.ON) == 1
    assert _dark(render(out, 1, 40)) == pytest.approx(_dark(render(data, 1, 40)), abs=30)


# --- audit round 4
# --- F2: OCMD /VE ------------------------------------------------------------------------------
@pdfium_locked
def _dark_pixels(data, idx, dpi=60):
    doc = pdfium.PdfDocument(data)
    im = doc[idx].render(scale=dpi / 72).to_pil().convert("L")
    return sum(1 for px in im.getdata() if px < 128)


def _ve_pdf(on_state, nested=False):
    pdf = pikepdf.Pdf.new()
    f = helvetica(pdf)
    ocg = pdf.make_indirect(Dictionary(Type=Name.OCG, Name=String("L")))
    ocg2 = pdf.make_indirect(Dictionary(Type=Name.OCG, Name=String("L2")))
    ve = Array([Name.Not, ocg])
    if nested:
        ve = Array([Name.And, ocg2, Array([Name.Not, ocg])])
    ocmd = pdf.make_indirect(Dictionary(Type=Name.OCMD, VE=ve))
    res = Dictionary(Font=Dictionary(F1=f), Properties=Dictionary(MC0=ocmd))
    for content in ("BT /F1 20 Tf 72 700 Td (burned) Tj ET", "/OC /MC0 BDC 0 0 0 rg 100 100 300 300 re f EMC"):
        d = Dictionary(Type=Name.Page, MediaBox=Array([0, 0, 612, 792]), Contents=pdf.make_stream(content.encode()),
                       Resources=res)
        pdf.pages.append(pikepdf.Page(pdf.make_indirect(d)))
    groups = [ocg, ocg2] if nested else [ocg]
    off = [] if on_state else [ocg]
    pdf.Root.OCProperties = Dictionary(OCGs=Array(groups), D=Dictionary(
        ON=Array([g for g in groups if g not in off]), OFF=Array(off)))
    return save_pdf(pdf)


@pytest.mark.parametrize("on_state", [True, False])
@pytest.mark.parametrize("nested", [False, True])
def test_ocmd_ve_keeps_the_visible_state_of_the_kept_page(on_state, nested):
    src = _ve_pdf(on_state, nested)
    out = redact_top(src)
    assert _dark_pixels(out, 1) == _dark_pixels(src, 1)
    with pikepdf.open(io.BytesIO(out)) as p:
        ocmd = p.pages[1].obj.Resources.Properties.MC0
        stack = [ocmd.VE]
        while stack:
            e = stack.pop()
            if isinstance(e, Array):
                stack.extend(list(e))
            elif isinstance(e, Dictionary):
                assert e.get("/Type") == Name.OCG


def test_ocmd_ve_with_an_element_that_is_no_group_is_refused_not_guessed():
    pdf = pikepdf.Pdf.new()
    ocg = pdf.make_indirect(Dictionary(Type=Name.OCG, Name=String("L")))
    ocmd = pdf.make_indirect(Dictionary(Type=Name.OCMD, VE=Array([Name.Not, Array([Name.Or, 5])])))
    res = Dictionary(Properties=Dictionary(MC0=ocmd))
    for content in ("0 g 1 1 5 5 re f", "/OC /MC0 BDC 0 0 0 rg 100 100 300 300 re f EMC"):
        d = Dictionary(Type=Name.Page, MediaBox=Array([0, 0, 612, 792]), Contents=pdf.make_stream(content.encode()),
                       Resources=res)
        pdf.pages.append(pikepdf.Page(pdf.make_indirect(d)))
    pdf.Root.OCProperties = Dictionary(OCGs=Array([ocg]), D=Dictionary(OFF=Array([ocg])))
    with pytest.raises(RedactionError):
        redact_top(save_pdf(pdf))


# --- F2 fuzz ----------------------------------------------------------------------------------------
def _rand_ve(rnd, groups, depth=0):
    op = rnd.choice([Name.And, Name.Or, Name.Not])
    n = 1 if op == Name.Not else rnd.randint(1, 3)
    items = [rnd.choice(groups) if depth > 1 or rnd.random() < 0.6 else _rand_ve(rnd, groups, depth + 1)
             for _ in range(n)]
    return Array([op] + items)


@pytest.mark.parametrize("block", range(4))
def test_fuzz_random_visibility_expressions_keep_the_kept_page_pixel_identical(block):
    for seed in range(block * 15, (block + 1) * 15):
        rnd = random.Random(seed)
        pdf = pikepdf.Pdf.new()
        f = helvetica(pdf)
        groups = [pdf.make_indirect(Dictionary(Type=Name.OCG, Name=String(f"G{i}"))) for i in range(3)]
        ocmd = pdf.make_indirect(Dictionary(Type=Name.OCMD, VE=_rand_ve(rnd, groups)))
        res = Dictionary(Font=Dictionary(F1=f), Properties=Dictionary(MC0=ocmd))
        for content in ("BT /F1 20 Tf 72 700 Td (burned) Tj ET", "/OC /MC0 BDC 0 g 100 100 300 300 re f EMC"):
            d = Dictionary(Type=Name.Page, MediaBox=Array([0, 0, 612, 792]),
                           Contents=pdf.make_stream(content.encode()), Resources=res)
            pdf.pages.append(pikepdf.Page(pdf.make_indirect(d)))
        off = [g for g in groups if rnd.random() < 0.5]
        pdf.Root.OCProperties = Dictionary(OCGs=Array(groups), D=Dictionary(
            ON=Array([g for g in groups if g not in off]), OFF=Array(off)))
        src = save_pdf(pdf)
        out = redact_top(src)
        assert _dark_pixels(out, 1) == _dark_pixels(src, 1), f"seed {seed}"


# --- audit round 5
# --- F2 ---------------------------------------------------------------------------------------------
def _layer_doc(state_off=()):
    S = "LAYERSECRET-55"
    pdf = two_pages_with_text()
    f = helvetica(pdf)
    a = pdf.make_indirect(Dictionary(Type=Name.OCG, Name=String("Layer A")))
    b = pdf.make_indirect(Dictionary(Type=Name.OCG, Name=String(S), Usage=Dictionary(
        CreatorInfo=Dictionary(Creator=String(S + "-usage"), Subtype=Name.Artwork))))
    ocmd = pdf.make_indirect(Dictionary(Type=Name.OCMD, OCGs=Array([a, b]), P=Name.AnyOn))
    off = [g for g, n in ((a, "a"), (b, "b")) if n in state_off]
    d = Dictionary(ON=Array([g for g in (a, b) if g not in off]))
    if off:
        d.OFF = Array(off)
    pdf.Root.OCProperties = Dictionary(OCGs=Array([a, b]), D=d)
    p0, p1 = pdf.pages
    p0.obj.Resources = Dictionary(Font=Dictionary(F1=f), Properties=Dictionary(MC0=ocmd, MC1=b))
    p0.obj.Contents = pdf.make_stream(b"/OC /MC1 BDC BT /F1 20 Tf 50 650 Td (z) Tj ET EMC")
    p1.obj.Resources = Dictionary(Font=Dictionary(F1=f), Properties=Dictionary(MC0=ocmd))
    p1.obj.Contents = pdf.make_stream(b"/OC /MC0 BDC BT /F1 20 Tf 50 700 Td (x) Tj ET EMC")
    return save_pdf(pdf), S


def test_ocg_only_a_burned_page_uses_loses_its_name_when_a_kept_ocmd_lists_it():
    data, S = _layer_doc()
    out = redact_pdf(data, TOP)
    assert not any(leaks(out, [S, S + "-usage"]).values())
    with pikepdf.open(io.BytesIO(out)) as p:
        om = p.pages[1].obj.Resources.Properties.MC0
        assert om.Type == Name.OCMD and len(om.OCGs) == 2    # the OCMD keeps its structure


@pytest.mark.parametrize("off", [(), ("b",), ("a",), ("a", "b")])
def test_stand_in_of_a_dropped_ocg_keeps_its_state(off):
    data, S = _layer_doc(off)
    out = redact_pdf(data, TOP)
    with pikepdf.open(io.BytesIO(out)) as p:
        oc = p.Root.OCProperties
        om = p.pages[1].obj.Resources.Properties.MC0
        off_ids = {g.objgen for g in oc.D.get("/OFF", [])}
        assert [g.objgen in off_ids for g in om.OCGs] == [n in off for n in ("a", "b")]


def test_stand_in_keeps_the_state_its_usage_gives_it():  # audit round 75: a hidden draft stamp appeared
    data, S = _layer_doc()
    with pikepdf.open(io.BytesIO(data)) as p:
        for name, group in zip("ab", p.Root.OCProperties.OCGs):
            group.Usage = Dictionary(View=Dictionary(ViewState=Name.OFF, Note=String(S)),
                                     Print=Dictionary(PrintState=Name.OFF))
        p.Root.OCProperties.D = Dictionary(AS=Array([Dictionary(
            Event=event, Category=Array([event]), OCGs=p.Root.OCProperties.OCGs) for event in (Name.View, Name.Print)]))
        data = save_pdf(p)
    out = redact_pdf(data, TOP)
    assert _dark_pixels(data, 1) == _dark_pixels(out, 1) == 0
    assert not any(leaks(out, [S]).values())


@pytest.mark.parametrize("indirect", [False, True])
def test_stand_in_takes_only_known_names_from_the_burned_layer(indirect):  # audit round 76
    data, S = _layer_doc()
    with pikepdf.open(io.BytesIO(data)) as p:
        def value(x):
            return p.make_indirect(x) if indirect else x
        group = p.Root.OCProperties.OCGs[1]
        group.Usage = Dictionary(View=Dictionary(ViewState=value(String(S))), Print=Dictionary(PrintState=value(Name("/" + S))),
                                 Export=Dictionary(ExportState=value(Name.OFF)))
        group.Intent = value(Name.Design)
        data = save_pdf(p)
        group.Intent = value(Name("/" + S))
        other = save_pdf(p)
    for source, intent in ((data, Name.Design), (other, None)):
        out = redact_pdf(source, TOP)
        assert not any(leaks(out, [S]).values())
        with pikepdf.open(io.BytesIO(out)) as p:
            stand_in = p.pages[1].obj.Resources.Properties.MC0.OCGs[1]
            assert dict(stand_in.Usage) == {"/Export": Dictionary(ExportState=Name.OFF)}
            assert stand_in.get("/Intent") == intent


def test_prove_refuses_a_copied_ocg_that_only_a_burned_page_uses_directly(monkeypatch):
    """The walker is switched back to the identity clone of every listed OCG: ``prove`` must still refuse."""
    data, _ = _layer_doc()
    monkeypatch.setattr(rc.Walker, "_ocg", lambda self, obj, force=False: self._typed("ocg", obj, force=True))
    with pytest.raises(RedactionError, match="Ebene"):
        redact_pdf(data, TOP)


# --- F5 ---------------------------------------------------------------------------------------------
def _annot_oc_doc(hidden=True):
    pdf = two_pages_with_text()
    f = helvetica(pdf)
    g = pdf.make_indirect(Dictionary(Type=Name.OCG, Name=String("Notes")))
    pdf.Root.OCProperties = Dictionary(OCGs=Array([g]), D=Dictionary(**({"OFF": Array([g])} if hidden else {})))
    for p in pdf.pages:
        p.obj.Resources = Dictionary(Font=Dictionary(F1=f))
        p.obj.Contents = pdf.make_stream(b"BT /F1 20 Tf 72 700 Td (page) Tj ET")
    ap = Stream(pdf, b"1 0 0 rg 0 0 50 50 re f")
    ap.Type, ap.Subtype, ap.BBox = Name.XObject, Name.Form, Array([0, 0, 50, 50])
    an = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Stamp, Rect=Array([10, 10, 60, 60]), F=4,
                                      OC=g, AP=Dictionary(N=pdf.make_indirect(ap))))
    pdf.pages[1].obj.Annots = Array([an])
    return save_pdf(pdf)


def test_annotation_on_a_hidden_layer_stays_hidden_on_an_untouched_page():
    out = redact_pdf(_annot_oc_doc(), TOP)
    with pikepdf.open(io.BytesIO(out)) as p:
        an = p.pages[1].obj.Annots[0]
        assert "/OC" in an and an.OC.Type == Name.OCG
        assert an.OC.objgen in {g.objgen for g in p.Root.OCProperties.D.OFF}


def test_annotation_oc_whitelist_entry_exists():
    assert rc.KINDS["node"].get("/OC") == "oc"


# --- audit round 11
def test_invalid_visibility_expression_names_its_category():
    pdf = text_pages()
    a = pdf.make_indirect(Array([1, 2, 3]))
    ocmd = pdf.make_indirect(Dictionary(Type=Name.OCMD, VE=a))
    pg = pdf.pages[1].obj
    pg.Resources.Properties = Dictionary(M0=ocmd)
    pg.Contents = pdf.make_stream(b"/OC /M0 BDC EMC")
    with pytest.raises(RedactionError) as ei:
        redact_pdf(save_pdf(pdf), PAGE_1)
    assert str(ei.value) != "Seitenanalyse fehlgeschlagen." and "Sichtbarkeit" in str(ei.value)


# --- F4: layer names ---------------------------------------------------------------------------------
def _unlisted_layer_doc(unlisted_key="PieceInfo"):
    pdf = pikepdf.Pdf.new()
    font = pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))
    ocg_b = pdf.make_indirect(Dictionary(Type=Name.OCG, Name=String("SECRET-LAYER-NAME")))
    ocg_k = pdf.make_indirect(Dictionary(Type=Name.OCG, Name=String("Ebene Eins")))
    ocmd = pdf.make_indirect(Dictionary(Type=Name.OCMD, OCGs=Array([ocg_b, ocg_k])))
    form = Stream(pdf, b"q Q")
    form.Type, form.Subtype, form.BBox = Name.XObject, Name.Form, Array([0, 0, 10, 10])
    form["/" + unlisted_key] = Dictionary(App=Dictionary(Private=Dictionary(Layer=ocg_b)))
    form = pdf.make_indirect(form)

    def res():
        return Dictionary(Font=Dictionary(F1=font), Properties=Dictionary(OB=ocg_b, OK=ocg_k, OM=ocmd),
                          XObject=Dictionary(X0=form))
    p0 = pdf.make_indirect(Dictionary(Type=Name.Page, MediaBox=Array([0, 0, 612, 792]), Resources=res(),
                                      Contents=pdf.make_stream(b"/OC /OB BDC BT /F1 12 Tf (burned) Tj ET EMC")))
    p1 = pdf.make_indirect(Dictionary(Type=Name.Page, MediaBox=Array([0, 0, 612, 792]), Resources=res(),
                                      Contents=pdf.make_stream(b"/X0 Do /OC /OK BDC EMC /OC /OM BDC BT /F1 12 Tf (kept) Tj ET EMC")))
    pdf.pages.append(pikepdf.Page(p0))
    pdf.pages.append(pikepdf.Page(p1))
    pdf.Root.OCProperties = Dictionary(OCGs=Array([ocg_b, ocg_k]), D=Dictionary())
    return save_pdf(pdf)


@pytest.mark.parametrize("key", ["PieceInfo", "Parent", "Foo"])
def test_layer_name_does_not_survive_through_an_unlisted_key_of_a_kept_form(key):
    out = redact_pdf(_unlisted_layer_doc(key), [(0, .1, .1, .9, .9)])
    blob = all_bytes(out)
    assert b"SECRET-LAYER-NAME" not in blob and "SECRET-LAYER-NAME".encode("utf-16-be") not in blob
    assert b"Ebene Eins" in blob  # the layer the kept page itself uses keeps its name


def test_prove_refuses_a_named_layer_the_planner_took_for_shared(monkeypatch):
    """The proof does not trust the planner: with a planner that forgets the burned-only layers the check still fires."""
    monkeypatch.setattr(rc, "burned_only_ocgs", lambda *a, **k: frozenset())
    with pytest.raises(RedactionError) as ei:
        redact_pdf(_unlisted_layer_doc("Foo"), [(0, .1, .1, .9, .9)])
    assert "Ebene" in str(ei.value)
