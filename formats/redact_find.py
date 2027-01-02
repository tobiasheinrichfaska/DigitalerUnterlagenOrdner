# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Text finding for the redaction pattern search: reads the TEXT LAYER of every page with pdfium,
runs the pure pattern search (``core.redaction_patterns``) and turns each hit into rectangles in
fractions of the visible page (``core.redaction_geometry``), ready for ``CoreApi.redact``.

Form values and annotation texts are searched too: every page with annotations is flattened IN MEMORY (so the
text layer holds what the renderer shows) and, for what has no appearance text, the annotation's strings are
searched and answered with the annotation's rectangle.

There is no OCR: a page without a text layer (a scan) is reported in ``pages_without_text``, a page with a large
picture in ``image_pages``, one with annotations that cannot be read in ``unsearched_annotations``.

Before pdfium parses any page, the pre-check computes what the page expands to (all content streams plus every
repetition of nested forms). It fails closed: what cannot be checked is refused with a reason.
Every pdfium call runs under the process-wide pdfium lock of ``belegtool_compress.raster``
(pdfium is not thread safe); the lock is held per page step, never across the pure matching.
Failures raise ``RedactionError`` (German reason); nothing is swallowed."""

from __future__ import annotations

import io
import logging
import math
import re
import time
from collections import Counter
from typing import Iterable, List, Optional

import pikepdf

from core import redaction_geometry as geo
from core.redaction import MAX_REGIONS, RedactionError
from core.redaction_patterns import PatternError, load_patterns
from formats import redact_budget
from formats.redact_copy import check_page_tree

TIME_BUDGET_S = 60.0
MAX_PAGES = 20000
MAX_CHARS_PER_PAGE = 400_000
MAX_STREAM_DECODED = 32 * 2 ** 20   # one page content / form stream, decoded (a bomb must not hold the pdfium lock)
MAX_FORM_DEPTH = 32
MAX_DOC_EXPANDED = 256 * 2 ** 20    # all pages together, every repetition counted
MAX_FORMS_PER_PAGE = 50_000         # form invocations (repetitions counted)
MAX_FORMS_PER_DOC = 500_000
_DO_COST = 256                      # one invocation costs pdfium something even when the form is empty
MAX_ANNOTS_PER_PAGE = 10_000
MAX_ANNOT_CHARS = 2_000_000
MAX_FIELD_PATHS = 100_000
_BAD_FORM = ("Die Datei kann nicht geprüft werden (fehlerhaftes Formular) und wird deshalb nicht "
             "durchsucht.")
MAX_OUTSIDE = 200
CHECK_DIGITS = frozenset(("iban", "steuer_id", "ustid"))
IMAGE_SHARE = 0.4                   # pictures covering this share of a page may hold unsearched text
LABEL_LEFT_PT = 220.0               # how far left of a form field its label is looked for
LABEL_ABOVE_PT = 18.0               # and how far above it
_NAME = re.compile(rb"/([^\x00\t\n\x0c\r ()<>\[\]{}/%]+)")
_UNREADABLE_KINDS = {"/Stamp", "/Ink", "/FileAttachment", "/RichMedia", "/Screen", "/Movie", "/Sound", "/3D"}
_TOO_MUCH = "Eine Seite enthält zu viel entpackten Inhalt für die Mustersuche."
_UNCHECKABLE = "Die Datei kann nicht geprüft werden und wird deshalb nicht durchsucht."
_TIMEOUT = "Zeitlimit der Mustersuche überschritten. Es wurde nichts übernommen."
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


def _check_deadline(deadline: float) -> None:
    if time.monotonic() > deadline:
        raise RedactionError(_TIMEOUT)


def _unmapped(tp, n: int, deadline: float) -> bool:
    """True when a character of the text page has no Unicode mapping (font without ToUnicode or unknown glyph
    names): what the page SHOWS is then not what the search reads. Caller holds the pdfium lock."""
    import pypdfium2.raw as pdfium_c
    for k in range(n):
        if not k % 1000:
            _check_deadline(deadline)
        if pdfium_c.FPDFText_HasUnicodeMapError(tp.raw, k) == 1:
            return True
    return False


def _upright(tp, k: int):
    """The turn of the page (degrees) at which character ``k`` stands upright, leaning ones the nearest; None for a
    blank or line end pdfium added. Caller holds the pdfium lock."""
    import pypdfium2.raw as pdfium_c
    if pdfium_c.FPDFText_IsGenerated(tp.raw, k) == 1:
        return None
    half = 180 if pdfium_c.FPDFText_GetFontSize(tp.raw, k) < 0 else 0  # a negative size turns the letters round
    return (round(-math.degrees(pdfium_c.FPDFText_GetCharAngle(tp.raw, k)) / 90) * 90 + half) % 360


def _turns(tp, deadline: float) -> set:
    """All of them on one text page. Caller holds the pdfium lock."""
    turns = set()
    for k in range(min(tp.count_chars(), MAX_CHARS_PER_PAGE)):
        if not k % 1000:
            _check_deadline(deadline)
        turns.add(_upright(tp, k))
    return turns - {None}


def _place(tp, k: int):
    """``(turn, start, line, end, size)`` of character ``k`` seen along its own writing direction (``line`` grows
    downwards); None for a character pdfium added or that has no extent. Caller holds the pdfium lock."""
    import ctypes
    import pypdfium2.raw as pdfium_c
    way = _upright(tp, k)
    x, y = ctypes.c_double(), ctypes.c_double()
    if way is None or not pdfium_c.FPDFText_GetCharOrigin(tp.raw, k, x, y):
        return None
    l, b, r, t = tp.get_charbox(k, loose=True)
    x, y = x.value, y.value
    start, line, end, size = {0: (x, -y, r, t - b), 90: (y, x, t, r - l),
                              180: (-x, y, -l, t - b), 270: (-y, -x, -b, r - l)}[way]
    return (way, start, line, end, size) if size > 0 else None


def _rejoined(tp, text: str, idx_map: List[int], deadline: float):
    """``(text, index map)`` without the line ends pdfium put INTO a line, None if there are none. Where every letter
    is a text object of its own, pdfium may take a narrow page for vertical text and end the line behind each letter:
    nothing at all was found there, without a word (audit 95). Caller holds the pdfium lock."""
    out, index, last, tight, k = [], [], None, 0, 0
    while k < len(text):
        if not k % 1000:
            _check_deadline(deadline)
        stop = k
        while stop < len(text) and text[stop] in "\r\n ":
            stop += 1
        if last is not None and "\n" in text[k:stop] and stop < len(text):
            a, b = _place(tp, idx_map[last]), _place(tp, idx_map[stop])
            if a and b and a[0] == b[0]:
                size, gap = max(a[4], b[4]), b[1] - a[3]
                if abs(b[2] - a[2]) < 0.3 * size and gap > -0.2 * size:
                    if gap > 0.12 * size:
                        out.append(" ")
                        index.append(idx_map[k])
                    else:
                        tight += 1
                    k = stop
        if k < stop:
            stop = k + 1
            last = last if text[k] in "\r\n " else k
        else:
            last, stop = k, k + 1
        out.append(text[k])
        index.append(idx_map[k])
        k = stop
    return ("".join(out), index) if tight >= 3 else None


def _resources(page_obj):
    node = page_obj
    for _ in range(64):
        if node is None:
            break
        res = node.get("/Resources")
        if res is not None:
            return res
        node = node.get("/Parent")
    return None


def _decode_name(raw: bytes) -> str:
    if b"#" in raw:
        raw = re.sub(rb"#([0-9A-Fa-f]{2})", lambda m: bytes([int(m.group(1), 16)]), raw)
    return raw.decode("utf-8", errors="surrogateescape")  # as pikepdf decodes dictionary keys


class _Cost:
    """What pdfium has to parse, computed without parsing: decoded sizes times repetitions. Streams are decoded and
    scanned once; every name in a content stream that is a form of its resources counts as one invocation (an
    over-estimate, never an under-estimate)."""

    def __init__(self, deadline: float):
        self.deadline = deadline
        self.scans: dict = {}
        self.fonts: set = set()   # font streams are parsed once per document
        self.doc_bytes = self.doc_forms = 0

    def _scan(self, streams) -> tuple:
        key = tuple(s.objgen for s in streams)
        hit = self.scans.get(key)
        if hit is None:
            _check_deadline(self.deadline)
            parts, size = [], 0
            for st in streams:
                parts.append(redact_budget.decode_limited(st, MAX_STREAM_DECODED))
                size += len(parts[-1])
                if size > MAX_STREAM_DECODED:
                    raise redact_budget.TooLarge("content")
            data = b"\n".join(parts)
            names = Counter(_NAME.findall(data))
            hit = self.scans[key] = (size, [(_decode_name(n), k) for n, k in names.items()])
        return hit

    def page(self, page_res, contents: list, appearances: list) -> None:
        self.memo: dict = {}
        self.stack: set = set()
        self.seen_fonts: set = set()
        self.font_bytes = 0
        size, forms = self._expand(contents, page_res, "page", page_res, 0) if contents else (0, 0)
        for ap in appearances:
            b, f = self._form(ap, page_res, "page", page_res, 0)
            size, forms = size + b, forms + f
        self._fonts(page_res, page_res, 0)
        size += self.font_bytes
        self._limit(size, forms)
        self.doc_bytes += size
        self.doc_forms += forms
        if self.doc_bytes > MAX_DOC_EXPANDED or self.doc_forms > MAX_FORMS_PER_DOC:
            raise RedactionError("Die Datei enthält zu viel entpackten Inhalt für die Mustersuche.")

    @staticmethod
    def _limit(size: int, forms: int) -> None:
        if size > MAX_STREAM_DECODED or forms > MAX_FORMS_PER_PAGE:
            raise RedactionError(_TOO_MUCH)

    def _expand(self, streams, res, token, page_res, depth) -> tuple:
        size, names = self._scan(streams)
        forms = 0
        tables = []
        for d in (res, page_res):
            xobjects = d.get("/XObject") if d is not None else None
            # items(), not get(): a name that is not valid UTF-8 cannot be looked up
            tables.append(dict(xobjects.items()) if xobjects is not None and names else {})
        for name, count in names:
            child = None
            for table in tables:
                child = table.get("/" + name)
                if child is not None:
                    break
            if child is None:
                continue
            if child.get("/Subtype") == "/Form":
                b, f = self._form(child, res, token, page_res, depth + 1)
                size, forms = size + count * b, forms + count * f
            else:
                size += count * _DO_COST
            self._limit(size, forms)
        self._limit(size, forms)
        return size, forms

    def _form(self, form, caller_res, caller_token, page_res, depth) -> tuple:
        og = form.objgen
        own = form.get("/Resources")
        key = (og, None if own is not None else caller_token)
        hit = self.memo.get(key)
        if hit is None:
            if depth > MAX_FORM_DEPTH or og in self.stack:
                raise RedactionError("Die Datei kann nicht geprüft werden (Formulare rufen sich selbst auf oder "
                                     "sind zu tief verschachtelt) und wird deshalb nicht durchsucht.")
            self.stack.add(og)
            res, token = (own, og) if own is not None else (caller_res, caller_token)
            if own is not None:
                self._fonts(own, page_res, depth)
            b, f = self._expand([form], res, token, page_res, depth)
            self.stack.discard(og)
            hit = self.memo[key] = (b + _DO_COST, f + 1)
        return hit

    def _fonts(self, res, page_res, depth: int) -> None:
        """What pdfium parses for the fonts of one resource dictionary (into ``font_bytes``)."""
        fonts = res.get("/Font") if res is not None else None
        for font in (fonts.values() if fonts is not None else ()):
            self._font(font, res, page_res, depth)

    def _font(self, font, res, page_res, depth: int) -> None:
        og = font.objgen
        if og != (0, 0):
            if og in self.seen_fonts:
                return
            self.seen_fonts.add(og)
        _check_deadline(self.deadline)
        for key in ("/ToUnicode", "/Encoding", "/CIDToGIDMap"):
            stream = font.get(key)
            if isinstance(stream, pikepdf.Stream):
                self._font_stream(stream)
        descriptor = font.get("/FontDescriptor")
        for key in ("/FontFile", "/FontFile2", "/FontFile3"):
            program = descriptor.get(key) if descriptor is not None else None
            # a font program may be large (CJK): only bounded, not counted as page content
            if program is not None and not redact_budget.fits(program):
                raise redact_budget.TooLarge("font program")
        kids = font.get("/DescendantFonts")
        if kids is not None and font.get("/Subtype") == "/Type0":
            for kid in kids:
                if kid.get("/Subtype") != "/Type0":
                    self._font(kid, res, page_res, depth)
        procs = font.get("/CharProcs") if font.get("/Subtype") == "/Type3" else None
        if procs is None:
            return
        own = font.get("/Resources")
        for proc in procs.values():
            size, _forms = self._expand([proc], own if own is not None else res, ("t3", og), page_res, depth + 1)
            self.font_bytes += size
            self._limit(self.font_bytes, 0)

    def _font_stream(self, stream) -> None:
        og = stream.objgen
        if og in self.fonts:
            return
        self.fonts.add(og)
        self.font_bytes += self._scan([stream])[0]
        self._limit(self.font_bytes, 0)


def _check_field_tree(acro) -> None:
    """pdfium walks the field tree of a form along EVERY path: refuse one whose shared or circular ``/Kids``
    multiply to more paths than any real form has."""
    fields = acro.get("/Fields") if acro is not None else None
    if fields is None:
        return
    paths: dict = {}
    open_nodes: set = set()

    def walk(node, depth) -> int:
        kids = node.get("/Kids") if hasattr(node, "get") else None
        if kids is None:
            return 1
        key = node.objgen if node.is_indirect else None
        if key in paths:
            return paths[key]
        if depth > 64 or (key is not None and key in open_nodes):
            raise RedactionError(_BAD_FORM)
        open_nodes.add(key)
        total = 1
        for kid in kids:
            total += walk(kid, depth + 1)
            if total > MAX_FIELD_PATHS:
                raise RedactionError(_BAD_FORM)
        open_nodes.discard(key)
        if key is not None:
            paths[key] = total
        return total

    total = 0
    for field in fields:
        total += walk(field, 0)
        if total > MAX_FIELD_PATHS:
            raise RedactionError(_BAD_FORM)


def _strings(value) -> list:
    if isinstance(value, pikepdf.String):
        return [str(value)]
    if isinstance(value, pikepdf.Array):
        return [str(v) for v in value if isinstance(v, pikepdf.String)]
    return []


def _field(annot, key):
    """``key`` of a widget, inherited through its field parents."""
    node = annot
    for _ in range(64):
        if node is None:
            break
        value = node.get(key)
        if value is not None:
            return value
        node = node.get("/Parent")
    return None


def _annotations(page_obj) -> dict:
    """``{"present", "texts": [(label, value, rect, is a field value)], "appearances", "unsearched"}``."""
    info = {"present": False, "texts": [], "appearances": [], "unsearched": False}
    annots = page_obj.get("/Annots")
    if annots is None:
        return info
    if len(annots) > MAX_ANNOTS_PER_PAGE:
        raise RedactionError("Eine Seite hat zu viele Anmerkungen für die Mustersuche.")
    for annot in annots:
        if not isinstance(annot, pikepdf.Dictionary):
            continue
        kind = str(annot.get("/Subtype"))
        if kind == "/Popup" or (kind == "/Link" and annot.get("/AP") is None):
            continue
        info["present"] = True
        ap = annot.get("/AP")
        normal = ap.get("/N") if ap is not None else None
        if isinstance(normal, pikepdf.Stream):
            info["appearances"].append(normal)
        elif normal is not None:
            info["appearances"].extend(v for v in normal.values() if isinstance(v, pikepdf.Stream))
        values = [("", t, False) for t in _strings(annot.get("/Contents")) + _strings(annot.get("/Subj"))]
        rich = annot.get("/RC")
        values += [("", re.sub(r"<[^<>]*>", " ", t), False) for t in _strings(rich)]
        unreadable = kind in _UNREADABLE_KINDS or isinstance(rich, pikepdf.Stream)
        if kind == "/Widget":
            name = " ".join(_strings(_field(annot, "/T")))
            label = name + ": " if name else ""
            for key in ("/V", "/DV", "/TU"):
                value = _field(annot, key)
                values += [(label, t, key != "/TU") for t in _strings(value)]
                unreadable = unreadable or isinstance(value, pikepdf.Stream)
            unreadable = unreadable or (_field(annot, "/FT") == "/Sig" and normal is not None)
        info["unsearched"] = info["unsearched"] or unreadable
        try:
            x0, y0, x1, y1 = (float(v) for v in annot.get("/Rect"))
        except (TypeError, ValueError):
            info["unsearched"] = True
            continue
        rect = (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
        info["texts"].extend((label, value, rect, field) for label, value, field in values if value.strip())
    return info


def _precheck(pdf_bytes: bytes, pdfium_count: int, deadline: float) -> list:
    """Refuse what pdfium must not be given (decompression bombs, repeated nested forms, a page tree that cannot be
    checked) BEFORE it parses a page - a parse would hold the process-wide pdfium lock and unbounded memory.
    Everything that goes wrong here refuses the file. Returns the annotation facts of every page."""
    try:
        with pikepdf.open(io.BytesIO(pdf_bytes)) as pk:
            try:
                check_page_tree(pk, pdfium_count, pdf_bytes)
            except RedactionError:
                raise RedactionError("Die Datei kann nicht geprüft werden (fehlerhafter Seitenbaum) und wird "
                                     "deshalb nicht durchsucht.") from None
            acro = pk.Root.get("/AcroForm")
            _check_field_tree(acro)
            xfa = acro is not None and acro.get("/XFA") is not None
            cost = _Cost(deadline)
            facts, chars = [], 0
            for page in pk.pages:
                _check_deadline(deadline)
                info = _annotations(page.obj)
                info["unsearched"] = info["unsearched"] or xfa
                chars += sum(len(t[1]) for t in info["texts"])
                if chars > MAX_ANNOT_CHARS:
                    raise RedactionError("Die Anmerkungen enthalten zu viel Text für die Mustersuche.")
                contents = page.obj.get("/Contents")
                if contents is None:
                    contents = []
                elif not isinstance(contents, pikepdf.Array):
                    contents = [contents]
                cost.page(_resources(page.obj), [c for c in contents if isinstance(c, pikepdf.Stream)],
                          info.pop("appearances"))
                facts.append(info)
            return facts
    except RedactionError:
        raise
    except redact_budget.TooLarge:
        raise RedactionError(_TOO_MUCH) from None
    except Exception as e:
        _LOG.warning("pattern search: pre-check failed: %s", e, exc_info=True)
        raise RedactionError(_UNCHECKABLE) from None


def find_matches(pdf_bytes: bytes, pattern_ids: Optional[Iterable[str]] = None, *,
                 time_budget: float = TIME_BUDGET_S, year_max: Optional[int] = None) -> dict:
    """``{"matches", "pages_without_text", "outside_visible", "outside_pages", "outside_visible_truncated",
    "image_pages", "unsearched_annotations", "unmapped_pages", "page_count"}``. One entry of ``matches`` is one RECTANGLE: a hit that
    wraps over several lines yields several entries with the same ``match`` number. ``page`` is 0-based (like the
    regions of ``redact``). A hit with no rectangle on the visible page (outside the CropBox, or text without any
    glyph box) is NOT in ``matches`` (it could not be covered); it is named in ``outside_visible`` (at most
    ``MAX_OUTSIDE``; ``outside_pages`` names every page)."""
    try:
        patterns = load_patterns()
    except PatternError:
        _LOG.error("pattern table is malformed", exc_info=True)
        raise RedactionError("Die Mustersuche ist nicht verfügbar.") from None
    try:
        wanted = patterns.select(pattern_ids)  # validates the ids before any work
    except PatternError as e:
        raise RedactionError(str(e)) from None
    redact_budget.start()  # the clock and counters of THIS call (never those of an earlier redaction)
    try:
        return _search(pdf_bytes, patterns, wanted, time.monotonic() + time_budget, year_max)
    finally:
        redact_budget.reset()


def _search(pdf_bytes, patterns, wanted, deadline, year_max) -> dict:
    import pypdfium2 as pdfium
    labels = patterns.labels()
    bg = _is_background()
    pdf = flat = None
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
        facts = _precheck(pdf_bytes, count, deadline)
        with _lock(bg):
            pdf.init_forms()  # only now: pdfium walks the field tree of a form
            if any(f["present"] for f in facts):
                flat = pdfium.PdfDocument(pdf_bytes)  # the copy that gets flattened; ``pdf`` stays untouched
                flat.init_forms()
        matches: list = []
        without_text: list = []
        outside: list = []
        outside_pages: set = set()
        image_pages: list = []
        context_unsure: list = []
        unsearched: list = []
        unmapped: list = []
        truncated = False
        match_no = 0
        needs_context = any(f.context is not None for p in patterns.patterns if p.id in wanted
                            for f in p.forms)
        for i in range(count):
            _check_deadline(deadline)
            hits, page_info = _scan_page(pdf, flat, i, bg, patterns, wanted, year_max, deadline, facts[i])
            if not page_info["text"]:
                without_text.append(i)
            if page_info["image"]:
                image_pages.append(i)
            if page_info["unsearched"]:
                unsearched.append(i)
            if page_info["unmapped"]:
                unmapped.append(i)
            if needs_context and facts[i]["texts"]:
                context_unsure.append(i)
            for hit, rects in hits:
                entry = {"page": i, "pattern": hit.pattern, "label": labels[hit.pattern],
                         "text": " ".join(hit.text.split()), "confidence": hit.confidence, "partial": hit.partial}
                for r in rects:
                    matches.append({"match": match_no, **entry,
                                    "region": {"page": i, "x0": r[0], "y0": r[1], "x1": r[2], "y1": r[3]}})
                if len(matches) > MAX_REGIONS:
                    raise RedactionError("Zu viele Treffer für eine Schwärzung – bitte die Suche auf "
                                         "einzelne Muster einschränken.")
                if rects:
                    match_no += 1
                    continue
                outside_pages.add(i)
                if len(outside) < MAX_OUTSIDE:
                    outside.append(entry)
                else:
                    truncated = True
        return {"matches": matches, "pages_without_text": without_text, "outside_visible": outside,
                "outside_pages": sorted(outside_pages), "outside_visible_truncated": truncated,
                "image_pages": image_pages, "unsearched_annotations": unsearched, "unmapped_pages": unmapped,
                "context_unsure_pages": context_unsure, "page_count": count}
    except RedactionError:
        raise
    except PatternError as e:  # PatternTimeout / PatternLimit: nothing partial is ever answered
        raise RedactionError(str(e)) from None
    except Exception as e:
        _LOG.warning("pattern search failed: %s", e, exc_info=True)
        raise RedactionError("Die Seiten des PDFs können nicht auf Text untersucht werden.") from None
    finally:
        for doc in (flat, pdf):
            if doc is not None:
                try:
                    with _lock(bg):
                        doc.close()
                except Exception:  # pragma: no cover
                    pass


def _large_image(page, bbox) -> bool:
    """True when pictures cover a large share of the page (a scan with a stamp or page number as its only text)."""
    import pypdfium2.raw as pdfium_c
    left, bottom, right, top = bbox
    area = max((right - left) * (top - bottom), 1.0)
    covered = 0.0
    for n, obj in enumerate(page.get_objects(max_depth=1)):
        if n >= 5000:
            break
        if obj.type == pdfium_c.FPDF_PAGEOBJ_FORM:
            if not any(o.type == pdfium_c.FPDF_PAGEOBJ_IMAGE
                       for o in page.get_objects(form=obj, max_depth=4)):
                continue
        elif obj.type != pdfium_c.FPDF_PAGEOBJ_IMAGE:
            continue
        x0, y0, x1, y1 = obj.get_bounds()
        covered += max(0.0, min(x1, right) - max(x0, left)) * max(0.0, min(y1, top) - max(y0, bottom))
        if covered >= IMAGE_SHARE * area:
            return True
    return False


def _scan_page(pdf, flat, i, bg, patterns, wanted, year_max, deadline, facts):
    """``(hits with rectangles, {"text", "image", "unsearched", "unmapped"})`` of one page. The page text is ALWAYS read from
    the untouched page; a page with annotations is additionally flattened in a SECOND in-memory copy (``flat``)
    and what only shows there is added. Flattening can drop text of the page itself (resources inherited from
    the page tree), so the flattened layer never replaces the original one."""
    import pypdfium2.raw as pdfium_c
    page = tp = flat_page = flat_tp = None
    unsearched = facts["unsearched"]
    try:
        with _lock(bg):
            page = pdf[i]
            geometry = (tuple(page.get_bbox()), page.get_rotation(), *page.get_size())
            image = _large_image(page, geometry[0])
            tp = page.get_textpage()
        has_text, out, unmapped = _every_way_up(page, tp, bg, patterns, wanted, year_max, deadline, geometry)
        if facts["present"]:
            with _lock(bg):
                flat_page = flat[i]
                rc = pdfium_c.FPDFPage_Flatten(flat_page, pdfium_c.FLAT_NORMALDISPLAY)
                if rc == pdfium_c.FLATTEN_FAIL:
                    unsearched = True
                elif rc == pdfium_c.FLATTEN_SUCCESS:
                    flat_page.close()
                    flat_page = flat[i]
                    flat_tp = flat_page.get_textpage()
            if flat_tp is not None:
                flat_has_text, more, flat_unmapped = _every_way_up(flat_page, flat_tp, bg, patterns, wanted, year_max,
                                                                   deadline, geometry)
                has_text = has_text or flat_has_text
                unmapped = unmapped or flat_unmapped
                _add_new(out, more)
        with _lock(bg):
            texts = [(_labels(tp, name, rect, field), value, rect)
                     for name, value, rect, field in facts["texts"]]
        bbox, rotation, w_pt, h_pt = geometry
        _add_annotation_hits(out, texts, patterns, wanted, year_max, deadline,
                             lambda box: _on_page(box, bbox, rotation, w_pt, h_pt))
        return out, {"text": has_text, "image": image, "unsearched": unsearched, "unmapped": unmapped}
    finally:
        with _lock(bg):
            for obj in (flat_tp, flat_page, tp, page):
                if obj is not None:
                    try:
                        obj.close()
                    except Exception:  # pragma: no cover
                        pass


def _every_way_up(page, tp, bg, patterns, wanted, year_max, deadline, geometry) -> tuple:
    """``_text_hits`` of a page whatever way up its text stands. pdfium puts the words in the order of the page AS
    DISPLAYED: on a sheet upside down the groups of an IBAN came backwards, were not found and looked like phone
    numbers. So such text is read with the page turned upright (the character boxes do not depend on the turn), and
    each reading answers only for the text that stands upright in it, and for a number whose check digits are
    right: two layers of text a little apart can be read on the sheet as it lies only."""
    with _lock(bg):
        turns = sorted(_turns(tp, deadline) - {geometry[1]})
    has_text, out, unmapped = _text_hits(tp, bg, patterns, wanted, year_max, deadline, geometry,
                                         geometry[1] if turns else None)
    for turn in turns:
        turned = None
        try:
            with _lock(bg):
                page.set_rotation(turn)
                turned = page.get_textpage()
            _add_new(out, _text_hits(turned, bg, patterns, wanted, year_max, deadline, geometry, turn)[1])
        finally:
            if turned is not None:
                with _lock(bg):
                    turned.close()
    return has_text, out, unmapped


def _text_hits(tp, bg, patterns, wanted, year_max, deadline, geometry, turn=None) -> tuple:
    """``(has text, [(hit, rectangles)], has unmapped characters)`` of one text page; with ``turn`` only the hits
    that stand upright at this turn of the page."""
    with _lock(bg):
        n = tp.count_chars()
        if n > MAX_CHARS_PER_PAGE:
            raise RedactionError("Eine Seite enthält zu viel Text für die Mustersuche.")
        text, idx_map = _read_text(tp, n)
        unmapped = _unmapped(tp, n, deadline)
        rejoined = _rejoined(tp, text, idx_map, deadline)
    if not text.strip():
        return False, [], unmapped
    out = _placed(tp, bg, text, idx_map, patterns, wanted, year_max, deadline, geometry, turn)
    if rejoined is not None:  # can only add
        _add_new(out, _placed(tp, bg, *rejoined, patterns, wanted, year_max, deadline, geometry, turn))
    return True, out, unmapped


def _placed(tp, bg, text, idx_map, patterns, wanted, year_max, deadline, geometry, turn) -> list:
    """``[(hit, rectangles)]`` of one reading of a text page."""
    found = patterns.find(text, wanted, year_max, deadline=deadline)
    bbox, rotation, w_pt, h_pt = geometry
    out = []
    if found:
        with _lock(bg):
            for hit in found:
                boxes, upright, askew = [], 0, 0
                for k in range(hit.start, hit.end):
                    if not (k - hit.start) % 1000:
                        _check_deadline(deadline)
                    if text[k] in "\r\n":
                        continue
                    l, b, r, t = tp.get_charbox(idx_map[k])
                    if r > l and t > b:  # a generated or invisible character has no box
                        boxes.append((l, b, r, t))
                    if turn is not None:
                        way = _upright(tp, idx_map[k])
                        upright += way == turn
                        askew += way not in (turn, None)
                if askew > upright and not (hit.confidence == "validated" and hit.pattern in CHECK_DIGITS):
                    continue
                # per line in user space, then to the visible page
                rects = [r for r in (_on_page(line, bbox, rotation, w_pt, h_pt)
                                     for line in geo.group_lines(boxes)) if r is not None]
                out.append((hit, rects))
    return out


def _key(hit) -> tuple:
    return hit.pattern, "".join(c for c in hit.text if c.isalnum())


def _same_place(a, b) -> bool:
    """The middle of one rectangle lies in the other: the padded ones of two lines overlap at their edges."""
    return any(q[0] <= (p[0] + p[2]) / 2 <= q[2] and q[1] <= (p[1] + p[3]) / 2 <= q[3] for p, q in ((a, b), (b, a)))


def _add_new(out: list, more: list) -> None:
    """Append the hits of ``more`` that are not already in ``out`` (same value at the same place; ``None`` stands for
    a place outside the visible page)."""
    shown: dict = {}
    for hit, rects in out:
        shown.setdefault(_key(hit), []).extend(rects or [None])
    for hit, rects in more:
        known = shown.setdefault(_key(hit), [])
        if all(any(r is k or (r and k and _same_place(r, k)) for k in known) for r in rects or [None]):
            continue
        known.extend(rects or [None])
        out.append((hit, rects))


def _labels(tp, name: str, rect, field: bool) -> list:
    """The texts that may name a value: the field name and, for a field value, the page text left of and
    above the field (user space; on a rotated page these are not the visible directions, which only costs
    context, never a shape hit)."""
    labels = [name]
    if field:
        x0, y0, x1, y1 = rect
        for left, bottom, right, top in ((x0 - LABEL_LEFT_PT, y0, x0 - 0.5, y1),
                                         (x0, y1 + 0.5, x1, y1 + LABEL_ABOVE_PT)):
            near = tp.get_text_bounded(left=left, bottom=bottom, right=right, top=top).split()
            if near:
                labels.append(" ".join(near)[-80:] + " ")
    return labels


def _on_page(box, bbox, rotation, w_pt, h_pt):
    """A user-space box as a padded rectangle of the visible page; None outside the CropBox (not coverable)."""
    vis = geo.visible_fractions(box, bbox, rotation)
    vis = geo.clip(vis) if vis is not None else None
    return None if vis is None else geo.pad(vis, w_pt, h_pt)


def _add_annotation_hits(out: list, texts: list, patterns, wanted, year_max, deadline, on_page) -> None:
    """Hits in annotation strings that the flattened text layer did not show (no appearance, a sticky note, a
    hidden field): answered with the annotation's whole rectangle."""
    shown: dict = {}
    for hit, rects in out:
        shown.setdefault(_key(hit), []).extend(rects)
    for labels, value, box in texts:
        _check_deadline(deadline)
        found = [hit for label in labels
                 for hit in patterns.find(label + value, wanted, year_max, deadline=deadline)
                 if hit.start >= len(label)]
        for hit in found:
            rect = on_page(box)
            known = shown.get(_key(hit))
            if known is not None and (rect is None or any(_same_place(r, rect) for r in known)):
                continue
            shown.setdefault(_key(hit), []).extend([rect] if rect is not None else [])
            out.append((hit, [rect] if rect is not None else []))
