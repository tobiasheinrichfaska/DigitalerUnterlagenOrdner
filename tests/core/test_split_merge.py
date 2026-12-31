# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Unit tests for Split / Merge engine commands (D3b)."""

import pytest

from core.model import Document, Node
from core.commands import (
    CommandError,
    Compress,
    Merge,
    Split,
    apply,
    command_from_dict,
    command_to_dict,
)
from core.commands import SplitInto
from doc_support import doc_of, TOKENS


class FakeEngine:
    """Pages are '|'-separated tokens — split/merge/page_count stay consistent."""

    def page_count(self, b: bytes) -> int:
        return (b.count(b"|") + 1) if b else 0

    def split(self, b: bytes):
        return list(b.split(b"|"))

    def merge(self, parts):
        return b"|".join(parts)

    def compress(self, b, dpi, method=None):
        return None

    def rotate(self, b, angle):
        return b


ENGINE = FakeEngine()


# --- Split -----------------------------------------------------------------

def split_doc() -> Document:
    a = Node(name="a", id="a", pdf_length=3, original_data=b"P1|P2|P3")
    z = Node(name="z", id="z", pdf_length=1, original_data=b"Z")
    return Document(Node(name="root", id="root", is_folder=True, children=(a, z)))


def test_split_replaces_leaf_with_page_leaves_in_place():
    d0 = split_doc()
    d1 = apply(d0, Split("a"), ENGINE)
    kids = d1.root.children
    assert [k.name for k in kids] == ["a_1", "a_2", "a_3", "z"]
    parts = [k.original_data for k in kids[:3]]
    assert parts == [b"P1", b"P2", b"P3"]
    # split parts carry the uncompressed source pages → still compressible
    assert all(k.pdf_length == 1 and not k.no_compression for k in kids[:3])
    assert d0.find("a") is not None  # original untouched (pure)


def test_split_parts_are_compressible():
    """Regression: split parts carry the uncompressed source, so Compress must work
    on them (previously they were wrongly flagged no_compression and rejected)."""
    class CompressEngine(FakeEngine):
        def compress(self, b, dpi, method=None):
            return b"C:" + b
    d1 = apply(split_doc(), Split("a"), ENGINE)
    part = d1.root.children[0]
    d2 = apply(d1, Compress(part.id, dpi=150, method="jpg"), CompressEngine())
    out = d2.find(part.id)
    assert out.is_compressed is True and out.current_data == b"C:P1"


def test_split_carries_applied_compression_per_page():
    """An applied (uncommitted) compressed node splits with its compression carried
    verbatim into each part — parts are pre-compressed AND keep their source."""
    a = Node(name="a", id="a", pdf_length=2, original_data=b"S1|S2",
             current_data=b"C1|C2", is_compressed=True, compression_method="jpg",
             dpi_current=150)
    doc = Document(Node(name="root", id="root", is_folder=True, children=(a,)))
    d1 = apply(doc, Split("a"), ENGINE)
    parts = d1.root.children
    assert [p.original_data for p in parts] == [b"S1", b"S2"]
    assert [p.current_data for p in parts] == [b"C1", b"C2"]
    assert all(p.is_compressed and p.compression_method == "jpg" and p.dpi_current == 150
               for p in parts)


def test_split_pikepdf_compression_not_carried():
    """pikepdf-structural compression is NOT carried (parts recompute from source)."""
    a = Node(name="a", id="a", pdf_length=2, original_data=b"S1|S2",
             current_data=b"C1|C2", is_compressed=True, compression_method="pikepdf")
    doc = Document(Node(name="root", id="root", is_folder=True, children=(a,)))
    parts = apply(doc, Split("a"), ENGINE).root.children
    assert [p.original_data for p in parts] == [b"S1", b"S2"]
    assert all(p.current_data is None and not p.is_compressed for p in parts)


def test_split_single_page_is_an_error():
    d0 = Document(Node(name="root", id="root", is_folder=True,
                       children=(Node(name="a", id="a", original_data=b"ONLYONE"),)))
    with pytest.raises(CommandError):
        apply(d0, Split("a"), ENGINE)


def test_split_errors():
    with pytest.raises(CommandError):
        apply(split_doc(), Split("root"), ENGINE)        # folder, not leaf
    with pytest.raises(CommandError):
        apply(split_doc(), Split("missing"), ENGINE)
    with pytest.raises(CommandError):
        apply(split_doc(), Split("a"))                   # no engine


# --- Merge -----------------------------------------------------------------

def merge_doc(a_kw=None, b_kw=None) -> Document:
    a = Node(name="a", id="a", pdf_length=1, original_data=b"A", **(a_kw or {}))
    b = Node(name="b", id="b", pdf_length=1, original_data=b"B", **(b_kw or {}))
    z = Node(name="z", id="z", pdf_length=1, original_data=b"Z")
    return Document(Node(name="root", id="root", is_folder=True, children=(a, b, z)))


