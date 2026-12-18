# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit round 12b: a radio / check box node that shares a burned widget keeps its look only if the look is
provably a symbol (path drawing only, short state names, one-character caption). Anything else loses /AP /MK /AS,
whatever type the field declares, and the independent proof refuses a result that still carries it."""

import io

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name, Stream, String

from core.redaction import RedactionError
from formats import redact_copy as rc
from formats.redact_pdf import redact_pdf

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
