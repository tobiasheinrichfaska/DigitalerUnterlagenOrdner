# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Text finding for the redaction pattern search: reads the TEXT LAYER of every page with pdfium,
runs the pure pattern search (``core.redaction_patterns``) and turns each hit into rectangles in
fractions of the visible page (``core.redaction_geometry``), ready for ``CoreApi.redact``.

There is no OCR: a page without a text layer (a scan) is reported in ``pages_without_text``.
Every pdfium call runs under the process-wide pdfium lock of ``belegtool_compress.raster``
(pdfium is not thread safe); the lock is held per page step, never across the pure matching.
Failures raise ``RedactionError`` (German reason); nothing is swallowed."""

from __future__ import annotations

import io
import logging
import time
from typing import Iterable, List, Optional

from core import redaction_geometry as geo
from core.redaction import MAX_REGIONS, RedactionError
from core.redaction_patterns import PatternError, load_patterns
from formats import redact_budget

TIME_BUDGET_S = 60.0
MAX_PAGES = 20000
MAX_CHARS_PER_PAGE = 400_000
MAX_STREAM_DECODED = 32 * 2 ** 20   # one page content / form stream, decoded (a bomb must not hold the pdfium lock)
MAX_FORM_DEPTH = 6
_LOG = logging.getLogger(__name__)


def _lock(background: bool):
    from belegtool_compress import raster
    return raster._pdfium_call(background)  # the package offers no text API; this is its documented lock


def _is_background() -> bool:
    from belegtool_compress import cpu
    return cpu.is_background_thread()


def _utf16_map(text: str) -> List[int]:
    """Python index -> pdfium character index (pdfium counts UTF-16 code units)."""
    out, idx = [], 0
    for ch in text:
        out.append(idx)
        idx += 2 if ord(ch) > 0xFFFF else 1
    return out


def _read_text(tp, n: int) -> tuple:
    """``(text, index map)`` of one text page. If pdfium's unit count disagrees with the decoded text the page
    is read character by character (every unit one character) so indices stay exact."""
    text = tp.get_text_range(0, n) if n else ""
    units = sum(2 if ord(c) > 0xFFFF else 1 for c in text)
    if units == n:
        return text, _utf16_map(text)
    text = "".join((tp.get_text_range(i, 1, errors="replace") or "�")[:1] for i in range(n))
    return text, list(range(len(text)))


def _page_streams(page, seen: set):
    """The content streams of a page and of the form XObjects it reaches (each object once)."""
    import pikepdf
    todo = []
    contents = page.obj.get("/Contents")
    if contents is not None:
        todo.extend((c, 0) for c in (contents if isinstance(contents, pikepdf.Array) else [contents]))
    res = page.obj.get("/Resources")
    if res is not None:
        todo.append((res, 0))
    while todo:
        obj, depth = todo.pop()
        try:
            key = obj.objgen if obj.is_indirect else None
        except Exception:
            key = None
        if key is not None:
            if key in seen:
                continue
            seen.add(key)
        if isinstance(obj, pikepdf.Stream):
            if obj.get("/Subtype") != pikepdf.Name.Image:
                yield obj
            obj = obj.get("/Resources")
            if obj is None or depth >= MAX_FORM_DEPTH:
                continue
            depth += 1
        if isinstance(obj, pikepdf.Dictionary) and "/XObject" in obj:
            xo = obj["/XObject"]
            if isinstance(xo, pikepdf.Dictionary):
                todo.extend((v, depth) for v in xo.values())


def _precheck_budget(pdf_bytes: bytes, deadline: float) -> None:
    """Refuse a page whose content decodes to far more than any real page (a decompression bomb) BEFORE pdfium
    parses it - the parse would hold the process-wide pdfium lock for minutes. A file pikepdf cannot open is
    left to pdfium (which then reports it)."""
    import pikepdf
    try:
        pk = pikepdf.open(io.BytesIO(pdf_bytes))
    except Exception:
        return
    try:
        seen: set = set()
        for page in pk.pages:
            for st in _page_streams(page, seen):
                if time.monotonic() > deadline:
                    raise RedactionError("Zeitlimit der Mustersuche überschritten. Es wurde nichts übernommen.")
                if not redact_budget.fits(st, MAX_STREAM_DECODED):
                    raise RedactionError("Eine Seite enthält zu viel entpackten Inhalt für die Mustersuche.")
    except RedactionError:
        raise
    except Exception:
        _LOG.warning("pattern search: budget pre-check failed", exc_info=True)
    finally:
        pk.close()


def find_matches(pdf_bytes: bytes, pattern_ids: Optional[Iterable[str]] = None, *,
                 time_budget: float = TIME_BUDGET_S, year_max: Optional[int] = None) -> dict:
    """``{"matches": [...], "pages_without_text": [page, ...], "outside_visible": [...], "page_count": n}``.
    One entry of ``matches`` is one RECTANGLE: a hit that wraps over several lines yields several entries
    with the same ``match`` number. ``page`` is 0-based (like the regions of ``redact``). A hit with no
    rectangle on the visible page (outside the CropBox, or text without any glyph box) is NOT in ``matches``
    (it could not be covered); it is named in ``outside_visible``."""
    import pypdfium2 as pdfium
    try:
        patterns = load_patterns()
    except PatternError:
        _LOG.error("pattern table is malformed", exc_info=True)
        raise RedactionError("Die Mustersuche ist nicht verfügbar.") from None
    try:
        wanted = patterns.select(pattern_ids)  # validates the ids before any work
    except PatternError as e:
        raise RedactionError(str(e)) from None
    labels = patterns.labels()
    deadline = time.monotonic() + time_budget
    _precheck_budget(pdf_bytes, deadline)
    bg = _is_background()
    pdf = None
    try:
        try:
            with _lock(bg):
                pdf = pdfium.PdfDocument(pdf_bytes)
                count = len(pdf)
        except Exception as e:
            _LOG.warning("pattern search: file not readable: %s", e)
            raise RedactionError("Das PDF kann nicht gelesen werden (beschädigt oder verschlüsselt).") from None
        if count > MAX_PAGES:
            raise RedactionError("Zu viele Seiten für die Mustersuche.")
        matches: list = []
        without_text: list = []
        outside: list = []
        match_no = 0
        for i in range(count):
            if time.monotonic() > deadline:
                raise RedactionError("Zeitlimit der Mustersuche überschritten. Es wurde nichts übernommen.")
            hits, page_info = _scan_page(pdf, i, bg, patterns, wanted, year_max, deadline)
            if page_info is None:
                without_text.append(i)
                continue
            for hit, rects in hits:
                for r in rects:
                    matches.append({"match": match_no, "page": i, "pattern": hit.pattern,
                                    "label": labels[hit.pattern], "text": " ".join(hit.text.split()),
                                    "confidence": hit.confidence,
                                    "region": {"page": i, "x0": r[0], "y0": r[1], "x1": r[2], "y1": r[3]}})
                    if len(matches) > MAX_REGIONS:
                        raise RedactionError("Zu viele Treffer für eine Schwärzung – bitte die Suche auf "
                                             "einzelne Muster einschränken.")
                if rects:
                    match_no += 1
                else:
                    outside.append({"page": i, "pattern": hit.pattern, "label": labels[hit.pattern],
                                    "text": " ".join(hit.text.split()), "confidence": hit.confidence})
        return {"matches": matches, "pages_without_text": without_text, "outside_visible": outside,
                "page_count": count}
    except RedactionError:
        raise
    except PatternError as e:  # PatternTimeout / PatternLimit: nothing partial is ever answered
        raise RedactionError(str(e)) from None
    except Exception as e:
        _LOG.warning("pattern search failed: %s", e, exc_info=True)
        raise RedactionError("Die Seiten des PDFs können nicht auf Text untersucht werden.") from None
    finally:
        if pdf is not None:
            try:
                with _lock(bg):
                    pdf.close()
            except Exception:  # pragma: no cover
                pass


def _scan_page(pdf, i, bg, patterns, wanted, year_max, deadline):
    """``(hits with rectangles, info)``; ``info`` is ``None`` for a page without any text."""
    page = tp = None
    try:
        with _lock(bg):
            page = pdf[i]
            tp = page.get_textpage()
            n = tp.count_chars()
            if n > MAX_CHARS_PER_PAGE:
                raise RedactionError("Eine Seite enthält zu viel Text für die Mustersuche.")
            text, idx_map = _read_text(tp, n)
            bbox, rotation = tuple(page.get_bbox()), page.get_rotation()
            w_pt, h_pt = page.get_size()
        if not text.strip():
            return [], None
        found = patterns.find(text, wanted, year_max, deadline=deadline)
        out = []
        if found:
            with _lock(bg):
                for hit in found:
                    boxes = []
                    for k in range(hit.start, hit.end):
                        if text[k] in "\r\n":
                            continue
                        l, b, r, t = tp.get_charbox(idx_map[k])
                        if r > l and t > b:  # a generated or invisible character has no box
                            boxes.append((l, b, r, t))
                    rects = []
                    for line in geo.group_lines(boxes):  # per line in user space, then to the visible page
                        vis = geo.visible_fractions(line, bbox, rotation)
                        vis = geo.clip(vis) if vis is not None else None  # outside the CropBox = not coverable
                        if vis is not None:
                            rects.append(geo.pad(vis, w_pt, h_pt))
                    out.append((hit, rects))
        return out, (w_pt, h_pt)
    finally:
        with _lock(bg):
            for obj in (tp, page):
                if obj is not None:
                    try:
                        obj.close()
                    except Exception:  # pragma: no cover
                        pass
