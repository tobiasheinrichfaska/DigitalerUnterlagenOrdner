# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Resources of the kept pages (fonts, images, forms, colour spaces): a kept page carries exactly what its own content
uses. Nothing of a burned page travels along - not through shared or inherited /Resources, unknown keys, a name that
only occurs in a string or comment - and nothing the page needs is lost or nulled. The proof checks it independently."""
import base64
import io
import random
import zlib

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name, Stream, String
from PIL import ImageChops

from core.redaction import RedactionError
from formats import redact_content as rcont, redact_copy as rc
from formats.redact_pdf import _assemble, redact_pdf
from helpers import pdfium_page_texts
from redact_pdf_parts import (
    all_stream_bytes, assert_clean, BAR, blank_pages, BOX, build_annots, build_shared, ENGINE, helvetica,
    out_secrets, PAGE_1, random_image, redact, redact_corner, redact_top, render_page, S_TEXT, save_pdf, secret_image, SECRET_PX,
    text_form, three_pages, TITLE_SECRET, TOP, two_pages_with_text, World,
)
from redact_support import leaks, pdfium_text


# --- structural audit 2026-12-18
def _xobjects(out, page):
    with pikepdf.open(io.BytesIO(out)) as pdf:
        res = pdf.pages[page].obj.get("/Resources")
        xo = res.get("/XObject") if res is not None else None
        return sorted(xo.keys()) if xo is not None else []


# --- leak 1: shared / inherited resources ------------------------------------------------------
@pytest.mark.parametrize("mode", ["inherited", "shared_indirect", "direct_each"])
def test_unused_shared_resources_do_not_travel_to_unaffected_pages(mode):
    src = build_shared(mode)
    assert S_TEXT in pdfium_text(src) and any(b == SECRET_PX for b in all_stream_bytes(src))
    out = ENGINE.redact(src, BOX, False, ())  # NO markers: the normal UI path
    assert_clean(out)
    assert _xobjects(out, 1) == ["/FmShared"]
    assert _xobjects(out, 2) == []
    t = pdfium_text(out)
    assert "KEEP-PAGE-ONE" in t and "KEEP-SHARED-FORM" in t and "KEEP-PAGE-TWO" in t


def test_form_without_own_resources_keeps_the_page_fonts():
    pdf = pikepdf.new()
    font = helvetica(pdf)
    nores = text_form(pdf, "NORES-TEXT", font, own_resources=False)
    res = Dictionary(Font=Dictionary(F1=font), XObject=Dictionary(FmNoRes=nores, ImSecret=secret_image(pdf)))
    for text in ("BT /F1 12 Tf 50 500 Td (burned) Tj ET /ImSecret Do", "/FmNoRes Do"):
        pdf.pages.append(pikepdf.Page(Dictionary(
            Type=Name.Page, MediaBox=[0, 0, 612, 792], Contents=pdf.make_stream(text.encode()), Resources=res)))
    out = ENGINE.redact(save_pdf(pdf), BOX, False, ())
    assert "NORES-TEXT" in pdfium_text(out)
    assert _xobjects(out, 1) == ["/FmNoRes"]
    assert_clean(out, [])


def test_inherited_page_geometry_is_flattened_onto_kept_pages():
    pdf = pikepdf.new()
    font = helvetica(pdf)
    for i in range(2):
        pdf.pages.append(pikepdf.Page(Dictionary(
            Type=Name.Page, Contents=pdf.make_stream(b"BT /F1 12 Tf 50 100 Td (T) Tj ET"),
            Resources=Dictionary(Font=Dictionary(F1=font)))))
    pdf.Root.Pages.MediaBox = [0, 0, 300, 400]
    pdf.Root.Pages.Rotate = 90
    out = ENGINE.redact(save_pdf(pdf), BOX, False, ())
    with pikepdf.open(io.BytesIO(out)) as o:
        kept = o.pages[1].obj
        assert [float(v) for v in kept.MediaBox] == [0, 0, 300, 400] and int(kept.Rotate) == 90


def test_undecodable_unaffected_page_is_rasterised_instead_of_copied():
    """If the page cannot be analysed it is never copied unproven: it is rendered too."""
    pdf = pikepdf.new()
    font = helvetica(pdf)
    pdf.pages.append(pikepdf.Page(Dictionary(
        Type=Name.Page, MediaBox=[0, 0, 612, 792], Resources=Dictionary(Font=Dictionary(F1=font)),
        Contents=pdf.make_stream(b"BT /F1 12 Tf 50 500 Td (burned) Tj ET"))))
    bad = pdf.make_stream(b"this is not a zlib stream at all")
    bad.Filter = Name.FlateDecode
    pdf.pages.append(pikepdf.Page(Dictionary(
        Type=Name.Page, MediaBox=[0, 0, 612, 792], Resources=Dictionary(Font=Dictionary(F1=font)), Contents=bad)))
    out = ENGINE.redact(save_pdf(pdf), BOX, False, ())
    assert _xobjects(out, 1) == ["/Im0"]


# --- the output-level proof does not depend on the markers --------------------------------------
def test_object_proof_catches_a_copier_that_follows_a_back_reference(monkeypatch):
    from formats import redact_copy
    # a copier that clones every node it is pointed at, burned pages' annotations included
    monkeypatch.setattr(redact_copy.Walker, "_node_ref", lambda self, val: self._typed("node", val, force=True)
                        if isinstance(val, pikepdf.Dictionary) and val.is_indirect else None)
    with pytest.raises(RedactionError, match="Selbstprüfung"):
        ENGINE.redact(build_annots(), BOX, False, ())


def test_digest_proof_refuses_a_stream_that_only_a_burned_page_had():
    from formats import redact_copy
    from formats.redact_pdf import verify
    pdf = pikepdf.new()
    pdf.add_blank_page()
    pdf.pages[0].obj.Contents = pdf.make_stream(b"q Q")
    pdf.pages[0].obj.Resources = Dictionary()
    leaked = pdf.make_stream(b"THE-BURNED-ONLY-STREAM")
    pdf.Root.Extra = leaked
    data = save_pdf(pdf)
    digest = redact_copy.digests_of(b"THE-BURNED-ONLY-STREAM")
    with pytest.raises(RedactionError, match="Selbstprüfung"):
        verify(data, 1, (), (), redact_copy.Forbidden(set(digest), lambda: set()))
    verify(data, 1, (), (), redact_copy.Forbidden(set(digest), lambda: set(digest)))  # the kept pages have it too


# --- audit round 2
def test_unknown_keys_of_page_resources_and_resource_objects_are_dropped():
    w = World()
    p1 = w.page1
    p1.Foo, p1.AA, p1.B, p1.Thumb = w.widget, w.extra, Array([w.note]), w.img
    p1.Resources.Evil = w.extra
    p1.Resources.Font.F1 = w.pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica,
                                                          Evil=w.widget, Foo=w.form))
    out = redact(w.data())
    assert out_secrets(out) == set()
    with pikepdf.open(io.BytesIO(out)) as pdf:
        pg = pdf.pages[1].obj
        assert "/Foo" not in pg and "/AA" not in pg and "/Evil" not in pg.Resources
        assert "/Evil" not in pg.Resources.Font.F1 and str(pg.Resources.Font.F1.BaseFont) == "/Helvetica"


def test_a_form_xobject_with_an_unknown_key_to_a_burned_object_is_cleaned():
    w = World()
    shared = w.pdf.make_stream(b"0 0 5 5 re f")
    shared.Type, shared.Subtype, shared.BBox = Name.XObject, Name.Form, Array([0, 0, 9, 9])
    shared.Evil, shared.Foo = w.widget, w.extra
    w.page1.Resources.XObject = Dictionary(Fx=shared)
    w.page1.Contents = w.pdf.make_stream(b"/Fx Do")
    out = redact(w.data())
    assert out_secrets(out) == set()
    with pikepdf.open(io.BytesIO(out)) as pdf:
        fx = pdf.pages[1].obj.Resources.XObject.Fx
        assert "/Evil" not in fx and "/Foo" not in fx and fx.read_bytes() == b"0 0 5 5 re f"


# --- audit round 4
SEC = "SECRETIMG-A1"


def _page(pdf, content):
    d = Dictionary(Type=Name.Page, MediaBox=Array([0, 0, 612, 792]), Contents=pdf.make_stream(content.encode()))
    pdf.pages.append(pikepdf.Page(pdf.make_indirect(d)))


def _marked_image(pdf, marker):
    s = pdf.make_stream(zlib.compress((marker * 40).encode()[:400]))
    s.Filter = Name.FlateDecode
    s.Type, s.Subtype = Name.XObject, Name.Image
    s.Width, s.Height, s.BitsPerComponent, s.ColorSpace = 20, 20, 8, Name.DeviceGray
    return s


def _shared(kept_content, collide=False):
    """Page 0 (burned) draws the secret image; page 1 (kept) has ``kept_content``; one shared /Resources."""
    pdf = pikepdf.Pdf.new()
    f, im = helvetica(pdf), _marked_image(pdf, SEC)
    if collide:
        shared = Dictionary(Font=Dictionary(X1=f), XObject=Dictionary(X1=im))
        _page(pdf, "q 100 0 0 100 50 600 cm /X1 Do Q")
    else:
        shared = Dictionary(Font=Dictionary(F1=f), XObject=Dictionary(Im0=im))
        _page(pdf, "q 100 0 0 100 50 600 cm /Im0 Do Q BT /F1 20 Tf 72 500 Td (BURNED) Tj ET")
    _page(pdf, kept_content)
    for pg in pdf.pages:
        if "/Resources" in pg.obj:
            del pg.obj["/Resources"]
    pdf.Root.Pages["/Resources"] = shared
    return save_pdf(pdf)


# --- F1: end to end (proofs from .tmp/audit4/a1.py) -----------------------------------------------
@pytest.mark.parametrize("kept", [
    "BT /F1 12 Tf 72 700 Td (path /Im0 here) Tj ET",
    "% /Im0\nBT /F1 12 Tf 72 700 Td (hi) Tj ET",
    "BT /F1 12 Tf 72 700 Td (hi) Tj ET",
])
def test_image_of_a_burned_page_does_not_survive_a_name_hit_in_a_string_or_comment(kept):
    out = redact_top(_shared(kept))
    assert not any(leaks(out, [SEC]).values())
    with pikepdf.open(io.BytesIO(out)) as p:
        res = p.pages[1].obj.Resources
        assert "/XObject" not in res or "/Im0" not in res.XObject
        assert "/F1" in res.Font


def test_resource_of_another_category_with_the_same_name_is_not_taken_along():
    out = redact_top(_shared("BT /X1 12 Tf 72 700 Td (kept) Tj ET", collide=True))
    assert not any(leaks(out, [SEC]).values())
    with pikepdf.open(io.BytesIO(out)) as p:
        res = p.pages[1].obj.Resources
        assert "/XObject" not in res or "/X1" not in res.XObject


def test_unparseable_content_of_a_kept_page_is_rasterised_not_copied():
    out = redact_top(_shared("BT /F1 12 Tf (never closed Tj ET"))
    assert not any(leaks(out, [SEC]).values())
    with pikepdf.open(io.BytesIO(out)) as p:
        assert "/Font" not in p.pages[1].obj.Resources


def test_proof_catches_a_planner_that_follows_names(monkeypatch):
    """The planner is switched back to the name filter: the independent proof must still refuse."""
    def by_name(res, data):
        names = {n for n in rcont.all_names(data)}
        return {c: set(names) for c in rc.CATEGORIES}

    monkeypatch.setattr(rc, "_PLAN_USAGE", by_name)
    with pytest.raises(RedactionError):
        redact_top(_shared("BT /F1 12 Tf 72 700 Td (path /Im0 here) Tj ET"))


def test_used_image_of_a_kept_page_is_kept_when_both_pages_use_it():
    out = redact_top(_shared("q 50 0 0 50 50 400 cm /Im0 Do Q"))
    with pikepdf.open(io.BytesIO(out)) as p:
        assert "/Im0" in p.pages[1].obj.Resources.XObject


def test_shared_resources_are_rebuilt_not_copied_whole():
    out = redact_top(_shared("BT /F1 12 Tf 72 700 Td (hi) Tj ET"))
    with pikepdf.open(io.BytesIO(out)) as p:
        assert list(p.pages[1].obj.Resources.keys()) == ["/Font"] or "/XObject" not in p.pages[1].obj.Resources


@pytest.mark.parametrize("block", range(6))
def test_fuzz_names_in_strings_comments_and_other_categories_never_pull_resources_along(block):
    for seed in range(block * 10, (block + 1) * 10):
        rnd = random.Random(seed)
        decoys = [rnd.choice(["/Im0", "/F1", "/X1"]) for _ in range(3)]
        pieces = [f"({decoys[0]} {rnd.randint(1, 9)})", f"% {decoys[1]}\n", f"[ ({decoys[2]}) ]"]
        rnd.shuffle(pieces)
        body = "BT /F1 12 Tf 72 700 Td " + " ".join(p for p in pieces if p.startswith("(")) + " Tj ET\n"
        body += "".join(p for p in pieces if p.startswith("%"))
        body += " ".join(p for p in pieces if p.startswith("[")) + " TJ"
        out = redact_top(_shared(body, collide=bool(seed % 2)))
        assert not any(leaks(out, [SEC]).values()), f"seed {seed}: {body!r}"


# --- audit round 5
KEEP = "KEEPTEXT-5Q"


def _text_of(data, page):
    return pdfium_page_texts(data)[page]


# --- F1 ---------------------------------------------------------------------------------------------
def _image_doc(kind, both=True):
    pdf = two_pages_with_text()
    f, im = helvetica(pdf), random_image(pdf, kind)
    for i, p in enumerate(pdf.pages):
        p.obj.Resources = Dictionary(Font=Dictionary(F1=f), XObject=Dictionary(Im=im))
        txt = "SECRET-5Z" if i == 0 else KEEP
        p.obj.Contents = pdf.make_stream(
            f"q 300 0 0 300 50 300 cm /Im Do Q BT /F1 24 Tf 72 740 Td ({txt}) Tj ET".encode())
    return save_pdf(pdf), im.objgen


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


def test_form_without_own_resources_is_still_tokenised():
    pdf = two_pages_with_text(1)
    form = Stream(pdf, b"/Fx 12 Tf /Im7 Do")
    form.Type, form.Subtype, form.BBox = Name.XObject, Name.Form, Array([0, 0, 10, 10])
    assert rc._inherit_usage("/XObject", form)["/Font"] == {"/Fx"}
    assert rc._inherit_usage("/XObject", form)["/XObject"] == {"/Im7"}
    pat = Stream(pdf, b"/Fy 12 Tf")
    pat.PatternType = 1
    assert rc._inherit_usage("/Pattern", pat)["/Font"] == {"/Fy"}


def test_two_page_document_with_picture_on_the_kept_page():
    pdf = two_pages_with_text()
    f, im = helvetica(pdf), random_image(pdf, "flate")
    pdf.pages[0].obj.Resources = Dictionary(Font=Dictionary(F1=f))
    pdf.pages[0].obj.Contents = pdf.make_stream(b"BT /F1 24 Tf 72 740 Td (SECRET-5Z) Tj ET")
    pdf.pages[1].obj.Resources = Dictionary(Font=Dictionary(F1=f), XObject=Dictionary(Im=im))
    pdf.pages[1].obj.Contents = pdf.make_stream(
        f"q 200 0 0 200 50 300 cm /Im Do Q BT /F1 24 Tf 72 740 Td ({KEEP}) Tj ET".encode())
    out, _, burned = _assemble(save_pdf(pdf), TOP, False)
    assert list(burned) == [0] and KEEP in _text_of(out, 1)
    assert not any(leaks(out, ["SECRET-5Z"]).values())


@pytest.mark.parametrize("variant", ["plain", "form_image", "pattern", "type3", "smask", "annot_ap"])
def test_no_clean_kept_page_is_rasterised_without_reason(variant):
    """Share of rasterised KEPT pages must be 0 for clean fixtures."""
    pdf = two_pages_with_text(3)
    f, im = helvetica(pdf), random_image(pdf, "flate", 40)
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
    out, _, burned = _assemble(save_pdf(pdf), TOP, False)
    assert list(burned) == [0]
    for pg in (1, 2):
        assert KEEP in _text_of(out, pg)


def test_image_xobject_of_the_burned_page_in_a_shared_resource_dictionary_is_not_tokenised_either():
    """A kept page that merely sits next to an image-heavy burned page copies fine."""
    data, _ = _image_doc("jpeg")
    out = redact_pdf(data, TOP)
    assert KEEP in _text_of(out, 1)


# --- F3 ---------------------------------------------------------------------------------------------
def _nested(depth):
    pdf = two_pages_with_text()
    f = helvetica(pdf)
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
    return save_pdf(pdf)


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
    pdf = two_pages_with_text()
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
    return save_pdf(pdf)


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
    pdf = two_pages_with_text(1)
    cut_icc = Stream(pdf, b"\x00" * 16)
    cut_icc.N = 3
    cut_icc = pdf.make_indirect(cut_icc)
    w = rc.Walker(pikepdf.new(), frozenset({cut_icc.objgen}), {})
    with pytest.raises(RedactionError):
        w.clone("cs", Array([Name.ICCBased, cut_icc]))


def test_unparseable_inline_image_of_a_kept_page_rasterises_it():
    pdf = two_pages_with_text()
    f = helvetica(pdf)
    for p in pdf.pages:
        p.obj.Resources = Dictionary(Font=Dictionary(F1=f))
    pdf.pages[0].obj.Contents = pdf.make_stream(b"BT /F1 20 Tf 72 700 Td (SECRET-5Z) Tj ET")
    pdf.pages[1].obj.Contents = pdf.make_stream(b"BT /F1 20 Tf 72 700 Td (x) Tj ET BI /W 1 /H 1 /BPC 8 /CS /G ID \x00 no end")
    out, _, burned = _assemble(save_pdf(pdf), TOP, False)
    assert list(burned) == [0, 1]
    assert not any(leaks(out, ["SECRET-5Z"]).values())


# --- audit round 6
# --- F3 -----------------------------------------------------------------------------------------
def _shared_form_doc():
    pdf = three_pages()
    p0, p1, _p2 = [p.obj for p in pdf.pages]
    f = helvetica(pdf)
    img = Stream(pdf, bytes(range(256)) * 4 + TITLE_SECRET.encode() * 3)
    img.Type, img.Subtype, img.Width, img.Height = Name.XObject, Name.Image, 32, 32
    img.ColorSpace, img.BitsPerComponent = Name.DeviceGray, 8
    shared = pdf.make_indirect(Dictionary(Font=Dictionary(F1=f), XObject=Dictionary(ImSecret=img)))
    form = Stream(pdf, b"BT /F1 12 Tf 10 10 Td (kept form) Tj ET")
    form.Type, form.Subtype, form.BBox, form.Resources = Name.XObject, Name.Form, Array([0, 0, 200, 50]), shared
    p0.Resources = Dictionary(Font=Dictionary(F1=f), XObject=Dictionary(ImSecret=img))
    p0.Contents = pdf.make_stream(b"BT /F1 20 Tf 72 700 Td (page zero) Tj ET q 100 0 0 100 72 500 cm /ImSecret Do Q")
    p1.Resources = Dictionary(Font=Dictionary(F1=f), XObject=Dictionary(Fm=form))
    p1.Contents = pdf.make_stream(b"BT /F1 20 Tf 72 700 Td (page one) Tj ET /Fm Do")
    return save_pdf(pdf), img


def test_shared_form_resources_keep_only_what_the_form_uses():
    src, _ = _shared_form_doc()
    out = redact_pdf(src, BAR)
    assert leaks(out, [TITLE_SECRET]) == {}
    assert "kept form" in pdfium_page_texts(out)[1]


def test_the_proof_refuses_a_form_that_kept_all_its_resources(monkeypatch):
    src, _ = _shared_form_doc()
    whole = rc.Walker._k_resources

    def keep_everything(self, obj, owner=None):
        out = Dictionary()
        for cat, kind in rc.CATEGORIES.items():
            sub = obj.get(cat)
            if isinstance(sub, Dictionary):
                out[cat] = Dictionary({k: self.clone(kind, sub[k]) for k in sub.keys()})
        return out

    monkeypatch.setattr(rc.Walker, "_k_resources", keep_everything)
    with pytest.raises(RedactionError):
        redact_pdf(src, BAR)
    assert whole  # the product implementation is untouched outside the patch


def test_form_with_unparseable_content_and_shared_resources_rasterises_the_page():
    src, _ = _shared_form_doc()
    pdf = pikepdf.open(io.BytesIO(src))
    form = pdf.pages[1].obj.Resources.XObject.Fm
    form.write(b"BT /F1 12 Tf (unterminated string Tj ET")
    out = redact_pdf(save_pdf(pdf), BAR)
    assert leaks(out, [TITLE_SECRET]) == {}
    with pikepdf.open(io.BytesIO(out)) as o:
        assert "/Font" not in o.pages[1].obj.Resources  # burned like a page that cannot be analysed


# --- F6 -----------------------------------------------------------------------------------------
def _cs_doc():
    pdf = three_pages()
    p0, p1, _p2 = [p.obj for p in pdf.pages]
    f = helvetica(pdf)
    cal = pdf.make_indirect(Dictionary(WhitePoint=Array([.95, 1, 1.09]), Gamma=Array([2.2, 2.2, 2.2])))
    lab = pdf.make_indirect(Dictionary(WhitePoint=Array([.95, 1, 1.09]), Range=Array([-100, 100, -100, 100])))
    tint = pdf.make_indirect(Dictionary(FunctionType=2, Domain=Array([0, 1]), C0=Array([1, 1, 1]),
                                        C1=Array([0, .5, 0]), N=1))
    attrs = pdf.make_indirect(Dictionary(Subtype=Name.NChannel, Colorants=Dictionary()))
    devn = Array([Name.DeviceN, Array([Name.Spot1]), Name.DeviceRGB, tint, attrs])
    p0.Resources = Dictionary(Font=Dictionary(F1=f))
    p0.Contents = pdf.make_stream(f"BT /F1 20 Tf 72 700 Td ({TITLE_SECRET}) Tj ET".encode())
    p1.Resources = Dictionary(ColorSpace=Dictionary(CS2=Array([Name.CalRGB, cal]), CS4=Array([Name.Lab, lab]), CS3=devn))
    p1.Contents = pdf.make_stream(b"/CS2 cs 0.2 0.4 0.6 sc 100 400 80 80 re f /CS3 cs 0.7 sc 250 400 80 80 re f "
                                  b"/CS4 cs 50 20 -30 sc 400 400 80 80 re f")
    return save_pdf(pdf)


def test_indirect_colour_space_parameters_are_copied_never_nulled():
    src = _cs_doc()
    out = redact_pdf(src, BAR)
    assert ImageChops.difference(render_page(src, 1), render_page(out, 1)).getbbox() is None
    o = pikepdf.open(io.BytesIO(out))
    cs = o.pages[1].obj.Resources.ColorSpace
    assert cs.CS2[1] is not None and "/WhitePoint" in cs.CS2[1]
    assert "/WhitePoint" in cs.CS4[1]
    assert cs.CS3[4] is not None and cs.CS3[4].Subtype == Name.NChannel


# --- audit round 10
def test_shared_nested_array_keeps_its_values():
    pdf = blank_pages()
    shared = pdf.make_indirect(Array([Array([1, 2]), Array([3, 4])]))
    a = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Square, Rect=Array([0, 0, 10, 10]),
                                     Border=Array([shared, shared])))
    pdf.pages[1].obj.Annots = Array([a])
    out = redact_pdf(save_pdf(pdf), PAGE_1)
    with pikepdf.open(io.BytesIO(out)) as p:
        b = p.pages[1].obj.Annots[0].Border
        assert [[int(x) for x in e] for e in b[0]] == [[1, 2], [3, 4]]
        assert [[int(x) for x in e] for e in b[1]] == [[1, 2], [3, 4]]


# --- F3: indirect scalars -----------------------------------------------------------------------
def test_indirect_name_as_colour_space_entry():
    pdf = blank_pages()
    page = pdf.pages[1].obj
    page.Resources = Dictionary(ColorSpace=Dictionary(CS0=pdf.make_indirect(Name.DeviceRGB)))
    page.Contents = pdf.make_stream(b"/CS0 cs 1 0 0 sc 0 0 10 10 re f")
    out = redact_pdf(save_pdf(pdf), PAGE_1)
    with pikepdf.open(io.BytesIO(out)) as p:
        assert p.pages[1].obj.Resources.ColorSpace.CS0 == Name.DeviceRGB


# --- audit round 72: what a kept page uses in a way the reader of its content did not see
def _page_two(content, resources):
    pdf = two_pages_with_text()
    font = helvetica(pdf)
    for page in pdf.pages:
        page.obj.Resources = Dictionary(Font=Dictionary(F1=font))
    pdf.pages[1].obj.Resources = resources(pdf, font)
    pdf.pages[1].obj.Contents = pdf.make_stream(content)
    return save_pdf(pdf)


def _looks_alike(before, after):
    difference = ImageChops.difference(render_page(before, 1), render_page(after, 1)).convert("L")
    return sum(difference.histogram()[100:]) < 200  # a page made a picture has softer edges


@pytest.mark.parametrize("own", [True, False])
def test_a_soft_mask_that_uses_the_resources_of_the_page_keeps_them(own):
    def resources(pdf, font):
        picture = pdf.make_stream(b"\xff" * 100)
        picture.Type, picture.Subtype, picture.Width, picture.Height = Name.XObject, Name.Image, 10, 10
        picture.BitsPerComponent, picture.ColorSpace = 8, Name.DeviceGray
        group = pdf.make_stream(b"q 400 0 0 400 50 300 cm /Mask1 Do Q")
        group.Type, group.Subtype, group.BBox = Name.XObject, Name.Form, Array([0, 0, 612, 792])
        group.Group = Dictionary(S=Name.Transparency, CS=Name.DeviceGray)
        found = Dictionary(Font=Dictionary(F1=font), ExtGState=Dictionary(GS1=Dictionary(
            Type=Name.ExtGState, SMask=Dictionary(Type=Name.Mask, S=Name.Luminosity, G=group))))
        (group if own else found)[Name.Resources if own else Name.XObject] = (
            Dictionary(XObject=Dictionary(Mask1=picture)) if own else Dictionary(Mask1=picture))
        return found
    data = _page_two(b"q /GS1 gs BT /F1 40 Tf 80 500 Td (Betrag 4711) Tj ET Q", resources)
    out = ENGINE.redact(data, BOX, False, ())
    assert "Betrag 4711" in pdfium_text(out) and _looks_alike(data, out)


@pytest.mark.parametrize("ends", [(b"\nEI", b"\nEI"), (b"EI", b"\nEI"), (b"EI", b"EI")])
@pytest.mark.parametrize("packed", ["a85", "flate"])
def test_what_stands_between_two_inline_pictures_stays(packed, ends):
    pixels = zlib.compress(bytes([200, 3, 199, 20] * 4))
    def picture(x, end):
        head = b"q 50 0 0 50 %d 100 cm BI /W 4 /H 4 /BPC 8 /CS /G /F " % x
        body = b"[/A85 /Fl] ID " + base64.a85encode(pixels) + b"~>" if packed == "a85" else b"/Fl ID " + pixels
        return head + body + end + b" Q\n"
    data = _page_two(picture(60, ends[0]) + b"BT /F1 40 Tf 80 500 Td (Betrag 4711) Tj ET q 200 0 0 200 300 100 cm /FX Do Q\n" + picture(160, ends[1]),
                     lambda pdf, font: Dictionary(Font=Dictionary(F1=font),
                                                  XObject=Dictionary(FX=secret_image(pdf))))
    out = ENGINE.redact(data, BOX, False, ())
    assert _looks_alike(data, out)
    # audit round 73: it stays text where the end of the picture is beyond doubt, else the page becomes a picture
    assert ("Betrag 4711" in pdfium_text(out)) == (packed == "a85" or ends[0] == b"\nEI")


def test_a_soft_mask_with_resources_of_its_own_takes_none_of_the_page():
    """Audit round 73: the same name there means another picture, here one that only the burned page shows."""
    def resources(pdf, font):
        secret = secret_image(pdf)
        pdf.pages[0].obj.Resources.XObject = Dictionary(M=secret)
        group = pdf.make_stream(b"/M Do 1 g 0 0 612 792 re f")
        group.Type, group.Subtype, group.BBox = Name.XObject, Name.Form, Array([0, 0, 612, 792])
        inner = pdf.make_stream(b"1 g 0 0 9 9 re f")
        inner.Type, inner.Subtype, inner.BBox = Name.XObject, Name.Form, Array([0, 0, 9, 9])
        group.Resources = Dictionary(XObject=Dictionary(M=inner))
        group.Group = Dictionary(S=Name.Transparency, CS=Name.DeviceGray)
        return Dictionary(Font=Dictionary(F1=font), XObject=Dictionary(M=secret), ExtGState=Dictionary(
            GS1=Dictionary(Type=Name.ExtGState, SMask=Dictionary(Type=Name.Mask, S=Name.Luminosity, G=group))))
    out = ENGINE.redact(_page_two(b"q /GS1 gs BT /F1 40 Tf 80 500 Td (Betrag 4711) Tj ET Q", resources), BOX, False, ())
    with pikepdf.open(io.BytesIO(out)) as result:
        assert "/XObject" not in result.pages[1].obj.Resources
    assert "Betrag 4711" in pdfium_text(out)


# --- audit round 96: what pdfium finds only in the list of the page
def _ink(data):
    return sum(render_page(data, 1).convert("L").histogram()[:200])


def _stamp(pdf, content, resources=None, subtype=Name.Form):
    look = pdf.make_stream(content)
    look.BBox = Array([0, 0, 200, 200])
    if subtype:
        look.Subtype = subtype
    if resources is not None:
        look.Resources = resources
    return pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Stamp, Rect=Array([300, 100, 500, 300]), F=4,
                                        AP=Dictionary(N=look)))


def _leaning(case):
    """Page 2 shows a picture that stands only in the list of the page, not in that of the form which draws it."""
    pdf = two_pages_with_text()
    font, picture = helvetica(pdf), secret_image(pdf)
    page = pdf.pages[1].obj
    page.Resources = Dictionary(Font=Dictionary(F1=font), XObject=Dictionary(Im=picture))
    draw = b"q 200 0 0 200 0 0 cm /Im Do Q"
    if case == "stamp":
        page.Annots = Array([_stamp(pdf, draw)])
        return save_pdf(pdf)

    def form(content, **resources):
        new = pdf.make_stream(content)
        new.Type, new.Subtype, new.BBox = Name.XObject, Name.Form, Array([0, 0, 612, 792])
        if resources:
            new.Resources = Dictionary(**resources)
        return new
    if case == "own":
        outer = form(draw, Font=Dictionary(F1=font))
    elif case == "own in own":
        outer = form(b"/In Do", XObject=Dictionary(In=form(draw, Font=Dictionary(F1=font))))
    elif case == "own in none in own":
        outer = form(b"/Mid Do", XObject=Dictionary(Mid=form(b"/In Do"), In=form(draw, Font=Dictionary(F1=font))))
    elif case == "mask":
        group = form(b"q 200 0 0 200 300 100 cm /Im Do Q", Font=Dictionary(F1=font))
        group.Group = Dictionary(S=Name.Transparency, CS=Name.DeviceGray)
        page.Resources.ExtGState = Dictionary(G0=Dictionary(SMask=Dictionary(S=Name.Luminosity, G=group)))
        page.Contents = pdf.make_stream(b"/G0 gs 0 g 300 100 200 200 re f")
        return save_pdf(pdf)
    page.Resources.XObject.Fm = outer
    page.Contents = pdf.make_stream(b"1 0 0 1 300 100 cm /Fm Do")
    return save_pdf(pdf)


@pytest.mark.parametrize("case", ["own", "own in own", "own in none in own", "stamp", "mask"])
def test_a_picture_only_the_list_of_the_page_names_stays(case):
    data = _leaning(case)
    out = redact_corner(data)
    assert _ink(data) > 10_000
    assert _looks_alike(data, out)


# Audit round 97: the state (the font) stands written out in the list and its mask (its letter) names it again.
@pytest.mark.parametrize("kind", ["mask", "letter"])
def test_what_names_itself_is_looked_at_once(kind, monkeypatch):
    pdf = two_pages_with_text()
    page = pdf.pages[1].obj
    if kind == "mask":
        group = pdf.make_stream(b"/G0 gs 1 g 300 100 200 200 re f")
        group.Type, group.Subtype, group.BBox = Name.XObject, Name.Form, Array([0, 0, 612, 792])
        group.Group = Dictionary(S=Name.Transparency, CS=Name.DeviceGray)
        page.Resources = Dictionary(
            ExtGState=Dictionary(G0=Dictionary(SMask=Dictionary(S=Name.Luminosity, G=group))))
        page.Contents = pdf.make_stream(b"/G0 gs 0 g 300 100 200 200 re f")
    else:
        page.Resources = Dictionary(Font=Dictionary())
        page.Resources.Font.T3 = _letter_font(b"1000 0 d0 BT /T3 1 Tf ET 0 0 1000 1000 re f", pdf)
        page.Contents = pdf.make_stream(b"BT /T3 200 Tf 300 100 Td (a) Tj ET")
    data = save_pdf(pdf)
    monkeypatch.setattr(rc, "_WORK_LIMIT", 2_000)
    assert _looks_alike(data, redact_corner(data))


@pytest.mark.parametrize("numbered", ["the whole list", "only its fonts"])
def test_a_font_in_the_list_it_names_itself_comes_to_an_end(monkeypatch, numbered):
    """Audit rounds 98, 99: the way to the list grew by one at every turn, until the program crashed or its time was up."""
    pdf = two_pages_with_text()
    page, fonts = pdf.pages[1].obj, Dictionary()
    if numbered == "the whole list":
        resources = pdf.make_indirect(Dictionary(Font=fonts))
        fonts = resources.Font
    else:
        fonts = pdf.make_indirect(fonts)
        resources = Dictionary(Font=fonts)
    fonts.T3 = _letter_font(b"1000 0 d0 BT /T3 1 Tf (a) Tj ET 0 0 400 400 re f", pdf, Resources=resources)
    data = b"BT /T3 200 Tf 300 100 Td (a) Tj ET"
    rc.reset_work()
    monkeypatch.setattr(rc, "_WORK_LIMIT", 2_000)
    rc.check_own_resources(page, resources, data)


def _letter_font(content, pdf, **more):
    return Dictionary(Type=Name.Font, Subtype=Name.Type3, FontBBox=Array([0, 0, 1000, 1000]), FirstChar=97, LastChar=97,
                      FontMatrix=Array([.001, 0, 0, .001, 0, 0]), Widths=Array([1000]),
                      CharProcs=Dictionary(a=pdf.make_stream(content)),
                      Encoding=Dictionary(Differences=Array([97, Name("/a")])), **more)


def test_a_font_whose_letters_are_pictures_stays():
    pdf = two_pages_with_text()
    page = pdf.pages[1].obj
    page.Resources = Dictionary(Font=Dictionary())
    page.Resources.Font.T3 = pdf.make_indirect(_letter_font(
        b"1000 0 d0 q 1000 0 0 1000 0 0 cm /Im Do Q", pdf,
        Resources=Dictionary(XObject=Dictionary(Im=secret_image(pdf)))))
    page.Contents = pdf.make_stream(b"BT /T3 200 Tf 300 100 Td (a) Tj ET")
    data = save_pdf(pdf)
    assert _ink(data) > 10_000
    assert _looks_alike(data, redact_corner(data))


def test_a_picture_behind_several_forms_without_a_list_stays():
    pdf = two_pages_with_text()
    page = pdf.pages[1].obj
    draws = {"A": b"/B Do", "B": b"/C Do", "C": b"/D Do", "D": b"q 200 0 0 200 300 100 cm /Im Do Q"}
    page.Resources = Dictionary(XObject=Dictionary(Im=secret_image(pdf)))
    for name, content in draws.items():
        form = pdf.make_stream(content)
        form.Type, form.Subtype, form.BBox = Name.XObject, Name.Form, Array([0, 0, 612, 792])
        page.Resources.XObject["/" + name] = form
    page.Contents = pdf.make_stream(b"/A Do")
    data = save_pdf(pdf)
    assert _ink(data) > 10_000
    assert _looks_alike(data, redact_corner(data))


@pytest.mark.parametrize("subtype", [Name.Form, None])
def test_a_stamp_keeps_its_picture(subtype):
    pdf = two_pages_with_text()
    pdf.pages[1].obj.Annots = Array([_stamp(pdf, b"q 200 0 0 200 0 0 cm /Im Do Q",
                                            Dictionary(XObject=Dictionary(Im=secret_image(pdf))), subtype)])
    data = save_pdf(pdf)
    out = redact_corner(data)
    assert _ink(data) > 10_000 and _looks_alike(data, out)
    with pikepdf.open(io.BytesIO(out)) as result:
        assert len(result.pages[1].obj.Annots) == 1  # copied, not made a picture


def test_a_stamp_without_a_subtype_takes_only_what_it_draws():
    pdf = two_pages_with_text()
    resources = pdf.make_indirect(Dictionary(XObject=Dictionary(Im=secret_image(pdf), Keep=text_form(pdf, "STEMPEL", helvetica(pdf)))))
    pdf.pages[0].obj.Resources = resources
    pdf.pages[0].obj.Contents = pdf.make_stream(b"q 200 0 0 200 0 400 cm /Im Do Q")
    pdf.pages[1].obj.Annots = Array([_stamp(pdf, b"/Keep Do", resources, None)])
    out = ENGINE.redact(save_pdf(pdf), BOX, False, ())
    with pikepdf.open(io.BytesIO(out)) as result:
        assert list(result.pages[1].obj.Annots[0].AP.N.Resources.XObject.keys()) == ["/Keep"]


def form_around(pdf, resources):
    outer = pdf.make_stream(b"/In Do")
    outer.Type, outer.Subtype, outer.BBox, outer.Resources = Name.XObject, Name.Form, Array([0, 0, 612, 792]), resources
    return outer


def test_a_name_found_nowhere_does_not_make_the_page_a_picture():
    pdf = two_pages_with_text()
    font = helvetica(pdf)
    page = pdf.pages[1].obj
    inner = text_form(pdf, "BLEIBT TEXT", font, own_resources=False)
    outer = form_around(pdf, Dictionary(Font=Dictionary(F1=font), XObject=Dictionary(In=inner)))  # /F1 and /In stand there
    page.Resources = Dictionary(Font=Dictionary(F1=font), XObject=Dictionary(Fm=outer, In=outer))
    page.Contents = pdf.make_stream(b"/Fm Do")
    page.Annots = Array([_stamp(pdf, b"BT /Helv 12 Tf 5 5 Td (x) Tj ET")])  # /Helv stands in the list of the form fields
    out = redact_corner(save_pdf(pdf))
    with pikepdf.open(io.BytesIO(out)) as result:
        assert len(result.pages[1].obj.Annots) == 1
    assert "BLEIBT TEXT" in pdfium_text(out)


@pytest.mark.parametrize("where", ["page", "form"])
def test_the_colours_a_list_sets_for_plain_ones_stay(where):
    """/DefaultRGB is named by no operator, yet it says what "1 0 0 rg" means."""
    pdf = two_pages_with_text()
    swapped = Array([Name.CalRGB, Dictionary(WhitePoint=Array([0.9505, 1, 1.089]), Gamma=Array([4, 4, 4]))])
    spaces = Dictionary(DefaultRGB=pdf.make_indirect(swapped), Unused=Name.DeviceGray)
    draw, page = b"0.5 0.6 0.7 rg 300 100 200 200 re f", pdf.pages[1].obj
    if where == "page":
        page.Resources, page.Contents = Dictionary(ColorSpace=spaces), pdf.make_stream(draw)
    else:
        form = pdf.make_stream(draw)
        form.Subtype, form.BBox, form.Resources = Name.Form, Array([0, 0, 612, 792]), Dictionary(ColorSpace=spaces)
        page.Resources, page.Contents = Dictionary(XObject=Dictionary(Fm=form)), pdf.make_stream(b"/Fm Do")
    out = redact_corner(save_pdf(pdf))
    with pikepdf.open(io.BytesIO(out)) as result:
        owner = result.pages[1].obj if where == "page" else result.pages[1].obj.Resources.XObject.Fm
        assert list(owner.Resources.ColorSpace.keys()) == ["/DefaultRGB"]
