# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit round 4 (2026-12-18).

F1: a resource of a burned page must never reach a kept page through a NAME hit (string, comment, other
resource category, shared page-tree /Resources); the content stream is tokenised, names count only as the
operand of the operator that looks them up in that category; an unparseable stream rasterises the page.
F2: an optional-content membership dictionary's /VE keeps its OCG references (visible content stays visible).
F3: a field hierarchy with a /T-less intermediate node below a named top field is redacted, not refused.
F4: the other_window warning also names the temporary copies of opened partial views."""

import io
import random
import time
import zlib

import pikepdf
import pypdfium2 as pdfium
import pytest
from pikepdf import Array, Dictionary, Name, Stream, String

from core.engine import RealEngine
from core.redaction import RedactionError, redaction_warnings
from formats import redact_content as rcont
from formats import redact_copy as rc
from tests.redact_support import leaks
from tests.helpers import pdfium_locked

ENGINE = RealEngine()
TOP = [(0, 0.0, 0.0, 1.0, 0.3)]
SEC = "SECRETIMG-A1"


def _redact(data, regions=TOP):
    return ENGINE.redact(data, regions, False, ())  # no markers: the normal UI path


def _save(pdf):
    b = io.BytesIO()
    pdf.save(b)
    return b.getvalue()


def _font(pdf):
    return pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))


def _page(pdf, content):
    d = Dictionary(Type=Name.Page, MediaBox=Array([0, 0, 612, 792]), Contents=pdf.make_stream(content.encode()))
    pdf.pages.append(pikepdf.Page(pdf.make_indirect(d)))


def _image(pdf, marker):
    s = pdf.make_stream(zlib.compress((marker * 40).encode()[:400]))
    s.Filter = Name.FlateDecode
    s.Type, s.Subtype = Name.XObject, Name.Image
    s.Width, s.Height, s.BitsPerComponent, s.ColorSpace = 20, 20, 8, Name.DeviceGray
    return s


def _shared(kept_content, collide=False):
    """Page 0 (burned) draws the secret image; page 1 (kept) has ``kept_content``; one shared /Resources."""
    pdf = pikepdf.Pdf.new()
    f, im = _font(pdf), _image(pdf, SEC)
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
    return _save(pdf)


# --- F1: tokeniser ----------------------------------------------------------------------------

@pytest.mark.parametrize("content,expected", [
    (b"/Im0 Do", {"/XObject": {"/Im0"}}),
    (b"(path /Im0 here) Tj", {}),
    (b"% /Im0 Do\n/F1 12 Tf", {"/Font": {"/F1"}}),
    (b"<2f496d30> Tj /F1 12 Tf", {"/Font": {"/F1"}}),
    (b"(a (nested /Im0) \\) /Im1) Tj /Im2 Do", {"/XObject": {"/Im2"}}),
    (b"/GS1 gs /Sh1 sh /CS1 cs /CS2 CS", {"/ExtGState": {"/GS1"}, "/Shading": {"/Sh1"},
                                          "/ColorSpace": {"/CS1", "/CS2"}}),
    (b"/Pattern cs 0.1 0.2 /P1 scn /P2 SCN", {"/ColorSpace": {"/Pattern"}, "/Pattern": {"/P1", "/P2"}}),
    (b"/OC /MC0 BDC EMC /Span << /MCID 0 >> BDC EMC /Tag /MC1 DP", {"/Properties": {"/MC0", "/MC1"}}),
    (b"/Im#30 Do", {"/XObject": {"/Im0"}}),
    (b"[ (x /Im9) 5 ] TJ /F2 1 Tf", {"/Font": {"/F2"}}),
    (b"q BI /W 1 /H 1 /BPC 8 /CS /G ID \x00 /Im7 Do EI Q /Im1 Do", {"/XObject": {"/Im1"}}),
    (b"BI /W 1 /H 1 /BPC 8 /CS /CS3 ID \x00\x01 EI", {"/ColorSpace": {"/CS3"}}),
    (b"/Im0 /Im1 Do", {"/XObject": {"/Im1"}}),
])
def test_tokeniser_counts_names_only_as_operands_of_the_matching_operator(content, expected):
    got = {k: v for k, v in rcont.used_resources(content).items() if v}
    assert got == expected


@pytest.mark.parametrize("content", [b"(unterminated /Im0 Do", b"BI /W 1 ID \x00 no end", b"<< /A /Im0 Do",
                                     b"[ /Im0 Do", b"<41 /Im0 Do"])
def test_tokeniser_refuses_what_it_cannot_parse(content):
    with pytest.raises(rcont.Unparseable):
        rcont.used_resources(content)


# --- F1: end to end (proofs from .tmp/audit4/a1.py) -----------------------------------------------

@pytest.mark.parametrize("kept", [
    "BT /F1 12 Tf 72 700 Td (path /Im0 here) Tj ET",
    "% /Im0\nBT /F1 12 Tf 72 700 Td (hi) Tj ET",
    "BT /F1 12 Tf 72 700 Td (hi) Tj ET",
])
def test_image_of_a_burned_page_does_not_survive_a_name_hit_in_a_string_or_comment(kept):
    out = _redact(_shared(kept))
    assert not any(leaks(out, [SEC]).values())
    with pikepdf.open(io.BytesIO(out)) as p:
        res = p.pages[1].obj.Resources
        assert "/XObject" not in res or "/Im0" not in res.XObject
        assert "/F1" in res.Font


def test_resource_of_another_category_with_the_same_name_is_not_taken_along():
    out = _redact(_shared("BT /X1 12 Tf 72 700 Td (kept) Tj ET", collide=True))
    assert not any(leaks(out, [SEC]).values())
    with pikepdf.open(io.BytesIO(out)) as p:
        res = p.pages[1].obj.Resources
        assert "/XObject" not in res or "/X1" not in res.XObject


def test_unparseable_content_of_a_kept_page_is_rasterised_not_copied():
    out = _redact(_shared("BT /F1 12 Tf (never closed Tj ET"))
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
        _redact(_shared("BT /F1 12 Tf 72 700 Td (path /Im0 here) Tj ET"))


def test_used_image_of_a_kept_page_is_kept_when_both_pages_use_it():
    out = _redact(_shared("q 50 0 0 50 50 400 cm /Im0 Do Q"))
    with pikepdf.open(io.BytesIO(out)) as p:
        assert "/Im0" in p.pages[1].obj.Resources.XObject


def test_shared_resources_are_rebuilt_not_copied_whole():
    out = _redact(_shared("BT /F1 12 Tf 72 700 Td (hi) Tj ET"))
    with pikepdf.open(io.BytesIO(out)) as p:
        assert list(p.pages[1].obj.Resources.keys()) == ["/Font"] or "/XObject" not in p.pages[1].obj.Resources


def test_fuzz_names_in_strings_comments_and_other_categories_never_pull_resources_along():
    deadline = time.monotonic() + 60
    ran = 0
    for seed in range(60):
        if time.monotonic() > deadline:
            break
        rnd = random.Random(seed)
        decoys = [rnd.choice(["/Im0", "/F1", "/X1"]) for _ in range(3)]
        pieces = [f"({decoys[0]} {rnd.randint(1, 9)})", f"% {decoys[1]}\n", f"[ ({decoys[2]}) ]"]
        rnd.shuffle(pieces)
        body = "BT /F1 12 Tf 72 700 Td " + " ".join(p for p in pieces if p.startswith("(")) + " Tj ET\n"
        body += "".join(p for p in pieces if p.startswith("%"))
        body += " ".join(p for p in pieces if p.startswith("[")) + " TJ"
        out = _redact(_shared(body, collide=bool(seed % 2)))
        ran += 1
        assert not any(leaks(out, [SEC]).values()), f"seed {seed}: {body!r}"
    assert ran >= 30


# --- F2: OCMD /VE ------------------------------------------------------------------------------

@pdfium_locked
def _dark(data, idx, dpi=60):
    doc = pdfium.PdfDocument(data)
    im = doc[idx].render(scale=dpi / 72).to_pil().convert("L")
    return sum(1 for px in im.getdata() if px < 128)


def _ve_pdf(on_state, nested=False):
    pdf = pikepdf.Pdf.new()
    f = _font(pdf)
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
    return _save(pdf)


@pytest.mark.parametrize("on_state", [True, False])
@pytest.mark.parametrize("nested", [False, True])
def test_ocmd_ve_keeps_the_visible_state_of_the_kept_page(on_state, nested):
    src = _ve_pdf(on_state, nested)
    out = _redact(src)
    assert _dark(out, 1) == _dark(src, 1)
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
        _redact(_save(pdf))


# --- F3: field hierarchy ---------------------------------------------------------------------------

S = ["SEC-V", "SEC-DV", "SEC-TU", "SEC-OPT", "SEC-DS", "SEC-RV"]


def _widget(pdf, page, **kw):
    d = Dictionary(Type=Name.Annot, Subtype=Name.Widget, Rect=Array([10, 10, 100, 40]), F=4, P=page)
    for k, v in kw.items():
        d["/" + k] = v
    return pdf.make_indirect(d)


def _two_pages():
    pdf = pikepdf.Pdf.new()
    f = _font(pdf)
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
    return _save(pdf)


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
    _assert_clean(_redact(_finish(pdf, p0, p1, [w0], [w1], [r])))


def test_two_intermediates_below_the_value_carrying_top_field_are_redacted():
    pdf, p0, p1 = _two_pages()
    r = _top(pdf)
    i0, i1 = pdf.make_indirect(Dictionary(Parent=r)), pdf.make_indirect(Dictionary(Parent=r))
    w0, w1 = _widget(pdf, p0, Parent=i0), _widget(pdf, p1, Parent=i1)
    i0.Kids, i1.Kids, r.Kids = Array([w0]), Array([w1]), Array([i0, i1])
    _assert_clean(_redact(_finish(pdf, p0, p1, [w0], [w1], [r])))


def test_deep_chain_of_t_less_nodes_passes_the_taint_down_to_every_kept_kid():
    pdf, p0, p1 = _two_pages()
    r = _top(pdf)
    a = pdf.make_indirect(Dictionary(Parent=r))
    b = pdf.make_indirect(Dictionary(Parent=a, V=String("SEC-V")))
    w0, w1 = _widget(pdf, p0, Parent=a), _widget(pdf, p1, Parent=b)
    b.Kids = Array([w1])
    a.Kids = Array([w0, b])
    r.Kids = Array([a])
    _assert_clean(_redact(_finish(pdf, p0, p1, [w0], [w1], [r])))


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


# --- F4: warning text ------------------------------------------------------------------------------

def test_other_window_warning_mentions_the_temporary_copy_of_partial_views():
    (w,) = [x for x in redaction_warnings({"other_windows": 1}) if x["code"] == "other_window"]
    assert "Teilansichten" in w["text"] and "temporären Ordner" in w["text"]


# --- F2 fuzz ----------------------------------------------------------------------------------------

def _rand_ve(rnd, groups, depth=0):
    op = rnd.choice([Name.And, Name.Or, Name.Not])
    n = 1 if op == Name.Not else rnd.randint(1, 3)
    items = [rnd.choice(groups) if depth > 1 or rnd.random() < 0.6 else _rand_ve(rnd, groups, depth + 1)
             for _ in range(n)]
    return Array([op] + items)


def test_fuzz_random_visibility_expressions_keep_the_kept_page_pixel_identical():
    deadline = time.monotonic() + 60
    ran = 0
    for seed in range(60):
        if time.monotonic() > deadline:
            break
        rnd = random.Random(seed)
        pdf = pikepdf.Pdf.new()
        f = _font(pdf)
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
        src = _save(pdf)
        out = _redact(src)
        ran += 1
        assert _dark(out, 1) == _dark(src, 1), f"seed {seed}"
    assert ran >= 30
