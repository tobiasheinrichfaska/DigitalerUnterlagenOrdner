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
from infra.pdf_pages import append_document, copy_pages, dropped_pages, missing_pages, settle_strays, strays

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
        with pikepdf.open(io.BytesIO(data), suppress_warnings=True, inherit_page_attributes=False) as pdf:
            settle_strays(pdf)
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
    attachments: tuple = ()  # names of embedded files (e-invoice XML, portfolio): not copied with the pages


class _Look(NamedTuple):
    """A PDF as pikepdf sees it."""
    pages: int = 0          # 0 = not readable for pikepdf
    encrypted: bool = False
    lost: int = 0
    doubtful: bool = True   # pikepdf had to work around damage
    attachments: tuple = ()
    rebuilt: bool = False   # its table of objects was damaged: pdfium may have found others
    strays: bool = False    # pdfium takes the size or rotation of a page from elsewhere


def _attachment_names(pdf) -> tuple:
    if "/Names" not in pdf.Root or "/EmbeddedFiles" not in pdf.Root.Names:
        return ()
    try:
        names = tuple(str(spec.filename or key) for key, spec in pdf.attachments.items())
        if "/JSONStructure" in pdf.docinfo:  # our own file: its stored variants are nothing to keep
            names = tuple(n for n in names if not n.startswith("variant_"))
        return names
    except Exception as e:
        logger.warning("Eingebettete Dateien nicht lesbar: %s", type(e).__name__)
        return ("?",)


def _cut_pages(pdf) -> set:
    """Numbers of the pages with content that states a length but delivers nothing: its end lies in a damaged spot.
    qpdf notices only when it reads the stream, and then writes an empty page."""
    empty = 32 if pdf.is_encrypted else 0  # what encryption makes of no content (AES: start value + padding)
    cut = set()
    for i, page in enumerate(pdf.pages):
        content = page.obj.get("/Contents")
        parts = content if isinstance(content, pikepdf.Array) else [content]
        try:
            # the bytes first: qpdf also finds them behind a length that cannot be read
            if any(isinstance(part, pikepdf.Stream) and not part.read_raw_bytes()
                   and int(part.get("/Length", 0)) > empty for part in parts):
                cut.add(i)
        except (pikepdf.PdfError, TypeError, ValueError):
            cut.add(i)
    return cut


def cut_pages(data: bytes) -> set:
    """Numbers of the pages of a damaged file that are empty once it is written anew."""
    try:
        with pikepdf.open(io.BytesIO(data), suppress_warnings=True, inherit_page_attributes=False) as pdf:
            return _cut_pages(pdf)
    except Exception as e:
        logger.warning("Leere Seiten nicht feststellbar: %s", type(e).__name__)
        return set()


def _look(data: bytes) -> _Look:
    try:
        with pikepdf.open(io.BytesIO(data), suppress_warnings=True, inherit_page_attributes=False) as pdf:
            lost, astray = missing_pages(pdf), strays(pdf)
            pages = len(pdf.pages)
            warnings = pdf.get_warnings()  # asking empties the list
            return _Look(pages, pdf.is_encrypted, max(lost, dropped_pages(warnings)) + len(_cut_pages(pdf)), bool(warnings),
                         _attachment_names(pdf),
                         # a page listed twice stays as it is: the redaction refuses such a file,
                         # and a rewrite would hide it by turning the page into two
                         any("reconstruct" in w for w in warnings)
                         and len({p.obj.objgen for p in pdf.pages}) == pages, astray)
    except pikepdf.PasswordError:
        raise ValueError("Datei ist passwortgeschützt") from None
    except Exception as e:
        logger.warning("PDF für pikepdf nicht lesbar: %s", type(e).__name__)
        return _Look()


def lost_pages(data: bytes, kept: int) -> int:
    """How many pages a damaged file has lost, of which ``kept`` are still there: what is seen in
    the page tree or, if the tree itself is damaged, what the file says about its length."""
    return max(_look(data).lost, _pdfium_pages(data) - kept, 0)


def _pdfium_pages(data: bytes) -> int:
    """Pages the preview can show; 0 if it cannot open the file. R9-5: pdfium may still read pages
    pikepdf cannot (/Root /Pages pointing straight at a /Page)."""
    from belegtool_compress import raster
    try:
        doc = raster.open_pdf(data)
        try:
            if doc.page_count > 0:
                doc.page_size(0)  # a cyclic tree counts a page that never loads
            return doc.page_count
        finally:
            doc.close()
    except Exception:
        return 0


def page_count(data: bytes) -> int:
    return _look(data).pages


def _copyable(data: bytes) -> bool:
    try:
        writer = PdfWriter()
        append_document(writer, data)
        writer.write(io.BytesIO())
        return len(writer.pages) > 0
    except Exception:
        return False


def _emptied_pages(original: bytes, repaired: bytes) -> int:
    """Pages that showed something in the damaged file and have no content left after the repair."""
    from belegtool_compress import raster
    try:
        with pikepdf.open(io.BytesIO(repaired), suppress_warnings=True) as pdf:
            bare = [i for i, p in enumerate(pdf.pages) if p.obj.get("/Contents") is None]
        if not bare:
            return 0

        def shown(data):
            doc = raster.open_pdf(data)
            try:
                return {i for i in bare if doc.render(i, 20, True).getextrema()[0] < 250}
            finally:
                doc.close()
        return len(shown(original) - shown(repaired))
    except Exception as e:
        logger.warning("Vergleich mit der beschädigten Datei nicht möglich: %s", type(e).__name__)
        return 0


def prepare_import(data: bytes) -> ImportedPdf:
    """The one check for a PDF that becomes an entry, whichever way it came (file, archive, mail):
    repaired if damaged, refused (ValueError, German reason) if it has no page or its pages cannot
    be copied. An entry that cannot be copied would keep the whole document from being saved.
    A file with a damaged table of objects, or one in which the preview and the page copy see different pages, is written
    anew: otherwise the user would see and sort something else than what gets saved."""
    original, data = data, sanitize_pdf(data)
    look = _look(data)
    shown = _pdfium_pages(data)
    damaged = look.doubtful or look.strays or bool(look.lost) or data is not original
    if look.pages and not damaged and shown == look.pages:
        return ImportedPdf(data, look.encrypted, 0, look.attachments)  # healthy: unchanged, no trial copy
    if not look.pages and not shown:
        raise ValueError("Datei enthält keine lesbaren Seiten")
    if look.lost or shown != look.pages:
        try:
            data = repair_pdf(data) if look.pages else _rewrite_tolerant(data)
        except ValueError:
            raise ValueError("beschädigte oder ungültige Datei") from None
    elif (look.rebuilt or look.strays) and data is original:
        try:
            data = repair_pdf(data)
        except ValueError as e:
            logger.warning("Beschädigtes PDF bleibt, wie es ist: %s", e)
    if not _copyable(data):
        raise ValueError("beschädigte oder ungültige Datei")
    lost = max(look.lost, lost_pages(original, page_count(data))) if damaged else 0
    if damaged and not lost and data is not original:
        lost = _emptied_pages(original, data)
    return ImportedPdf(data, look.encrypted, lost, look.attachments)


def attachments_text(names) -> str:
    shown = ", ".join("".join(c for c in n if c.isprintable() and c != ";")[:60] for n in names[:3])
    more = ", …" if len(names) > 3 else ""
    return (f"enthält eingebettete Dateien ({shown}{more}), die beim Speichern und Exportieren "
            "entfallen – Originaldatei aufbewahren")


def lost_pages_text(count: int) -> str:
    return f"In der Datei beschädigte Seiten fehlen (Anzahl: {count})"
