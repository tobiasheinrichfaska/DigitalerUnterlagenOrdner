# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""No library text and no document text in refusals: every unexpected error becomes a German message."""
import pikepdf
import pytest

from core.redaction import RedactionError
from formats import redact_copy as rc
from formats.redact_pdf import redact_pdf
from redact_pdf_parts import blank_pages, PAGE_1, save_pdf, text_pages


# --- audit round 10
def test_unexpected_library_error_becomes_a_german_refusal_without_raw_text(monkeypatch):
    def boom(*a, **k):
        raise pikepdf.PdfError("parsed object: trailing data GEHEIM-Wert")
    monkeypatch.setattr(rc, "build_page", boom)
    pdf = blank_pages()
    with pytest.raises(RedactionError) as ei:
        redact_pdf(save_pdf(pdf), [(1, 0.0, 0.0, 1.0, 1.0)])
    msg = str(ei.value)
    assert "GEHEIM" not in msg and "trailing" not in msg and "PdfError" not in msg


def test_unexpected_error_outside_the_copy_step_is_wrapped_too(monkeypatch):
    def boom(*a, **k):
        raise pikepdf.PdfError("trailing data GEHEIM-Wert")
    monkeypatch.setattr(rc, "plan_page", boom)
    pdf = blank_pages(3)
    with pytest.raises(RedactionError) as ei:
        redact_pdf(save_pdf(pdf), PAGE_1)
    assert "GEHEIM" not in str(ei.value) and "trailing" not in str(ei.value)


# --- audit round 11
# --- F5: messages, parent type ------------------------------------------------------------------------
def test_unreadable_pdf_message_has_no_library_text(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("LIBTEXT Maximum page tree depth reached")
    monkeypatch.setattr(pikepdf, "open", boom)
    with pytest.raises(RedactionError) as ei:
        redact_pdf(b"%PDF-1.4\n", PAGE_1)
    assert "LIBTEXT" not in str(ei.value) and "page tree depth" not in str(ei.value)


def test_raster_failure_message_has_no_library_text(monkeypatch):
    import belegtool_compress.raster as raster

    def boom(*a, **k):
        raise RuntimeError("LIBTEXT pdfium says")
    monkeypatch.setattr(raster, "open_pdf", boom)
    with pytest.raises(RedactionError) as ei:
        redact_pdf(save_pdf(text_pages()), PAGE_1)
    assert "LIBTEXT" not in str(ei.value)
