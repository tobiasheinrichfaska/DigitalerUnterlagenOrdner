# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
import io
from typing import NamedTuple

import pikepdf
from pypdf import PdfReader, PdfWriter
from pypdf.errors import PdfReadError
from pypdf.generic import NameObject
from infra.limits import BOMB_CAP_BYTES
from infra.log_config import logger
from infra.pdf_pages import append_document, copy_pages, missing_pages

# Deflate-bomb guard for the repair step: pikepdf re-encodes (and may inflate)
# streams without a decoded-size bound. A genuine repaired PDF stays within a small
# multiple of its input; a bomb explodes far past it. Cap at max(absolute, ratio×in)
# and discard the repair when it blows the cap (the original — unreadable — is
# returned, so downstream fitz/pypdf just fails normally instead of OOMing here).
_REPAIR_ABS_CAP = BOMB_CAP_BYTES  # 500 MB, mirrors the archive caps
_REPAIR_RATIO = 50


def _rewrite_tolerant(data: bytes) -> bytes:
    """Page copy through pypdf, which can rebuild a lost xref/trailer where qpdf gives up."""
    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        writer = PdfWriter()
        copy_pages(writer, reader)
        if not writer.pages:
            raise ValueError("keine Seiten")
        _keep_form(reader, writer)
        buf = io.BytesIO()
        writer.write(buf)
    except Exception:
        raise ValueError("Datei ist zu stark beschädigt") from None
    return buf.getvalue()


def _keep_form(reader, writer) -> None:
    """add_page takes the widgets but not the catalog /AcroForm; without it they show empty."""
    try:
        form = reader.trailer["/Root"].get("/AcroForm")
        if form is not None:
            writer._root_object[NameObject("/AcroForm")] = writer._add_object(
                form.get_object().clone(writer))
    except Exception as e:
        logger.warning("Reparatur: Formularfelder nicht übernommen: %s", e)


def repair_pdf(data: bytes) -> bytes:
    """Full rewrite (new xref, no bytes outside the PDF). Raises with the reason."""
    cap = max(_REPAIR_ABS_CAP, len(data) * _REPAIR_RATIO)
    try:
        with pikepdf.open(io.BytesIO(data), suppress_warnings=True) as pdf:
            if not len(pdf.pages):
                raise ValueError("keine lesbaren Seiten")
            buf = io.BytesIO()
            pdf.save(buf, compress_streams=True)
    except pikepdf.PasswordError:
        raise ValueError("Datei ist passwortgeschützt") from None
    except pikepdf.PdfError:
        buf = io.BytesIO(_rewrite_tolerant(data))
    repaired = buf.getvalue()
    if len(repaired) > cap:
        raise ValueError("Ergebnis wäre unverhältnismäßig groß")
    return repaired


def sanitize_pdf(data: bytes) -> bytes:
    """
    Versucht, die PDF-Datei zu lesen und neu zu schreiben, falls nötig.
    Verändert nichts, wenn das Original ohne Fehler lesbar ist.
    Keine aktive Komprimierung.

    Der Reparaturversuch nutzt pikepdf, das viele praxisübliche Korruptionen
    beheben kann (fehlende xref-Tabellen, kaputte Objekt-Streams usw.).
    """
    try:
        # Versuch: Original ist bereits lesbar
        PdfReader(io.BytesIO(data))
        # CP-2: pdfium only finds "%PDF-" within the first 1024 bytes; pypdf/pikepdf accept more
        # junk, so such a file would import fine but render blank -> normalise it.
        if data.find(b"%PDF-") <= 1024:
            return data  # Kein Problem, unverändert zurückgeben
        logger.info("sanitize_pdf: Vorspann vor %%PDF- > 1024 Bytes – normalisiere via pikepdf.")

    except PdfReadError as read_error:
        logger.warning("sanitize_pdf: PDF unlesbar – versuche Reparatur: %s", read_error)

    except Exception as e:
        logger.warning("sanitize_pdf: Allgemeiner Fehler – versuche Reparatur: %s", e)

    # Reparaturversuch via pikepdf (behandelt kaputte xref-Tabellen / Objekt-Streams)
    cap = max(_REPAIR_ABS_CAP, len(data) * _REPAIR_RATIO)
    try:
        with pikepdf.open(io.BytesIO(data), suppress_warnings=True) as pdf:
            buf = io.BytesIO()
            pdf.save(buf, compress_streams=True)
            repaired = buf.getvalue()
        if len(repaired) > cap:
            logger.warning(
                "sanitize_pdf: Reparatur produzierte %d Bytes (> %d, mögliche Deflate-Bombe) "
                "– Reparatur verworfen.", len(repaired), cap)
            return data
        logger.info("sanitize_pdf: PDF erfolgreich via pikepdf repariert.")
        return repaired
    except Exception as e:
        logger.warning("sanitize_pdf: Reparatur gescheitert – Original wird verwendet: %s", e)
        return data


class ImportedPdf(NamedTuple):
    data: bytes         # repaired where needed, else unchanged
    encrypted: bool     # opened with the empty password: the owner's restrictions get lost
    lost_pages: int     # pages the file lists but no longer holds


def _pdfium_reads(data: bytes) -> bool:
    """R9-5: pdfium may still read pages pikepdf cannot (/Root /Pages pointing straight at a /Page)."""
    from belegtool_compress import raster
    try:
        doc = raster.open_pdf(data)
        try:
            if doc.page_count < 1:
                return False
            doc.page_size(0)  # a cyclic tree counts a page that never loads
            return True
        finally:
            doc.close()
    except Exception:
        return False


def _copyable(data: bytes) -> bool:
    try:
        writer = PdfWriter()
        append_document(writer, data)
        writer.write(io.BytesIO())
        return len(writer.pages) > 0
    except Exception:
        return False


def prepare_import(data: bytes) -> ImportedPdf:
    """The one check for a PDF that becomes an entry, whichever way it came (file, archive, mail):
    repaired if damaged, refused (ValueError, German reason) if it has no page or its pages cannot
    be copied. An entry that cannot be copied would keep the whole document from being saved."""
    data = sanitize_pdf(data)
    pages, encrypted, lost, doubtful = 0, False, 0, True
    try:
        with pikepdf.open(io.BytesIO(data), suppress_warnings=True, inherit_page_attributes=False) as pdf:
            lost = missing_pages(pdf)
            pages = len(pdf.pages)
            encrypted = pdf.is_encrypted
            doubtful = bool(pdf.get_warnings())
    except pikepdf.PasswordError:
        raise ValueError("Datei ist passwortgeschützt") from None
    except Exception as e:
        logger.warning("PDF für pikepdf nicht lesbar: %s", type(e).__name__)
    if pages < 1 and not _pdfium_reads(data):
        raise ValueError("Datei enthält keine lesbaren Seiten")
    if (pages < 1 or doubtful) and not _copyable(data):  # a healthy file is not copied for a trial
        raise ValueError("beschädigte oder ungültige Datei")
    return ImportedPdf(data, encrypted, lost if pages else 0)


def lost_pages_text(count: int) -> str:
    return f"In der Datei beschädigte Seiten fehlen (Anzahl: {count})"
