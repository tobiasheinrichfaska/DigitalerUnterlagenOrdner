# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""What is this file really? Content decides, the extension is only a hint.

Pure and light (stdlib only; pikepdf is imported on demand for object streams).
A defective PDF is never opened silently: the caller refuses it and offers a repair.
"""
import io
import os
import re
from dataclasses import dataclass

PDF, BELEGTOOL, ZIP, MAIL = "pdf", "belegtool", "zip", "mail"
DANGEROUS, EMPTY, OTHER = "dangerous", "empty", "other"

POLYGLOT, PREFIX, NO_EOF = "polyglot", "prefix", "no_eof"

# German source texts (keys of webui/src/i18n/en.js) for the reason a PDF is refused.
DEFECT_TEXT = {
    POLYGLOT: "Datei ist zugleich PDF und ZIP-Archiv",
    PREFIX: "zusätzliche Daten vor dem PDF-Anfang",
    NO_EOF: "Datei ist unvollständig (PDF-Ende fehlt)",
}

PDF_EXTENSIONS = (".pdf", ".belegtool")
MAIL_EXTENSIONS = (".eml", ".msg")

# Largest file whose compressed object streams are opened to look for the structure.
STRUCTURE_SCAN_CAP = 200 * 1024 * 1024

_HEADER = b"%PDF-"
_EOF = b"%%EOF"
_HARMLESS_LEAD = b" \t\r\n\f\x00"
_BOM = b"\xef\xbb\xbf"
_DANGEROUS = (
    (b"MZ", "Windows-Programm (EXE/DLL)"),
    (b"\x7fELF", "ELF-Binärdatei"),
    (b"\xca\xfe\xba\xbe", "Mach-O-/Java-Binärdatei"),
    (b"\xfe\xed\xfa\xce", "Mach-O-/Java-Binärdatei"),
    (b"\xfe\xed\xfa\xcf", "Mach-O-/Java-Binärdatei"),
    (b"\xce\xfa\xed\xfe", "Mach-O-/Java-Binärdatei"),
    (b"\xcf\xfa\xed\xfe", "Mach-O-/Java-Binärdatei"),
    (b"#!", "Skript (Shebang)"),
)
_ZIP_STARTS = (b"PK\x03\x04", b"PK\x05\x06")
_OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_MSG_MARKER = "__substg1.0_".encode("utf-16-le")
_MAIL_HEADER = re.compile(
    rb"^(?:From|To|Subject|Date|Received|Return-Path|MIME-Version|Content-Type|Message-ID|Delivered-To):",
    re.M | re.I)
# Headers only mail carries; "Content-Type" and "Date" also lead a saved HTTP response.
_MAIL_ONLY_HEADER = re.compile(
    rb"^(?:From|To|Subject|Received|Return-Path|MIME-Version|Message-ID|Delivered-To):",
    re.M | re.I)
# An object opened after the last %%EOF = an update that was never finished.
_OPEN_OBJECT = re.compile(rb"(?<![\d.])\d{1,10}[ \t\r\n]{1,4}\d{1,5}[ \t\r\n]{1,4}obj(?![a-z])")


@dataclass(frozen=True)
class Sniff:
    kind: str
    defects: tuple = ()
    label: str = ""  # what a dangerous file looks like

    @property
    def repairable(self) -> bool:
        return self.kind in (PDF, BELEGTOOL) and bool(self.defects)


def sniff_file(path: str) -> Sniff:
    with open(path, "rb") as f:
        data = f.read()
    return sniff_bytes(data, os.path.splitext(path)[1].lower())


def sniff_bytes(data: bytes, ext: str = "") -> Sniff:
    if not data:
        return Sniff(EMPTY)
    if data[257:262] != b"ustar":  # a tar starts with its first member's NAME
        for magic, label in _DANGEROUS:
            if data.startswith(magic):
                return Sniff(DANGEROUS, label=label)
    header = data.find(_HEADER)
    if data.startswith(_ZIP_STARTS):
        return _pdf(data, header) if _zip_then_pdf(data, header) else Sniff(ZIP)
    if header >= 0 and _harmless(data[:header]):
        return _pdf(data, header)
    if data.startswith(_OLE):
        return Sniff(MAIL) if ext == ".msg" or _MSG_MARKER in data else Sniff(OTHER)
    if ext in PDF_EXTENSIONS or not ext:
        if _looks_like_mail(data):
            return Sniff(MAIL)
        return _pdf(data, header) if header >= 0 else Sniff(OTHER)
    return Sniff(MAIL) if ext in MAIL_EXTENSIONS else Sniff(OTHER)


def has_structure(data: bytes) -> bool:
    """Whether a PDF carries the organizer's /JSONStructure."""
    if b"/JSONStructure" in data:
        return True
    if b"/ObjStm" not in data or len(data) > STRUCTURE_SCAN_CAP:
        return False
    try:  # another tool may have moved the Info dict into a compressed object stream
        import pikepdf
        with pikepdf.open(io.BytesIO(data), suppress_warnings=True) as pdf:
            return "/JSONStructure" in pdf.docinfo
    except Exception:
        return False


