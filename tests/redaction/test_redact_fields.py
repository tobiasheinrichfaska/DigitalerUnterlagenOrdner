# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Form fields with widgets on a burned AND a kept page lose value, texts and appearance on every kept node; fields only
on kept pages stay as they are. The self-check refuses a leftover even when the caller passes no markers."""
import io
import random

import pikepdf
import pytest
from PIL import Image
from pikepdf import Array, Dictionary, Name, Stream, String

from core.redaction import RedactionError
from formats import redact_copy as rc
from formats.redact_pdf import redact_pdf
from redact_pdf_parts import (
    all_bytes, assert_clean, base_pages, blank_pages, BOX, ENGINE, helvetica, out_secrets, PAGE_1, redact,
    redact_corner, redact_top, S_KIDT, S_KIDV, save_pdf, SEC, text_pages, three_blank_pages, TOP_STRIP, World,
)
from redact_support import leaks
from services.render import render_page


# --- structural audit 2026-12-18
def build_field_siblings():
    pdf = pikepdf.new()
    font = helvetica(pdf)
    for _ in range(2):
        pdf.pages.append(pikepdf.Page(Dictionary(
            Type=Name.Page, MediaBox=[0, 0, 612, 792], Resources=Dictionary(Font=Dictionary(F1=font)),
            Contents=pdf.make_stream(b"BT /F1 12 Tf 50 500 Td (page) Tj ET"))))
    p0, p1 = (p.obj for p in pdf.pages)
    group = pdf.make_indirect(Dictionary(T=String("grp"), FT=Name.Tx))
    secret = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, T=String(S_KIDT), V=String(S_KIDV),
                                          Rect=[10, 10, 90, 30], F=4, Parent=group, P=p0))
    keep = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, T=String("kid"), V=String("KEEPV"),
                                        Rect=[10, 10, 90, 30], F=4, Parent=group, P=p1))
    group.Kids = Array([secret, keep])
    p0.Annots, p1.Annots = Array([secret]), Array([keep])
    pdf.Root.AcroForm = pdf.make_indirect(Dictionary(Fields=Array([group]), DA=String("/Helv 0 Tf 0 g"),
                                                     DR=Dictionary(Font=Dictionary(Helv=font))))
    return save_pdf(pdf)


def test_field_tree_siblings_on_a_burned_page_are_not_copied():
    out = ENGINE.redact(build_field_siblings(), BOX, False, ())
    assert_clean(out, [S_KIDV, S_KIDT])
    with pikepdf.open(io.BytesIO(out)) as pdf:
        fields = list(pdf.Root.AcroForm.Fields)
        assert len(fields) == 1 and str(fields[0].T) == "grp"
        assert [str(k.T) for k in fields[0].Kids] == ["kid"] and str(fields[0].Kids[0].V) == "KEEPV"
        assert fields[0].Kids[0].Parent.objgen == fields[0].objgen


# --- audit round 2
def test_widget_of_a_kept_page_keeps_its_value_and_a_burned_widget_is_gone():
    w = World()
    kept = w.pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, FT=Name.Tx, T=String("kept"),
                                          V=String("KEEPVALUE"), Rect=[1, 1, 50, 20], F=4,
                                          A=Dictionary(S=Name.JavaScript, JS=String("x")), AA=Dictionary()))
    w.keep_annots(kept)
    w.pdf.Root.AcroForm.Fields = Array([w.widget, kept])
    out = redact(w.data())
    assert out_secrets(out) == set()
    with pikepdf.open(io.BytesIO(out)) as pdf:
        fields = list(pdf.Root.AcroForm.Fields)
        assert [str(f.T) for f in fields] == ["kept"] and str(fields[0].V) == "KEEPVALUE"
        assert "/A" not in fields[0] and "/AA" not in fields[0]


# --- audit round 3
VALUE_KEYS = ("/V", "/DV", "/TU", "/TM", "/Opt", "/Contents", "/RV")


def _shared_field(widget_pages=(0, 1), extra=None):
    pdf = base_pages(max(widget_pages) + 1 if max(widget_pages) > 1 else 2)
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
    out = redact_corner(save_pdf(_shared_field()))
    assert not any(leaks(out, [SEC]).values())
    with pikepdf.open(io.BytesIO(out)) as pdf:
        f = pdf.Root.AcroForm.Fields[0]
        assert str(f.T) == "name"  # structure survives: the kept widget is still a working field
        assert not any(k in f for k in VALUE_KEYS)
        w = pdf.pages[1].obj.Annots[0]
        assert not any(k in w for k in VALUE_KEYS) and "/AP" not in w  # audit 10: the look would carry the value


def test_field_only_on_kept_pages_is_unchanged():
    out = redact_corner(save_pdf(_shared_field(widget_pages=(1,))))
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
        redact_corner(save_pdf(_shared_field()))


def test_self_check_refuses_when_the_value_survives_on_a_widget_with_its_own_value(monkeypatch):
    real = rc.plan_form

    def no_taint(src, plans):
        form, owned = real(src, plans)
        form.tainted = set()
        return form, owned

    monkeypatch.setattr(rc, "plan_form", no_taint)
    with pytest.raises(RedactionError):
        redact_corner(save_pdf(_shared_field(extra={"/RV": String("rv-" + SEC)})))


# --- fuzz: multi-kid fields and OCGs ------------------------------------------------------------
def _fuzz_pdf(seed):
    rng = random.Random(seed)
    npages = rng.randint(2, 4)
    pdf = base_pages(npages)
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
    return save_pdf(pdf), burned, use


@pytest.mark.parametrize("block", range(8))
def test_fuzz_multi_kid_fields_and_layers_never_leak_texts_of_a_burned_widget(block):
    for seed in range(block * 25, (block + 1) * 25):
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
            continue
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


# --- audit round 4
# --- F3: field hierarchy ---------------------------------------------------------------------------
S = ["SEC-V", "SEC-DV", "SEC-TU", "SEC-OPT", "SEC-DS", "SEC-RV"]


def _widget(pdf, page, **kw):
    d = Dictionary(Type=Name.Annot, Subtype=Name.Widget, Rect=Array([10, 10, 100, 40]), F=4, P=page)
    for k, v in kw.items():
        d["/" + k] = v
    return pdf.make_indirect(d)


def _two_pages():
    pdf = pikepdf.Pdf.new()
    f = helvetica(pdf)
    for i in range(2):
        d = Dictionary(Type=Name.Page, MediaBox=Array([0, 0, 612, 792]), Resources=Dictionary(Font=Dictionary(F1=f)),
                       Contents=pdf.make_stream(b"BT /F1 20 Tf 72 700 Td (page %d) Tj ET" % i))
        pdf.pages.append(pikepdf.Page(pdf.make_indirect(d)))
    return pdf, pdf.pages[0].obj, pdf.pages[1].obj


def _top(pdf):
    return pdf.make_indirect(Dictionary(T=String("r"), FT=Name.Tx, V=String("SEC-V"), DV=String("SEC-DV"),
                                        TU=String("SEC-TU"), DS=String("SEC-DS"), RV=String("SEC-RV"),
                                        Opt=Array([String("SEC-OPT")])))


def _finish(pdf, p0, p1, w0, w1, tops):
    p0.Annots = Array(w0)
    p1.Annots = Array(w1)
    pdf.Root.AcroForm = Dictionary(Fields=Array(tops), DA=String("/F1 0 Tf"))
    return save_pdf(pdf)


def _assert_clean(out):
    assert not any(leaks(out, S).values())
    with pikepdf.open(io.BytesIO(out)) as p:
        assert len(p.Root.AcroForm.Fields) == 1  # the kept widget is still a field


def test_three_level_hierarchy_with_a_t_less_middle_node_is_redacted():
    pdf, p0, p1 = _two_pages()
    r = _top(pdf)
    mid = pdf.make_indirect(Dictionary(Parent=r))
    w0, w1 = _widget(pdf, p0, Parent=mid), _widget(pdf, p1, Parent=mid)
    mid.Kids = Array([w0, w1])
    r.Kids = Array([mid])
    _assert_clean(redact_top(_finish(pdf, p0, p1, [w0], [w1], [r])))


def test_two_intermediates_below_the_value_carrying_top_field_are_redacted():
    pdf, p0, p1 = _two_pages()
    r = _top(pdf)
    i0, i1 = pdf.make_indirect(Dictionary(Parent=r)), pdf.make_indirect(Dictionary(Parent=r))
    w0, w1 = _widget(pdf, p0, Parent=i0), _widget(pdf, p1, Parent=i1)
    i0.Kids, i1.Kids, r.Kids = Array([w0]), Array([w1]), Array([i0, i1])
    _assert_clean(redact_top(_finish(pdf, p0, p1, [w0], [w1], [r])))


def test_deep_chain_of_t_less_nodes_passes_the_taint_down_to_every_kept_kid():
    pdf, p0, p1 = _two_pages()
    r = _top(pdf)
    a = pdf.make_indirect(Dictionary(Parent=r))
    b = pdf.make_indirect(Dictionary(Parent=a, V=String("SEC-V")))
    w0, w1 = _widget(pdf, p0, Parent=a), _widget(pdf, p1, Parent=b)
    b.Kids = Array([w1])
    a.Kids = Array([w0, b])
    r.Kids = Array([a])
    _assert_clean(redact_top(_finish(pdf, p0, p1, [w0], [w1], [r])))


def test_planner_taint_covers_every_ancestor_up_to_the_named_field():
    pdf, p0, p1 = _two_pages()
    r = _top(pdf)
    mid = pdf.make_indirect(Dictionary(Parent=r))
    w0, w1 = _widget(pdf, p0, Parent=mid), _widget(pdf, p1, Parent=mid)
    mid.Kids = Array([w0, w1])
    r.Kids = Array([mid])
    with pikepdf.open(io.BytesIO(_finish(pdf, p0, p1, [w0], [w1], [r]))) as src:
        plans = [rc.plan_page(src, 1)]
        rc.screen(plans, {plans[0].page.objgen: 1})
        form, _owned = rc.plan_form(src, plans)
        top = src.Root.AcroForm.Fields[0]
        assert top.objgen in form.tainted and top.Kids[0].objgen in form.tainted


# --- audit round 9
def test_same_named_fields_with_equal_values_on_two_pages_are_not_refused():
    pdf = three_blank_pages()
    fields = []
    for i in (0, 1):
        a = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, FT=Name.Tx, T=String("name"),
                                         V=String("Max Mustermann"), Rect=Array([10, 10, 100, 30])))
        fields.append(a)
        pdf.pages[i].obj.Annots = Array([a])
    pdf.Root.AcroForm = Dictionary(Fields=Array(fields))
    out = redact_pdf(save_pdf(pdf), TOP_STRIP)
    with pikepdf.open(io.BytesIO(out)) as p:
        assert str(p.pages[1].obj.Annots[0].V) == "Max Mustermann"


def test_shared_widget_object_on_both_pages_never_keeps_its_value():
    pdf = three_blank_pages()
    a = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, FT=Name.Tx, T=String("x"),
                                     V=String("GEHEIM"), Rect=Array([10, 10, 100, 30])))
    for i in (0, 1):
        pdf.pages[i].obj.Annots = Array([a])
    pdf.Root.AcroForm = Dictionary(Fields=Array([a]))
    try:
        out = redact_pdf(save_pdf(pdf), TOP_STRIP)
    except RedactionError as e:
        assert "GEHEIM" not in str(e)
        return
    assert b"GEHEIM" not in out


def test_shared_parent_field_value_never_survives():
    pdf = three_blank_pages()
    parent = pdf.make_indirect(Dictionary(FT=Name.Tx, T=String("p"), V=String("GEHEIM")))
    kids = []
    for i in (0, 1):
        k = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, Parent=parent,
                                         Rect=Array([10, 10, 100, 30])))
        kids.append(k)
        pdf.pages[i].obj.Annots = Array([k])
    parent.Kids = Array(kids)
    pdf.Root.AcroForm = Dictionary(Fields=Array([parent]))
    try:
        out = redact_pdf(save_pdf(pdf), TOP_STRIP)
    except RedactionError as e:
        assert "GEHEIM" not in str(e)
        return
    assert b"GEHEIM" not in out


def test_refusal_names_the_kind_of_object_not_the_value():
    from formats import redact_copy as rc
    msg = rc.field_refusal("Formularfeld")
    assert "Formularfeld" in msg and "Selbstprüfung" in msg


# --- audit round 10
# --- F4 / F6: fields ----------------------------------------------------------------------------
def _ap(pdf, text):
    s = Stream(pdf, f"BT /Helv 12 Tf 2 4 Td ({text}) Tj ET".encode())
    s["/Type"] = Name.XObject
    s["/Subtype"] = Name.Form
    s["/BBox"] = Array([0, 0, 200, 20])
    s["/Resources"] = Dictionary(Font=Dictionary(Helv=Dictionary(Type=Name.Font, Subtype=Name.Type1,
                                                                 BaseFont=Name.Helvetica)))
    return Dictionary(N=pdf.make_indirect(s))


def _kid_widget(pdf, page, parent, **kw):
    return pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, Rect=Array([10, 10, 200, 30]), F=4,
                                        P=page.obj, Parent=parent, **kw))


def test_ap_of_a_field_shared_with_a_burned_page_is_not_carried():
    pdf = blank_pages(3)
    p = pdf.make_indirect(Dictionary(FT=Name.Tx, T=String("n"), V=String("GEHEIMWERT")))
    ws = [_kid_widget(pdf, pdf.pages[i], p, AP=_ap(pdf, "GEHEIMWERT")) for i in range(3)]
    p.Kids = Array(ws)
    for i in range(3):
        pdf.pages[i].obj.Annots = Array([ws[i]])
    pdf.Root.AcroForm = pdf.make_indirect(Dictionary(Fields=Array([p]), DA=String("/Helv 12 Tf 0 g")))
    out = redact_pdf(save_pdf(pdf), [(1, 0.0, 0.0, 1.0, 1.0)])
    with pikepdf.open(io.BytesIO(out)) as o:
        for i in (0, 2):
            for a in o.pages[i].obj.Annots:
                assert "/AP" not in a and "/V" not in a
        assert "/NeedAppearances" not in o.Root.AcroForm  # it would redraw the other fields, too
        flat = io.BytesIO()
        o.save(flat, object_stream_mode=pikepdf.ObjectStreamMode.disable,
               stream_decode_level=pikepdf.StreamDecodeLevel.generalized, compress_streams=False)
        assert b"GEHEIMWERT" not in flat.getvalue()


def test_ap_of_an_independent_field_on_a_kept_page_stays():
    pdf = blank_pages(3)
    w = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, Rect=Array([10, 10, 200, 30]), F=4,
                                     FT=Name.Tx, T=String("own"), V=String("BLEIBT"), AP=_ap(pdf, "BLEIBT"),
                                     P=pdf.pages[2].obj))
    pdf.pages[2].obj.Annots = Array([w])
    pdf.Root.AcroForm = pdf.make_indirect(Dictionary(Fields=Array([w]), DA=String("/Helv 12 Tf 0 g")))
    out = redact_pdf(save_pdf(pdf), [(0, 0.0, 0.0, 1.0, 1.0)])
    with pikepdf.open(io.BytesIO(out)) as o:
        a = o.pages[2].obj.Annots[0]
        assert str(a.V) == "BLEIBT" and "/AP" in a


def test_same_widget_on_burned_and_kept_page_is_refused_with_the_way_out():
    pdf = blank_pages(3)
    w = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, Rect=Array([10, 10, 200, 30]), F=4,
                                     FT=Name.Tx, T=String("a"), V=String("GEHEIMWERT"), AP=_ap(pdf, "GEHEIMWERT")))
    pdf.pages[0].obj.Annots = Array([w])
    pdf.pages[1].obj.Annots = Array([w])
    pdf.Root.AcroForm = pdf.make_indirect(Dictionary(Fields=Array([w])))
    with pytest.raises(RedactionError) as ei:
        redact_pdf(save_pdf(pdf), [(0, 0.0, 0.0, 1.0, 1.0)])
    msg = str(ei.value)
    assert "Dasselbe Formularfeld" in msg and "„Ganze Datei rastern“" in msg and "GEHEIMWERT" not in msg
    redact_pdf(save_pdf(pdf), [(0, 0.0, 0.0, 1.0, 1.0)], rasterize_all=True)  # and that way is open


# --- audit round 11
# --- F3: /MK /RC /AS --------------------------------------------------------------------------------
def _shared_text_field(extra_top=None, kid_extra=None):
    """Field node with one widget on the burned page 0 and one on the kept page 1."""
    pdf = text_pages()
    top = pdf.make_indirect(Dictionary(FT=Name.Tx, T=String("top"), V=String("ZFLDvalue")))
    for k, v in (extra_top or {}).items():
        top["/" + k] = v
    kids = []
    for i in (0, 1):
        w = Dictionary(Type=Name.Annot, Subtype=Name.Widget, Rect=Array([10, 10, 100, 40]), F=4,
                       P=pdf.pages[i].obj, Parent=top)
        for k, v in (kid_extra or {}).items():
            w["/" + k] = v
        w = pdf.make_indirect(w)
        pdf.pages[i].obj.Annots = Array([w])
        kids.append(w)
    top.Kids = Array(kids)
    pdf.Root.AcroForm = pdf.make_indirect(Dictionary(Fields=Array([top])))
    return save_pdf(pdf)


def test_a_shared_field_that_names_its_type_only_at_the_widgets_is_redacted():  # audit round 83: untested
    data = _shared_text_field(kid_extra={"FT": Name.Tx})
    with pikepdf.open(io.BytesIO(data)) as pdf:
        del pdf.Root.AcroForm.Fields[0].FT
        data = save_pdf(pdf)
    assert b"ZFLDvalue" in all_bytes(data) and b"ZFLDvalue" not in all_bytes(redact_pdf(data, PAGE_1))


@pytest.mark.parametrize("key", ["MK", "RC", "AS"])
def test_mk_rc_as_of_a_field_shared_with_a_burned_widget_are_not_carried(key):
    val = {"MK": Dictionary(CA=String("ZMKcaption"), AC=String("ZMKalt"), RC=String("ZMKrollover")),
           "RC": String("ZRCrich"), "AS": Name("/ZASstate")}[key]
    data = _shared_text_field(extra_top={key: val}, kid_extra={key: val})
    out = redact_pdf(data, PAGE_1)
    blob = all_bytes(out)
    for needle in (b"ZMKcaption", b"ZMKalt", b"ZMKrollover", b"ZRCrich", b"ZASstate", b"ZFLDvalue"):
        assert needle not in blob, needle


def test_mk_of_an_independent_widget_is_kept():
    pdf = text_pages()
    w = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, FT=Name.Btn, Ff=1 << 16, T=String("push"),
                                     Rect=Array([10, 10, 100, 40]), F=4, P=pdf.pages[1].obj,
                                     MK=Dictionary(CA=String("KEEPcaption"))))
    pdf.pages[1].obj.Annots = Array([w])
    pdf.Root.AcroForm = pdf.make_indirect(Dictionary(Fields=Array([w])))
    assert b"KEEPcaption" in all_bytes(redact_pdf(save_pdf(pdf), PAGE_1))


def test_a_parent_that_is_no_field_node_is_not_followed():
    pdf = text_pages()
    thread = pdf.make_indirect(Dictionary(I=Dictionary(Title=String("ZTHREADsecret"))))
    w = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, FT=Name.Tx, T=String("a"),
                                     Rect=Array([10, 10, 100, 40]), F=4, P=pdf.pages[1].obj, Parent=thread))
    pdf.pages[1].obj.Annots = Array([w])
    pdf.Root.AcroForm = pdf.make_indirect(Dictionary(Fields=Array([w])))
    assert b"ZTHREADsecret" not in all_bytes(redact_pdf(save_pdf(pdf), PAGE_1))


# --- audit round 72
@pytest.mark.parametrize("burned_kid", ["stray", "names its page", "copied into the page"])
def test_a_widget_on_no_page_at_all_takes_no_value_away(burned_kid):
    """Splitting leaves the widgets of the other part in the field: they belong to no page here."""
    pdf = _shared_field(widget_pages=(1,))
    field = pdf.Root.AcroForm.Fields[0]
    other = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, Rect=Array([72, 600, 172, 620]), F=4,
                                         Parent=field))
    field.Kids.append(other)
    if burned_kid == "names its page":
        other.P = pdf.pages[0].obj
    if burned_kid == "copied into the page":
        pdf.pages[0].obj.Annots = Array([Dictionary(Type=Name.Annot, Subtype=Name.Widget, F=4, Parent=field,
                                                    Rect=Array([72, 600, 172, 620]))])
    out = redact_corner(save_pdf(pdf))
    with pikepdf.open(io.BytesIO(out)) as result:
        assert ("/V" in result.Root.AcroForm.Fields[0]) == (burned_kid == "stray")


def test_a_burned_widget_below_a_kid_counts_without_naming_its_parent():
    """Audit round 73: the kid itself lies on no page, its own kid on the burned one."""
    pdf = _shared_field(widget_pages=(1,))
    field = pdf.Root.AcroForm.Fields[0]
    widget = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, Rect=Array([72, 600, 172, 620]), F=4))
    field.Kids.append(pdf.make_indirect(Dictionary(Kids=Array([widget]), Parent=field)))
    pdf.pages[0].obj.Annots = Array([widget])
    with pikepdf.open(io.BytesIO(redact_corner(save_pdf(pdf)))) as result:
        assert "/V" not in result.Root.AcroForm.Fields[0]


def test_a_part_of_a_split_form_keeps_the_value_on_the_page_that_stays():
    pdf = _shared_field(widget_pages=(1, 2, 3))
    part = ENGINE.split_chunks(save_pdf(pdf), 2)[0][0]
    with pikepdf.open(io.BytesIO(redact_corner(part))) as result:
        assert str(result.Root.AcroForm.Fields[0].V) == SEC


def test_fields_the_document_never_showed_stay_unseen():
    """A page cut out by another program keeps its fields, but no viewer draws them without /AcroForm. With a
    new one they came up on the kept page and covered its print."""
    pdf = _shared_field(widget_pages=(1,))
    look = pdf.make_stream(b"0 0 0 rg 0 0 100 20 re f")
    look.Type, look.Subtype, look.BBox = Name.XObject, Name.Form, Array([0, 0, 100, 20])
    pdf.pages[1].obj.Annots[0].AP = Dictionary(N=look)
    del pdf.Root.AcroForm
    data = save_pdf(pdf)
    out = redact_corner(data)
    assert render_page(data, 1, 72) == render_page(out, 1, 72)


def test_the_other_fields_keep_their_look_beside_a_field_that_lost_its_value():
    """Audit round 76: /NeedAppearances made viewers draw every field of the file anew, from its raw value."""
    pdf = blank_pages(2)
    shared = pdf.make_indirect(Dictionary(FT=Name.Tx, T=String("n"), V=String("GEHEIMWERT")))
    shared.Kids = Array([_kid_widget(pdf, page, shared, AP=_ap(pdf, "GEHEIMWERT")) for page in pdf.pages])
    box = Dictionary(N=pdf.make_stream(b"0 0 1 rg 0 0 100 40 re f", Type=Name.XObject, Subtype=Name.Form, BBox=Array([0, 0, 100, 40])))
    amount = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, FT=Name.Tx, T=String("Betrag"), V=String("1234.5"),
                                          DA=String("/Helv 12 Tf 0 g"), F=4, Rect=Array([10, 60, 110, 100]), AP=box))
    for page, kid in zip(pdf.pages, shared.Kids):
        page.obj.Annots = Array([kid])
    pdf.pages[1].obj.Annots.append(amount)
    pdf.Root.AcroForm = pdf.make_indirect(Dictionary(Fields=Array([shared, amount]), DA=String("/Helv 12 Tf 0 g")))

    def blue(data):
        image = Image.open(io.BytesIO(render_page(data, 1, 72))).convert("RGB").crop((10, 200, 110, 240))
        return sum(n for n, (r, g, b) in image.getcolors(1 << 24) if b > r + 100)
    data = save_pdf(pdf)
    out = redact_pdf(data, [(0, 0.0, 0.0, 1.0, 1.0)])
    assert blue(out) == blue(data) > 3000
