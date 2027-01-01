# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""#13 configurable export split — grouping engine (top-folder / any-folder levels).

Locks the previously-untested top-level boundary split and adds the any-folder level
(a large folder may be split across parts at child boundaries; a leaf is never split).
The page level is covered separately. Grouping is pure (page counts only); the actual
multi-file assembly is exercised lightly for validity.
"""
import io
import logging
import os
import pikepdf
import fitz

from formats.pdf_node import PDFNode
from formats.toc_export import (
    _split_at_boundaries, _pack_units, _plan_groups, count_node_pages,
)
from core import engine
from core.api import CoreApi
from core.bridge import save_belegtool
from core.model import Document, Node
from doc_support import api_with_children, api_with_sheets
from helpers import create_valid_pdf
from reportlab.pdfgen import canvas
import core.api as capi


def _pdf(n=1):
    d = fitz.open()
    for i in range(n):
        d.new_page(width=300, height=300).insert_text((40, 60), f"p{i}")
    b = d.tobytes()
    d.close()
    return b


def _leaf(name, pages=1):
    n = PDFNode(name=name, pdf_data=_pdf(pages))
    n.pdf_length = pages
    return n


def _folder(name, children):
    f = PDFNode(name=name, is_folder=True)
    for c in children:
        f.add_child(c)
    return f


def _names(groups):
    return [[n.name for n in g] for g in groups]


# ------------------------------------------------ pure packing (regression + new)
def test_pack_units_greedy_with_oversized_alone():
    units = [('a', 2), ('b', 2), ('c', 2)]
    assert _pack_units(units, 3) == [['a'], ['b'], ['c']]          # 2+2>3 each time
    assert _pack_units(units, 4) == [['a', 'b'], ['c']]            # 2+2=4 fits
    assert _pack_units([('big', 10), ('x', 1)], 3) == [['big'], ['x']]  # oversized alone


def test_split_at_boundaries_matches_top_level_packing():
    a, b, c = _leaf('a', 2), _leaf('b', 2), _leaf('c', 2)
    assert _names(_split_at_boundaries([a, b, c], 3)) == [['a'], ['b'], ['c']]
    assert _names(_split_at_boundaries([a, b, c], 4)) == [['a', 'b'], ['c']]


# --------------------------------------------------------------- top-folder level
def test_top_level_never_splits_a_folder():
    # F has 4 pages; at threshold 2 the TOP level keeps it whole (its own oversized part).
    f = _folder('F', [_leaf('l1'), _leaf('l2'), _leaf('l3'), _leaf('l4')])
    groups = _plan_groups([f, _leaf('x')], 2, 'top')
    assert _names(groups) == [['F'], ['x']]
    assert count_node_pages(groups[0][0]) == 4                     # whole folder in one part


# --------------------------------------------------------------- any-folder level
def test_any_folder_splits_a_large_folder_at_child_boundaries():
    f = _folder('F', [_leaf('l1'), _leaf('l2'), _leaf('l3'), _leaf('l4')])
    groups = _plan_groups([f], 2, 'folder')
    assert len(groups) == 2                                        # 4 leaves / 2 per part
    # each part rebuilds folder F holding its 2 leaves (a leaf is never split)
    for g in groups:
        assert len(g) == 1 and g[0].name == 'F' and g[0].is_folder
        assert [c.name for c in g[0].children] in (['l1', 'l2'], ['l3', 'l4'])


def test_any_folder_keeps_nested_paths():
    inner = _folder('inner', [_leaf('a'), _leaf('b')])
    outer = _folder('outer', [inner])
    groups = _plan_groups([outer], 1, 'folder')                   # 1 page per part → 2 parts
    assert len(groups) == 2
    for g in groups:
        assert g[0].name == 'outer' and g[0].children[0].name == 'inner'
        assert len(g[0].children[0].children) == 1                # one leaf per part


def test_any_folder_single_part_when_under_threshold():
    f = _folder('F', [_leaf('l1'), _leaf('l2')])
    groups = _plan_groups([f], 10, 'folder')
    assert len(groups) == 1 and _names(groups) == [['F']]


# ------------------------------------------------------------- mid-document level
def test_page_level_splits_a_leaf_across_parts():
    big = _leaf('big', 4)
    groups = _plan_groups([big], 3, 'page')                # 4 pages / 3 → 3 + 1
    assert len(groups) == 2
    assert count_node_pages(groups[0][0]) == 3
    assert count_node_pages(groups[1][0]) == 1
    # both parts reference the same source document (name carries the page range)
    assert groups[0][0].name.startswith('big') and groups[1][0].name.startswith('big')


def test_page_level_does_not_slice_a_leaf_that_fits():
    a, b = _leaf('a', 2), _leaf('b', 2)
    groups = _plan_groups([a, b], 2, 'page')
    assert len(groups) == 2
    assert groups[0][0] is a and groups[1][0] is b          # whole leaves, untouched


def test_page_level_keeps_folder_structure():
    f = _folder('F', [_leaf('l', 3)])
    groups = _plan_groups([f], 2, 'page')                   # 3 pages / 2 → 2 parts
    assert len(groups) == 2
    for g in groups:
        assert g[0].name == 'F' and g[0].is_folder and len(g[0].children) == 1


def test_page_level_export_produces_the_right_number_of_parts(tmp_path):
    from formats.toc_export import export_pdf_split_with_toc
    paths = export_pdf_split_with_toc([_leaf('big', 5)], str(tmp_path / 'out.pdf'), 2, 'page')
    assert len(paths) == 3                                  # 5 pages / 2 → 3 parts
    for p in paths:
        with pikepdf.open(p) as pdf:
            assert len(pdf.pages) >= 1


# ---------------------------------------------------- cross-reference page numbers
def test_cross_reference_entries_carry_a_page_number(tmp_path):
    from formats.toc_export import export_pdf_split_with_toc
    paths = export_pdf_split_with_toc([_leaf('a', 2), _leaf('b', 2), _leaf('c', 2)],
                                      str(tmp_path / 'out.pdf'), 2, 'top')
    assert len(paths) == 3
    d = fitz.open(paths[0])
    text = "".join(p.get_text() for p in d)
    d.close()
    # part 1's TOC points at the other files AND shows a page within them ("S. N")
    assert '→' in text and 'S.' in text


# --------------------------------------------------------------- multi-file export
def test_export_split_writes_valid_part_files(tmp_path):
    from formats.toc_export import export_pdf_split_with_toc
    nodes = [_leaf('a', 2), _leaf('b', 2), _leaf('c', 2)]
    paths = export_pdf_split_with_toc(nodes, str(tmp_path / 'out.pdf'), 3)
    assert len(paths) >= 2                                         # actually split
    for p in paths:
        with pikepdf.open(p) as pdf:
            assert len(pdf.pages) >= 1                             # each part is a valid PDF


def test_export_split_on_empty_forest_writes_nothing(tmp_path):
    from formats.toc_export import export_pdf_split_with_toc
    out = tmp_path / 'out.pdf'
    assert export_pdf_split_with_toc([], str(out), 3) == []        # no groups → no paths
    assert not out.exists()                                        # and no file written


# --- N-1 + N-3 (QS 2026-11-04): split-TOC headers/offsets and failed page slices ----


from formats.toc_export import _part_paths, _slice_leaf, export_pdf_split_with_toc


def _toc_text(path, pages=3):
    """Text of the first TOC pages of an exported part, in draw order."""
    d = fitz.open(path)
    try:
        return "\n".join(d[i].get_text() for i in range(min(pages, d.page_count)))
    finally:
        d.close()


def test_slice_leaf_failure_reports_problem_and_real_count():
    """pdf_length claims 4 pages, the bytes hold 2: slicing pages 3-4 must yield a
    part with its REAL count (0) and report the problem — not a lying empty part."""
    leaf = _leaf("big", pages=2)
    leaf.pdf_length = 4
    problems = []
    part = _slice_leaf(leaf, [2, 3], problems)
    assert part.pdf_length == 0            # real count, never len(indices)
    assert problems and "big" in problems[0]


def test_slice_leaf_ok_keeps_real_count_and_no_problem():
    leaf = _leaf("fine", pages=3)
    problems = []
    part = _slice_leaf(leaf, [0, 1], problems)
    assert part.pdf_length == 2 and problems == []


def test_split_toc_cross_refs_use_target_parts_offset(tmp_path):
    """43 one-page docs in parts of 15 → the parts' TOC PAGE COUNTS DIFFER (that is the
    bug's trigger: the old code added the OWN part's offset to every cross-ref). A ref
    printed in part 1 must name the page where the doc REALLY is in the target part."""
    leaves = [_leaf(f"D{i:03d}") for i in range(43)]
    base = str(tmp_path / "out.pdf")
    paths = export_pdf_split_with_toc(leaves, base, 15, level='top')
    assert len(paths) == 3

    # TOC page count per part = index of the first content page ("p0" only on content)
    def toc_pages(path):
        d = fitz.open(path)
        try:
            return next(i for i in range(d.page_count) if "p0" in d[i].get_text())
        finally:
            d.close()

    counts = [toc_pages(p) for p in paths]
    assert len(set(counts)) > 1, counts  # precondition: unequal TOCs, else the test proves nothing

    import re
    # every reference to the first document of another part: page = that part's TOC count + 1.
    # All of them: parts 1 and 3 have equally long TOCs, a wrong offset shows at part 2 only (audit round 86)
    for at in range(3):
        printed = _toc_text(paths[at])
        for to in {0, 1, 2} - {at}:
            m = re.search(rf"D{15 * to:03d}\s*\n?→ out_Teil_{to + 1}\.pdf, S\. (\d+)", printed)
            assert m, printed[:2000]
            assert int(m.group(1)) == counts[to] + 1


def test_split_toc_leading_cross_refs_have_a_header(tmp_path):
    """Part >= 2 starts with cross-refs to earlier parts — they must sit under an
    'In anderen Dateien:' header, and the own section under 'In dieser Datei:'."""
    leaves = [_leaf(f"D{i:03d}") for i in range(45)]
    base = str(tmp_path / "out.pdf")
    paths = export_pdf_split_with_toc(leaves, base, 15, level='top')

    txt2 = _toc_text(paths[1])  # middle part: refs BEFORE and AFTER the own section
    first_ref = txt2.find("→ ")
    first_other_header = txt2.find("In anderen Dateien:")
    assert first_other_header != -1 and first_other_header < first_ref
    assert txt2.count("In anderen Dateien:") == 2  # re-shown after the own section

    txt3 = _toc_text(paths[2])  # last part: all refs lead, own section follows
    assert txt3.find("In anderen Dateien:") != -1
    assert txt3.find("In anderen Dateien:") < txt3.find("→ ")
    assert "In dieser Datei:" in txt3


def test_r2_02_same_named_sibling_folders_stay_apart_and_ordered():
    a, b, c = _leaf("a"), _leaf("b"), _leaf("c")
    root = [_folder("Neuer Ordner", [a]), _folder("Y", [c]), _folder("Neuer Ordner", [b])]
    for level in ("folder", "page"):
        parts = _plan_groups(root, 10, level)
        assert len(parts) == 1
        top = parts[0]
        assert [f.name for f in top] == ["Neuer Ordner", "Y", "Neuer Ordner"]
        assert [[l.name for l in f.children] for f in top] == [["a"], ["c"], ["b"]]
# ---------------------------------------------- audit v3 F-6 / F-7
from formats.toc_export import _plan_groups, plan_split_paths  # noqa: E402


def _flat_names(forest):
    out = []
    for n in forest:
        out.append(n.name) if not n.is_folder else out.append((n.name, _flat_names(n.children)))
    return out


def test_f6_same_named_folders_stay_separate_and_ordered():
    root = _folder("R", [_folder("Sonstiges", [_leaf("A")]), _folder("Bank", [_leaf("B")]),
                         _folder("Sonstiges", [_leaf("C")])])
    (part,) = _plan_groups([root], 100, 'folder')
    assert _flat_names(part) == [("R", [("Sonstiges", ["A"]), ("Bank", ["B"]), ("Sonstiges", ["C"])])]


def test_f7_planning_does_not_reparent_source_leaves():
    leaf = _leaf("L")
    folder = _folder("F", [leaf])
    _plan_groups([folder], 100, 'folder')
    assert leaf.parent is folder
    # plan then export with ancestor + descendant both selected -> leaf exported once
    plan_split_paths([folder, leaf], "x.pdf", 100, 'folder')
    from formats.pdf_storage import PDFStorage
    assert PDFStorage.filter_keep_ancestors([folder, leaf]) == [folder]


# --- audit R1
def test_c5_single_part_split_export_honours_options(tmp_path):
    import pikepdf
    node = Node(name="big", id="big", pdf_length=3, original_data=create_valid_pdf(pages=3))
    api, sid = api_with_children([node])
    out = tmp_path / "o.pdf"
    r = api.export(sid, str(out), None, {"toc": False, "index": False, "bookmarks": False,
                                         "split_pages": 2, "split_level": "top"})
    assert r["ok"], r
    with pikepdf.open(out) as pdf:
        assert len(pdf.pages) == 3  # no TOC page prepended
    assert r["paths"] == [str(out)]


def test_c5_single_part_split_export_ignores_overwrite_guard(tmp_path):
    """will_split=False for a single part: an existing target must NOT trigger the
    split-part overwrite guard (the native save dialog already confirmed it)."""
    node = Node(name="big", id="big", pdf_length=3, original_data=create_valid_pdf(pages=3))
    api, sid = api_with_children([node])
    out = tmp_path / "o.pdf"
    out.write_bytes(b"old")
    r = api.export(sid, str(out), None, {"toc": False, "split_pages": 2, "split_level": "top"})
    assert r["ok"] and r.get("code") != "exists", r
    assert out.read_bytes() != b"old"


def test_n2_plan_split_paths_runs_once_and_bad_level_is_a_result(tmp_path, monkeypatch):
    import formats.toc_export as te
    node = Node(name="big", id="big", pdf_length=3, original_data=create_valid_pdf(pages=3))
    api, sid = api_with_children([node])
    calls = []
    orig = te.plan_split_paths
    monkeypatch.setattr(te, "plan_split_paths", lambda *a, **k: calls.append(1) or orig(*a, **k))
    out = tmp_path / "o.pdf"
    out.write_bytes(b"old")
    r = api.export(sid, str(out), None, {"split_pages": 2, "split_level": "top"})
    assert r["ok"] and len(calls) == 1
    r = api.export(sid, str(tmp_path / "p.pdf"), None, {"split_pages": 2, "split_level": "bogus"})
    assert r["ok"] is False and "error" in r  # no exception through the bridge


# --- audit round 43
def test_an_empty_folder_after_an_oversized_sheet_gets_no_file_of_its_own(tmp_path):
    api, sid = api_with_sheets(tmp_path, [1, 5])
    resp = api.export(sid, str(tmp_path / "E.pdf"), options={"split_pages": 2, "split_level": "top"})
    assert resp["ok"] and len(resp["paths"]) == 2
    assert _pack_units([("a", 6), ("leer", 0)], 5) == [["a", "leer"]]


# --- audit round 37
# --- split export: a part of its own for nothing but empty folders ------------------
def test_an_empty_folder_gets_no_part_of_its_own(monkeypatch):
    from formats import toc_export
    monkeypatch.setattr(toc_export, "count_node_pages", len)
    assert _split_at_boundaries(["", "aaaaaa", "bbbbb"], 5) == [["", "aaaaaa"], ["bbbbb"]]
    assert _pack_units([("leer", 0), ("a", 6), ("b", 5)], 5) == [["leer", "a"], ["b"]]


# --- mutation audit x3
def _sheet(name, pages=1):
    n = PDFNode(name=name, pdf_data=_pdf(pages))
    n.pdf_length = pages
    return n


# MU-17  toc_export.py:737  part naming: one part keeps the base path, n>1 gets _Teil_i
def test_part_paths_single_and_multi():
    assert _part_paths("out.pdf", 1) == ["out.pdf"]
    assert _part_paths("out.pdf", 0) == ["out.pdf"]
    assert _part_paths(os.path.join("d", "out.pdf"), 3) == [
        os.path.join("d", f"out_Teil_{i}.pdf") for i in (1, 2, 3)]
    assert _part_paths("noext", 2) == ["noext_Teil_1.pdf", "noext_Teil_2.pdf"]


# MU-18  toc_export.py:565/769/770/766  single-group + empty branches of the split export
def test_split_export_with_one_group_writes_a_single_file_and_returns_its_path(tmp_path):
    base = str(tmp_path / "all.pdf")
    paths = export_pdf_split_with_toc([_sheet("A", 2), _sheet("B", 1)], base, max_pages=100)
    assert paths == [base]
    assert os.path.exists(base)
    assert not os.path.exists(str(tmp_path / "all_Teil_1.pdf"))
    with pikepdf.open(base) as pdf:
        assert len(pdf.pages) == 1 + 3            # one TOC page + 3 content pages


def test_split_export_of_an_empty_forest_writes_nothing(tmp_path):
    base = str(tmp_path / "none.pdf")
    assert export_pdf_split_with_toc([], base, max_pages=10) == []
    assert not os.path.exists(base)


# --- mutation audit R20
def test_a12_export_with_exactly_max_parts_is_allowed(tmp_path, monkeypatch):
    src = Document(Node(name="root", is_folder=True, children=tuple(
        Node(name=f"N{i}", pdf_length=1, original_data=create_valid_pdf(1)) for i in range(6))))
    p = tmp_path / "s.belegtool"
    save_belegtool(src, p)
    api = CoreApi()
    sid = api.open(path=str(p))["session"]
    opts = {"split_pages": 1, "split_level": "top"}
    r0 = api.export(sid, str(tmp_path / "D.pdf"), options=opts)
    n = len(r0["paths"])
    assert r0["ok"] and n >= 2
    monkeypatch.setattr(capi, "MAX_EXPORT_PARTS", n)
    r = api.export(sid, str(tmp_path / "E.pdf"), options={"split_pages": 1, "split_level": "top"})
    assert r["ok"] is True and len(r["paths"]) == n
    monkeypatch.setattr(capi, "MAX_EXPORT_PARTS", n - 1)
    r2 = api.export(sid, str(tmp_path / "F.pdf"), options={"split_pages": 1, "split_level": "top"})
    assert r2["ok"] is False and "Teile" in r2["error"]


# --- corpus findings CP-1 ... CP-3
def test_cp3_slice_leaf_drops_dead_internal_links():
    b = io.BytesIO()
    c = canvas.Canvas(b)
    for i in range(4):
        c.bookmarkPage(f"p{i}")
        c.drawString(100, 700, f"S{i}")
        c.linkRect("", f"p{(i + 2) % 4}", (10, 10, 100, 40))
        c.linkURL("https://example.org", (10, 100, 100, 140))
        c.showPage()
    c.save()
    leaf = PDFNode(name="d", pdf_data=b.getvalue())
    part = _slice_leaf(leaf, [0, 1])
    with pikepdf.open(io.BytesIO(part.current_pdf_data)) as p:
        n_uri = 0
        own = {pg.obj.objgen for pg in p.pages}
        for pg in p.pages:
            for a in pg.obj.get("/Annots", []):
                dest = a.get("/Dest")
                if dest is not None:
                    assert dest[0] is not None and dest[0].objgen in own
                act = a.get("/A")
                if act is not None and act.get("/S") == pikepdf.Name.GoTo:
                    d = act.get("/D")
                    assert d is not None and not isinstance(d, pikepdf.Name) and d[0].objgen in own
                act = a.get("/A")
                if act is not None and act.get("/S") == pikepdf.Name.URI:
                    n_uri += 1
        assert n_uri == 2


# --- audit ST
class _Boom:
    def __contains__(self, k):
        raise RuntimeError("inner-boom")


class _Page:
    def __init__(self, obj):
        self.obj = obj


class _BadObj(dict):
    def get(self, k, d=None):
        raise RuntimeError("outer-boom")


def test_cut_cross_refs_logs_inner_and_outer_failures(caplog):
    class Pdf:
        pages = [_Page({"/Annots": [_Boom()]}), _Page(_BadObj())]
    with caplog.at_level(logging.DEBUG, logger="core.engine"):
        engine._cut_page_cross_references(Pdf())
    text = " ".join(r.getMessage() + (r.exc_text or "") + repr(r.exc_info) for r in caplog.records)
    assert "inner-boom" in text and "outer-boom" in text
