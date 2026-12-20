# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit round 8: URI outline entries are not carried, the tokeniser cache does not outlive a redaction."""

import io

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name, String

from core.redaction import RedactionError
from formats import redact_copy as rc
from formats.redact_pdf import redact_pdf
from tests.redact_support import leaks
from tests.test_redact_audit7 import TOP, _doc, _item, _link, _outline, _save, _titles

MARK = "ZQURITITLEZQ"


def _uri_doc():
    pdf = _doc()
    P = [p.obj for p in pdf.pages]
    uri = _item(pdf, MARK + " beschreibt Geschwaerztes", A=Dictionary(S=Name.URI, URI=String("http://x.example/" + MARK)))
    _link(pdf, uri, [_item(pdf, "kid", Array([P[2], Name.Fit]))])
    _outline(pdf, [uri, _item(pdf, "k", Array([P[3], Name.Fit]))])
    return pdf


def test_uri_entry_title_and_uri_never_reach_the_result_kids_move_up():
    out = redact_pdf(_save(_uri_doc()), TOP)
    assert _titles(out) == ["kid", "k"]
    assert leaks(out, [MARK]) == {}


def test_prove_outline_refuses_a_uri_entry_on_its_own():
    src = _uri_doc()
    kept = rc.KeptPages({src.pages[i].obj.objgen: i - 1 for i in range(1, 5)})
    dst = _doc(4)  # a faulty builder that carried the URI entry (title + action) into the result
    _outline(dst, [_item(dst, MARK, A=Dictionary(S=Name.URI, URI=String("http://x.example/")))])
    with pytest.raises(RedactionError):
        rc.prove_outline(dst, {0}, src, kept)
    with pytest.raises(RedactionError):  # also without the source: no URI action in an outline at all
        rc.prove_outline(dst, {0})


def test_tokeniser_cache_is_empty_after_a_redaction():
    pdf = _doc()
    pdf.pages[1].obj.Contents = pdf.make_stream(b"0 0 m 5 5 l S")
    rc._tokenised_usage.cache_clear()
    redact_pdf(_save(pdf), TOP)
    assert rc._tokenised_usage.cache_info().currsize == 0


def test_tokeniser_cache_is_empty_after_a_failed_redaction():
    pdf = _doc()
    pdf.pages[1].obj.Contents = pdf.make_stream(b"0 0 m 5 5 l S")
    rc._tokenised_usage.cache_clear()
    rc._content_usage(b"/F1 12 Tf (x) Tj")
    with pytest.raises(RedactionError):
        redact_pdf(_save(pdf), [(99, 0.0, 0.0, 1.0, 1.0)])
    assert rc._tokenised_usage.cache_info().currsize == 0