def test_merge_uncompressed_concatenates():
    d1 = apply(merge_doc(), Merge(("a", "b")), ENGINE)
    kids = d1.root.children
    assert [k.id for k in kids][1:] == ["z"]  # merged sits first, z after
    merged = kids[0]
    assert merged.name == "a" and merged.original_data == b"A|B"
    assert merged.pdf_length == 2
    assert merged.is_compressed is False and merged.current_data is None


def test_merge_keeps_position_among_remaining():
    a = Node(name="a", id="a", original_data=b"A")
    b = Node(name="b", id="b", original_data=b"B")
    z = Node(name="z", id="z", original_data=b"Z")
    doc = Document(Node(name="root", id="root", is_folder=True, children=(z, a, b)))
    d1 = apply(doc, Merge(("a", "b")), ENGINE)
    # merged is a new node (new id) named after the first; it sits in a's slot.
    assert [k.name for k in d1.root.children] == ["z", "a"]
    assert d1.root.children[1].original_data == b"A|B"


def test_merge_same_dpi_keeps_compression():
    d1 = apply(
        merge_doc(
            a_kw=dict(is_compressed=True, dpi_current=150, current_data=b"ca"),
            b_kw=dict(is_compressed=True, dpi_current=150, current_data=b"cb"),
        ),
        Merge(("a", "b")), ENGINE)
    merged = d1.root.children[0]
    assert merged.is_compressed is True and merged.dpi_current == 150
    assert merged.current_data == b"ca|cb"


def test_merge_dpi_conflict_drops_compression():
    d1 = apply(
        merge_doc(
            a_kw=dict(is_compressed=True, dpi_current=100, current_data=b"ca"),
            b_kw=dict(is_compressed=True, dpi_current=200, current_data=b"cb"),
        ),
        Merge(("a", "b")), ENGINE)
    merged = d1.root.children[0]
    assert merged.no_compression is True
    assert merged.is_compressed is False
    assert merged.dpi_current is None and merged.current_data is None


def test_merge_mixed_compression_is_uncompressed():
    d1 = apply(
        merge_doc(a_kw=dict(is_compressed=True, dpi_current=150, current_data=b"ca")),
        Merge(("a", "b")), ENGINE)
    merged = d1.root.children[0]
    assert merged.is_compressed is False and merged.current_data is None
    assert merged.no_compression is False


def test_merge_propagates_no_compression():
    d1 = apply(merge_doc(a_kw=dict(no_compression=True)), Merge(("a", "b")), ENGINE)
    assert d1.root.children[0].no_compression is True


def test_merge_errors():
    with pytest.raises(CommandError):
        apply(merge_doc(), Merge(("a",)), ENGINE)                    # < 2
    with pytest.raises(CommandError):
        apply(merge_doc(), Merge(("a", "root")), ENGINE)            # folder, not leaf
    with pytest.raises(CommandError):
        apply(merge_doc(), Merge(("a", "missing")), ENGINE)
    with pytest.raises(CommandError):
        apply(merge_doc(), Merge(("a", "b")))                       # no engine
    # different parents
    inner = Node(name="b", id="b", original_data=b"B")
    f = Node(name="f", id="f", is_folder=True, children=(inner,))
    a = Node(name="a", id="a", original_data=b"A")
    doc = Document(Node(name="root", id="root", is_folder=True, children=(a, f)))
    with pytest.raises(CommandError):
        apply(doc, Merge(("a", "b")), ENGINE)


# --- serialisation ---------------------------------------------------------

def test_split_merge_serialisation_roundtrip():
    assert command_from_dict(command_to_dict(Split("a"))) == Split("a")
    m = Merge(("a", "b"))
    back = command_from_dict(command_to_dict(m))
    assert back == m and isinstance(back.node_ids, tuple)


# --- M-2 (QS-Gegenprüfung 2026-11-04): Split/Merge silently dropped tags, VZ and
# dpi_original — tag views / Stichwortverzeichnis lost entries without any hint.

def test_split_carries_tags_vz_and_dpi_original():
    a = Node(name="a", id="a", pdf_length=3, original_data=b"P1|P2|P3",
             tags=("Steuer", "2024"), vz_start=2024, vz_end=2025, dpi_original=300)
    doc = Document(Node(name="root", id="root", is_folder=True, children=(a,)))
    d1 = apply(doc, Split("a"), ENGINE)
    for part in d1.root.children:
        assert part.tags == ("Steuer", "2024")
        assert (part.vz_start, part.vz_end) == (2024, 2025)
        assert part.dpi_original == 300
        assert part.id != "a"  # parts are NEW nodes, never id clones


def test_split_committed_carries_tags_and_vz():
    a = Node(name="a", id="a", pdf_length=2, original_data=None,
             current_data=b"C1|C2", is_compressed=True, compression_method="jpg",
             tags=("Beleg",), vz_start=2023, vz_end=2023)
    doc = Document(Node(name="root", id="root", is_folder=True, children=(a,)))
    d1 = apply(doc, Split("a"), ENGINE)
    for part in d1.root.children:
        assert part.tags == ("Beleg",)
        assert (part.vz_start, part.vz_end) == (2023, 2023)


