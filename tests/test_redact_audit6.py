# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit round 6 (2026-12-18), PDF side.

F2: a page that is redacted again (its content is the raster wrapper of the first redaction) is accepted;
    the proof only forbids streams of the ORIGINAL burned pages that are not part of the new raster result.
F3: a form XObject shared through a common resource dictionary keeps only the entries its own content uses.
F6: colour spaces with indirect parameter dictionaries (CalRGB, Lab, DeviceN /Attributes) are copied, never nulled.
F7: outline, named destinations, /Lang /MarkInfo /ViewerPreferences /PageLabels of kept pages survive; whatever
    belongs to burned pages (titles, label prefixes) does not."""

import io

import pikepdf
import pypdfium2 as pdfium
import pytest
from pikepdf import Array, Dictionary, Name, Stream, String
from PIL import ImageChops

from core.redaction import RedactionError
from formats import redact_copy as rc
from formats.redact_pdf import redact_pdf
from tests.redact_support import leaks

SEC = "ZQSECRETZQ"
TOP = [(0, 0.05, 0.05, 0.6, 0.12)]


def _save(pdf):
    b = io.BytesIO()
    pdf.save(b)
    return b.getvalue()


def _font(pdf):
    return pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))


def _pdf3():
    pdf = pikepdf.Pdf.new()
    for _ in range(3):
        pdf.add_blank_page(page_size=(612, 792))
    return pdf


def _text_doc(n=3):
    pdf = pikepdf.Pdf.new()
    f = _font(pdf)
    for i in range(n):
        pdf.add_blank_page(page_size=(612, 792))
        p = pdf.pages[i].obj
        p.Resources = Dictionary(Font=Dictionary(F1=f))
        p.Contents = pdf.make_stream(f"BT /F1 24 Tf 72 700 Td (PAGE-{i}-{SEC}) Tj ET".encode())
    return _save(pdf)


def _render(data, i, scale=1):
    d = pdfium.PdfDocument(data)
    try:
        return d[i].render(scale=scale).to_pil().convert("RGB")
    finally:
        d.close()


# --- F2 -----------------------------------------------------------------------------------------

def test_the_same_page_can_be_redacted_twice():
    once = redact_pdf(_text_doc(), TOP)
    twice = redact_pdf(once, [(0, 0.2, 0.3, 0.4, 0.4)])
    img = _render(twice, 0)
    W, H = img.size
    assert img.getpixel((int(W * 0.3), int(H * 0.35))) == (0, 0, 0)       # the new box
    assert img.getpixel((int(W * 0.3), int(H * 0.09))) == (0, 0, 0)       # the first box stays burned


def test_same_page_again_together_with_another_page_and_after_rasterize_all():
    once = redact_pdf(_text_doc(), TOP)
    both = redact_pdf(once, [(0, 0.2, 0.3, 0.4, 0.4), (1, 0.1, 0.1, 0.2, 0.2)])
    assert len(pikepdf.open(io.BytesIO(both)).pages) == 3
    allp = redact_pdf(_text_doc(), TOP, True)
    assert redact_pdf(allp, [(0, 0.2, 0.3, 0.4, 0.4)])


def test_three_redactions_in_a_row():
    data = _text_doc()
    for box in ((0, .2, .3, .4, .4), (0, .5, .5, .6, .6), (0, .1, .7, .2, .8)):
        data = redact_pdf(data, [box])
    d = pdfium.PdfDocument(data)
    assert d[0].get_textpage().get_text_range().strip() == "" and "PAGE-1" in d[1].get_textpage().get_text_range()
    d.close()


def test_the_proof_still_refuses_an_original_stream_that_survives_in_the_output(monkeypatch):
    """Not weakened: the exemption covers only streams the NEW raster result itself contains."""
    from formats import redact_pdf as rp
    real = rp._image_page
    src = _text_doc()
    pdf = pikepdf.open(io.BytesIO(src))
    orig = pdf.pages[0].obj.Contents.read_bytes()

    def leaky(dst, img, w, h):
        page = real(dst, img, w, h)
        dst.Root.Junk = Stream(dst, orig)   # a forgotten copy of the burned page's own content stream
        return page

    monkeypatch.setattr(rp, "_image_page", leaky)
    with pytest.raises(RedactionError):
        redact_pdf(src, TOP)


# --- F3 -----------------------------------------------------------------------------------------

def _shared_form_doc():
    pdf = _pdf3()
    p0, p1, _p2 = [p.obj for p in pdf.pages]
    f = _font(pdf)
    img = Stream(pdf, bytes(range(256)) * 4 + SEC.encode() * 3)
    img.Type, img.Subtype, img.Width, img.Height = Name.XObject, Name.Image, 32, 32
    img.ColorSpace, img.BitsPerComponent = Name.DeviceGray, 8
    shared = pdf.make_indirect(Dictionary(Font=Dictionary(F1=f), XObject=Dictionary(ImSecret=img)))
    form = Stream(pdf, b"BT /F1 12 Tf 10 10 Td (kept form) Tj ET")
    form.Type, form.Subtype, form.BBox, form.Resources = Name.XObject, Name.Form, Array([0, 0, 200, 50]), shared
    p0.Resources = Dictionary(Font=Dictionary(F1=f), XObject=Dictionary(ImSecret=img))
    p0.Contents = pdf.make_stream(b"BT /F1 20 Tf 72 700 Td (page zero) Tj ET q 100 0 0 100 72 500 cm /ImSecret Do Q")
    p1.Resources = Dictionary(Font=Dictionary(F1=f), XObject=Dictionary(Fm=form))
    p1.Contents = pdf.make_stream(b"BT /F1 20 Tf 72 700 Td (page one) Tj ET /Fm Do")
    return _save(pdf), img


def test_shared_form_resources_keep_only_what_the_form_uses():
    src, _ = _shared_form_doc()
    out = redact_pdf(src, TOP)
    assert leaks(out, [SEC]) == {}
    d = pdfium.PdfDocument(out)
    assert "kept form" in d[1].get_textpage().get_text_range()
    d.close()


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
        redact_pdf(src, TOP)
    assert whole  # the product implementation is untouched outside the patch


def test_form_with_unparseable_content_and_shared_resources_rasterises_the_page():
    src, _ = _shared_form_doc()
    pdf = pikepdf.open(io.BytesIO(src))
    form = pdf.pages[1].obj.Resources.XObject.Fm
    form.write(b"BT /F1 12 Tf (unterminated string Tj ET")
    out = redact_pdf(_save(pdf), TOP)
    assert leaks(out, [SEC]) == {}
    with pikepdf.open(io.BytesIO(out)) as o:
        assert "/Font" not in o.pages[1].obj.Resources  # burned like a page that cannot be analysed


# --- F6 -----------------------------------------------------------------------------------------

def _cs_doc():
    pdf = _pdf3()
    p0, p1, _p2 = [p.obj for p in pdf.pages]
    f = _font(pdf)
    cal = pdf.make_indirect(Dictionary(WhitePoint=Array([.95, 1, 1.09]), Gamma=Array([2.2, 2.2, 2.2])))
    lab = pdf.make_indirect(Dictionary(WhitePoint=Array([.95, 1, 1.09]), Range=Array([-100, 100, -100, 100])))
    tint = pdf.make_indirect(Dictionary(FunctionType=2, Domain=Array([0, 1]), C0=Array([1, 1, 1]),
                                        C1=Array([0, .5, 0]), N=1))
    attrs = pdf.make_indirect(Dictionary(Subtype=Name.NChannel, Colorants=Dictionary()))
    devn = Array([Name.DeviceN, Array([Name.Spot1]), Name.DeviceRGB, tint, attrs])
    p0.Resources = Dictionary(Font=Dictionary(F1=f))
    p0.Contents = pdf.make_stream(f"BT /F1 20 Tf 72 700 Td ({SEC}) Tj ET".encode())
    p1.Resources = Dictionary(ColorSpace=Dictionary(CS2=Array([Name.CalRGB, cal]), CS4=Array([Name.Lab, lab]), CS3=devn))
    p1.Contents = pdf.make_stream(b"/CS2 cs 0.2 0.4 0.6 sc 100 400 80 80 re f /CS3 cs 0.7 sc 250 400 80 80 re f "
                                  b"/CS4 cs 50 20 -30 sc 400 400 80 80 re f")
    return _save(pdf)


def test_indirect_colour_space_parameters_are_copied_never_nulled():
    src = _cs_doc()
    out = redact_pdf(src, TOP)
    assert ImageChops.difference(_render(src, 1), _render(out, 1)).getbbox() is None
    o = pikepdf.open(io.BytesIO(out))
    cs = o.pages[1].obj.Resources.ColorSpace
    assert cs.CS2[1] is not None and "/WhitePoint" in cs.CS2[1]
    assert "/WhitePoint" in cs.CS4[1]
    assert cs.CS3[4] is not None and cs.CS3[4].Subtype == Name.NChannel


# --- F7 -----------------------------------------------------------------------------------------

def _doc_level():
    pdf = _pdf3()
    f = _font(pdf)
    pages = [p.obj for p in pdf.pages]
    for i, p in enumerate(pages):
        p.Resources = Dictionary(Font=Dictionary(F1=f))
        p.Contents = pdf.make_stream(f"BT /F1 20 Tf 72 700 Td (page {i}) Tj ET".encode())
    root = pdf.Root
    root.Lang = String("de-DE")
    root.MarkInfo = Dictionary(Marked=True, Secret=String(SEC + "markinfo"))
    root.ViewerPreferences = Dictionary(HideToolbar=True, FitWindow=True, Evil=String(SEC + "vp"))
    root.PageLabels = Dictionary(Nums=Array([0, Dictionary(S=Name.D, P=String(SEC + "A-")),
                                              1, Dictionary(S=Name.D),
                                              2, Dictionary(S=Name.R, St=5)]))
    root.StructTreeRoot = pdf.make_indirect(Dictionary(Type=Name.StructTreeRoot, K=String(SEC + "struct")))
    root.Names = Dictionary(Dests=Dictionary(Names=Array([String("sec2"), Array([pages[2], Name.Fit]),
                                                          String("sec0"), Array([pages[0], Name.Fit])])))
    l_named = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Link, Rect=Array([10, 10, 50, 30]),
                                           A=Dictionary(S=Name.GoTo, D=String("sec2"))))
    l_dead = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Link, Rect=Array([10, 40, 50, 60]),
                                          A=Dictionary(S=Name.GoTo, D=String("sec0"))))
    pages[1].Annots = Array([l_named, l_dead])

    def item(title, page, kids=()):
        d = {"/Title": String(title), "/Dest": Array([pages[page], Name.Fit])} if page is not None else {"/Title": String(title)}
        it = pdf.make_indirect(Dictionary(d))
        return it, list(kids)

    a, _ = item(SEC + "outline-burned", 0)
    b, _ = item("Kept-two", 2)
    c, _ = item("Kept-child", 1)
    grp, _ = item("Group", None)
    grp.Kids = Array([c])
    c.Parent = grp
    top = pdf.make_indirect(Dictionary(Type=Name.Outlines))
    chain = [a, grp, b]
    for i, it in enumerate(chain):
        it.Parent = top
        if i:
            it.Prev = chain[i - 1]
        if i < len(chain) - 1:
            it.Next = chain[i + 1]
    grp.First = grp.Last = c
    grp.Count = 1
    top.First, top.Last, top.Count = chain[0], chain[-1], 3
    root.Outlines = top
    return _save(pdf)


def _titles(items):
    out = []
    for it in items:
        out.append(str(it.Title))
        out += _titles(it.get("/Kids", []))
    return out


def test_outline_keeps_kept_pages_and_drops_burned_ones():
    out = redact_pdf(_doc_level(), TOP)
    assert leaks(out, [SEC]) == {}
    pdf = pikepdf.open(io.BytesIO(out))
    flat, node = [], pdf.Root.Outlines.First
    while node is not None:
        flat.append(node)
        node = node.get("/Next")
    assert [str(n.Title) for n in flat] == ["Group", "Kept-two"]
    assert flat[1].Dest[0].objgen == pdf.pages[2].obj.objgen
    child = flat[0].First
    assert str(child.Title) == "Kept-child" and child.Dest[0].objgen == pdf.pages[1].obj.objgen


def test_named_destinations_to_kept_pages_become_explicit_links():
    out = redact_pdf(_doc_level(), TOP)
    pdf = pikepdf.open(io.BytesIO(out))
    annots = pdf.pages[1].obj.Annots
    assert len(annots) == 1                                    # the link to the burned page is gone
    dest = annots[0].A.D
    assert isinstance(dest, Array) and dest[0].objgen == pdf.pages[2].obj.objgen


def test_lang_markinfo_viewerprefs_pagelabels_survive_by_positive_list():
    out = redact_pdf(_doc_level(), TOP)
    pdf = pikepdf.open(io.BytesIO(out))
    assert str(pdf.Root.Lang) == "de-DE"
    assert pdf.Root.MarkInfo.Marked is True and "/Secret" not in pdf.Root.MarkInfo
    assert pdf.Root.ViewerPreferences.HideToolbar is True and "/Evil" not in pdf.Root.ViewerPreferences
    labels = pdf.Root.PageLabels.Nums
    flat = {int(labels[i]): labels[i + 1] for i in range(0, len(labels), 2)}
    assert "/P" not in flat[0]                                 # prefix of the burned page is gone
    assert flat[0].S == Name.D
    assert flat[2].S == Name.R and int(flat[2].St) == 5
    assert "/StructTreeRoot" not in pdf.Root


def test_a_kept_page_in_a_range_starting_on_a_kept_page_keeps_the_prefix():
    pdf = pikepdf.open(io.BytesIO(_doc_level()))
    pdf.Root.PageLabels = Dictionary(Nums=Array([1, Dictionary(S=Name.D, P=String("Anh-"))]))
    out = redact_pdf(_save(pdf), TOP)
    o = pikepdf.open(io.BytesIO(out))
    labels = o.Root.PageLabels.Nums
    flat = {int(labels[i]): labels[i + 1] for i in range(0, len(labels), 2)}
    assert "/P" not in flat[0] and str(flat[1].P) == "Anh-" and int(flat[1].get("/St", 1)) == 1
