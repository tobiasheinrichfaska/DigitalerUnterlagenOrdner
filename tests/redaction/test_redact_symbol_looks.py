# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Radio buttons and check boxes that share a field with a burned widget: the kept look survives only if it is provably
a symbol and is then REBUILT from parsed path operations (no comments, strings or foreign keys); the selection goes."""
import io

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name, Stream, String

from core.redaction import RedactionError
from formats import redact_copy as rc
from formats.redact_pdf import redact_pdf
from redact_support import render


# --- audit round 12
# --- F2 -----------------------------------------------------------------------------------------
def _state_stream(pdf, gray):
    s = Stream(pdf, b"%s g 0 0 10 10 re f" % gray)
    s.Type, s.Subtype, s.BBox = Name.XObject, Name.Form, Array([0, 0, 10, 10])
    return pdf.make_indirect(s)


def _radio_pdf(flags=1 << 15, ft=Name.Btn):
    pdf = pikepdf.Pdf.new()
    for _ in range(2):
        pdf.add_blank_page(page_size=(200, 200))

    def kid(pg, rect, on, state, with_ap=True):
        d = Dictionary(Type=Name.Annot, Subtype=Name.Widget, Rect=Array(rect), F=4, P=pdf.pages[pg].obj,
                       MK=Dictionary(CA=String("l")))
        if state is not None:
            d.AS = Name("/" + state)
        if with_ap:
            d.AP = Dictionary(N=Dictionary(**{on: _state_stream(pdf, b"0"), "Off": _state_stream(pdf, b"0.5")}))
        return pdf.make_indirect(d)

    k0 = kid(0, [10, 10, 30, 30], "A", "Off")
    k1 = kid(1, [10, 10, 30, 30], "B", "B")
    k2 = kid(1, [50, 10, 70, 30], "C", "Off")
    top = pdf.make_indirect(Dictionary(FT=ft, Ff=flags, T=String("grp"), V=Name.A, Kids=Array([k0, k1, k2])))
    for k in (k0, k1, k2):
        k.Parent = top
    pdf.pages[0].Annots = Array([k0])
    pdf.pages[1].Annots = Array([k1, k2])
    pdf.Root.AcroForm = Dictionary(Fields=Array([top]))
    b = io.BytesIO()
    pdf.save(b)
    return b.getvalue()


def _kept_kids(out):
    r = pikepdf.open(io.BytesIO(out))
    return r, list(r.pages[1].Annots)


def test_radio_group_keeps_state_names_look_and_caption_but_not_the_selection():
    out = redact_pdf(_radio_pdf(), [(0, 0, 0, 1, 1)])
    r, kids = _kept_kids(out)
    assert len(kids) == 2
    for a in kids:
        assert str(a.AS) == "/Off"
        assert "/V" not in a and "/V" not in a.Parent
        assert sorted(a.AP.N.keys()) in (["/B", "/Off"], ["/C", "/Off"])
        assert str(a.MK.CA) == "l"
        assert "/RC" not in a.MK and "/AC" not in a.MK


def test_radio_off_look_is_drawn():
    out = redact_pdf(_radio_pdf(), [(0, 0, 0, 1, 1)])
    img = render(out, 1, 72).convert("L")
    # kid k2 (50..70 x, 10..30 from the bottom) draws its Off state: grey, not white
    px = img.getpixel((60, 200 - 20))
    assert 100 < px < 160, px


def test_checkbox_group_behaves_like_radio():
    out = redact_pdf(_radio_pdf(flags=0), [(0, 0, 0, 1, 1)])
    _r, kids = _kept_kids(out)
    assert all("/AP" in a and str(a.AS) == "/Off" for a in kids)


def test_pushbutton_group_still_loses_look_and_caption():
    out = redact_pdf(_radio_pdf(flags=1 << 16), [(0, 0, 0, 1, 1)])
    _r, kids = _kept_kids(out)
    assert all("/AP" not in a and "/MK" not in a and "/AS" not in a for a in kids)


@pytest.mark.parametrize("ft", [Name.Tx, Name.Ch])
def test_text_and_choice_groups_still_lose_look_and_value(ft):
    out = redact_pdf(_radio_pdf(flags=0, ft=ft), [(0, 0, 0, 1, 1)])
    _r, kids = _kept_kids(out)
    assert all("/AP" not in a and "/MK" not in a and "/V" not in a and "/AS" not in a for a in kids)


def test_radio_symbol_stream_with_text_is_not_a_leak_path():
    # the kept look is the kept widgets' own state streams; the redacted widget's streams do not come along
    out = redact_pdf(_radio_pdf(), [(0, 0, 0, 1, 1)])
    r = pikepdf.open(io.BytesIO(out))
    assert len(list(r.pages[0].get("/Annots", []))) == 0


# --- audit round 12b
M = "SECRETMARK"
TEXT = b"BT /F1 8 Tf 0 0 Td (%s) Tj ET" % M.encode()
PATH = b"0 g 0 0 10 10 re f"


def _form(pdf, body, res=None):
    s = Stream(pdf, body)
    s.Type, s.Subtype, s.BBox = Name.XObject, Name.Form, Array([0, 0, 10, 10])
    s.Resources = res if res is not None else Dictionary(
        Font=Dictionary(F1=pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))))
    return pdf.make_indirect(s)


def build(variant, flags=1 << 15):
    pdf = pikepdf.Pdf.new()
    for _ in range(2):
        pdf.add_blank_page(page_size=(200, 200))

    def kid(pg, rect, on, state):
        d = Dictionary(Type=Name.Annot, Subtype=Name.Widget, Rect=Array(rect), F=4, P=pdf.pages[pg].obj,
                       AS=Name("/" + state))
        d.AP = Dictionary(N=Dictionary(**{on: _form(pdf, PATH), "Off": _form(pdf, PATH)}))
        return pdf.make_indirect(d)

    k0 = kid(0, [10, 10, 30, 30], "A", "A")
    k1 = kid(1, [10, 10, 30, 30], "B", "Off")
    top = Dictionary(FT=Name.Btn, Ff=flags, T=String("grp"), V=Name.A, Kids=Array([k0, k1]))
    if variant == "n_text":
        k1.AP.N.Off = _form(pdf, TEXT)
    if variant == "d_text":
        k1.AP.D = Dictionary(Off=_form(pdf, TEXT))
    if variant == "r_text":
        k1.AP.R = Dictionary(Off=_form(pdf, TEXT))
    if variant == "single_stream_text":
        k1.AP.N = _form(pdf, TEXT)
    if variant == "nested_do":
        inner = _form(pdf, TEXT)
        k1.AP.N.Off = _form(pdf, b"/X Do", Dictionary(XObject=Dictionary(X=inner)))
    if variant == "image":
        im = Stream(pdf, bytes(range(256)) * 4)
        im.Type, im.Subtype, im.Width, im.Height = Name.XObject, Name.Image, 32, 32
        im.ColorSpace, im.BitsPerComponent = Name.DeviceGray, 8
        k1.AP.N.Off = _form(pdf, b"q 10 0 0 10 0 0 cm /Im Do Q",
                            Dictionary(XObject=Dictionary(Im=pdf.make_indirect(im))))
    if variant == "inline_image":
        k1.AP.N.Off = _form(pdf, b"q BI /W 1 /H 1 /CS /G /BPC 8 ID \x00 EI Q")
    if variant == "unparseable":
        k1.AP.N.Off = _form(pdf, b"0 g (unterminated")
    if variant == "mk_ca":
        k1.MK = Dictionary(CA=String(M))
    if variant == "mk_ca_long":
        k1.MK = Dictionary(CA=String("ll"))
    if variant == "mk_other_string":
        k1.MK = Dictionary(CA=String("l"), TP=String(M))
    if variant == "mk_icon":
        k1.MK = Dictionary(CA=String("l"), I=_form(pdf, TEXT))
    if variant == "state_n":
        k1.AP.N["/" + M] = _form(pdf, PATH)
    if variant == "state_d":
        k1.AP.D = Dictionary(**{"/" + M: _form(pdf, PATH)})
    if variant == "parentchain":  # type and flags only on the grandparent
        del top["/FT"], top["/Ff"]
        k1.AP.N.Off = _form(pdf, TEXT)
    if variant == "kid_declares_tx":
        k1.FT = Name.Tx
        k1.AP.N.Off = _form(pdf, TEXT)
    if variant == "ok_paths":
        k1.MK = Dictionary(CA=String("l"), BC=Array([0, 0, 0]), R=0)
        k1.AP.D = Dictionary(Off=_form(pdf, PATH))
    top = pdf.make_indirect(top)
    k0.Parent = top
    k1.Parent = top
    if variant == "parentchain":
        gp = pdf.make_indirect(Dictionary(FT=Name.Btn, Ff=flags, Kids=Array([top])))
        top.Parent = gp
        top = gp
    pdf.pages[0].Annots = Array([k0])
    pdf.pages[1].Annots = Array([k1])
    pdf.Root.AcroForm = Dictionary(Fields=Array([top]))
    b = io.BytesIO()
    pdf.save(b)
    return b.getvalue()


def hits(out):
    found = []
    if M.encode() in out:
        found.append("raw")
    pdf = pikepdf.open(io.BytesIO(out))
    for o in pdf.objects:
        if isinstance(o, pikepdf.Stream):
            try:
                if M.encode() in o.read_bytes():
                    found.append("stream")
            except Exception:
                pass
        if M in repr(o) and not isinstance(o, pikepdf.Stream):
            found.append("object")
    return found


def run(variant, flags=1 << 15):
    return redact_pdf(build(variant, flags), [(0, 0, 0, 1, 1)], False, ())


LEAKY = ["n_text", "d_text", "r_text", "single_stream_text", "nested_do", "mk_ca", "state_n", "state_d",
         "mk_other_string", "parentchain", "kid_declares_tx"]


@pytest.mark.parametrize("variant", LEAKY)
@pytest.mark.parametrize("flags", [1 << 15, 0])
def test_marker_never_reaches_the_output(variant, flags):
    try:
        out = run(variant, flags)
    except RedactionError as e:
        assert M not in str(e)
        return
    assert hits(out) == []


@pytest.mark.parametrize("variant", ["n_text", "d_text", "nested_do", "image", "inline_image",
                                     "mk_ca", "mk_ca_long", "mk_icon", "state_n", "state_d", "parentchain"])
def test_a_look_that_is_not_a_provable_symbol_is_dropped(variant):
    out = run(variant)
    r = pikepdf.open(io.BytesIO(out))
    for a in r.pages[1].Annots:
        assert "/AP" not in a and "/MK" not in a and "/AS" not in a, variant
    assert r.Root.AcroForm.get("/NeedAppearances") == True  # noqa: E712


def test_pure_path_look_is_kept():
    out = run("ok_paths")
    r = pikepdf.open(io.BytesIO(out))
    (a,) = list(r.pages[1].Annots)
    assert str(a.AS) == "/Off" and sorted(a.AP.N.keys()) == ["/B", "/Off"] and "/D" in a.AP
    assert str(a.MK.CA) == "l"


def test_proof_refuses_a_kept_look_that_is_not_a_symbol():
    # the proof decides on the result itself, not on the declared type: feed it an unfiltered copy as "result"
    src = pikepdf.open(io.BytesIO(build("n_text")))
    kid = src.pages[1].Annots[0]
    top = kid.Parent
    nodes = {top.objgen: (top, top), kid.objgen: (kid, kid)}
    with pytest.raises(RedactionError) as e:
        rc._prove_fields(src, [0], nodes)
    assert M not in str(e.value)


def test_unparseable_look_is_refused_or_dropped_never_kept():
    try:
        out = run("unparseable")
    except RedactionError:
        return
    r = pikepdf.open(io.BytesIO(out))
    assert all("/AP" not in a for a in r.pages[1].Annots)


# --- audit round 12c
def _form_with(pdf, body, res=None, **kw):
    s = Stream(pdf, body)
    s.Type, s.Subtype, s.BBox = Name.XObject, Name.Form, Array([0, 0, 10, 10])
    s.Resources = res if res is not None else Dictionary(
        Font=Dictionary(F1=pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))))
    for k, v in kw.items():
        s["/" + k] = v
    return pdf.make_indirect(s)


def build_look(variant, flags=1 << 15, target=None, key=None, val=None):
    pdf = pikepdf.Pdf.new()
    for _ in range(2):
        pdf.add_blank_page(page_size=(200, 200))

    def kid(pg, rect, on, state):
        d = Dictionary(Type=Name.Annot, Subtype=Name.Widget, Rect=Array(rect), F=4, P=pdf.pages[pg].obj,
                       AS=Name("/" + state))
        d.AP = Dictionary(N=Dictionary(**{on: _form_with(pdf, PATH), "Off": _form_with(pdf, PATH)}))
        return pdf.make_indirect(d)

    k0 = kid(0, [10, 10, 30, 30], "A", "A")
    k1 = kid(1, [10, 10, 30, 30], "B", "Off")
    top = Dictionary(FT=Name.Btn, Ff=flags, T=String("grp"), V=Name.A, Kids=Array([k0, k1]))
    if variant == "comment":
        k1.AP.N.Off = _form_with(pdf, b"0 g % " + M.encode() + b"\n0 0 10 10 re f")
    if variant == "stringoperand":
        k1.AP.N.Off = _form_with(pdf, b"(" + M.encode() + b") q Q 0 0 10 10 re f")
    if variant == "hexstring":
        k1.AP.N.Off = _form_with(pdf, b"<" + M.encode().hex().encode() + b"> q Q 0 0 10 10 re f")
    if variant == "nameoperand":
        k1.AP.N.Off = _form_with(pdf, b"/" + M.encode() + b" 1 w 0 0 10 10 re f")
    if variant == "dofname":
        inner = _form_with(pdf, PATH)
        k1.AP.N.Off = _form_with(pdf, b"/" + M.encode() + b" Do", Dictionary(XObject=Dictionary(**{M: inner})))
    if variant == "formname":
        k1.AP.N.Off = _form_with(pdf, PATH, Name=String(M))
    if variant == "formmatrix_str":
        k1.AP.N.Off = _form_with(pdf, PATH, Matrix=Array([1, 0, 0, 1, 0, String(M)]))
    if variant == "form_extra_key":
        k1.AP.N.Off = _form_with(pdf, PATH, PieceInfo=Dictionary(X=String(M)), Metadata=Stream(pdf, M.encode()))
    if variant == "form_resources_string":
        k1.AP.N.Off = _form_with(pdf, PATH, Dictionary(Properties=Dictionary(X=Dictionary(Title=String(M)))))
    if variant == "adobe_check":
        k1.AP.N.Off = _form_with(pdf, b"q 0 0 1 rg BT /ZaDb 12 Tf 0 g 1 2 Td (4) Tj ET Q")
    if variant == "adobe_bmc":
        k1.AP.N.Off = _form_with(pdf, b"/Tx BMC q 0 g 1 1 8 8 re f Q EMC")
    if variant == "zadb_marker":
        k1.AP.N.Off = _form_with(pdf, b"BT /ZaDb 12 Tf 0 0 Td (" + M.encode() + b") Tj ET")
    if variant == "zadb_other_font":
        k1.AP.N.Off = _form_with(pdf, b"BT /F1 12 Tf 0 0 Td (4) Tj ET")
    if variant == "zadb_escape":
        k1.AP.N.Off = _form_with(pdf, b"BT /ZaDb 12 Tf 0 0 Td (\\064) Tj ET")
    if variant == "bmc_marker":
        k1.AP.N.Off = _form_with(pdf, b"/" + M.encode() + b" BMC EMC")
    if variant == "bmc_props":
        k1.AP.N.Off = _form_with(pdf, b"/Span <</ActualText (" + M.encode() + b")>> BDC EMC")
    if variant == "choice1":
        k1.AP.N["/Choice1"] = _form_with(pdf, PATH)
    if variant == "freetext_state":
        k1.AP.N["/Hello"] = _form_with(pdf, PATH)
    if variant == "nested_do_path":
        inner = _form_with(pdf, PATH)
        k1.AP.N.Off = _form_with(pdf, b"q /X Do Q", Dictionary(XObject=Dictionary(X=inner)))
    if variant == "node_attr":
        (k1 if target == "kid" else top)[key] = val
    top = pdf.make_indirect(top)
    k0.Parent = top
    k1.Parent = top
    pdf.pages[0].Annots = Array([k0])
    pdf.pages[1].Annots = Array([k1])
    pdf.Root.AcroForm = Dictionary(Fields=Array([top]))
    b = io.BytesIO()
    pdf.save(b)
    return b.getvalue()


def hits_everywhere(out):
    found = []
    if M.encode() in out:
        found.append("raw")
    pdf = pikepdf.open(io.BytesIO(out))
    for o in pdf.objects:
        if isinstance(o, pikepdf.Stream):
            try:
                if M.encode() in o.read_bytes():
                    found.append("stream")
            except Exception:
                pass
            if M in repr(dict(o.items())):
                found.append("streamdict")
        elif M in repr(o):
            found.append("object")
    return found


def redact_bytes(data):
    return redact_pdf(data, [(0, 0, 0, 1, 1)], False, ())


def outcome(variant, **kw):
    try:
        return redact_bytes(build_look(variant, **kw))
    except RedactionError as e:
        assert M not in str(e)
        return None


# -- 1. the look is rebuilt, nothing foreign survives --------------------------------------------------------------
UNPROVABLE = ["comment", "stringoperand", "hexstring", "nameoperand", "dofname", "formname", "formmatrix_str",
         "form_extra_key", "form_resources_string", "zadb_marker", "zadb_escape", "bmc_marker", "bmc_props"]


@pytest.mark.parametrize("variant", UNPROVABLE)
@pytest.mark.parametrize("flags", [1 << 15, 0])
def test_marker_in_an_unprovable_look_never_reaches_the_output(variant, flags):
    out = outcome(variant, flags=flags)
    if out is not None:
        assert hits_everywhere(out) == []


@pytest.mark.parametrize("variant", ["comment", "stringoperand", "hexstring", "nameoperand", "formmatrix_str", "zadb_marker",
                                     "zadb_other_font", "zadb_escape", "bmc_marker", "bmc_props"])
def test_unprovable_content_loses_the_look(variant):
    out = outcome(variant)
    assert out is not None
    r = pikepdf.open(io.BytesIO(out))
    assert all("/AP" not in a for a in r.pages[1].Annots)


@pytest.mark.parametrize("variant", ["formname", "form_extra_key", "form_resources_string"])
def test_foreign_stream_dict_content_is_dropped_but_the_symbol_stays(variant):
    r = pikepdf.open(io.BytesIO(outcome(variant)))
    (a,) = list(r.pages[1].Annots)
    st = a.AP.N.Off
    assert set(st.keys()) <= {"/Type", "/Subtype", "/BBox", "/Matrix", "/Resources", "/Length", "/Filter"}
    assert bytes(st.read_bytes()).split() == b"0 g 0 0 10 10 re f".split()


def test_nested_path_form_is_rebuilt_with_neutral_names():
    r = pikepdf.open(io.BytesIO(outcome("nested_do_path")))
    (a,) = list(r.pages[1].Annots)
    st = a.AP.N.Off
    assert b"/X0 Do" in st.read_bytes() and list(st.Resources.XObject.keys()) == ["/X0"]


def test_proof_checks_stream_dict_and_contents_of_the_result():
    src = pikepdf.open(io.BytesIO(build_look("comment")))
    assert rc.symbol_look_ok(src.pages[1].Annots[0], strict=True) is False
    src = pikepdf.open(io.BytesIO(build_look("formname")))
    assert rc.symbol_look_ok(src.pages[1].Annots[0], strict=True) is False  # extra /Name: not what we write
    assert rc.symbol_look_ok(src.pages[1].Annots[0]) is True  # the copy drops it


# -- 3. Adobe style looks --------------------------------------------------------------------------------------------
def test_zapfdingbats_check_is_rebuilt_and_kept():
    r = pikepdf.open(io.BytesIO(outcome("adobe_check")))
    (a,) = list(r.pages[1].Annots)
    st = a.AP.N.Off
    assert b"(4) Tj" in st.read_bytes() and b"/ZaDb 12 Tf" in st.read_bytes()
    assert str(st.Resources.Font.ZaDb.BaseFont) == "/ZapfDingbats"


def test_bmc_look_is_kept():
    r = pikepdf.open(io.BytesIO(outcome("adobe_bmc")))
    (a,) = list(r.pages[1].Annots)
    assert b"/Tx BMC" in a.AP.N.Off.read_bytes() and b"EMC" in a.AP.N.Off.read_bytes()


def test_choice_state_names_are_kept_free_text_is_not():
    r = pikepdf.open(io.BytesIO(outcome("choice1")))
    (a,) = list(r.pages[1].Annots)
    assert "/Choice1" in a.AP.N
    r = pikepdf.open(io.BytesIO(outcome("freetext_state")))
    assert all("/AP" not in x for x in r.pages[1].Annots)


# -- 2. whitelist on shared nodes -------------------------------------------------------------------------------------
def S():
    return String(M)


LEAK_KEYS = [("/DA", S), ("/Subj", S), ("/Name", lambda: Name("/" + M)), ("/TU", S), ("/TM", S), ("/DS", S),
             ("/RV", S), ("/Contents", S), ("/NM", S), ("/Cap", S), ("/State", S), ("/CreationDate", S), ("/TI", S),
             ("/I", lambda: Array([S()])), ("/Opt", lambda: Array([S()])), ("/DV", S), ("/V", S),
             ("/MaxLen", S), ("/Q", S), ("/Border", lambda: Array([S()])),
             ("/BS", lambda: Dictionary(S=Name("/" + M), W=2)), ("/H", lambda: Name("/" + M)),
             ("/DA#font", lambda: String("/" + M + " 12 Tf 0 g")), ("/Type", lambda: Name("/" + M)),
             ("/Subtype", lambda: Name("/" + M)), ("/FT", lambda: Name("/" + M)),
             ("/Rect", lambda: Array([0, 0, 1, S()])), ("/F", S), ("/Ff", S),
             ("/AA", lambda: Dictionary(U=Dictionary(S=Name.JavaScript, JS=String(M)))),
             ("/A", lambda: Dictionary(S=Name.JavaScript, JS=String(M))),
             ("/Popup", lambda: Dictionary(Contents=String(M))), ("/IRT", lambda: Dictionary(Contents=String(M))),
             ("/StructParent", S), ("/OC", lambda: Dictionary(Name=String(M)))]


@pytest.mark.parametrize("target", ["kid", "parent"])
@pytest.mark.parametrize("key,make", LEAK_KEYS, ids=[k for k, _ in LEAK_KEYS])
def test_shared_nodes_keep_only_whitelisted_typed_keys(target, key, make):
    out = outcome("node_attr", target=target, key=key.split("#")[0], val=make())
    if out is not None:
        assert hits_everywhere(out) == []


def test_non_whitelisted_keys_are_removed_from_shared_nodes():
    out = outcome("node_attr", target="kid", key="/Subj", val=String("harmless"))
    r = pikepdf.open(io.BytesIO(out))
    (a,) = list(r.pages[1].Annots)
    assert "/Subj" not in a and "/Parent" in a and "/Rect" in a and str(a.Subtype) == "/Widget"


def test_harmless_typed_keys_survive_on_shared_nodes():
    pdf = pikepdf.open(io.BytesIO(build_look("node_attr", target="kid", key="/Q", val=1)))
    kid = pdf.pages[1].Annots[0]
    kid.DA = String("/Helv 12 Tf 0 g")
    kid.MaxLen = 5
    kid.Border = Array([0, 0, 1])
    kid.BS = Dictionary(W=1, S=Name.S)
    kid.H = Name.I
    b = io.BytesIO()
    pdf.save(b)
    r = pikepdf.open(io.BytesIO(redact_bytes(b.getvalue())))
    (a,) = list(r.pages[1].Annots)
    assert str(a.DA) == "/Helv 12 Tf 0 g" and a.Q == 1 and a.MaxLen == 5 and list(a.Border) == [0, 0, 1]
    assert str(a.BS.S) == "/S" and str(a.H) == "/I"


def test_proof_refuses_a_shared_node_with_a_non_whitelisted_key():
    for key, val in (("/Subj", String("x")), ("/DA", String(M)), ("/Q", String(M)), ("/H", Name("/" + M))):
        src = pikepdf.open(io.BytesIO(build_look("node_attr", target="kid", key=key, val=val)))
        kid = src.pages[1].Annots[0]
        for k in rc.VALUE_KEYS + ("/AP",):
            if k in kid:
                del kid[k]
        with pytest.raises(RedactionError) as e:
            rc._prove_fields(src, [0], {kid.objgen: (kid, kid)})
        assert M not in str(e.value)
