# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""core/sniff.py — content-based file detection (pure, no UI)."""
import io
import subprocess
import sys
import zipfile
from pathlib import Path

import pikepdf
import pytest

from core import sniff
from helpers import create_valid_pdf


def _zip(member="a.txt", payload=b"hallo", method=zipfile.ZIP_DEFLATED) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", method) as z:
        z.writestr(member, payload)
    return buf.getvalue()


def _pdf(**save) -> bytes:
    with pikepdf.new() as pdf:
        pdf.add_blank_page()
        buf = io.BytesIO()
        pdf.save(buf, **save)
        return buf.getvalue()


def _structured(objstm: bool) -> bytes:
    with pikepdf.new() as pdf:
        pdf.add_blank_page()
        pdf.docinfo["/JSONStructure"] = '{"name": "root", "children": []}'
        buf = io.BytesIO()
        mode = pikepdf.ObjectStreamMode.generate if objstm else pikepdf.ObjectStreamMode.disable
        pdf.save(buf, object_stream_mode=mode, compress_streams=True)
        return buf.getvalue()


def test_module_imports_no_heavy_or_ui_libraries():
    code = ("import sys, core.sniff; "
            "bad = {'pikepdf','pypdf','PIL','webview','fitz','pypdfium2'} & set(sys.modules); "
            "sys.exit(1 if bad else 0)")
    root = Path(__file__).resolve().parents[2]
    assert subprocess.run([sys.executable, "-c", code], cwd=root).returncode == 0


def test_empty():
    assert sniff.sniff_bytes(b"", ".pdf").kind == sniff.EMPTY


@pytest.mark.parametrize("head", [
    b"MZ\x90\x00", b"\x7fELF\x02", b"\xca\xfe\xba\xbe", b"\xcf\xfa\xed\xfe",
    b"\xfe\xed\xfa\xce", b"#!/bin/sh\n",
])
@pytest.mark.parametrize("ext", [".pdf", ".belegtool", ""])
def test_executables_are_dangerous_whatever_the_extension(head, ext):
    data = head + b"\x00" * 20 + _pdf()  # even with a PDF header close behind
    result = sniff.sniff_bytes(data, ext)
    assert result.kind == sniff.DANGEROUS and result.label and not result.repairable


@pytest.mark.parametrize("data", [
    _pdf(),
    _pdf() + b"\n",
    _pdf() + b"\x00" * 5000,                      # padded
    _pdf() + b"junk after the end marker " * 200,  # trailing garbage
    b"\xef\xbb\xbf" + _pdf(),                      # BOM / blank lines are harmless
    b"\r\n" + _pdf(),
    # incremental update (what signing tools and form fillers append)
    _pdf() + b"7 0 obj\n<< /Type /Sig >>\nendobj\nxref\n0 1\ntrailer\n<<>>\nstartxref\n9\n%%EOF\n",
    _pdf() + b"7 0 obj\n<<>>\nendobj\nstartxref\n9\n%%EOF\n" + b"\x00" * 3000,
], ids=["plain", "newline", "nul-pad", "trailing-junk", "bom", "blank-line", "incremental", "incr-pad"])
def test_common_real_world_pdfs_are_accepted(data):
    result = sniff.sniff_bytes(data, ".pdf")
    assert (result.kind, result.defects) == (sniff.PDF, ())


def test_zip_attachment_inside_a_pdf_is_not_a_polyglot():
    with pikepdf.new() as pdf:
        pdf.add_blank_page()
        pdf.attachments["a.zip"] = _zip()
        buf = io.BytesIO()
        pdf.save(buf, compress_streams=False, stream_decode_level=pikepdf.StreamDecodeLevel.none)
    assert b"PK\x05\x06" in buf.getvalue()
    assert sniff.sniff_bytes(buf.getvalue(), ".pdf").defects == ()


