# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
import io
import pikepdf
from pypdf import PdfReader, PdfWriter
from pypdf.errors import PdfReadError
from pypdf.generic import NameObject
from infra.limits import BOMB_CAP_BYTES
from infra.log_config import logger
from infra.pdf_pages import copy_pages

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
