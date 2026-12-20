# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""A page tree that lists the SAME page object twice with a matching /Count must be refused by the redaction and
the pattern search. pikepdf's default open (``inherit_page_attributes=True``) silently gives the second occurrence
its own copy, so a check on that repaired tree saw two distinct pages and redacted one of them while the other one
kept the secret text and its content stream (found 2026-12-20)."""

import io

import pikepdf
import pytest

from core.api import CoreApi
from core.redaction import Region, RedactionError
from formats.redact_find import find_matches
from formats.redact_pdf import redact_pdf
from redact_support import rd

SECRET = "DE89370400440532013000"  # a valid IBAN, so the pattern search would offer it
BOX = (0.05, 0.05, 0.6, 0.2)


def _raw_pdf(objs: dict) -> bytes:
    out = io.BytesIO()
    out.write(b"%PDF-1.7\n")
    off = {}
    for n in sorted(objs):
        off[n] = out.tell()
        out.write(b"%d 0 obj\n" % n + objs[n] + b"\nendobj\n")
    xref = out.tell()
    size = max(objs) + 1
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % size)
    for n in range(1, size):
        out.write(b"%010d 00000 n \n" % off[n])
    out.write(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (size, xref))
    return out.getvalue()


def _page(contents: int, parent: int = 2) -> bytes:
    return (b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 612 792] /Contents %d 0 R "
            b"/Resources << /Font << /F1 5 0 R >> >> >>" % (parent, contents))


def _stream(text: str) -> bytes:
    data = f"BT /F1 24 Tf 72 700 Td ({text}) Tj ET".encode()
    return b"<< /Length %d >>\nstream\n" % len(data) + data + b"\nendstream"


def _doc(kind: str) -> bytes:
    objs = {1: b"<< /Type /Catalog /Pages 2 0 R >>", 3: _page(4), 4: _stream(SECRET),
            5: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"}
    if kind == "twice":
        objs[2] = b"<< /Type /Pages /Kids [3 0 R 3 0 R] /Count 2 >>"
    elif kind == "around_other":
        objs[2] = b"<< /Type /Pages /Kids [3 0 R 6 0 R 3 0 R] /Count 3 >>"
        objs[6], objs[7] = _page(7), _stream("harmlos")
    elif kind == "nested":  # the second occurrence sits in an intermediate /Pages node
        objs[2] = b"<< /Type /Pages /Kids [3 0 R 6 0 R] /Count 2 >>"
        objs[6] = b"<< /Type /Pages /Parent 2 0 R /Kids [3 0 R] /Count 1 >>"
    elif kind == "inherited":  # positive control: legitimate inheritance, every page once
        objs[2] = (b"<< /Type /Pages /Kids [3 0 R 6 0 R] /Count 2 /MediaBox [0 0 612 792] "
                   b"/Resources << /Font << /F1 5 0 R >> >> >>")
        objs[3] = b"<< /Type /Page /Parent 2 0 R /Contents 4 0 R >>"
        objs[6], objs[7] = b"<< /Type /Page /Parent 2 0 R /Contents 7 0 R >>", _stream("harmlos")
    return _raw_pdf(objs)


DUPLICATES = [("twice", 2), ("around_other", 3), ("nested", 2)]


def _cases():
    for kind, n in DUPLICATES:
        for page in range(n):
            yield kind, page


def test_the_fixture_really_lists_one_page_object_twice():
    with pikepdf.open(io.BytesIO(_doc("twice")), inherit_page_attributes=False) as pdf:
        kids = [k.objgen for k in pdf.Root.Pages.Kids]
    assert kids[0] == kids[1]


@pytest.mark.parametrize("kind,page", list(_cases()))
def test_duplicate_page_with_matching_count_is_refused(kind, page):
    with pytest.raises(RedactionError, match="Seitenbaum"):
        redact_pdf(_doc(kind), [Region(page, *BOX)])


@pytest.mark.parametrize("kind", [k for k, _ in DUPLICATES])
def test_duplicate_page_is_refused_by_the_pattern_search(kind):
    with pytest.raises(RedactionError, match="Seitenbaum"):
        find_matches(_doc(kind))


@pytest.mark.parametrize("mode", ["copy", "replace"])
def test_duplicate_page_is_refused_through_core_api(tmp_path, mode):
    p = tmp_path / "doppelt.pdf"
    p.write_bytes(_doc("twice"))
    api = CoreApi()
    sid = api.open()["session"]
    nid = api.import_paths(sid, [str(p)])["tree"]["children"][0]["id"]
    before = api._sessions[sid].document
    r = rd(api, sid, nid, [[0, *BOX]], mode=mode, confirmed=True)
    assert r["ok"] is False and "Seitenbaum" in r.get("error", "")
    assert api._sessions[sid].document is before
    assert api.find_redaction_matches(sid, nid)["ok"] is False


def test_inherited_page_attributes_still_redact_and_remove_the_text():
    out = redact_pdf(_doc("inherited"), [Region(0, *BOX)], markers=(SECRET,))
    assert SECRET.encode() not in out
    with pikepdf.open(io.BytesIO(out)) as pdf:
        assert len(pdf.pages) == 2
        assert all(SECRET.encode() not in o.read_bytes() for o in pdf.objects if isinstance(o, pikepdf.Stream))
    assert find_matches(_doc("inherited"))["page_count"] == 2
