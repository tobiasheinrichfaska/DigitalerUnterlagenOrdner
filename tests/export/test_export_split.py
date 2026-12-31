# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""#13 configurable export split — grouping engine (top-folder / any-folder levels).

Locks the previously-untested top-level boundary split and adds the any-folder level
(a large folder may be split across parts at child boundaries; a leaf is never split).
The page level is covered separately. Grouping is pure (page counts only); the actual
multi-file assembly is exercised lightly for validity.
"""
import pikepdf
import fitz

from formats.pdf_node import PDFNode
from formats.toc_export import (
    _split_at_boundaries, _pack_units, _plan_groups, count_node_pages,
)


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

import os as _os

from formats.toc_export import _slice_leaf, export_pdf_split_with_toc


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

    printed = _toc_text(paths[0])
    import re
    m = re.search(r"D030\s*\n?→ out_Teil_3\.pdf, S\. (\d+)", printed)
    assert m, printed[:2000]
    # D030 is part 3's first doc → its real 1-based page is part 3's TOC count + 1
    assert int(m.group(1)) == counts[2] + 1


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
