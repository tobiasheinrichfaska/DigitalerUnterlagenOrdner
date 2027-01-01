# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""No library text and no document text in refusals: every unexpected error becomes a German message."""
import ast
import re
from pathlib import Path

import pikepdf
import pytest

from core.redaction import RedactionError, WARNING_TEXTS
from formats import redact_copy as rc
from formats import redact_pdf as rp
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


# --- audit round 78: the English window showed the refusals in German, and one named a button that does not exist
ROOT = Path(__file__).resolve().parents[2]
EN = (ROOT / "webui" / "src" / "i18n" / "en.js").read_text(encoding="utf-8")


def _fixed_texts(path: Path):
    """Every fixed text a RedactionError of this file is raised with."""
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "RedactionError" and node.args:
            arg = node.args[0]
            if isinstance(arg, ast.Constant):
                yield arg.value


def test_every_fixed_refusal_is_in_the_english_table():
    """The UI translates backend texts by their German wording; a text missing in en.js shows German."""
    files = [*sorted((ROOT / "formats").glob("redact_*.py")), ROOT / "core" / "redaction.py"]
    texts = {t for f in files for t in _fixed_texts(f)}
    assert len(texts) > 30
    texts |= {*rc._REFUSALS.values(), *rc.PAGE_TREE_MESSAGES.values(), *WARNING_TEXTS, rp._TOO_MANY_PAGES,
              rc.field_refusal("Formularfeld"), rc.field_refusal("Anmerkung"), *_errors_of_redact()}
    missing = sorted(t for t in texts - {"unknown session"} if f"'{t}':" not in EN)
    assert not missing, missing


def _errors_of_redact():
    """The fixed ``error`` texts CoreApi.redact answers itself."""
    tree = ast.parse((ROOT / "core" / "api.py").read_text(encoding="utf-8"))
    for fn in ast.walk(tree):
        if isinstance(fn, ast.FunctionDef) and "redact" in fn.name:
            for d in ast.walk(fn):
                if isinstance(d, ast.Dict):
                    yield from (v.value for k, v in zip(d.keys, d.values)
                                if getattr(k, "value", None) == "error" and isinstance(v, ast.Constant))


def test_a_refusal_names_the_way_out_as_the_panel_calls_it():
    panel = (ROOT / "webui" / "src" / "RedactionPanel.jsx").read_text(encoding="utf-8")
    for text in (rc.field_refusal("Formularfeld"), rc.field_refusal("Anmerkung"), rc._REFUSALS["annots"]):
        name = re.search("„([^“]+)“", text).group(1)
        assert f"t('{name}" in panel, text
