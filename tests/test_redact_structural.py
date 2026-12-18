# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Structural redaction leaks (audit 2026-12-18): the unaffected pages must carry NOTHING that is
reachable only from a burned page - shared/inherited /Resources, shared indirect Resources,
shared form XObjects, annotation chains (/IRT, /Popup, /Parent), field-tree siblings - proven
without relying on the markers the caller supplies (decoded-stream digests + object proof)."""

import io
import zlib

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name, String

from core.engine import RealEngine
from core.redaction import RedactionError
from redact_support import leaks, pdfium_text

ENGINE = RealEngine()
BOX = [(0, 0.05, 0.05, 0.95, 0.95)]

SECRET_PX = bytes((x * 7 + y * 13 + c * 29 + 5) % 256 for y in range(40) for x in range(40) for c in range(3))
S_TEXT, S_FORM = "SECRETPAGETEXT-91", "SECRETFORMTEXT-91"
S_NOTE0, S_POP0 = "SECRETNOTE0-91", "SECRETPOPUP0-91"
S_KIDV, S_KIDT = "SECRETKIDV-91", "SECRETKIDNAME-91"
S_STRUCT, S_OCG = "SECRETSTRUCT-91", "SECRETOCG-91"
SECRETS = [S_TEXT, S_FORM, S_NOTE0, S_POP0, S_KIDV, S_KIDT, S_STRUCT, S_OCG]


def _font(pdf):
    return pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))


def _form(pdf, text, font, own_resources=True):
    s = pdf.make_stream(f"BT /F1 12 Tf 10 10 Td ({text}) Tj ET".encode())
    s.Type, s.Subtype, s.BBox = Name.XObject, Name.Form, Array([0, 0, 300, 50])
    if own_resources:
        s.Resources = Dictionary(Font=Dictionary(F1=font))
    return s


def _image(pdf):
    s = pdf.make_stream(zlib.compress(SECRET_PX))
    s.Type, s.Subtype, s.Width, s.Height = Name.XObject, Name.Image, 40, 40
    s.ColorSpace, s.BitsPerComponent, s.Filter = Name.DeviceRGB, 8, Name.FlateDecode
    return s


def _save(pdf):
    b = io.BytesIO()
    pdf.save(b)
    return b.getvalue()


def build_shared(mode):
    """3 pages; ImSecret/FmSecret are used by page 1 only, FmShared by pages 1 and 2."""
    pdf = pikepdf.new()
    font = _font(pdf)
    entries = dict(ImSecret=_image(pdf), FmSecret=_form(pdf, S_FORM, font), FmShared=_form(pdf, "KEEP-SHARED-FORM", font))
    contents = [
        f"q 200 0 0 60 50 600 cm /ImSecret Do Q /FmSecret Do /FmShared Do BT /F1 12 Tf 50 500 Td ({S_TEXT}) Tj ET",
        "/FmShared Do BT /F1 12 Tf 50 500 Td (KEEP-PAGE-ONE) Tj ET",
        "BT /F1 12 Tf 50 500 Td (KEEP-PAGE-TWO) Tj ET",
    ]
    shared = pdf.make_indirect(Dictionary(Font=Dictionary(F1=font), XObject=Dictionary(**entries)))
    for text in contents:
        pg = Dictionary(Type=Name.Page, MediaBox=[0, 0, 612, 792], Contents=pdf.make_stream(text.encode()))
        if mode == "shared_indirect":
            pg.Resources = shared
        elif mode == "direct_each":  # control: every page lists only what it uses
            used = [k for k in entries if f"/{k} " in text + " "]
            pg.Resources = Dictionary(Font=Dictionary(F1=font),
                                      XObject=Dictionary(**{k: entries[k] for k in used}))
        pdf.pages.append(pikepdf.Page(pg))
    if mode == "inherited":
        pdf.Root.Pages.Resources = shared
    return _save(pdf)


def _all_stream_bytes(data):
    out = []
    with pikepdf.open(io.BytesIO(data)) as pdf:
        for o in pdf.objects:
            if isinstance(o, pikepdf.Stream):
                for rd in (o.read_bytes, o.read_raw_bytes):
                    try:
                        out.append(rd())
                    except Exception:
                        pass
    return out


def assert_clean(out, texts=SECRETS):
    assert leaks(out, texts) == {}
    assert not any(b == SECRET_PX for b in _all_stream_bytes(out)), "the secret image pixels are still in the file"


def _xobjects(out, page):
    with pikepdf.open(io.BytesIO(out)) as pdf:
        res = pdf.pages[page].obj.get("/Resources")
        xo = res.get("/XObject") if res is not None else None
        return sorted(xo.keys()) if xo is not None else []


# --- leak 1: shared / inherited resources ------------------------------------------------------

@pytest.mark.parametrize("mode", ["inherited", "shared_indirect", "direct_each"])
def test_unused_shared_resources_do_not_travel_to_unaffected_pages(mode):
    src = build_shared(mode)
    assert S_TEXT in pdfium_text(src) and any(b == SECRET_PX for b in _all_stream_bytes(src))
    out = ENGINE.redact(src, BOX, False, ())  # NO markers: the normal UI path
    assert_clean(out)
    assert _xobjects(out, 1) == ["/FmShared"]
    assert _xobjects(out, 2) == []
    t = pdfium_text(out)
    assert "KEEP-PAGE-ONE" in t and "KEEP-SHARED-FORM" in t and "KEEP-PAGE-TWO" in t


def test_form_without_own_resources_keeps_the_page_fonts():
    pdf = pikepdf.new()
    font = _font(pdf)
    nores = _form(pdf, "NORES-TEXT", font, own_resources=False)
    res = Dictionary(Font=Dictionary(F1=font), XObject=Dictionary(FmNoRes=nores, ImSecret=_image(pdf)))
    for text in ("BT /F1 12 Tf 50 500 Td (burned) Tj ET /ImSecret Do", "/FmNoRes Do"):
        pdf.pages.append(pikepdf.Page(Dictionary(
            Type=Name.Page, MediaBox=[0, 0, 612, 792], Contents=pdf.make_stream(text.encode()), Resources=res)))
    out = ENGINE.redact(_save(pdf), BOX, False, ())
    assert "NORES-TEXT" in pdfium_text(out)
    assert _xobjects(out, 1) == ["/FmNoRes"]
    assert_clean(out, [])


def test_inherited_page_geometry_is_flattened_onto_kept_pages():
    pdf = pikepdf.new()
    font = _font(pdf)
    for i in range(2):
        pdf.pages.append(pikepdf.Page(Dictionary(
            Type=Name.Page, Contents=pdf.make_stream(b"BT /F1 12 Tf 50 100 Td (T) Tj ET"),
            Resources=Dictionary(Font=Dictionary(F1=font)))))
    pdf.Root.Pages.MediaBox = [0, 0, 300, 400]
    pdf.Root.Pages.Rotate = 90
    out = ENGINE.redact(_save(pdf), BOX, False, ())
    with pikepdf.open(io.BytesIO(out)) as o:
        kept = o.pages[1].obj
        assert [float(v) for v in kept.MediaBox] == [0, 0, 300, 400] and int(kept.Rotate) == 90


def test_undecodable_unaffected_page_is_rasterised_instead_of_copied():
    """If the page cannot be analysed it is never copied unproven: it is rendered too."""
    pdf = pikepdf.new()
    font = _font(pdf)
    pdf.pages.append(pikepdf.Page(Dictionary(
        Type=Name.Page, MediaBox=[0, 0, 612, 792], Resources=Dictionary(Font=Dictionary(F1=font)),
        Contents=pdf.make_stream(b"BT /F1 12 Tf 50 500 Td (burned) Tj ET"))))
    bad = pdf.make_stream(b"this is not a zlib stream at all")
    bad.Filter = Name.FlateDecode
    pdf.pages.append(pikepdf.Page(Dictionary(
        Type=Name.Page, MediaBox=[0, 0, 612, 792], Resources=Dictionary(Font=Dictionary(F1=font)), Contents=bad)))
    out = ENGINE.redact(_save(pdf), BOX, False, ())
    assert _xobjects(out, 1) == ["/Im0"]


# --- leak 2: annotation chains -------------------------------------------------------------------

def build_annots():
    pdf = pikepdf.new()
    font = _font(pdf)
    for _ in range(3):
        pdf.pages.append(pikepdf.Page(Dictionary(
            Type=Name.Page, MediaBox=[0, 0, 612, 792], Resources=Dictionary(Font=Dictionary(F1=font)),
            Contents=pdf.make_stream(b"BT /F1 12 Tf 50 500 Td (page) Tj ET"))))
    p0, p1, p2 = (p.obj for p in pdf.pages)

    def annot(contents, page, **kw):
        return pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Text, Rect=[10, 10, 30, 30],
                                            Contents=String(contents), P=page, **kw))

    a0 = annot(S_NOTE0, p0)
    pop0 = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Popup, Rect=[40, 10, 90, 60],
                                        Contents=String(S_POP0), Parent=a0, P=p0))
    a0.Popup = pop0
    p0.Annots = Array([a0, pop0])
    a1 = annot("KEEP-REPLY", p1, IRT=a0, RT=Name.R)                       # reply to a note on the burned page
    a2 = annot("KEEP-NOTE2", p1)
    pop2 = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Popup, Rect=[40, 10, 90, 60],
                                        Contents=String("KEEP-POPUP2"), Parent=a2, P=p1))
    a2.Popup = pop2
    stray = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Popup, Rect=[1, 1, 2, 2],
                                         Contents=String("KEEP-STRAY"), Parent=a0, P=p0))  # popup of a burned note
    p1.Annots = Array([a1, a2, pop2, stray])
    a3 = annot("KEEP-REPLY2", p2, IRT=a1, RT=Name.R)                       # reply chain among kept pages
    p2.Annots = Array([a3])
    return _save(pdf)


def _annots(out, page):
    with pikepdf.open(io.BytesIO(out)) as pdf:
        return {str(a.get("/Contents", "")): {k: (a[k].get("/Contents") if isinstance(a[k], Dictionary) else a[k])
                                              for k in ("/IRT", "/Popup", "/Parent") if k in a}
                for a in pdf.pages[page].obj.get("/Annots", [])}


def test_annotation_chains_never_reach_a_burned_page():
    out = ENGINE.redact(build_annots(), BOX, False, ())
    assert_clean(out)
    one = _annots(out, 1)
    assert "/IRT" not in one["KEEP-REPLY"]
    assert str(one["KEEP-NOTE2"]["/Popup"]) == "KEEP-POPUP2" and str(one["KEEP-POPUP2"]["/Parent"]) == "KEEP-NOTE2"
    assert "/Parent" not in one["KEEP-STRAY"]
    assert str(_annots(out, 2)["KEEP-REPLY2"]["/IRT"]) == "KEEP-REPLY"  # among kept pages it stays


def build_field_siblings():
    pdf = pikepdf.new()
    font = _font(pdf)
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
    return _save(pdf)


def test_field_tree_siblings_on_a_burned_page_are_not_copied():
    out = ENGINE.redact(build_field_siblings(), BOX, False, ())
    assert_clean(out, [S_KIDV, S_KIDT])
    with pikepdf.open(io.BytesIO(out)) as pdf:
        fields = list(pdf.Root.AcroForm.Fields)
        assert len(fields) == 1 and str(fields[0].T) == "grp"
        assert [str(k.T) for k in fields[0].Kids] == ["kid"] and str(fields[0].Kids[0].V) == "KEEPV"
        assert fields[0].Kids[0].Parent.objgen == fields[0].objgen


def test_document_level_carriers_are_not_copied():
    src = build_shared("shared_indirect")
    with pikepdf.open(io.BytesIO(src)) as pdf:
        ocg = pdf.make_indirect(Dictionary(Type=Name.OCG, Name=String(S_OCG)))
        pdf.Root.OCProperties = Dictionary(OCGs=Array([ocg]), D=Dictionary(Order=Array([ocg])))
        pdf.Root.StructTreeRoot = pdf.make_indirect(Dictionary(Type=Name.StructTreeRoot, K=Dictionary(
            S=Name.P, ActualText=String(S_STRUCT), Pg=pdf.pages[0].obj)))
        for p in pdf.pages:
            p.obj.StructParents = 0
        src = _save(pdf)
    out = ENGINE.redact(src, BOX, False, ())
    assert_clean(out)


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
    data = _save(pdf)
    digest = redact_copy.digests_of(b"THE-BURNED-ONLY-STREAM")
    with pytest.raises(RedactionError, match="Selbstprüfung"):
        verify(data, 1, (), (), redact_copy.Forbidden(set(digest), lambda: set()))
    verify(data, 1, (), (), redact_copy.Forbidden(set(digest), lambda: set(digest)))  # the kept pages have it too
