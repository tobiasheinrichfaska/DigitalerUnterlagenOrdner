# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""R2-03: untyped /JSONStructure values must not crash export or split strings."""
import io
from pypdf import PdfWriter, PdfReader
from formats.pdf_storage import PDFStorage


def _parse(node_data, pages=1):
    w = PdfWriter()
    for _ in range(pages):
        w.add_blank_page(100, 100)
    buf = io.BytesIO()
    w.write(buf)
    reader = PdfReader(io.BytesIO(buf.getvalue()))
    st = PDFStorage()
    node = st._parse_node(node_data, reader, [0], pages)
    return st, node


def test_tags_string_not_split_and_non_str_dropped():
    st, n = _parse({"name": "x", "pdf_length": 1, "tags": "xyz"})
    assert n.tags == [] and st.load_warnings
    st, n = _parse({"name": "x", "pdf_length": 1, "tags": [1, "b"]})
    assert n.tags == ["b"] and st.load_warnings


def test_non_string_name_and_status_coerced():
    st, n = _parse({"name": 5, "pdf_length": 1, "status": 3})
    assert n.name == "unnamed" and n.status == "" and len(st.load_warnings) == 2


def test_folder_tags_checked():
    st, n = _parse({"name": "f", "is_folder": True, "tags": {"a": 1}, "children": []})
    assert n.tags == [] and st.load_warnings


def test_valid_values_unchanged():
    st, n = _parse({"name": "x", "pdf_length": 1, "tags": ["a", "b"], "status": "erfasst"})
    assert n.tags == ["a", "b"] and n.status == "erfasst" and not st.load_warnings