def strip_for_repair(data: bytes) -> bytes:
    """Cut what does not belong to the PDF: a leading block and an appended ZIP."""
    start = data.find(_HEADER)
    if start < 0:
        return data
    end = len(data)
    eocd = _appended_zip(data)
    if eocd is not None and eocd > start:
        end = eocd
    return data[start:end]


def _harmless(lead: bytes) -> bool:
    return not lead.removeprefix(_BOM).strip(_HARMLESS_LEAD)


def _pdf(data: bytes, header: int) -> Sniff:
    defects = []
    polyglot = data.startswith(_ZIP_STARTS) or _appended_zip(data) is not None
    if polyglot:
        defects.append(POLYGLOT)
    elif not _harmless(data[:header]):
        defects.append(PREFIX)
    last = data.rfind(_EOF)
    if last < 0 or (not polyglot and _OPEN_OBJECT.search(data, last + len(_EOF))):
        defects.append(NO_EOF)
    return Sniff(BELEGTOOL if has_structure(data) else PDF, tuple(defects))


def _eocd(data: bytes):
    """(end-record position, start of the archive, end of the archive) or None."""
    pos = data.rfind(b"PK\x05\x06", max(0, len(data) - 66_000))
    if pos < 0 or len(data) < pos + 22:
        return None
    size = int.from_bytes(data[pos + 12:pos + 16], "little")
    offset = int.from_bytes(data[pos + 16:pos + 20], "little")
    directory = pos - size
    if not size or directory < 0 or data[directory:directory + 4] != b"PK\x01\x02":
        return None
    end = pos + 22 + int.from_bytes(data[pos + 20:pos + 22], "little")
    return pos, max(0, directory - offset), end


def _appended_zip(data: bytes):
    """Start of a ZIP glued behind the PDF. A ZIP stored as an attachment sits inside a
    PDF object, so objects and the end marker still follow it — that one is fine."""
    found = _eocd(data)
    if found is None:
        return None
    pos, start, end = found
    at_end = end >= len(data.rstrip(_HARMLESS_LEAD))
    behind = pos > data.rfind(_EOF) or pos > data.rfind(b"endobj")
    return start if at_end or behind else None


def _zip_then_pdf(data: bytes, header: int) -> bool:
    if not 0 <= header < 1024:
        return False
    found = _eocd(data)
    return found is not None and data.rfind(_EOF) >= found[2]


def _looks_like_mail(data: bytes) -> bool:
    head = data[:4096]
    first = _MAIL_HEADER.match(head)
    if first is None or len(_MAIL_HEADER.findall(head)) < 2:
        return False
    header_block = re.split(rb"\r?\n\r?\n", head, maxsplit=1)[0]
    return _MAIL_ONLY_HEADER.search(header_block) is not None
