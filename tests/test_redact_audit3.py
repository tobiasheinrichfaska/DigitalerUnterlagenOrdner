# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit round 3 (2026-12-18).

F1: a form field with several widgets (one on a burned page, one on a kept page) must not keep its value
or texts on the shared field node - and the self-check must catch it even when the caller passes no markers.
F2: optional-content state (``/OCProperties`` /D /OFF) of the layers a kept page uses is carried over, so a
hidden layer stays hidden; layers only burned pages use are not."""

import io
import random
import time

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name, String

from core.engine import RealEngine
from core.redaction import RedactionError
from formats import redact_copy as rc
from tests.redact_support import leaks, render

ENGINE = RealEngine()
BOX = [(0, 0.05, 0.05, 0.5, 0.2)]
SEC = "SECRETMARK9x"
VALUE_KEYS = ("/V", "/DV", "/TU", "/TM", "/Opt", "/Contents", "/RV")


def _redact(data):
    return ENGINE.redact(data, BOX, False, ())  # no markers: the normal UI path


def _base(n=2):
    pdf = pikepdf.Pdf.new()
    for _ in range(n):
        pdf.add_blank_page(page_size=(612, 792))
    font = pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))
    for p in pdf.pages:
        p.obj.Resources = Dictionary(Font=Dictionary(F1=font))
    return pdf


def _save(pdf):
    b = io.BytesIO()
    pdf.save(b)
    return b.getvalue()


def _shared_field(widget_pages=(0, 1), extra=None):
    pdf = _base(max(widget_pages) + 1 if max(widget_pages) > 1 else 2)
    for i, p in enumerate(pdf.pages):
        p.obj.Contents = pdf.make_stream(b"BT /F1 12 Tf 72 700 Td (page%d) Tj ET" % i)
    ap = pikepdf.Stream(pdf, b"")
    ap.Type, ap.Subtype, ap.BBox = Name.XObject, Name.Form, Array([0, 0, 100, 20])
    apr = pdf.make_indirect(ap)
    parent = pdf.make_indirect(Dictionary(FT=Name.Tx, T=String("name"), V=String(SEC), DV=String("dv-" + SEC),
                                          TU=String("tip-" + SEC), TM=String("tm-" + SEC),
                                          Opt=Array([String("opt-" + SEC)])))
    if extra:
        for k, v in extra.items():
            parent[k] = v
    kids = []
    for n in widget_pages:
        w = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, Rect=Array([72, 600, 172, 620]), F=4,
                                         P=pdf.pages[n].obj, Parent=parent, AP=Dictionary(N=apr),
                                         Contents=String("wc-" + SEC)))
        pdf.pages[n].obj.Annots = Array([w])
        kids.append(w)
    parent.Kids = Array(kids)
    pdf.Root.AcroForm = pdf.make_indirect(Dictionary(Fields=Array([parent]), DA=String("/Helv 12 Tf 0 g")))
    return pdf


# --- F1 --------------------------------------------------------------------------------------

def test_field_with_widgets_on_burned_and_kept_page_loses_value_and_texts():
    out = _redact(_save(_shared_field()))
    assert not any(leaks(out, [SEC]).values())
    with pikepdf.open(io.BytesIO(out)) as pdf:
        f = pdf.Root.AcroForm.Fields[0]
        assert str(f.T) == "name"  # structure survives: the kept widget is still a working field
        assert not any(k in f for k in VALUE_KEYS)
        w = pdf.pages[1].obj.Annots[0]
        assert not any(k in w for k in VALUE_KEYS) and "/AP" not in w  # audit 10: the look would carry the value


def test_field_only_on_kept_pages_is_unchanged():
    out = _redact(_save(_shared_field(widget_pages=(1,))))
    with pikepdf.open(io.BytesIO(out)) as pdf:
        f = pdf.Root.AcroForm.Fields[0]
        assert str(f.V) == SEC and str(f.TU) == "tip-" + SEC and len(f.Kids) == 1
        assert str(pdf.pages[1].obj.Annots[0].Contents) == "wc-" + SEC


def test_self_check_refuses_a_field_value_of_a_burned_widget_even_without_markers(monkeypatch):
    """The planner's stripping is switched off: the independent proof must still refuse."""
    real = rc.plan_form

    def no_taint(src, plans):
        form, owned = real(src, plans)
        form.tainted = set()
        return form, owned

    monkeypatch.setattr(rc, "plan_form", no_taint)
    with pytest.raises(RedactionError):
        _redact(_save(_shared_field()))


