# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Splitting a PDF with form fields opens and analyses the source once, not once per part.

Counts operations instead of seconds (review 2026-12: 400 pages x 5 fields took 62 s)."""
import io
import threading

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name, String

import core.engine
import formats.pdf_forms as pdf_forms
import formats.toc_export as toc_export
from core.engine import RealEngine
from formats.pdf_node import PDFNode


def _form(pages, hierarchical=False):
    """One text field per page; ``hierarchical`` puts all of them under one root field (XFA-style)."""
    pdf = pikepdf.new()
    root = pdf.make_indirect(Dictionary(T=String("form"))) if hierarchical else None
    fields = []
    for i in range(pages):
        pdf.add_blank_page(page_size=(400, 400))
        page = pdf.pages[i]
        field = pdf.make_indirect(Dictionary(
            Type=Name.Annot, Subtype=Name.Widget, FT=Name.Tx, T=String(f"f{i}"), V=String(f"value {i}"),
            Rect=Array([50, 200, 350, 240]), F=4, P=page.obj, DA=String("/Helv 12 Tf 0 g")))
        if hierarchical:
            field.Parent = root
        page.obj.Annots = Array([field])
        fields.append(field)
    if hierarchical:
        root.Kids = Array(fields)
        fields = [root]
    pdf.Root.AcroForm = Dictionary(Fields=Array(fields), NeedAppearances=True)
    out = io.BytesIO()
    pdf.save(out)
    return out.getvalue()


def _values(data):
    found = {}

    def walk(field, prefix):
        full = ".".join(p for p in (prefix, str(field.T) if "/T" in field else None) if p)
        if "/V" in field:
            found[full] = str(field.V)
        for kid in field.get("/Kids", []):
            walk(kid, full)

    with pikepdf.open(io.BytesIO(data)) as pdf:
        for field in pdf.Root.AcroForm.Fields:
            walk(field, "")
    return found


def _count(monkeypatch, owner, name):
    """Calls made by this thread only: preview threads of an earlier test may still open documents."""
    real, calls, me = getattr(owner, name), [], threading.get_ident()

    def counted(*args, **kwargs):
        if threading.get_ident() == me:
            calls.append(None)
        return real(*args, **kwargs)

    monkeypatch.setattr(owner, name, counted)
    return calls


def _cost(monkeypatch, run, data):
    with monkeypatch.context() as patch:
        opens = _count(patch, pikepdf, "open")
        walks = _count(patch, pdf_forms, "_indirect_widgets")
        prunes = _count(patch, pdf_forms, "_prune")
        cuts = _count(patch, core.engine, "_cut_page_cross_references")
        run(data)
    return len(opens), len(walks), len(prunes), len(cuts)


SPLITS = {"split": lambda d: RealEngine().split(d), "chunks": lambda d: RealEngine().split_chunks(d, 2)}


@pytest.mark.parametrize("hierarchical", [False, True], ids=["flat", "tree"])
@pytest.mark.parametrize("kind", SPLITS)
def test_split_cost_is_linear_in_the_pages(kind, hierarchical, monkeypatch):
    small = _cost(monkeypatch, SPLITS[kind], _form(8, hierarchical))
    large = _cost(monkeypatch, SPLITS[kind], _form(32, hierarchical))
    assert large[0] == small[0] <= 3  # opens: independent of the number of parts
    assert large[1] <= 4 * small[1]  # page walks for widgets
    assert large[2] <= 4 * small[2]  # field nodes visited while pruning
    assert large[3] == small[3] <= 1  # source prepared once


@pytest.mark.parametrize("hierarchical", [False, True], ids=["flat", "tree"])
def test_parts_of_a_shared_source_do_not_affect_each_other(hierarchical):
    """Pruning for one part must not remove fields a later part shows."""
    data = _form(5, hierarchical)
    prefix = "form." if hierarchical else ""
    expected = [{f"{prefix}f{i}": f"value {i}"} for i in range(5)]
    assert [_values(p) for p in RealEngine().split(data)] == expected
    chunks = RealEngine().split_chunks(data, 2)
    assert [_values(p) for p, _ in chunks] == [{**expected[0], **expected[1]},
                                              {**expected[2], **expected[3]}, expected[4]]
    for i, part in enumerate(RealEngine().split(data)):
        assert part == pdf_forms.concat_pages([(data, [i])])


def _page_split(data, pages, size=2):
    leaf = PDFNode(name="L", pdf_data=data)
    leaf.pdf_length = pages
    problems = []
    groups = toc_export._plan_groups([leaf], size, "page", problems)
    return [part for group in groups for part in group], problems


def _export_cost(monkeypatch, data, pages):
    """Opens of the SOURCE (each part is opened too, for its links), page walks, prunes, cuts."""
    with monkeypatch.context() as patch:
        real_open, opens = pikepdf.open, []

        def counted(stream, *args, **kwargs):
            if stream.getvalue() == data:
                opens.append(None)
            return real_open(stream, *args, **kwargs)

        patch.setattr(pikepdf, "open", counted)
        walks = _count(patch, pdf_forms, "_indirect_widgets")
        prunes = _count(patch, pdf_forms, "_prune")
        cuts = _count(patch, core.engine, "_cut_page_cross_references")
        _page_split(data, pages)
    return len(opens), len(walks), len(prunes), len(cuts)


@pytest.mark.parametrize("hierarchical", [False, True], ids=["flat", "tree"])
def test_page_level_export_split_cost_is_linear_in_the_pages(hierarchical, monkeypatch):
    small = _export_cost(monkeypatch, _form(8, hierarchical), 8)
    large = _export_cost(monkeypatch, _form(32, hierarchical), 32)
    assert large[0] == small[0] <= 3  # the test leaf, form check, one parse
    assert large[1] <= 4 * small[1]
    assert large[2] <= 4 * small[2]
    assert large[3] == small[3] <= 1


def test_page_level_export_split_reads_a_plain_pdf_once(monkeypatch):
    out = io.BytesIO()
    pdf = pikepdf.new()
    for _ in range(12):
        pdf.add_blank_page()
    pdf.save(out)
    readers = _count(monkeypatch, toc_export, "open_reader")
    parts, problems = _page_split(out.getvalue(), 12)
    assert [p.pdf_length for p in parts] == [2] * 6 and not problems
    assert len(readers) == 1


@pytest.mark.parametrize("hierarchical", [False, True], ids=["flat", "tree"])
def test_page_level_export_split_parts_equal_single_cuts(hierarchical):
    """Shared parse, same bytes; a failing slice (claimed pages missing) leaves the others whole."""
    data = _form(5, hierarchical)
    parts, problems = _page_split(data, 7)
    assert [p.pdf_length for p in parts] == [2, 2, 0, 0]
    assert len(problems) == 2
    for part, indices in zip(parts, ([0, 1], [2, 3])):
        assert part.current_pdf_data == pdf_forms.concat_pages([(data, indices)])
