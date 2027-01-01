# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Outline, page labels, named destinations, /Lang and other document-level entries: only what belongs to kept pages
survives, titles and label prefixes of burned pages go, URI entries are not carried."""
import io

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name, String

from core.redaction import RedactionError
from formats import redact_copy as rc
from formats.redact_pdf import redact_pdf
from redact_pdf_parts import (
    assert_clean, BAR, blank_pages, BOX, build_shared, ENGINE, helvetica, PAGE_1, PAGE_2, S_OCG, S_STRUCT, save_pdf,
    text_doc, three_blank_pages, three_pages, TITLE_SECRET, TOP_STRIP,
)
from redact_support import leaks


# --- structural audit 2026-12-18
def test_document_level_carriers_are_not_copied():
    src = build_shared("shared_indirect")
    with pikepdf.open(io.BytesIO(src)) as pdf:
        ocg = pdf.make_indirect(Dictionary(Type=Name.OCG, Name=String(S_OCG)))
        pdf.Root.OCProperties = Dictionary(OCGs=Array([ocg]), D=Dictionary(Order=Array([ocg])))
        pdf.Root.StructTreeRoot = pdf.make_indirect(Dictionary(Type=Name.StructTreeRoot, K=Dictionary(
            S=Name.P, ActualText=String(S_STRUCT), Pg=pdf.pages[0].obj)))
        for p in pdf.pages:
            p.obj.StructParents = 0
        src = save_pdf(pdf)
    out = ENGINE.redact(src, BOX, False, ())
    assert_clean(out)


# --- audit round 6
# --- F7 -----------------------------------------------------------------------------------------
def _doc_level():
    pdf = three_pages()
    f = helvetica(pdf)
    pages = [p.obj for p in pdf.pages]
    for i, p in enumerate(pages):
        p.Resources = Dictionary(Font=Dictionary(F1=f))
        p.Contents = pdf.make_stream(f"BT /F1 20 Tf 72 700 Td (page {i}) Tj ET".encode())
    root = pdf.Root
    root.Lang = String("de-DE")
    root.MarkInfo = Dictionary(Marked=True, Secret=String(TITLE_SECRET + "markinfo"))
    root.ViewerPreferences = Dictionary(HideToolbar=True, FitWindow=True, Evil=String(TITLE_SECRET + "vp"))
    root.PageLabels = Dictionary(Nums=Array([0, Dictionary(S=Name.D, P=String(TITLE_SECRET + "A-")),
                                              1, Dictionary(S=Name.D),
                                              2, Dictionary(S=Name.R, St=5)]))
    root.StructTreeRoot = pdf.make_indirect(Dictionary(Type=Name.StructTreeRoot, K=String(TITLE_SECRET + "struct")))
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

    a, _ = item(TITLE_SECRET + "outline-burned", 0)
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
    return save_pdf(pdf)


def test_outline_keeps_kept_pages_and_drops_burned_ones():
    out = redact_pdf(_doc_level(), BAR)
    assert leaks(out, [TITLE_SECRET]) == {}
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
    out = redact_pdf(_doc_level(), BAR)
    pdf = pikepdf.open(io.BytesIO(out))
    annots = pdf.pages[1].obj.Annots
    assert len(annots) == 1                                    # the link to the burned page is gone
    dest = annots[0].A.D
    assert isinstance(dest, Array) and dest[0].objgen == pdf.pages[2].obj.objgen


def test_a_destination_whose_name_is_no_utf8_is_resolved_too():
    """Audit round 87: the whole redaction was refused because of such a link."""
    with pikepdf.open(io.BytesIO(_doc_level())) as pdf:
        pdf.Root.Dests = Dictionary()
        pdf.Root.Dests["/Kap\udce4"] = Array([pdf.pages[2].obj, Name.Fit])
        pdf.pages[1].obj.Annots[0].A.D = pikepdf.Object.parse(b"/Kap#E4")
        src = save_pdf(pdf)
    with pikepdf.open(io.BytesIO(redact_pdf(src, BAR))) as out:
        link, = out.pages[1].obj.Annots
        assert link.A.D[0].objgen == out.pages[2].obj.objgen


def test_lang_markinfo_viewerprefs_pagelabels_survive_by_positive_list():
    out = redact_pdf(_doc_level(), BAR)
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
    out = redact_pdf(save_pdf(pdf), BAR)
    o = pikepdf.open(io.BytesIO(out))
    labels = o.Root.PageLabels.Nums
    flat = {int(labels[i]): labels[i + 1] for i in range(0, len(labels), 2)}
    assert "/P" not in flat[0] and str(flat[1].P) == "Anh-" and int(flat[1].get("/St", 1)) == 1


# --- audit round 7
def _item(pdf, title, dest=None, **kw):
    d = Dictionary(Title=String(title))
    if dest is not None:
        d["/Dest"] = dest
    for k, v in kw.items():
        d["/" + k] = v
    return pdf.make_indirect(d)


def _link(pdf, parent, items):
    for i, it in enumerate(items):
        it.Parent = parent
        if i:
            it.Prev = items[i - 1]
        if i < len(items) - 1:
            it.Next = items[i + 1]
    parent.First, parent.Last = items[0], items[-1]


def _outline(pdf, top_items):
    root = pdf.make_indirect(Dictionary(Type=Name.Outlines))
    _link(pdf, root, top_items)
    root.Count = len(top_items)
    pdf.Root.Outlines = root


def _titles(out):
    pdf = pikepdf.open(io.BytesIO(out))
    res = []

    def walk(node):
        while node is not None:
            res.append(str(node.Title))
            walk(node.get("/First"))
            node = node.get("/Next")

    top = pdf.Root.get("/Outlines")
    if top is not None:
        walk(top.get("/First"))
    return res


def _group_doc(kept_child_first=True):
    pdf = text_doc()
    P = [p.obj for p in pdf.pages]
    grp = _item(pdf, TITLE_SECRET + "-GROUP")
    burned = _item(pdf, "child-burned", Array([P[1], Name.Fit]))
    kept = _item(pdf, "child-kept", Array([P[3], Name.Fit]))
    _link(pdf, grp, [kept, burned] if kept_child_first else [burned, kept])
    grp.Count = 2
    tail = _item(pdf, "tail-kept", Array([P[2], Name.Fit]))
    _outline(pdf, [grp, tail])
    return save_pdf(pdf)


@pytest.mark.parametrize("kept_first", [True, False])
def test_group_title_dissolves_when_a_descendant_pointed_at_a_burned_page(kept_first):
    out = redact_pdf(_group_doc(kept_first), PAGE_2)
    assert leaks(out, [TITLE_SECRET]) == {}
    assert _titles(out) == ["child-kept", "tail-kept"]


def test_nested_group_above_a_burned_grandchild_dissolves_too():
    pdf = text_doc()
    P = [p.obj for p in pdf.pages]
    outer, inner = _item(pdf, TITLE_SECRET + "-OUTER"), _item(pdf, "inner-clean")
    burned = _item(pdf, "b", Array([P[1], Name.Fit]))
    kept = _item(pdf, "k", Array([P[3], Name.Fit]))
    _link(pdf, inner, [burned])
    _link(pdf, outer, [inner, kept])
    _outline(pdf, [outer])
    out = redact_pdf(save_pdf(pdf), PAGE_2)
    assert leaks(out, [TITLE_SECRET]) == {}
    assert _titles(out) == ["k"]  # inner has nothing left, the outer group is tainted by its burned descendant


def test_group_of_only_kept_entries_stays():
    pdf = text_doc()
    P = [p.obj for p in pdf.pages]
    grp = _item(pdf, "group-ok")
    _link(pdf, grp, [_item(pdf, "a", Array([P[2], Name.Fit])), _item(pdf, "b", Array([P[3], Name.Fit]))])
    _outline(pdf, [grp])
    assert _titles(redact_pdf(save_pdf(pdf), PAGE_2)) == ["group-ok", "a", "b"]


def test_prove_outline_refuses_a_group_title_of_a_dissolved_group():
    src = pikepdf.open(io.BytesIO(_group_doc()))
    kept = rc.KeptPages({src.pages[i].obj.objgen: i for i in (0, 2, 3, 4)})
    kept.named = {}
    dst = pikepdf.new()
    for _ in range(5):
        dst.add_blank_page()
    top = dst.make_indirect(Dictionary(Type=Name.Outlines))
    leak = dst.make_indirect(Dictionary(Title=String(TITLE_SECRET + "-GROUP"), Parent=top))
    top.First = top.Last = leak
    dst.Root.Outlines = top
    rc.prove_outline(dst, {1})  # old signature: only the targets are checked
    with pytest.raises(RedactionError):
        rc.prove_outline(dst, {1}, src, kept)


def test_prove_outline_accepts_a_correct_result():
    src_bytes = _group_doc()
    src = pikepdf.open(io.BytesIO(src_bytes))
    kept = rc.KeptPages({src.pages[i].obj.objgen: i for i in (0, 2, 3, 4)})
    kept.named = {}
    dst = pikepdf.open(io.BytesIO(redact_pdf(src_bytes, PAGE_2)))
    rc.prove_outline(dst, {1}, src, kept)


# --- F2: page-label prefix ------------------------------------------------------------------
def _labels(out):
    pdf = pikepdf.open(io.BytesIO(out))
    nums = pdf.Root.PageLabels.Nums
    flat = {int(nums[i]): {str(k): v for k, v in nums[i + 1].items()} for i in range(0, len(nums), 2)}
    pdf.close()
    return flat


def test_label_prefix_of_a_range_that_begins_on_a_burned_page_is_dropped_for_the_whole_range():
    pdf = text_doc()
    pdf.Root.PageLabels = Dictionary(Nums=Array([0, Dictionary(S=Name.r), 1, Dictionary(S=Name.D, P=String(TITLE_SECRET + "-"), St=1)]))
    out = redact_pdf(save_pdf(pdf), PAGE_2)
    assert leaks(out, [TITLE_SECRET]) == {}
    flat = _labels(out)
    assert all("/P" not in v for v in flat.values())
    assert flat[1]["/S"] == Name.D and int(flat[1].get("/St", 1)) == 1


def test_label_prefix_of_a_range_beginning_on_a_kept_page_stays_and_numbering_continues():
    pdf = text_doc()
    pdf.Root.PageLabels = Dictionary(Nums=Array([0, Dictionary(S=Name.D, P=String("Anh-"))]))
    out = redact_pdf(save_pdf(pdf), PAGE_2)
    flat = _labels(out)
    assert str(flat[0]["/P"]) == "Anh-"
    assert str(flat[2]["/P"]) == "Anh-" and int(flat[2]["/St"]) == 3


def test_label_range_after_a_burned_start_counts_from_st():
    pdf = text_doc()
    pdf.Root.PageLabels = Dictionary(Nums=Array([1, Dictionary(S=Name.D, P=String(TITLE_SECRET + "-"), St=7)]))
    out = redact_pdf(save_pdf(pdf), PAGE_2)
    assert leaks(out, [TITLE_SECRET]) == {}
    flat = _labels(out)
    assert flat[1]["/S"] == Name.D and int(flat[1]["/St"]) == 7
    assert "/P" not in flat[1]


# --- F3: URI entries, /Count ----------------------------------------------------------------
def test_uri_outline_entry_is_dropped_since_round_8():
    pdf = text_doc()
    P = [p.obj for p in pdf.pages]
    uri = _item(pdf, "web", A=Dictionary(S=Name.URI, URI=String("http://example.org/x"), Evil=String(TITLE_SECRET)))
    gt = _item(pdf, "goto-burned", A=Dictionary(S=Name.GoTo, D=Array([P[1], Name.Fit])))
    launch = _item(pdf, "launch", A=Dictionary(S=Name.Launch, F=String("cmd.exe")))
    _outline(pdf, [uri, gt, launch, _item(pdf, "k", Array([P[2], Name.Fit]))])
    out = redact_pdf(save_pdf(pdf), PAGE_2)
    assert _titles(out) == ["k"]
    assert leaks(out, [TITLE_SECRET, "cmd.exe", "example.org"]) == {}


@pytest.mark.parametrize("count", [String("abc"), Name.Foo, Array([1])])
def test_non_numeric_count_is_ignored_not_refused(count):
    pdf = text_doc()
    P = [p.obj for p in pdf.pages]
    grp = _item(pdf, "grp")
    grp.Count = count
    _link(pdf, grp, [_item(pdf, "k", Array([P[2], Name.Fit]))])
    _outline(pdf, [grp])
    out = redact_pdf(save_pdf(pdf), PAGE_2)
    assert _titles(out) == ["grp", "k"]
    o = pikepdf.open(io.BytesIO(out))
    assert int(o.Root.Outlines.First.Count) == -1  # closed, recomputed


# --- audit round 8
MARK = "ZQURITITLEZQ"


def _uri_doc():
    pdf = text_doc()
    P = [p.obj for p in pdf.pages]
    uri = _item(pdf, MARK + " beschreibt Geschwaerztes", A=Dictionary(S=Name.URI, URI=String("http://x.example/" + MARK)))
    _link(pdf, uri, [_item(pdf, "kid", Array([P[2], Name.Fit]))])
    _outline(pdf, [uri, _item(pdf, "k", Array([P[3], Name.Fit]))])
    return pdf


def test_uri_entry_title_and_uri_never_reach_the_result_kids_move_up():
    out = redact_pdf(save_pdf(_uri_doc()), PAGE_2)
    assert _titles(out) == ["kid", "k"]
    assert leaks(out, [MARK]) == {}


def test_prove_outline_refuses_a_uri_entry_on_its_own():
    src = _uri_doc()
    kept = rc.KeptPages({src.pages[i].obj.objgen: i - 1 for i in range(1, 5)})
    dst = text_doc(4)  # a faulty builder that carried the URI entry (title + action) into the result
    _outline(dst, [_item(dst, MARK, A=Dictionary(S=Name.URI, URI=String("http://x.example/")))])
    with pytest.raises(RedactionError):
        rc.prove_outline(dst, {0}, src, kept)
    with pytest.raises(RedactionError):  # also without the source: no URI action in an outline at all
        rc.prove_outline(dst, {0})


# --- audit round 9
@pytest.mark.parametrize("lang,kept", [("de-DE", True), ("en", True), ("x" * 40, False),
                                         ("ZQLANG secret text", False), ("", False)])
def test_lang_only_as_short_tag(lang, kept):
    pdf = three_blank_pages()
    pdf.Root.Lang = String(lang)
    out = redact_pdf(save_pdf(pdf), TOP_STRIP)
    with pikepdf.open(io.BytesIO(out)) as p:
        assert ("/Lang" in p.Root) is kept
        if kept:
            assert str(p.Root.Lang) == lang


# --- audit round 10
def test_indirect_scalars_in_outline_and_labels():
    pdf = blank_pages(3)
    root = pdf.make_indirect(Dictionary(Type=Name.Outlines))
    item = pdf.make_indirect(Dictionary(Title=pdf.make_indirect(String("Kapitel 2")), Parent=root,
                                        Dest=Array([pdf.pages[1].obj, Name.Fit])))
    root.First = root.Last = item
    root.Count = 1
    pdf.Root.Outlines = root
    pdf.Root.PageLabels = Dictionary(Nums=Array([0, Dictionary(S=Name.D, P=pdf.make_indirect(String("A-")))]))
    out = redact_pdf(save_pdf(pdf), PAGE_1)
    with pikepdf.open(io.BytesIO(out)) as p:
        assert str(p.Root.Outlines.First.Title) == "Kapitel 2"


# --- F5: /Lang ----------------------------------------------------------------------------------
@pytest.mark.parametrize("tag,kept", [
    ("de", True), ("de-DE", True), ("EN-us", True), ("zh-Hans-CN", True), ("es-419", True), ("fil", True),
    ("Max-Mustermann-Str", False), ("abcdefghij", False), ("de-DE-1996", False), ("de-x-private", False),
    ("de DE", False), ("d", False), ("", False),
])
def test_lang_only_as_strict_tag(tag, kept):
    assert bool(rc._LANG_TAG.fullmatch(tag)) is kept


def test_lang_free_text_is_dropped_in_the_result():
    pdf = blank_pages(2)
    pdf.Root.Lang = String("Rechnung-Mueller")
    out = redact_pdf(save_pdf(pdf), [(0, 0.0, 0.0, 1.0, 1.0)])
    with pikepdf.open(io.BytesIO(out)) as o:
        assert "/Lang" not in o.Root