def test_self_check_refuses_when_the_value_survives_on_a_widget_with_its_own_value(monkeypatch):
    real = rc.plan_form

    def no_taint(src, plans):
        form, owned = real(src, plans)
        form.tainted = set()
        return form, owned

    monkeypatch.setattr(rc, "plan_form", no_taint)
    with pytest.raises(RedactionError):
        _redact(_save(_shared_field(extra={"/RV": String("rv-" + SEC)})))


# --- F2 --------------------------------------------------------------------------------------

def _ocg_pdf():
    pdf = _base()
    hidden = pdf.make_indirect(Dictionary(Type=Name.OCG, Name=String("Hidden")))
    only_burned = pdf.make_indirect(Dictionary(Type=Name.OCG, Name=String("BurnedOnly-" + SEC)))
    pdf.Root.OCProperties = Dictionary(OCGs=Array([hidden, only_burned]),
                                       D=Dictionary(OFF=Array([hidden]), Order=Array([hidden, only_burned])))
    pdf.pages[0].obj.Resources.Properties = Dictionary(MC1=only_burned)
    pdf.pages[0].obj.Contents = pdf.make_stream(b"/OC /MC1 BDC BT /F1 24 Tf 72 700 Td (x) Tj ET EMC")
    pdf.pages[1].obj.Resources.Properties = Dictionary(MC0=hidden)
    pdf.pages[1].obj.Contents = pdf.make_stream(
        b"/OC /MC0 BDC 0 0 0 rg 50 50 400 400 re f EMC BT /F1 24 Tf 72 700 Td (visible) Tj ET")
    return _save(pdf)


def _dark(im):
    g = im.convert("L")
    return sum(1 for v in g.getdata() if v < 128)


def test_hidden_layer_stays_hidden_on_a_kept_page():
    data = _ocg_pdf()
    out = _redact(data)
    before, after = render(data, 1, 60), render(out, 1, 60)
    # the layer is OFF in the source: only the text is dark; a revealed 400x400 block would add tens of thousands
    assert _dark(after) < 3000 and abs(_dark(after) - _dark(before)) < 50


def test_ocproperties_carries_only_the_layers_kept_pages_use():
    out = _redact(_ocg_pdf())
    assert b"BurnedOnly" not in out
    with pikepdf.open(io.BytesIO(out)) as pdf:
        oc = pdf.Root.OCProperties
        assert len(oc.OCGs) == 1 and str(oc.OCGs[0].Name) == "Hidden"
        assert len(oc.D.OFF) == 1 and oc.D.OFF[0].objgen == oc.OCGs[0].objgen
        assert "/Order" not in oc.D


def test_visible_layer_state_and_base_state_are_kept():
    pdf = _base()
    a = pdf.make_indirect(Dictionary(Type=Name.OCG, Name=String("A")))
    b = pdf.make_indirect(Dictionary(Type=Name.OCG, Name=String("B")))
    pdf.Root.OCProperties = Dictionary(OCGs=Array([a, b]), D=Dictionary(BaseState=Name.OFF, ON=Array([a])))
    pdf.pages[1].obj.Resources.Properties = Dictionary(MA=a, MB=b)
    pdf.pages[1].obj.Contents = pdf.make_stream(
        b"/OC /MA BDC 0 0 0 rg 50 50 400 400 re f EMC /OC /MB BDC 1 0 0 rg 100 100 100 100 re f EMC")
    data = _save(pdf)
    out = _redact(data)
    with pikepdf.open(io.BytesIO(out)) as o:
        d = o.Root.OCProperties.D
        assert str(d.BaseState) == "/OFF" and len(d.ON) == 1
    assert _dark(render(out, 1, 40)) == pytest.approx(_dark(render(data, 1, 40)), abs=30)


