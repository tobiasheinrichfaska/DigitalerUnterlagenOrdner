# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Redaction of a PDF by rasterising only the affected pages.

An affected page is rendered by pdfium (annotations + form fields drawn), black boxes are
burned into the PIXELS (Pillow) and the page is replaced by that one image. The result is built
in a brand-new ``pikepdf.Pdf`` so nothing of the source document level survives (Info, XMP,
outline, attachments, names, JavaScript). Unaffected pages are copied as pages (form values
kept, internal link/dest cross references cut, page-level /Metadata /PieceInfo /Thumb dropped).

FAIL CLOSED: before the result is returned it is checked (page count, no text/fonts on a
burned page, none of the caller's marker strings anywhere in the decompressed file). Any doubt
raises ``RedactionError``; nothing is returned. What cannot be proven is listed in CLAUDE.md
(text inside scanned images, other copies on disk/RAM)."""

from __future__ import annotations

import hashlib
import io
import logging
import math
import threading
from collections import defaultdict
from contextlib import ExitStack
from typing import Iterable

import pikepdf
from PIL import Image, ImageDraw

from core.redaction import REDACT_DPI, RedactionError, affected_pages, normalize_regions

_JPEG_QUALITY = 88
_MAX_BURNED_PAGES = 1000          # rendered pages per operation
_TOO_MANY_PAGES = ("Zu viele Seiten für eine Schwärzung (mehr als %d Seiten oder zu viele Bildpunkte): "
                   "bitte die Datei in Teilen schwärzen. Es wurde nichts geschwärzt." % _MAX_BURNED_PAGES)
_MAX_BURN_PIXELS = 2_000_000_000  # rendered pixels per operation (one A4 page at 200 DPI = 3.9 Mpx)


# --- image part (small copy of belegtool_compress.compress, which stays unchanged) ----------

def _png_idat(data: bytes):
    """``(width, height, colour_type, idat)`` of an 8-bit, non-interlaced grey/RGB PNG."""
    import struct
    pos, idat, hdr = 8, [], None
    while pos + 8 <= len(data):
        length, ctype = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            hdr = struct.unpack(">IIBBBBB", body)
        elif ctype == b"IDAT":
            idat.append(body)
        elif ctype == b"IEND":
            break
    if hdr is None or not idat or hdr[2] != 8 or hdr[3] != 2 or hdr[6] != 0:
        raise RedactionError("Interner Fehler: PNG nicht einbettbar.")
    return hdr[0], hdr[1], b"".join(idat)


def _image_xobject(pdf, img: Image.Image):
    """Smaller of JPEG / PNG as a PDF image XObject."""
    Name = pikepdf.Name
    jpg, png = io.BytesIO(), io.BytesIO()
    img.save(jpg, "JPEG", quality=_JPEG_QUALITY, optimize=True)
    img.save(png, "PNG", compress_level=6)
    w, h = img.size
    if len(jpg.getvalue()) <= len(png.getvalue()):
        stream = pikepdf.Stream(pdf, jpg.getvalue())
        stream.Filter = Name.DCTDecode
    else:
        _w, _h, idat = _png_idat(png.getvalue())
        stream = pikepdf.Stream(pdf, idat)
        stream.Filter = Name.FlateDecode
        stream.DecodeParms = pikepdf.Dictionary(Predictor=15, Colors=3, BitsPerComponent=8, Columns=w)
    stream.Type, stream.Subtype = Name.XObject, Name.Image
    stream.ColorSpace, stream.BitsPerComponent = Name.DeviceRGB, 8
    stream.Width, stream.Height = w, h
    return stream


_notes = threading.local()


def take_notes() -> dict:
    """What the last redaction on this thread observed and the result bytes cannot tell (read once):
    ``reduced_pages`` = burned pages rendered below ``REDACT_DPI`` because of the pixel budget (0-based)."""
    n = getattr(_notes, "value", None) or {}
    _notes.value = {"reduced_pages": []}
    return {"reduced_pages": sorted(n.get("reduced_pages", []))}


def _burn_page(doc, index: int, regions) -> tuple:
    """Render page ``index`` and burn the boxes in: ``(image, width_pt, height_pt)``."""
    from belegtool_compress import pixels
    from formats import redact_budget as rb
    rb.check_time()
    w_pt, h_pt = doc.page_size(index)
    dpi = pixels.capped_dpi_for_size(w_pt, h_pt, REDACT_DPI)
    if dpi < REDACT_DPI:
        logging.getLogger(__name__).info("redaction: page %d rendered at %s DPI (budget)", index, dpi)
        if getattr(_notes, "value", None) is None:
            _notes.value = {"reduced_pages": []}
        _notes.value["reduced_pages"].append(index)
    img = doc.render(index, dpi).convert("RGB")
    W, H = img.size
    draw = ImageDraw.Draw(img)
    for r in regions:
        # outward rounding + 1 px so sub-pixel misalignment never leaves a bright edge
        x0, y0 = max(0, math.floor(r.x0 * W) - 1), max(0, math.floor(r.y0 * H) - 1)
        x1, y1 = min(W - 1, math.ceil(r.x1 * W)), min(H - 1, math.ceil(r.y1 * H))
        draw.rectangle([x0, y0, max(x0, x1), max(y0, y1)], fill=(0, 0, 0))
    return img, w_pt, h_pt


def _check_burn_budget(doc, burned_idx) -> None:
    """Refuse a job that would render too many pages / pixels (before anything is rendered)."""
    from belegtool_compress import pixels
    refusal = RedactionError(_TOO_MANY_PAGES)
    if len(burned_idx) > _MAX_BURNED_PAGES:
        raise refusal
    total = 0
    for i in burned_idx:
        w_pt, h_pt = doc.page_size(i)
        dpi = pixels.capped_dpi_for_size(w_pt, h_pt, REDACT_DPI)
        total += math.ceil(w_pt * dpi / 72.0) * math.ceil(h_pt * dpi / 72.0)
        if total > _MAX_BURN_PIXELS:
            raise refusal


def _burn_into_page(dst, doc, i, regions, log):
    """Render one page, burn it, encode it into ``dst`` and free the bitmap at once (peak = one page)."""
    try:
        img, w_pt, h_pt = _burn_page(doc, i, regions)
        try:
            return _image_page(dst, img, w_pt, h_pt)
        finally:
            img.close()
    except RedactionError:
        raise
    except Exception as e:
        log.warning("redaction: rendering failed: %s", e)
        raise RedactionError("Eine Seite kann nicht dargestellt werden. Es wurde nichts geschwärzt.") from None


def _image_page(dst, img, w_pt, h_pt):
    xobj = _image_xobject(dst, img)
    content = "q %.4f 0 0 %.4f 0 0 cm /Im0 Do Q" % (w_pt, h_pt)
    return pikepdf.Page(pikepdf.Dictionary(
        Type=pikepdf.Name.Page,
        MediaBox=pikepdf.Array([0, 0, float(w_pt), float(h_pt)]),
        Contents=dst.make_stream(content.encode("ascii")),
        Resources=pikepdf.Dictionary(XObject=pikepdf.Dictionary(Im0=xobj))))


def _plain_digest(stream) -> str:
    """SHA-256 of the decoded bytes (streamed); an image codec we cannot decode (DCT) or a stream too large to decode
    counts by its raw bytes."""
    from formats import redact_budget as rb
    return rb.decoded_digest(stream) or hashlib.sha256(stream.read_raw_bytes()).hexdigest()


def _own_raster_digests(dst, burned) -> set:
    """SHA-256 of the DECODED bytes of the content and image streams of the raster pages this run just built
    (decoded: the saved file stores them compressed, the build below still holds them plain)."""
    out = set()
    for i in burned:
        page = dst.pages[i].obj
        out.add(_plain_digest(page.Contents))
        for im in page.Resources.XObject.values():
            out.add(_plain_digest(im))
    return out


class _Burned(tuple):
    """The burned page indices; ``forbidden`` carries the proof material to ``verify``."""
    forbidden = None


# --- assembly -------------------------------------------------------------------------------

def _assemble(pdf_bytes: bytes, regions, rasterize_all: bool):
    """``(result bytes, page count, burned page indices)``; the indices carry ``.forbidden``."""
    from belegtool_compress import raster
    from formats import redact_copy as rc
    log = logging.getLogger(__name__)
    try:
        src = pikepdf.open(io.BytesIO(pdf_bytes), suppress_warnings=True)
        n = len(src.pages)
    except Exception as e:
        log.warning("redaction: source not readable: %s", e)
        raise RedactionError("Das PDF kann nicht gelesen werden (beschädigt, verschlüsselt oder fehlerhaft "
                             "aufgebaut). Es wurde nichts geschwärzt.") from None
    stack = ExitStack()
    try:
        if n > rc._MAX_PAGES:
            raise rc._refuse("pages")
        try:
            doc_cm = raster.open_pdf(pdf_bytes)
        except Exception as e:
            log.warning("redaction: rasteriser refused the file: %s", e)
            raise RedactionError("Die Seiten des PDFs können nicht dargestellt werden. Es wurde nichts "
                                 "geschwärzt.") from None
        doc = stack.enter_context(doc_cm)  # stays open: burned pages are rendered one by one while the result is built
        rc.check_page_tree(src, doc.page_count, pdf_bytes)  # refuses an ambiguous page tree before anything else
        regions = normalize_regions(list(regions), n)
        burned_idx = set(range(n)) if rasterize_all else set(affected_pages(regions))
        by_page = defaultdict(list)
        for r in regions:
            by_page[r.page].append(r)
        plans, verified = {}, set()
        for i in range(n):
            rc._tick()
            if i not in burned_idx:
                try:
                    plans[i] = rc.plan_page(src, i, verified)
                except rc.Doubt:
                    burned_idx.add(i)  # cannot be analysed: rendered like a burned page, never copied unproven
        try:
            _check_burn_budget(doc, sorted(burned_idx))
        except RedactionError:
            raise
        except Exception as e:
            log.warning("redaction: page size not readable: %s", e)
            raise RedactionError("Eine Seite kann nicht dargestellt werden. Es wurde nichts geschwärzt.") from None
        kept_plans = [plans[i] for i in sorted(plans)]
        kept_pages = rc.KeptPages({plans[i].page.objgen: i for i in plans if plans[i].page.is_indirect})
        kept_pages.named = rc.named_dests(src)
        rc.screen(kept_plans, kept_pages)
        form, owned = rc.plan_form(src, kept_plans)
        cut = rc.compute_cut(src)
        with pikepdf.new() as dst:
            walker = rc.Walker(dst, cut, kept_pages)
            walker.burned_only_ocgs = rc.burned_only_ocgs(src, sorted(burned_idx), kept_plans, form, cut, kept_pages)
            try:
                walker.register(form.owned_objs)
                for i in range(n):
                    if i in burned_idx:
                        dst.pages.append(_burn_into_page(dst, doc, i, by_page[i], log))
                    else:
                        dst.pages.append(rc.build_page(walker, plans[i]))
                walker.strip = set(form.tainted)
                walker.fill_nodes()
                rc.build_acroform(walker, dst, form)
                rc.build_ocproperties(walker, dst, src)
                rc.build_document_level(walker, dst, src, kept_pages, set(burned_idx))
                walker.apply_fixups(dst.pages)
                rc.prove_outline(dst, burned_idx, src, kept_pages)
                forbidden = rc.prove(src, sorted(burned_idx), kept_plans, form, walker.copied, cut, walker.kept_nodes,
                                     dst, walker.memo)
                # the NEW raster pages are the result itself: a byte-equal stream (the wrapper of an earlier
                # redaction of the same page, the same pixels) is not a leak of the original
                forbidden.own = _own_raster_digests(dst, sorted(burned_idx))
            except RedactionError:
                raise
            except Exception as e:
                raise RedactionError("Seiten konnten nicht übernommen werden (unerwarteter Fehler in der PDF-Struktur).") from None
            out = io.BytesIO()
            dst.save(out)
            marked = _Burned(sorted(burned_idx))
            marked.forbidden = forbidden
            return out.getvalue(), n, marked
    finally:
        stack.close()
        src.close()


# --- self-check -----------------------------------------------------------------------------

def _needles(marker: str) -> set:
    spell = {marker.encode("utf-8"), marker.encode("utf-16-be"),
             b"\xfe\xff" + marker.encode("utf-16-be"), marker.encode("utf-16-le")}
    try:
        spell.add(marker.encode("latin-1"))
    except UnicodeEncodeError:
        pass
    out = set(spell)
    for s in spell:
        out.add(s.hex().upper().encode())
        out.add(s.hex().lower().encode())
    return out


def _is_own_raster(stream, forbidden) -> bool:
    """The stream is byte-equal (decoded) to one the NEW raster pages consist of: it is the result, not a leftover."""
    own = getattr(forbidden, "own", None) or ()
    try:
        return _plain_digest(stream) in own
    except Exception:
        return False


def verify(result: bytes, page_count: int, burned: Iterable[int], markers=(), forbidden=None) -> None:
    """Raise ``RedactionError`` unless ``result`` is provably free of what we can check."""
    from pypdf import PdfReader
    try:
        with pikepdf.open(io.BytesIO(result)) as pdf:
            if len(pdf.pages) != page_count:
                raise RedactionError("Selbstprüfung: Seitenzahl weicht ab.")
            for p in burned:
                obj = pdf.pages[p].obj
                res = obj.get("/Resources")
                if res is None or "/Font" in res or "/Annots" in obj or "/AA" in obj:
                    raise RedactionError(f"Selbstprüfung: Seite {p + 1} ist nicht rein bildhaft.")
                xo = res.get("/XObject")
                if xo is None or len(list(xo.keys())) != 1:
                    raise RedactionError(f"Selbstprüfung: Seite {p + 1} hat unerwartete Inhalte.")
                data = b"".join(s.read_bytes() for s in (
                    list(obj.Contents) if isinstance(obj.Contents, pikepdf.Array) else [obj.Contents]))
                if b"BT" in data or b"TJ" in data or b"Tj" in data:
                    raise RedactionError(f"Selbstprüfung: Seite {p + 1} enthält Text.")
            if forbidden is not None and forbidden.digests:
                from formats.redact_copy import stream_digests
                for o in pdf.objects:
                    if isinstance(o, pikepdf.Stream):
                        hit = forbidden.digests.intersection(stream_digests(o))
                        if hit and not hit & forbidden.kept() and not _is_own_raster(o, forbidden):
                            raise RedactionError("Selbstprüfung: ein Datenstrom, den nur eine geschwärzte Seite hatte, "
                                                 "ist noch in der Datei.")
            blobs = [result]
            if markers:
                from formats import redact_budget as rb
                total = 0.0
                for o in pdf.objects:
                    if isinstance(o, pikepdf.Stream):
                        total += rb.generalized_size(o)
                        if total > 2 * rb.DIGEST_LIMIT:
                            raise RedactionError("Datei zu komplex: Der Inhalt der Datei ist entpackt zu groß für "
                                                 "die Selbstprüfung. Es wurde nichts geschwärzt.")
                flat = io.BytesIO()
                pdf.save(flat, object_stream_mode=pikepdf.ObjectStreamMode.disable,
                         stream_decode_level=pikepdf.StreamDecodeLevel.generalized,
                         compress_streams=False)
                blobs.append(flat.getvalue())
                try:
                    for name, spec in pdf.attachments.items():
                        blobs.append(name.encode("utf-8"))
                except Exception:
                    pass
        reader = PdfReader(io.BytesIO(result))
        for p in burned:
            if (reader.pages[p].extract_text() or "").strip():
                raise RedactionError(f"Selbstprüfung: Seite {p + 1} enthält noch Text.")
        for m in markers:
            if any(n in b for b in blobs for n in _needles(m)):
                raise RedactionError("Selbstprüfung: ein zu schwärzender Text ist noch in der Datei enthalten.")
    except RedactionError:
        raise
    except Exception as e:  # unreadable result: never hand it out
        raise RedactionError(f"Selbstprüfung fehlgeschlagen: {e}") from e


def redact_pdf(pdf_bytes: bytes, regions, rasterize_all: bool = False, markers=()) -> bytes:
    """Redacted copy of ``pdf_bytes`` (see module docstring). Raises ``RedactionError``."""
    if not isinstance(pdf_bytes, (bytes, bytearray)) or not pdf_bytes:
        raise RedactionError("Keine PDF-Daten.")
    from formats import redact_budget as rb, redact_copy as rc
    _notes.value = {"reduced_pages": []}
    rc.reset_work()
    try:
        result, n, burned = _assemble(bytes(pdf_bytes), regions, bool(rasterize_all))
        verify(result, n, burned, tuple(markers or ()), getattr(burned, "forbidden", None))
        return result
    except RedactionError:
        raise
    except Exception as e:  # never hand a library error (it may quote file content) to the caller
        logging.getLogger(__name__).error("redaction failed unexpectedly: %s", type(e).__name__)
        raise RedactionError("Die Datei konnte nicht geschwärzt werden (unerwarteter Fehler beim Verarbeiten der "
                             "PDF-Struktur). Es wurde nichts geschwärzt.") from None
    finally:
        rc._tokenised_usage.cache_clear()  # decoded content of kept pages must not stay in RAM
        rc._work.drawings = {}
        rb.reset()
