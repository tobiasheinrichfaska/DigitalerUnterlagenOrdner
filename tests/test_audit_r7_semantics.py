# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit R7 (Semantik des Kerns): R7-M1/M2/L1/L2/L3/L5/L6 regression guards."""
import unicodedata

import pytest

from core.commands import (
    Compress, CommandError, Merge, Rename, SetTags, Split, SplitInto, TagMany, apply,
)
from core.model import Document, Node, normalize_tag


class FakeEngine:
    """Pages are '|'-separated tokens."""

    def page_count(self, b):
        return (b.count(b"|") + 1) if b else 0

    def split(self, b):
        return list(b.split(b"|"))

    def split_chunks(self, b, size):
        pages = b.split(b"|") if b else []
        return [(b"|".join(pages[i:i + size]), len(pages[i:i + size]))
                for i in range(0, len(pages), size)]

    def merge(self, parts):
        return b"|".join(parts)

    def compress(self, b, dpi, method=None):
        return b"C" + b


ENGINE = FakeEngine()


def _doc(*leaves):
    return Document(Node(name="root", id="root", is_folder=True, children=tuple(leaves)))


# --- R7-M1: a compress result with a different page count is refused ---------

def test_compress_with_wrong_page_count_is_refused():
    class Truncating(FakeEngine):
        def compress(self, b, dpi, method=None):
            return b"X|Y"  # 2 pages for a 3-page node (e.g. stale persisted variant)
    a = Node(name="a", id="a", pdf_length=3, original_data=b"1|2|3")
    d0 = _doc(a)
    with pytest.raises(CommandError, match="Seitenzahl"):
        apply(d0, Compress("a", dpi=150, method="jpg"), Truncating())
    assert d0.find("a").current_data is None


def test_compress_page_count_guard_skipped_when_pdf_length_unknown():
    a = Node(name="a", id="a", pdf_length=0, original_data=b"1|2|3")
    out = apply(_doc(a), Compress("a", dpi=150, method="jpg"), ENGINE)
    assert out.find("a").is_compressed is True


# --- R7-M2: committed + source merge must not be recompressible --------------

def test_merge_committed_with_source_is_not_recompressible():
    a = Node(name="a", id="a", pdf_length=1, original_data=b"a1")
    b = Node(name="b", id="b", pdf_length=1, original_data=None, current_data=b"Cb1",
             is_compressed=True, dpi_current=150, compression_method="jpg")
    d1 = apply(_doc(a, b), Merge(("a", "b")), ENGINE)
    merged = d1.root.children[0]
    assert merged.no_compression is True
    with pytest.raises(CommandError):
        apply(d1, Compress(merged.id, dpi=150, method="jpg"), ENGINE)


# --- R7-L1: is_compressed implies dpi_current --------------------------------

def test_merge_committed_with_different_dpi_keeps_a_dpi():
    def committed(i, dpi, data):
        return Node(name=i, id=i, pdf_length=1, original_data=None, current_data=data,
                    is_compressed=True, dpi_current=dpi, compression_method="jpg")
    d1 = apply(_doc(committed("a", 100, b"A"), committed("b", 150, b"B")),
               Merge(("a", "b")), ENGINE)
    m = d1.root.children[0]
    assert m.is_compressed is True and m.dpi_current == 100  # lowest = effective quality


# --- R7-L2 / L3: no silent no-ops, no empty folder ---------------------------

def test_split_single_page_is_an_error():
    d0 = _doc(Node(name="a", id="a", pdf_length=1, original_data=b"ONE"))
    with pytest.raises(CommandError, match="eine Seite"):
        apply(d0, Split("a"), ENGINE)
    with pytest.raises(CommandError, match="eine Seite"):
        apply(d0, SplitInto("a", 5, False), ENGINE)


def test_split_into_size_not_smaller_than_pages_has_own_message():
    # R8-H15: 3 pages, size >= 3 -> one chunk; message must not claim "one page"
    d0 = _doc(Node(name="a", id="a", pdf_length=3, original_data=b"1|2|3"))
    for size in (10, 3):
        with pytest.raises(CommandError, match="Teilgröße"):
            apply(d0, SplitInto("a", size, False), ENGINE)
    out = apply(d0, SplitInto("a", 2, False), ENGINE)
    assert [c.name for c in out.root.children] == ["a_1", "a_2"]
    one = apply(d0, SplitInto("a", 10, True), ENGINE)  # into_folder: one part allowed
    assert len(one.root.children) == 1


def test_split_into_folder_on_zero_page_leaf_is_an_error():
    class Zero(FakeEngine):
        def split_chunks(self, b, size):
            return []
    d0 = _doc(Node(name="a", id="a", pdf_length=0, original_data=b"EMPTY"))
    with pytest.raises(CommandError):
        apply(d0, SplitInto("a", 1, True), Zero())


# --- R7-L5: whitespace-only names ---------------------------------------------

def test_rename_rejects_whitespace_only_and_trims():
    d0 = _doc(Node(name="a", id="a", original_data=b"A"))
    with pytest.raises(CommandError):
        apply(d0, Rename("a", "   "), None)
    assert apply(d0, Rename("a", "  neu  "), None).find("a").name == "neu"


# --- R7-L6: tag normalisation -------------------------------------------------

NFC, NFD = "étude", unicodedata.normalize("NFD", "étude")


def test_normalize_tag():
    assert NFC != NFD
    assert normalize_tag(NFD) == NFC
    assert normalize_tag("  a   b ") == "a b"
    assert normalize_tag("   ") == ""


def test_settags_and_tagmany_normalise():
    d0 = _doc(Node(name="a", id="a", original_data=b"A"))
    d1 = apply(d0, SetTags("a", (NFC, NFD, " x ", "x", "  ")), None)
    assert d1.find("a").tags == (NFC, "x")
    d2 = apply(d1, TagMany(("a",), NFD, False), None)
    assert d2.find("a").tags == ("x",)
    d3 = apply(d2, TagMany(("a",), "  y  z ", True), None)
    assert d3.find("a").tags == ("x", "y z")


def test_loader_normalises_tags():
    from formats.pdf_storage import PDFStorage
    st = PDFStorage.__new__(PDFStorage)
    st.load_warnings = []
    assert st._tags(["x", "x ", " x", "", "  ", NFD, NFC], "n") == ["x", NFC]
