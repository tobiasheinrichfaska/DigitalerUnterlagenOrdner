# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit round 5 (2026-12-18).

F1: only form XObjects / tiling patterns are tokenised as content streams; an image never is, so an
    untouched page with a picture is copied, not rasterised.
F2: an OCG that only a burned page uses and that a kept page's OCMD merely lists keeps neither /Name nor
    /Usage (a nameless stand-in with the same state takes its place).
F3: a resource chain nested deeper than the copier follows is refused, never silently dropped.
F4: an ICC profile that is also an output intent survives when a kept page uses it via /Group, an
    appearance stream or its resources (no ``[/ICCBased null]``).
F5: /OC of an annotation of a kept page is carried over together with its group.
Fuzz: the BI/ID/EI scanner never throws anything but ``Unparseable``; names in the data block never count."""

import io
import random
import zlib

import pikepdf
import pypdfium2 as pdfium
import pytest
from pikepdf import Array, Dictionary, Name, Stream, String

from core.redaction import RedactionError
from formats import redact_content as rcont
from formats import redact_copy as rc
from formats.redact_pdf import _assemble, redact_pdf
from tests.redact_support import leaks

TOP = [(0, 0.0, 0.0, 1.0, 0.3)]
KEEP = "KEEPTEXT-5Q"


def _save(pdf):
    b = io.BytesIO()
    pdf.save(b)
    return b.getvalue()


def _font(pdf):
    return pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))


def _pdf(n=2):
    pdf = pikepdf.Pdf.new()
    for _ in range(n):
        pdf.add_blank_page(page_size=(612, 792))
    return pdf


def _rand_image(pdf, kind, size=120):
    rnd = random.Random(7)
    raw = bytes(rnd.randrange(256) for _ in range(size * size * 3))
    if kind == "jpeg":
        from PIL import Image
        buf = io.BytesIO()
        Image.frombytes("RGB", (size, size), raw).save(buf, "JPEG")
        st = Stream(pdf, buf.getvalue())
        st.Filter = Name.DCTDecode
    else:
        st = Stream(pdf, zlib.compress(raw))
        st.Filter = Name.FlateDecode
    st.Type, st.Subtype = Name.XObject, Name.Image
    st.Width = st.Height = size
    st.ColorSpace, st.BitsPerComponent = Name.DeviceRGB, 8
    return pdf.make_indirect(st)


def _text_of(data, page):
    return pdfium.PdfDocument(data)[page].get_textpage().get_text_range()


# --- F1 ---------------------------------------------------------------------------------------------

def _image_doc(kind, both=True):
    pdf = _pdf()
    f, im = _font(pdf), _rand_image(pdf, kind)
    for i, p in enumerate(pdf.pages):
        p.obj.Resources = Dictionary(Font=Dictionary(F1=f), XObject=Dictionary(Im=im))
        txt = "SECRET-5Z" if i == 0 else KEEP
        p.obj.Contents = pdf.make_stream(
            f"q 300 0 0 300 50 300 cm /Im Do Q BT /F1 24 Tf 72 740 Td ({txt}) Tj ET".encode())
    return _save(pdf), im.objgen


@pytest.mark.parametrize("kind", ["jpeg", "flate"])
def test_untouched_page_with_an_image_is_copied_not_rasterised(kind):
    data, _ = _image_doc(kind)
    out, n, burned = _assemble(data, TOP, False)
    assert list(burned) == [0]                       # only the touched page is burned
    assert KEEP in _text_of(out, 1)                  # text of the kept page is still text
    assert len(out) < 3 * len(data) + 60_000         # not a full-page raster of page 2
    with pikepdf.open(io.BytesIO(out)) as p:
        im = p.pages[1].obj.Resources.XObject.Im
        assert im.Subtype == Name.Image and int(im.Width) == 120
    with pikepdf.open(io.BytesIO(data)) as p:
        orig = p.pages[1].obj.Resources.XObject.Im.read_raw_bytes()
    assert orig in out                               # the original image bytes, not a re-encoding


def test_inherit_usage_never_tokenises_an_image_or_other_non_content_stream():
    pdf = _pdf(1)
    im = _rand_image(pdf, "jpeg")
    shading = pdf.make_stream(b"\x00\x01\x02")
    shading.ShadingType = 4
    out = rc._inherit_usage("/XObject", im)
    assert all(not v for v in out.values())
    assert all(not v for v in rc._inherit_usage("/Pattern", shading).values())
    assert all(not v for v in rc._inherit_usage("/Shading", shading).values())


def test_form_without_own_resources_is_still_tokenised():
    pdf = _pdf(1)
    form = Stream(pdf, b"/Fx 12 Tf /Im7 Do")
    form.Type, form.Subtype, form.BBox = Name.XObject, Name.Form, Array([0, 0, 10, 10])
    assert rc._inherit_usage("/XObject", form)["/Font"] == {"/Fx"}
    assert rc._inherit_usage("/XObject", form)["/XObject"] == {"/Im7"}
    pat = Stream(pdf, b"/Fy 12 Tf")
    pat.PatternType = 1
    assert rc._inherit_usage("/Pattern", pat)["/Font"] == {"/Fy"}


def test_two_page_document_with_picture_on_the_kept_page():
    pdf = _pdf()
    f, im = _font(pdf), _rand_image(pdf, "flate")
    pdf.pages[0].obj.Resources = Dictionary(Font=Dictionary(F1=f))
    pdf.pages[0].obj.Contents = pdf.make_stream(b"BT /F1 24 Tf 72 740 Td (SECRET-5Z) Tj ET")
    pdf.pages[1].obj.Resources = Dictionary(Font=Dictionary(F1=f), XObject=Dictionary(Im=im))
    pdf.pages[1].obj.Contents = pdf.make_stream(
        f"q 200 0 0 200 50 300 cm /Im Do Q BT /F1 24 Tf 72 740 Td ({KEEP}) Tj ET".encode())
    out, _, burned = _assemble(_save(pdf), TOP, False)
    assert list(burned) == [0] and KEEP in _text_of(out, 1)
    assert not any(leaks(out, ["SECRET-5Z"]).values())


@pytest.mark.parametrize("variant", ["plain", "form_image", "pattern", "type3", "smask", "annot_ap"])
def test_no_clean_kept_page_is_rasterised_without_reason(variant):
    """Share of rasterised KEPT pages must be 0 for clean fixtures."""
    pdf = _pdf(3)
    f, im = _font(pdf), _rand_image(pdf, "flate", 40)
    for i, p in enumerate(pdf.pages):
        res = Dictionary(Font=Dictionary(F1=f))
        body = f"BT /F1 20 Tf 72 740 Td ({'SECRET-5Z' if i == 0 else KEEP}) Tj ET "
        if i:
            if variant == "form_image":
                fm = Stream(pdf, b"q 50 0 0 50 0 0 cm /Im Do Q")
                fm.Type, fm.Subtype, fm.BBox = Name.XObject, Name.Form, Array([0, 0, 50, 50])
                fm.Resources = Dictionary(XObject=Dictionary(Im=im))
                res.XObject = Dictionary(Fm=pdf.make_indirect(fm))
                body += "/Fm Do"
            elif variant == "pattern":
                pt = Stream(pdf, b"0 0 5 5 re f")
                pt.PatternType, pt.PaintType, pt.TilingType = 1, 1, 1
                pt.BBox, pt.XStep, pt.YStep, pt.Resources = Array([0, 0, 5, 5]), 5, 5, Dictionary()
                res.Pattern = Dictionary(P1=pdf.make_indirect(pt))
                body += "/Pattern cs /P1 scn 100 100 100 100 re f"
            elif variant == "type3":
                gp = Stream(pdf, b"500 0 d0 0 0 400 400 re f")
                t3 = Dictionary(Type=Name.Font, Subtype=Name.Type3, FontBBox=Array([0, 0, 500, 500]),
                                FontMatrix=Array([0.001, 0, 0, 0.001, 0, 0]),
                                CharProcs=Dictionary(a=pdf.make_indirect(gp)), FirstChar=97, LastChar=97,
                                Widths=Array([500]), Encoding=Dictionary(Type=Name.Encoding,
                                                                          Differences=Array([97, Name.a])))
                res.Font.T3 = pdf.make_indirect(t3)
                body += "BT /T3 20 Tf 72 600 Td (a) Tj ET"
            elif variant == "smask":
                grp = Stream(pdf, b"0.5 g 0 0 50 50 re f")
                grp.Type, grp.Subtype, grp.BBox = Name.XObject, Name.Form, Array([0, 0, 50, 50])
                grp.Group = Dictionary(S=Name.Transparency, CS=Name.DeviceGray)
                gs = Dictionary(Type=Name.ExtGState, SMask=Dictionary(Type=Name.Mask, S=Name.Luminosity,
                                                                      G=pdf.make_indirect(grp)))
                res.ExtGState = Dictionary(G1=pdf.make_indirect(gs))
                body += "/G1 gs 0 0 50 50 re f"
            elif variant == "annot_ap":
                ap = Stream(pdf, b"1 0 0 rg 0 0 50 50 re f")
                ap.Type, ap.Subtype, ap.BBox = Name.XObject, Name.Form, Array([0, 0, 50, 50])
                an = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Stamp, Rect=Array([10, 10, 60, 60]),
                                                  F=4, AP=Dictionary(N=pdf.make_indirect(ap))))
                p.obj.Annots = Array([an])
        p.obj.Resources = res
        p.obj.Contents = pdf.make_stream(body.encode())
    out, _, burned = _assemble(_save(pdf), TOP, False)
    assert list(burned) == [0]
    for pg in (1, 2):
        assert KEEP in _text_of(out, pg)


def test_image_xobject_of_the_burned_page_in_a_shared_resource_dictionary_is_not_tokenised_either():
    """A kept page that merely sits next to an image-heavy burned page copies fine."""
    data, _ = _image_doc("jpeg")
    out = redact_pdf(data, TOP)
    assert KEEP in _text_of(out, 1)


# --- F2 ---------------------------------------------------------------------------------------------

def _layer_doc(state_off=()):
    S = "LAYERSECRET-55"
    pdf = _pdf()
    f = _font(pdf)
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
    return _save(pdf), S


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


def test_prove_refuses_a_copied_ocg_that_only_a_burned_page_uses_directly(monkeypatch):
    """The walker is switched back to the identity clone of every listed OCG: ``prove`` must still refuse."""
    data, _ = _layer_doc()
    monkeypatch.setattr(rc.Walker, "_ocg", lambda self, obj, force=False: self._typed("ocg", obj, force=True))
    with pytest.raises(RedactionError, match="Ebene"):
        redact_pdf(data, TOP)


# --- F3 ---------------------------------------------------------------------------------------------

def _nested(depth):
    pdf = _pdf()
    f = _font(pdf)
    inner = Stream(pdf, b"BT /F1 24 Tf 10 10 Td (DEEPLEAF) Tj ET")
    inner.Type, inner.Subtype, inner.BBox = Name.XObject, Name.Form, Array([0, 0, 300, 50])
    inner.Resources = Dictionary(Font=Dictionary(F1=f))
    cur = pdf.make_indirect(inner)
    for _ in range(depth):
        s = Stream(pdf, b"/X Do")
        s.Type, s.Subtype, s.BBox = Name.XObject, Name.Form, Array([0, 0, 300, 50])
        s.Resources = Dictionary(XObject=Dictionary(X=cur))
        cur = pdf.make_indirect(s)
    for p in pdf.pages:
        p.obj.Resources = Dictionary(XObject=Dictionary(X=cur))
        p.obj.Contents = pdf.make_stream(b"/X Do")
    return _save(pdf)


@pytest.mark.parametrize("depth", [3, 12, 20, 30])
def test_deeply_nested_forms_survive_on_the_kept_page(depth):
    out = redact_pdf(_nested(depth), [(0, 0.0, 0.0, 1.0, 0.05)])
    assert "DEEPLEAF" in _text_of(out, 1)


def test_nesting_beyond_the_limit_is_refused_not_silently_dropped():
    try:
        out = redact_pdf(_nested(200), [(0, 0.0, 0.0, 1.0, 0.05)])
    except RedactionError:
        return
    assert "DEEPLEAF" in _text_of(out, 1)         # either refused or kept - never an empty page


# --- F4 ---------------------------------------------------------------------------------------------

def _icc_doc():
    pdf = _pdf()
    icc0 = Stream(pdf, b"\x00" * 128)
    icc0.N, icc0.Alternate = 3, Name.DeviceRGB
    icc0 = pdf.make_indirect(icc0)
    icc = Stream(pdf, b"\x01" * 128)
    icc.N = 3
    icc = pdf.make_indirect(icc)
    pdf.Root.OutputIntents = Array([pdf.make_indirect(Dictionary(
        Type=Name.OutputIntent, S=Name.GTS_PDFA1, OutputConditionIdentifier=String("x"), DestOutputProfile=icc))])
    for p in pdf.pages:
        p.obj.Contents = pdf.make_stream(b"q /CS0 cs 1 0 0 sc 50 400 200 200 re f Q")
        p.obj.Resources = Dictionary(ColorSpace=Dictionary(CS0=Array([Name.ICCBased, icc0])))
        p.obj.Group = Dictionary(S=Name.Transparency, CS=Array([Name.ICCBased, icc]), I=True)
    ap = Stream(pdf, b"/CS1 cs 0 0 1 sc 0 0 100 100 re f")
    ap.Type, ap.Subtype, ap.BBox = Name.XObject, Name.Form, Array([0, 0, 100, 100])
    ap.Resources = Dictionary(ColorSpace=Dictionary(CS1=Array([Name.ICCBased, icc])))
    an = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Stamp, Rect=Array([300, 100, 400, 200]),
                                      F=4, AP=Dictionary(N=pdf.make_indirect(ap))))
    pdf.pages[1].obj.Annots = Array([an])
    return _save(pdf)


def _icc_arrays(obj, seen=None, found=None):
    seen = set() if seen is None else seen
    found = [] if found is None else found
    if isinstance(obj, (Dictionary, Stream)):
        if obj.is_indirect:
            if obj.objgen in seen:
                return found
            seen.add(obj.objgen)
        for k in obj.keys():
            if k in ("/Parent", "/P"):
                continue
            _icc_arrays(obj[k], seen, found)
    elif isinstance(obj, Array):
        if len(obj) == 2 and isinstance(obj[0], Name) and obj[0] == Name.ICCBased:
            found.append(obj[1])
        for e in obj:
            _icc_arrays(e, seen, found)
    return found


def test_icc_profile_shared_with_an_output_intent_survives_group_ap_and_resources():
    out = redact_pdf(_icc_doc(), TOP)
    with pikepdf.open(io.BytesIO(out)) as p:
        found = _icc_arrays(p.pages[1].obj)
        assert len(found) == 3
        assert all(isinstance(x, Stream) and int(x.N) == 3 for x in found)


def test_a_colour_space_array_that_would_lose_its_profile_is_refused_not_nulled():
    pdf = _pdf(1)
    cut_icc = Stream(pdf, b"\x00" * 16)
    cut_icc.N = 3
    cut_icc = pdf.make_indirect(cut_icc)
    w = rc.Walker(pikepdf.new(), frozenset({cut_icc.objgen}), {})
    with pytest.raises(RedactionError):
        w.clone("cs", Array([Name.ICCBased, cut_icc]))


# --- F5 ---------------------------------------------------------------------------------------------

def _annot_oc_doc(hidden=True):
    pdf = _pdf()
    f = _font(pdf)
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
    return _save(pdf)


def test_annotation_on_a_hidden_layer_stays_hidden_on_an_untouched_page():
    out = redact_pdf(_annot_oc_doc(), TOP)
    with pikepdf.open(io.BytesIO(out)) as p:
        an = p.pages[1].obj.Annots[0]
        assert "/OC" in an and an.OC.Type == Name.OCG
        assert an.OC.objgen in {g.objgen for g in p.Root.OCProperties.D.OFF}


def test_annotation_oc_whitelist_entry_exists():
    assert rc.KINDS["node"].get("/OC") == "oc"


# --- Fuzz: inline images ------------------------------------------------------------------------------

_DECOYS = [b"EI", b"xEI", b"EIx", b" EI\x00", b" EI\xff\xfe", b"/Evil Do", b"/Evil gs", b"(", b")", b"<<", b">>", b"%",
           b"/Evil BDC", b"\nEI\x80", b"\tEI\x01 ", b"BI", b"ID", b"[", b"]", b"/F9 Tf"]


def _blob(rnd):
    parts = []
    for _ in range(rnd.randrange(0, 12)):
        parts.append(rnd.choice(_DECOYS) if rnd.random() < 0.6 else bytes(rnd.randrange(256) for _ in range(rnd.randrange(1, 9))))
    return b"".join(parts)


def _terminates_early(blob):
    """True if the scanner may end the image inside ``blob`` (a genuine ambiguity, not a bug)."""
    probe = b"ID " + blob + b" EI Q"
    first = rcont._find_ei(probe, 3)
    return first != len(probe) - 2


@pytest.mark.parametrize("seed", range(300))
def test_names_in_the_inline_image_data_block_never_count(seed):
    rnd = random.Random(seed)
    blob = _blob(rnd)
    if _terminates_early(blob):
        pytest.skip("data legitimately contains a terminator")
    stream = b"q BI /W 1 /H 1 /BPC 8 /CS /G ID " + blob + b"\nEI Q /Real Do /F1 12 Tf"
    got = rcont.used_resources(stream)
    assert got["/XObject"] == {"/Real"}
    assert got["/Font"] == {"/F1"}
    assert all(not got[c] for c in ("/ExtGState", "/Properties", "/Shading", "/Pattern"))


@pytest.mark.parametrize("seed", range(300))
def test_random_content_with_inline_images_never_raises_anything_but_unparseable(seed):
    rnd = random.Random(1000 + seed)
    toks = [b"BI", b"ID", b"EI", b"/W 4", b"/CS /G", b"q", b"Q", b"(str)", b"(un", b"<41>", b"<<", b">>", b"[", b"]",
            b"%c\n", b"/N Do", b"/F Tf", b"12", b"\x00\xff", b"BDC", b"/OC", b"cs", b"sc", b"{", b"}"]
    data = b" ".join(rnd.choice(toks) if rnd.random() < 0.8 else _blob(rnd) for _ in range(rnd.randrange(1, 40)))
    try:
        out = rcont.used_resources(data)
    except rcont.Unparseable:
        return
    assert set(out) == set(rcont.CATS)


def test_unparseable_inline_image_of_a_kept_page_rasterises_it():
    pdf = _pdf()
    f = _font(pdf)
    for p in pdf.pages:
        p.obj.Resources = Dictionary(Font=Dictionary(F1=f))
    pdf.pages[0].obj.Contents = pdf.make_stream(b"BT /F1 20 Tf 72 700 Td (SECRET-5Z) Tj ET")
    pdf.pages[1].obj.Contents = pdf.make_stream(b"BT /F1 20 Tf 72 700 Td (x) Tj ET BI /W 1 /H 1 /BPC 8 /CS /G ID \x00 no end")
    out, _, burned = _assemble(_save(pdf), TOP, False)
    assert list(burned) == [0, 1]
    assert not any(leaks(out, ["SECRET-5Z"]).values())
