# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit round 9 (2026-12-18).

F1: equal text on an independent object of a kept page is no reason to refuse; shared objects still are.
F2: annotations without /AP on a kept page keep their (pdfium-made) look when the document had an /AcroForm.
F3: /Lang is carried only as a short language tag.
F4: a lowered resolution on an oversized page is reported as warning ``reduced_resolution``."""

import io

import pikepdf
import pypdfium2 as pdfium
import pytest
from pikepdf import Array, Dictionary, Name, String
from PIL import ImageChops

from core.redaction import RedactionError, redaction_warnings
from formats import redact_pdf as rp
from formats.redact_pdf import redact_pdf
from tests.helpers import pdfium_locked

BOX = [(0, 0.0, 0.0, 1.0, 0.2)]


def _save(pdf):
    b = io.BytesIO()
    pdf.save(b)
    return b.getvalue()


def _pages(n=3):
    pdf = pikepdf.Pdf.new()
    for _ in range(n):
        pdf.add_blank_page(page_size=(300, 300))
    return pdf


@pdfium_locked
def _render(data, i):
    d = pdfium.PdfDocument(data)
    try:
        return d[i].render(scale=1, may_draw_forms=True).to_pil().convert("RGB")
    finally:
        d.close()


def test_equal_stamp_text_on_two_pages_is_not_refused():
    pdf = _pages()
    for i in (0, 1):
        a = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Stamp, Rect=Array([10, 10, 60, 60]),
                                         Contents=String("Bezahlt")))
        pdf.pages[i].obj.Annots = Array([a])
    out = redact_pdf(_save(pdf), BOX)
    with pikepdf.open(io.BytesIO(out)) as p:
        assert len(p.pages) == 3
        assert str(p.pages[1].obj.Annots[0].Contents) == "Bezahlt"


def test_one_stamp_object_on_a_kept_and_a_burned_page_stays_on_the_kept_page():
    pdf = _pages()
    a = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Stamp, Rect=Array([10, 10, 60, 60]),
                                     Contents=String("Bezahlt")))
    for i in (0, 1):
        pdf.pages[i].obj.Annots = Array([a])
    out = redact_pdf(_save(pdf), BOX)
    with pikepdf.open(io.BytesIO(out)) as p:
        assert str(p.pages[1].obj.Annots[0].Contents) == "Bezahlt"
        assert "/Annots" not in p.pages[0].obj


def test_same_named_fields_with_equal_values_on_two_pages_are_not_refused():
    pdf = _pages()
    fields = []
    for i in (0, 1):
        a = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, FT=Name.Tx, T=String("name"),
                                         V=String("Max Mustermann"), Rect=Array([10, 10, 100, 30])))
        fields.append(a)
        pdf.pages[i].obj.Annots = Array([a])
    pdf.Root.AcroForm = Dictionary(Fields=Array(fields))
    out = redact_pdf(_save(pdf), BOX)
    with pikepdf.open(io.BytesIO(out)) as p:
        assert str(p.pages[1].obj.Annots[0].V) == "Max Mustermann"


def test_shared_widget_object_on_both_pages_never_keeps_its_value():
    pdf = _pages()
    a = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, FT=Name.Tx, T=String("x"),
                                     V=String("GEHEIM"), Rect=Array([10, 10, 100, 30])))
    for i in (0, 1):
        pdf.pages[i].obj.Annots = Array([a])
    pdf.Root.AcroForm = Dictionary(Fields=Array([a]))
    try:
        out = redact_pdf(_save(pdf), BOX)
    except RedactionError as e:
        assert "GEHEIM" not in str(e)
        return
    assert b"GEHEIM" not in out


def test_shared_parent_field_value_never_survives():
    pdf = _pages()
    parent = pdf.make_indirect(Dictionary(FT=Name.Tx, T=String("p"), V=String("GEHEIM")))
    kids = []
    for i in (0, 1):
        k = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, Parent=parent,
                                         Rect=Array([10, 10, 100, 30])))
        kids.append(k)
        pdf.pages[i].obj.Annots = Array([k])
    parent.Kids = Array(kids)
    pdf.Root.AcroForm = Dictionary(Fields=Array([parent]))
    try:
        out = redact_pdf(_save(pdf), BOX)
    except RedactionError as e:
        assert "GEHEIM" not in str(e)
        return
    assert b"GEHEIM" not in out


def test_refusal_names_the_kind_of_object_not_the_value():
    from formats import redact_copy as rc
    msg = rc.field_refusal("Formularfeld")
    assert "Formularfeld" in msg and "Selbstprüfung" in msg


def test_annots_without_ap_keep_their_look_when_the_document_had_an_acroform():
    pdf = _pages()
    for i in (0, 1):
        a = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Square, Rect=Array([20, 20, 120, 120]),
                                         C=Array([1, 0, 0]), IC=Array([0, 1, 0]), F=4))
        pdf.pages[i].obj.Annots = Array([a])
    pdf.Root.AcroForm = Dictionary(Fields=Array([]), NeedAppearances=True)
    data = _save(pdf)
    out = redact_pdf(data, BOX)
    assert ImageChops.difference(_render(data, 1), _render(out, 1)).getbbox() is None
    with pikepdf.open(io.BytesIO(out)) as p:
        assert "/AcroForm" in p.Root


def test_no_acroform_is_invented_when_the_original_had_none():
    pdf = _pages()
    a = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Square, Rect=Array([20, 20, 120, 120])))
    pdf.pages[1].obj.Annots = Array([a])
    out = redact_pdf(_save(pdf), BOX)
    with pikepdf.open(io.BytesIO(out)) as p:
        assert "/AcroForm" not in p.Root


@pytest.mark.parametrize("lang,kept", [("de-DE", True), ("en", True), ("x" * 40, False),
                                         ("ZQLANG secret text", False), ("", False)])
def test_lang_only_as_short_tag(lang, kept):
    pdf = _pages()
    pdf.Root.Lang = String(lang)
    out = redact_pdf(_save(pdf), BOX)
    with pikepdf.open(io.BytesIO(out)) as p:
        assert ("/Lang" in p.Root) is kept
        if kept:
            assert str(p.Root.Lang) == lang


def test_reduced_resolution_is_reported(monkeypatch):
    from belegtool_compress import pixels
    monkeypatch.setattr(pixels, "capped_dpi_for_size", lambda w, h, dpi: 40)
    rp.take_notes()
    redact_pdf(_save(_pages()), BOX)
    assert rp.take_notes()["reduced_pages"] == [0]
    assert rp.take_notes()["reduced_pages"] == []  # taken once


def test_normal_resolution_reports_nothing():
    rp.take_notes()
    redact_pdf(_save(_pages()), BOX)
    assert rp.take_notes()["reduced_pages"] == []


def test_reduced_resolution_warning_text_and_details():
    ws = [w for w in redaction_warnings({"reduced_pages": [0, 2]}) if w["code"] == "reduced_resolution"]
    assert len(ws) == 1 and ws[0]["details"] == ["1", "3"]
    assert "reduced_resolution" not in [w["code"] for w in redaction_warnings({"reduced_pages": []})]


def test_api_answer_carries_the_reduced_resolution_warning(monkeypatch):
    from belegtool_compress import pixels
    import os
    import tempfile

    from core.api import CoreApi
    from tests.redact_support import TEXT_BOX, make_marker_pdf, rd
    monkeypatch.setattr(pixels, "capped_dpi_for_size", lambda w, h, dpi: 40)
    api = CoreApi()
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "o.pdf")
        open(p, "wb").write(make_marker_pdf())
        sid = api.open(path=p)["session"]
        nid = [n.id for n in api._sessions[sid].document.root.iter() if not n.is_folder][0]
        r = rd(api, sid, nid, [[0, *TEXT_BOX]], confirmed=True)
        assert r["ok"], r
        assert "reduced_resolution" in [w["code"] for w in r["warnings"]]