def test_merge_unions_tags_and_spans_vz():
    a = Node(name="a", id="a", pdf_length=1, original_data=b"A",
             tags=("x", "y"), vz_start=2023, vz_end=2023)
    b = Node(name="b", id="b", pdf_length=1, original_data=b"B",
             tags=("y", "z"), vz_start=2024, vz_end=2025)
    doc = Document(Node(name="root", id="root", is_folder=True, children=(a, b)))
    d1 = apply(doc, Merge(("a", "b")), ENGINE)
    merged = d1.root.children[0]
    assert merged.tags == ("x", "y", "z")  # ordered union, no duplicates
    assert (merged.vz_start, merged.vz_end) == (2023, 2025)  # spanned


def test_merge_keeps_identical_tags_and_vz():
    a = Node(name="a", id="a", pdf_length=1, original_data=b"A",
             tags=("Steuer",), vz_start=2024, vz_end=2024)
    b = Node(name="b", id="b", pdf_length=1, original_data=b"B",
             tags=("Steuer",), vz_start=2024, vz_end=2024)
    doc = Document(Node(name="root", id="root", is_folder=True, children=(a, b)))
    d1 = apply(doc, Merge(("a", "b")), ENGINE)
    merged = d1.root.children[0]
    assert merged.tags == ("Steuer",)
    assert (merged.vz_start, merged.vz_end) == (2024, 2024)


def test_merge_without_any_vz_stays_none():
    a = Node(name="a", id="a", pdf_length=1, original_data=b"A")
    b = Node(name="b", id="b", pdf_length=1, original_data=b"B")
    doc = Document(Node(name="root", id="root", is_folder=True, children=(a, b)))
    merged = apply(doc, Merge(("a", "b")), ENGINE).root.children[0]
    assert merged.tags == () and merged.vz_start is None and merged.vz_end is None


# --- I-3 (QS 2026-11-04): SetNodeBytes must recompute pdf_length from the new bytes —
# a stale count makes the loader slice the NEXT node's pages into this one on reload.

def test_set_node_bytes_recomputes_pdf_length():
    from core.commands import SetNodeBytes
    a = Node(name="a", id="a", pdf_length=1, original_data=b"P1")
    doc = Document(Node(name="root", id="root", is_folder=True, children=(a,)))
    d1 = apply(doc, SetNodeBytes("a", b"N1|N2"), ENGINE)  # FakeEngine: 2 pages
    assert d1.find("a").pdf_length == 2


def test_set_node_bytes_without_engine_keeps_old_count():
    from core.commands import SetNodeBytes
    a = Node(name="a", id="a", pdf_length=1, original_data=b"P1")
    doc = Document(Node(name="root", id="root", is_folder=True, children=(a,)))
    d1 = apply(doc, SetNodeBytes("a", b"N1|N2"), None)  # no engine → keep, don't guess
    assert d1.find("a").pdf_length == 1


# --- audit R7
# --- R7-M2: committed + source merge must not be recompressible --------------
def test_merge_committed_with_source_is_not_recompressible():
    a = Node(name="a", id="a", pdf_length=1, original_data=b"a1")
    b = Node(name="b", id="b", pdf_length=1, original_data=None, current_data=b"Cb1",
             is_compressed=True, dpi_current=150, compression_method="jpg")
    d1 = apply(doc_of(a, b), Merge(("a", "b")), TOKENS)
    merged = d1.root.children[0]
    assert merged.no_compression is True
    with pytest.raises(CommandError):
        apply(d1, Compress(merged.id, dpi=150, method="jpg"), TOKENS)


# --- R7-L1: is_compressed implies dpi_current --------------------------------
def test_merge_committed_with_different_dpi_keeps_a_dpi():
    def committed(i, dpi, data):
        return Node(name=i, id=i, pdf_length=1, original_data=None, current_data=data,
                    is_compressed=True, dpi_current=dpi, compression_method="jpg")
    d1 = apply(doc_of(committed("a", 100, b"A"), committed("b", 150, b"B")),
               Merge(("a", "b")), TOKENS)
    m = d1.root.children[0]
    assert m.is_compressed is True and m.dpi_current == 100  # lowest = effective quality


# --- R7-L2 / L3: no silent no-ops, no empty folder ---------------------------
def test_split_of_a_single_page_says_so():
    d0 = doc_of(Node(name="a", id="a", pdf_length=1, original_data=b"ONE"))
    with pytest.raises(CommandError, match="eine Seite"):
        apply(d0, Split("a"), TOKENS)
    with pytest.raises(CommandError, match="eine Seite"):
        apply(d0, SplitInto("a", 5, False), TOKENS)


# --- mutation audit x3
# MU-2  core/commands.py:253  Merge.__post_init__ `if not isinstance(..., tuple)`
def test_merge_normalises_list_node_ids_to_hashable_tuple():
    m = Merge(["a", "b"])
    assert m.node_ids == ("a", "b") and isinstance(m.node_ids, tuple)
    assert hash(m) == hash(Merge(("a", "b")))
    assert m == Merge(("a", "b"))
