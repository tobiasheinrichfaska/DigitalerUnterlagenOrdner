# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit round 31: names in the table of contents and the tag index were cut by character count,
so a wide name (or a long file name in a cross-reference) was printed over the text on its right."""

import pypdfium2 as pdfium
import pytest

from formats.toc_export import _IndexEntry, _render_index_pdf, _render_toc_pdf, _TocItem
from tests.helpers import pdfium_locked

_LONG = "Kontoauszug Sparkasse Karlsruhe Geschäftskonto 2024 2"
_WIDE = "WWWWWWWWW MMMMMMMMM " * 8
_FILE = "Steuerunterlagen 2024 Mustermann Max und Erika_Teil_2.pdf"


@pdfium_locked
def _rows(data):
    """[[(left, right, text)]] per printed line; every drawString is one text object."""
    doc = pdfium.PdfDocument(data)
    page, lines = doc[0], {}
    text = page.get_textpage()
    for obj in page.get_objects():
        if obj.type != pdfium.raw.FPDF_PAGEOBJ_TEXT:
            continue
        left, _b, right, _t = obj.get_bounds()
        baseline = round(obj.get_matrix().f)
        lines.setdefault(baseline, []).append((left, right, text.get_text_bounded(*obj.get_bounds())))
    width = page.get_width()
    return [sorted(v) for v in lines.values()], width


def _assert_no_overlap(data):
    rows, width = _rows(data)
    assert any(len(r) >= 2 for r in rows)  # the arrow of a cross-reference is an object of its own
    for row in rows:
        assert row[0][0] > 0 and row[-1][1] < width
        for a, b in zip(row, row[1:]):
            assert a[1] < b[0], f"printed over each other: {row}"
    return rows


@pytest.mark.parametrize("name", [_LONG, _WIDE])
@pytest.mark.parametrize("depth", [0, 6, 60])
@pytest.mark.parametrize("other", [None, _FILE, _FILE.replace("Max", "Max " * 30)])
def test_toc_rows_do_not_overlap(name, depth, other):
    items = [_TocItem(depth, name, 2, 2, False, other_file=other),
             _TocItem(depth, name, 2, 2, True, other_file=other)]
    data, _links = _render_toc_pdf(items, subtitle="Teil 1", other_offsets={})
    rows = _assert_no_overlap(data)
    if other:  # the end tells the parts apart and carries the page
        assert any("_Teil_2.pdf, S. 2" in r[-1][2] for r in rows)


def test_index_rows_do_not_overlap():
    data, _links = _render_index_pdf([_IndexEntry(True, "Bank"), _IndexEntry(False, _WIDE, 12345)], 1)
    _assert_no_overlap(data)


def test_a_very_wide_tag_stays_on_the_page():
    data, _links = _render_index_pdf([_IndexEntry(True, _WIDE), _IndexEntry(False, "a", 1)], 1)
    _assert_no_overlap(data)


def test_a_name_that_fits_is_printed_whole():
    data, _links = _render_toc_pdf([_TocItem(1, _LONG, 1, 1, False)])
    rows, _w = _rows(data)
    assert any(_LONG in cell[2] for r in rows for cell in r)
