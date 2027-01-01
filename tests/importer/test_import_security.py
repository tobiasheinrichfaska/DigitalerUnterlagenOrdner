# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit finding 4: content-based import validation (magic-byte sniffing)."""

import zipfile
import pytest

from universal_importer import _not_importable, converters, UniversalImporter

verify = UniversalImporter.verify_content_matches_extension


def test_rejects_executable_masquerading_as_pdf():
    with pytest.raises(ValueError, match="EXE|Programm"):
        verify(b"MZ\x90\x00\x03\x00\x00\x00", ".pdf", "rechnung.pdf")


def test_rejects_elf_masquerading_as_png():
    with pytest.raises(ValueError, match="ELF"):
        verify(b"\x7fELF\x02\x01\x01\x00", ".png", "logo.png")


def test_rejects_script_shebang():
    with pytest.raises(ValueError, match="Skript|Shebang"):
        verify(b"#!/bin/sh\nrm -rf /", ".pdf", "evil.pdf")


def test_rejects_extension_content_mismatch():
    # PNG bytes claiming to be a JPEG.
    with pytest.raises(ValueError, match="Unerwarteter Inhalt"):
        verify(b"\x89PNG\r\n\x1a\n", ".jpg", "photo.jpg")


def test_accepts_matching_pdf():
    verify(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3", ".pdf", "ok.pdf")  # no raise


def test_accepts_matching_jpeg():
    verify(b"\xff\xd8\xff\xe0\x00\x10JFIF", ".jpg", "ok.jpg")  # no raise


def test_ambiguous_types_are_left_to_converter():
    # Office/zip/text have no leading-magic entry -> not pre-rejected here.
    verify(b"PK\x03\x04whatever", ".docx", "doc.docx")  # no raise
    verify(b"any text content", ".txt", "notes.txt")    # no raise


def test_not_importable_includes_reason():
    node = _not_importable("x.pdf", reason="unerwarteter Typ")
    assert node["children"] == []
    assert "nicht importierbar" in node["name"]
    assert "unerwarteter Typ" in node["name"]


# --- HTML/email link policy (xhtml2pdf link_callback) ---------------------
from universal_importer.converters import block_remote_link as block


@pytest.mark.parametrize("uri", [
    "http://evil.example/pixel.png",         # remote → tracking/SSRF
    "https://evil.example/x.png",
    "//evil.example/x.png",                  # protocol-relative
    "file:///C:/Windows/win.ini",            # local file → LFI
    "file:///etc/passwd",
    "C:\\Users\\me\\secret.pdf",             # absolute local path
    "/etc/shadow",                           # absolute posix path
    "../../secret.pdf",                       # relative path traversal
    "secret.pdf",                             # bare relative
    "ftp://host/x",                           # other scheme
])
def test_html_link_blocks_remote_and_local(uri):
    # Only self-contained inline content may load; everything else is dropped,
    # so a malicious HTML/.eml/.msg cannot embed a local file or call out. The result is
    # an inert data: placeholder — NEVER None (xhtml2pdf falls back to the original uri then;
    # see tests/importer/test_html_import_e2e.py).
    from universal_importer.converters import _BLOCKED_PLACEHOLDER
    assert block(uri, "") == _BLOCKED_PLACEHOLDER


@pytest.mark.parametrize("uri", [
    "data:image/png;base64,iVBORw0KGgo=",    # inline base64 image
    "DATA:image/png;base64,iVBORw0KGgo=",    # case-insensitive
    "cid:logo@mail",                          # MIME content-id (no FS/network)
    "  data:image/gif;base64,R0lGOD  ",      # surrounding whitespace tolerated
])
def test_html_link_allows_inline_only(uri):
    assert block(uri, "") == uri


# --- the gate also runs on the PATH branch (import dialog / OS drag) -------
def test_path_import_refuses_exe_masquerading_as_image(tmp_path):
    f = tmp_path / "foto.jpg"
    f.write_bytes(b"MZ\x90\x00 not an image at all")
    with pytest.raises(ValueError, match="EXE|Programm"):
        UniversalImporter.convert(str(f))


def test_path_import_refuses_magic_mismatch(tmp_path):
    f = tmp_path / "scan.pdf"
    f.write_bytes(b"GIF89a definitely not a pdf")
    with pytest.raises(ValueError, match="Unerwarteter Inhalt"):
        UniversalImporter.convert(str(f))


def test_path_import_still_accepts_a_real_file(tmp_path):
    from helpers import create_valid_pdf
    f = tmp_path / "ok.pdf"
    f.write_bytes(create_valid_pdf(pages=1))
    result = UniversalImporter.convert(str(f))
    assert result.data.getvalue().startswith(b"%PDF")


# --- the app's own single-file .pdf path (CoreApi, not convert()) ----------
# Found 2026-10-10 while building the manual-test samples (MT-05): a disguised EXE became an
# empty 0-page node, silently. Closed by the content check in core/sniff.py.
def test_app_import_refuses_exe_masquerading_as_pdf(tmp_path):
    from core.api import CoreApi
    f = tmp_path / "rechnung.pdf"
    f.write_bytes(b"MZ\x90\x00 not a pdf at all")
    api = CoreApi()
    session = api.open()["session"]
    resp = api.import_paths(session, [str(f)])
    assert resp["ok"] is False
    assert "Programm" in resp["error"]


# --- text/HTML render bound (audit 2026-06-16, finding #1) ----------------
from infra.limits import BOMB_CAP_BYTES
from universal_importer.converters import html_to_pdf, txt_to_pdf


def test_txt_to_pdf_rejects_oversized_input():
    # An oversized text file must be refused, not pin the worker. Build a string
    # one byte over the cap without materialising 500 MB of distinct content.
    huge = "a" * (BOMB_CAP_BYTES + 1)
    with pytest.raises(ValueError, match="zu groß"):
        txt_to_pdf(huge)
    with pytest.raises(ValueError, match="zu groß"):
        txt_to_pdf(huge.encode("ascii"))


def test_html_to_pdf_rejects_oversized_input():
    huge = b"<p>" + b"a" * (BOMB_CAP_BYTES + 1)
    with pytest.raises(ValueError, match="zu groß"):
        html_to_pdf(huge)


def test_exceeds_byte_cap_measures_str_in_utf8_bytes(monkeypatch):
    # F-4: a str must be capped by its UTF-8 BYTE length, not its char count.
    from universal_importer import converters
    monkeypatch.setattr(converters, "BOMB_CAP_BYTES", 10)
    assert converters._exceeds_byte_cap("ä" * 6) is True    # 6 chars, 12 bytes > 10
    assert converters._exceeds_byte_cap("a" * 6) is False   # 6 ASCII bytes < 10
    assert converters._exceeds_byte_cap(b"a" * 11) is True  # bytes measured directly
    assert converters._exceeds_byte_cap(b"a" * 9) is False


def test_txt_to_pdf_caps_multibyte_str_by_bytes(monkeypatch):
    from universal_importer import converters
    monkeypatch.setattr(converters, "BOMB_CAP_BYTES", 10)
    with pytest.raises(ValueError, match="zu groß"):
        converters.txt_to_pdf("ä" * 6)  # 12 bytes > 10-byte cap
    out = converters.txt_to_pdf("äa")    # 3 bytes ≤ cap → still renders
    assert out.data.getvalue().startswith(b"%PDF")


def test_txt_to_pdf_wraps_long_line_without_truncation():
    # A long single line (no spaces) must wrap onto multiple rows, keeping every
    # character — and finish quickly (the wrap is O(n), not O(n²)).
    line = "X" * 20_000
    result = txt_to_pdf(line)
    pdf = result.data.getvalue()
    assert pdf.startswith(b"%PDF")
    import fitz  # PyMuPDF
    with fitz.open(stream=pdf, filetype="pdf") as doc:
        text = "".join(page.get_text() for page in doc)
    assert text.count("X") == 20_000  # nothing dropped off the page edge


# --- Office content gate (security review 2026-11-25, H-4) ------------------------------
# scan_ooxml_external_targets() is fail-open for "not a ZIP" (legacy OLE has no .rels). Word
# picks its parser by CONTENT, so an RTF/MHT/HTML file named .docx slipped past the scan and
# could still pull a remote template (UNC NTLM leak / SSRF) on open. The extension must match
# the real container: ZIP for OOXML/ODF, OLE compound file for legacy .doc/.xls/.ppt.
_OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 8


@pytest.mark.parametrize("ext", [".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp"])
@pytest.mark.parametrize("payload", [
    rb"{\rtf1{\*\template \\attacker\share\evil.dotm}}",   # RTF with remote template
    b"MIME-Version: 1.0\r\nContent-Type: multipart/related",  # MHT
    b"<html><body><link rel=attachedTemplate href=x></body></html>",
    _OLE,                                                    # legacy file renamed to OOXML
])
def test_zip_based_office_extension_requires_zip_magic(ext, payload):
    with pytest.raises(ValueError, match="Unerwarteter Inhalt"):
        verify(payload, ext, "x" + ext)


@pytest.mark.parametrize("ext", [".doc", ".xls", ".ppt"])
@pytest.mark.parametrize("payload", [
    rb"{\rtf1{\*\template \\attacker\share\evil.dotm}}",
    b"<html><body>x</body></html>",
    b"PK\x03\x04" + b"\x00" * 12,                            # a ZIP named .doc
])
def test_legacy_office_extension_requires_ole_magic(ext, payload):
    with pytest.raises(ValueError, match="Unerwarteter Inhalt"):
        verify(payload, ext, "x" + ext)


@pytest.mark.parametrize("ext", [".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp"])
def test_real_zip_office_files_pass_the_gate(ext):
    verify(b"PK\x03\x04" + b"\x14\x00\x06\x00" + b"\x00" * 8, ext, "ok" + ext)


@pytest.mark.parametrize("ext", [".doc", ".xls", ".ppt"])
def test_real_ole_office_files_pass_the_gate(ext):
    verify(_OLE, ext, "ok" + ext)


def test_path_import_refuses_rtf_disguised_as_docx(tmp_path):
    f = tmp_path / "Rechnung.docx"
    f.write_bytes(rb"{\rtf1{\*\template \\attacker\share\evil.dotm}}")
    with pytest.raises(ValueError, match="Unerwarteter Inhalt"):
        UniversalImporter.convert(str(f))


def test_txt_to_pdf_rejects_page_bomb_quickly():
    # R1-05: 5M newlines are only 5 MB (under any byte cap) but ~100k pages.
    import time
    t = time.thread_time()
    with pytest.raises(ValueError, match="zu groß"):
        txt_to_pdf("\n" * 5_000_000)
    assert time.thread_time() - t < 30


def test_text_and_html_have_their_own_lower_byte_cap():
    from universal_importer import converters
    assert converters.TEXT_CAP_BYTES < BOMB_CAP_BYTES
    big = b"a" * (converters.TEXT_CAP_BYTES + 1)
    with pytest.raises(ValueError, match="zu groß"):
        txt_to_pdf(big)
    with pytest.raises(ValueError, match="zu groß"):
        html_to_pdf(b"<p>" + big)


def test_txt_page_cap_is_inclusive(monkeypatch):
    # NF-03: exactly MAX_TEXT_PAGES pages are allowed (was off-by-one: max-1).
    from universal_importer import converters
    monkeypatch.setattr(converters, "MAX_TEXT_PAGES", 2)
    txt_to_pdf("x\n" * 105)  # 53 lines/page -> 2 pages
    with pytest.raises(ValueError, match="zu groß"):
        txt_to_pdf("x\n" * 107)  # 3 pages


def test_html_has_a_page_cap_too(monkeypatch):
    # NF-03: the "plus a page cap" comment now holds for HTML as well.
    from universal_importer import converters
    monkeypatch.setattr(converters, "MAX_TEXT_PAGES", 2)
    html_to_pdf("<p>kurz</p>")
    many = "".join(f"<p style='page-break-after:always'>{i}</p>" for i in range(5))
    with pytest.raises(ValueError, match="zu groß"):
        html_to_pdf(many)


# --- audit v3 (F)
@pytest.mark.parametrize("target", ["/\\h\\s\\t.dotm", "\\/h/s/t.dotm", "http:\\\\h\\t.dotm"])
def test_f5_slash_variants_flagged(tmp_path, target):
    p = tmp_path / "x.docx"
    rels = ('<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="r1" Type="http://x/attachedTemplate" TargetMode="External" Target="%s"/></Relationships>'
            % target.replace("&", "&amp;"))
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("word/_rels/settings.xml.rels", rels)
    assert converters.scan_ooxml_external_targets(str(p)) == target


# --- audit ST
_BODY = ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
         '<Relationship Id="r1" Type="x/styles" Target="styles.xml"/></Relationships>')
_BOMB = ('<?xml version="1.0"?><!DOCTYPE r [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;&a;">]>'
         + _BODY)


def _docx(tmp_path, rels: bytes):
    p = tmp_path / "t.docx"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("word/_rels/document.xml.rels", rels)
    return str(p)


@pytest.mark.parametrize("raw", [
    _BOMB.encode("utf-8"),
    _BOMB.replace("DOCTYPE", "doctype").replace("ENTITY", "entity").encode("utf-8"),
    b"\xff\xfe" + _BOMB.encode("utf-16-le"),
    b"\xfe\xff" + _BOMB.encode("utf-16-be"),
    _BOMB.encode("utf-16-le"),
    _BOMB.encode("utf-16-be"),
])
def test_rels_with_doctype_is_refused(tmp_path, raw):
    assert converters.scan_ooxml_external_targets(_docx(tmp_path, raw)) == converters.SCAN_UNREADABLE


def test_plain_rels_still_ok(tmp_path):
    assert converters.scan_ooxml_external_targets(_docx(tmp_path, _BODY.encode())) is None