@pytest.mark.parametrize("data, defect", [
    (_pdf() + _zip(), "polyglot"),
    (_pdf() + _zip() + b"\n\n", "polyglot"),
    (_pdf() + _zip() + b"trailing", "polyglot"),
    (b"HTTP/1.1 200 OK\r\n\r\n<x>" + _pdf(), "prefix"),
    (b"x" * 3000 + _pdf(), "prefix"),
    (_pdf()[:-40], "no_eof"),
    (_pdf() + b"7 0 obj\n<< /Length 900 >>\nstream\nabc", "no_eof"),  # cut incremental update
], ids=["appended-zip", "appended-zip-newline", "appended-zip-tail", "lead", "lead-far", "cut", "cut-update"])
def test_ambiguous_or_damaged_pdfs_are_flagged_and_repairable(data, defect):
    result = sniff.sniff_bytes(data, ".pdf")
    assert result.kind == sniff.PDF and defect in result.defects and result.repairable


def test_zip_then_pdf_is_a_polyglot():
    result = sniff.sniff_bytes(_zip() + _pdf(), ".pdf")
    assert result.kind == sniff.PDF and "polyglot" in result.defects


def test_zip_with_a_stored_pdf_member_is_just_a_zip():
    data = _zip("r.pdf", _pdf(), zipfile.ZIP_STORED)
    assert sniff.sniff_bytes(data, ".zip") == sniff.Sniff(sniff.ZIP)
    assert sniff.sniff_bytes(data, ".pdf") == sniff.Sniff(sniff.ZIP)


@pytest.mark.parametrize("objstm", [False, True])
def test_belegtool_is_recognised_also_inside_object_streams(objstm):
    data = _structured(objstm)
    assert (b"/JSONStructure" in data) is not objstm
    assert sniff.sniff_bytes(data, ".pdf").kind == sniff.BELEGTOOL


def test_structure_scan_of_object_streams_is_size_capped(monkeypatch):
    monkeypatch.setattr(sniff, "STRUCTURE_SCAN_CAP", 10)
    assert sniff.has_structure(_structured(True)) is False


@pytest.mark.parametrize("data, ext, kind", [
    (_zip(), ".zip", sniff.ZIP),
    (_zip(), ".pdf", sniff.ZIP),
    (b"From: a@b.de\r\nSubject: x\r\n\r\n%PDF-1.4 quoted", ".eml", sniff.MAIL),
    (b"Received: x\r\nFrom: a@b.de\r\nSubject: x\r\n\r\nhi", ".pdf", sniff.MAIL),
    (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + "__substg1.0_".encode("utf-16-le"), ".pdf", sniff.MAIL),
    (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 32, ".pdf", sniff.OTHER),
    (b"hello world", ".pdf", sniff.OTHER),
    (b"Subject: only one line that looks like a header\r\n\r\nhi", ".pdf", sniff.OTHER),
    (b"Date: Fri, 1 Jan 2027\r\nContent-Type: text/html\r\n\r\nFrom: me", ".pdf", sniff.OTHER),
    (b"GIF89a....", ".pdf", sniff.OTHER),
    (_pdf(), ".zip", sniff.PDF),
    (_pdf(), "", sniff.PDF),
])
def test_kind_follows_the_content(data, ext, kind):
    assert sniff.sniff_bytes(data, ext).kind == kind


def test_a_tar_whose_first_member_name_starts_with_mz_is_not_an_executable():
    data = b"MZ-report.pdf".ljust(257, b"\x00") + b"ustar" + b"\x00" * 250
    assert sniff.sniff_bytes(data, ".tar").kind != sniff.DANGEROUS


def test_strip_for_repair_removes_prefix_and_appended_zip():
    pdf = _pdf()
    assert sniff.strip_for_repair(b"junk" + pdf) == pdf
    cleaned = sniff.strip_for_repair(pdf + _zip())
    assert cleaned.startswith(b"%PDF-") and b"PK\x05\x06" not in cleaned
    assert sniff.strip_for_repair(_zip() + pdf).startswith(b"%PDF-")
