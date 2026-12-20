# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit round 12c: a kept symbol look is REBUILT from parsed path operations (nothing foreign survives: no
comments, strings, stream-dict extras); kept field nodes that share a burned widget keep only whitelisted keys with
typed values; Adobe-style ZapfDingbats / marked-content looks survive when they are provably one fixed glyph."""

import io

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name, Stream, String

from core.redaction import RedactionError
from formats import redact_copy as rc
from formats.redact_pdf import redact_pdf

M = "SECRETMARK"
PATH = b"0 g 0 0 10 10 re f"


def _form(pdf, body, res=None, **kw):
    s = Stream(pdf, body)
    s.Type, s.Subtype, s.BBox = Name.XObject, Name.Form, Array([0, 0, 10, 10])
    s.Resources = res if res is not None else Dictionary(
        Font=Dictionary(F1=pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))))
    for k, v in kw.items():
        s["/" + k] = v
    return pdf.make_indirect(s)


def build(variant, flags=1 << 15, target=None, key=None, val=None):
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
    if variant == "comment":
        k1.AP.N.Off = _form(pdf, b"0 g % " + M.encode() + b"\n0 0 10 10 re f")
    if variant == "stringoperand":
        k1.AP.N.Off = _form(pdf, b"(" + M.encode() + b") q Q 0 0 10 10 re f")
    if variant == "hexstring":
        k1.AP.N.Off = _form(pdf, b"<" + M.encode().hex().encode() + b"> q Q 0 0 10 10 re f")
    if variant == "nameoperand":
        k1.AP.N.Off = _form(pdf, b"/" + M.encode() + b" 1 w 0 0 10 10 re f")
    if variant == "dofname":
        inner = _form(pdf, PATH)
        k1.AP.N.Off = _form(pdf, b"/" + M.encode() + b" Do", Dictionary(XObject=Dictionary(**{M: inner})))
    if variant == "formname":
        k1.AP.N.Off = _form(pdf, PATH, Name=String(M))
    if variant == "formmatrix_str":
        k1.AP.N.Off = _form(pdf, PATH, Matrix=Array([1, 0, 0, 1, 0, String(M)]))
    if variant == "form_extra_key":
        k1.AP.N.Off = _form(pdf, PATH, PieceInfo=Dictionary(X=String(M)), Metadata=Stream(pdf, M.encode()))
    if variant == "form_resources_string":
        k1.AP.N.Off = _form(pdf, PATH, Dictionary(Properties=Dictionary(X=Dictionary(Title=String(M)))))
    if variant == "adobe_check":
        k1.AP.N.Off = _form(pdf, b"q 0 0 1 rg BT /ZaDb 12 Tf 0 g 1 2 Td (4) Tj ET Q")
    if variant == "adobe_bmc":
        k1.AP.N.Off = _form(pdf, b"/Tx BMC q 0 g 1 1 8 8 re f Q EMC")
    if variant == "zadb_marker":
        k1.AP.N.Off = _form(pdf, b"BT /ZaDb 12 Tf 0 0 Td (" + M.encode() + b") Tj ET")
    if variant == "zadb_other_font":
        k1.AP.N.Off = _form(pdf, b"BT /F1 12 Tf 0 0 Td (4) Tj ET")
    if variant == "zadb_escape":
        k1.AP.N.Off = _form(pdf, b"BT /ZaDb 12 Tf 0 0 Td (\\064) Tj ET")
    if variant == "bmc_marker":
        k1.AP.N.Off = _form(pdf, b"/" + M.encode() + b" BMC EMC")
    if variant == "bmc_props":
        k1.AP.N.Off = _form(pdf, b"/Span <</ActualText (" + M.encode() + b")>> BDC EMC")
    if variant == "choice1":
        k1.AP.N["/Choice1"] = _form(pdf, PATH)
    if variant == "freetext_state":
        k1.AP.N["/Hello"] = _form(pdf, PATH)
    if variant == "nested_do_path":
        inner = _form(pdf, PATH)
        k1.AP.N.Off = _form(pdf, b"q /X Do Q", Dictionary(XObject=Dictionary(X=inner)))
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
            if M in repr(dict(o.items())):
                found.append("streamdict")
        elif M in repr(o):
            found.append("object")
    return found


def run(data):
    return redact_pdf(data, [(0, 0, 0, 1, 1)], False, ())


def outcome(variant, **kw):
    try:
        return run(build(variant, **kw))
    except RedactionError as e:
        assert M not in str(e)
        return None


# -- 1. the look is rebuilt, nothing foreign survives --------------------------------------------------------------
LEAKY = ["comment", "stringoperand", "hexstring", "nameoperand", "dofname", "formname", "formmatrix_str",
         "form_extra_key", "form_resources_string", "zadb_marker", "zadb_escape", "bmc_marker", "bmc_props"]


@pytest.mark.parametrize("variant", LEAKY)
@pytest.mark.parametrize("flags", [1 << 15, 0])
def test_marker_never_reaches_the_output(variant, flags):
    out = outcome(variant, flags=flags)
    if out is not None:
        assert hits(out) == []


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
    src = pikepdf.open(io.BytesIO(build("comment")))
    assert rc.symbol_look_ok(src.pages[1].Annots[0], strict=True) is False
    src = pikepdf.open(io.BytesIO(build("formname")))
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
        assert hits(out) == []


def test_non_whitelisted_keys_are_removed_from_shared_nodes():
    out = outcome("node_attr", target="kid", key="/Subj", val=String("harmless"))
    r = pikepdf.open(io.BytesIO(out))
    (a,) = list(r.pages[1].Annots)
    assert "/Subj" not in a and "/Parent" in a and "/Rect" in a and str(a.Subtype) == "/Widget"


def test_harmless_typed_keys_survive_on_shared_nodes():
    pdf = pikepdf.open(io.BytesIO(build("node_attr", target="kid", key="/Q", val=1)))
    kid = pdf.pages[1].Annots[0]
    kid.DA = String("/Helv 12 Tf 0 g")
    kid.MaxLen = 5
    kid.Border = Array([0, 0, 1])
    kid.BS = Dictionary(W=1, S=Name.S)
    kid.H = Name.I
    b = io.BytesIO()
    pdf.save(b)
    r = pikepdf.open(io.BytesIO(run(b.getvalue())))
    (a,) = list(r.pages[1].Annots)
    assert str(a.DA) == "/Helv 12 Tf 0 g" and a.Q == 1 and a.MaxLen == 5 and list(a.Border) == [0, 0, 1]
    assert str(a.BS.S) == "/S" and str(a.H) == "/I"


def test_proof_refuses_a_shared_node_with_a_non_whitelisted_key():
    for key, val in (("/Subj", String("x")), ("/DA", String(M)), ("/Q", String(M)), ("/H", Name("/" + M))):
        src = pikepdf.open(io.BytesIO(build("node_attr", target="kid", key=key, val=val)))
        kid = src.pages[1].Annots[0]
        for k in rc.VALUE_KEYS + ("/AP",):
            if k in kid:
                del kid[k]
        with pytest.raises(RedactionError) as e:
            rc._prove_fields(src, [0], {kid.objgen: (kid, kid)})
        assert M not in str(e.value)