# --- fuzz: multi-kid fields and OCGs ------------------------------------------------------------

def _fuzz_pdf(seed):
    rng = random.Random(seed)
    npages = rng.randint(2, 4)
    pdf = _base(npages)
    for i, p in enumerate(pdf.pages):
        p.obj.Contents = pdf.make_stream(b"BT /F1 12 Tf 72 700 Td (p%d) Tj ET" % i)
    ocgs = [pdf.make_indirect(Dictionary(Type=Name.OCG, Name=String(f"L{j}-{SEC}-{j}"))) for j in range(3)]
    use = {}
    for i, p in enumerate(pdf.pages):
        mine = [o for o in ocgs if rng.random() < 0.5]
        use[i] = mine
        if mine:
            p.obj.Resources.Properties = Dictionary({f"/M{j}": o for j, o in enumerate(mine)})
    pdf.Root.OCProperties = Dictionary(OCGs=Array(ocgs), D=Dictionary(
        OFF=Array([o for o in ocgs if rng.random() < 0.5]), Order=Array(ocgs)))
    fields = []
    for fi in range(rng.randint(1, 3)):
        top = pdf.make_indirect(Dictionary(FT=Name.Tx, T=String(f"f{fi}"), V=String(f"VAL{fi}-{SEC}"),
                                           TU=String(f"TIP{fi}-{SEC}")))
        group = top
        if rng.random() < 0.4:  # an intermediate node
            group = pdf.make_indirect(Dictionary(T=String("mid"), Parent=top, V=String("MID-" + SEC)))
            top.Kids = Array([group])
        kids = []
        for _ in range(rng.randint(1, 3)):
            pg = rng.randrange(npages)
            w = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, Rect=Array([10, 10, 90, 30]), F=4,
                                             P=pdf.pages[pg].obj, Parent=group, Contents=String("C-" + SEC)))
            a = pdf.pages[pg].obj.get("/Annots")
            pdf.pages[pg].obj.Annots = Array(list(a) + [w]) if a is not None else Array([w])
            kids.append(w)
        group.Kids = Array(kids)
        fields.append(top)
    pdf.Root.AcroForm = pdf.make_indirect(Dictionary(Fields=Array(fields)))
    burned = rng.randrange(npages)
    return _save(pdf), burned, use


def test_fuzz_multi_kid_fields_and_layers_never_leak_texts_of_a_burned_widget():
    deadline = time.monotonic() + 60
    ran = 0
    for seed in range(200):
        if time.monotonic() > deadline:
            break
        data, burned, _use = _fuzz_pdf(seed)
        # widgets of the burned page: every field touching it must lose its texts; fields only on kept pages keep them
        with pikepdf.open(io.BytesIO(data)) as src:
            touched = set()
            for a in src.pages[burned].obj.get("/Annots", []):
                n = a
                while isinstance(n.get("/Parent"), Dictionary):
                    n = n.Parent
                touched.add(str(n.T))
        try:
            out = ENGINE.redact(data, [(burned, 0.05, 0.05, 0.5, 0.2)], False, ())
        except RedactionError:
            ran += 1
            continue
        ran += 1
        with pikepdf.open(io.BytesIO(out)) as o:
            for f in o.Root.get("/AcroForm", Dictionary()).get("/Fields", []):
                stack = [f]
                while stack:
                    n = stack.pop()
                    if str(f.T) in touched:
                        assert not any(k in n for k in VALUE_KEYS), f"seed {seed}: {n.get('/T')} kept a value"
                    stack.extend(list(n.get("/Kids", [])))
            if "/OCProperties" in o.Root:
                names = {str(g.Name) for g in o.Root.OCProperties.OCGs}
                for g in o.Root.OCProperties.get("/D", Dictionary()).get("/OFF", []):
                    assert str(g.Name) in names
    assert ran >= 100
