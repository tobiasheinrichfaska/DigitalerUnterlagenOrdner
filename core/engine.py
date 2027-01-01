# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""The PDF engine port — the impure boundary the data-driven commands call.

Engine-backed commands (compress/rotate/split/merge) need real byte work. They
talk to an ``Engine`` so their *structural* logic stays pure and testable with a
fake engine; ``RealEngine`` wraps the existing services / pypdf for production.
"""

from __future__ import annotations

import hashlib
import io
import logging
import re
import threading
from contextlib import contextmanager
from collections import OrderedDict
from typing import List, Optional, Protocol, runtime_checkable

import pikepdf
from pypdf import PdfReader, PdfWriter

from formats.own_resources import keep_own_resources
from formats.pdf_forms import any_form, concat_pages, has_form, split_every
from infra.pdf_pages import append_document


@runtime_checkable
class Engine(Protocol):
    def page_count(self, pdf_bytes: bytes) -> int: ...

    def compress(self, pdf_bytes: bytes, dpi: int, method=None) -> Optional[bytes]:
        """Smaller re-encoded PDF. ``method`` picks one (jpg/png/pikepdf); None = best.
        Returns None if that method didn't beat the original."""

    def compress_methods(self, pdf_bytes: bytes, dpi: int) -> dict:
        """Map of method -> result size, only for methods smaller than the original."""

    def rotate(self, pdf_bytes: bytes, angle: int) -> bytes:
        """All pages rotated by ``angle`` degrees (multiple of 90)."""

    def split(self, pdf_bytes: bytes) -> List[bytes]:
        """One single-page PDF per page (used in D3b)."""

    def split_chunks(self, pdf_bytes: bytes, size: int) -> List[tuple]:
        """``(pdf_bytes, page_count)`` for consecutive chunks of ``size`` pages —
        direct page-range copy (avoids the per-page split + re-merge round-trip)."""

    def merge(self, parts: List[bytes]) -> bytes:
        """Concatenate PDFs page-by-page (used in D3b)."""

    def redact(self, pdf_bytes: bytes, regions, rasterize_all: bool = False, markers=()) -> bytes:
        """PDF with black boxes burned into the pixels of the affected pages (or of all pages with
        ``rasterize_all``); fail-closed self-check, raises ``core.redaction.RedactionError``."""


_log = logging.getLogger(__name__)


def _cut_page_cross_references(pdf, keep_field_parents: bool = False) -> None:
    """Prepare the (private, in-memory) parse of the source for copying single pages out of it.
    qpdf nulls references to other source pages on copy, which would leave DEAD internal links
    (GoTo/Dest -> null) in every part; drop those annotations. Also cut what would drag the
    siblings' structures along: an annotation's ``/P`` and (non-popup) ``/Parent`` (form-field
    trees reach the widgets of every other page) and article beads ``/B``. ``keep_field_parents``
    keeps a widget's ``/Parent`` (formats.pdf_forms: the field holds name and value; the ``/P``
    removal above already stops the tree from dragging sibling pages along)."""
    for page_idx, page in enumerate(pdf.pages):
        obj = page.obj
        try:
            if "/B" in obj:
                del obj["/B"]
            annots = obj.get("/Annots")
            if annots is None:
                continue
            keep = pikepdf.Array()
            for a in annots:
                try:
                    if "/Dest" in a:
                        continue
                    act = a.get("/A")
                    if act is not None and act.get("/S") == pikepdf.Name.GoTo:
                        continue
                    if "/P" in a:
                        del a["/P"]
                    if ("/Parent" in a and a.get("/Subtype") != pikepdf.Name.Popup
                            and not (keep_field_parents and a.get("/Subtype") == pikepdf.Name.Widget)):
                        del a["/Parent"]
                except Exception as exc:
                    _log.warning("annotation skipped on page %d: %r", page_idx, exc)
                    continue
                keep.append(a)
            obj["/Annots"] = keep
        except Exception as exc:
            _log.warning("annotation cleanup failed on page %d: %r", page_idx, exc)
            continue


# CP-4: a text/vector-only PDF can't shrink by rasterising (a 150-dpi page image is >= ~20 KB,
# a text page a few KB), yet evaluating the render methods costs ~60 s on 1000 pages.
_TEXT_ONLY_MAX_BYTES_PER_PAGE = 20_000
# BI is a keyword: preceded by a delimiter/whitespace/start, followed by ANY delimiter or whitespace
# (`BI/W 2 ...` is valid). Over-matching only costs a full evaluation (any doubt => not text-only).
_INLINE_IMAGE_RE = re.compile(rb"(?:^|[\s>\])\x00])BI(?=[\s/<\[(\x00]|$)")


def _inherited(obj, key):
    seen = set()
    for _ in range(64):
        if obj is None or id(obj) in seen:
            return None
        seen.add(id(obj))
        if key in obj:
            return obj[key]
        obj = obj.get("/Parent")
    return None


_DECODE_CAP = 4_000_000          # inflated bytes scanned per content stream
_DECODE_TOTAL_CAP = 64_000_000   # inflated bytes scanned per document


def _capped_stream_bytes(st, cap=_DECODE_CAP):
    """Decoded bytes of a stream, or None when it inflates beyond ``cap`` (R16-1: a deflate
    bomb must never be fully inflated just to look for inline images)."""
    import zlib
    try:
        filt = st.get("/Filter")
        if filt is None:
            raw = st.read_raw_bytes()
            return raw if len(raw) <= cap else None
        names = [str(f) for f in filt] if isinstance(filt, pikepdf.Array) else [str(filt)]
        if names == ["/FlateDecode"] and st.get("/DecodeParms") is None:
            d = zlib.decompressobj()
            out = d.decompress(st.read_raw_bytes(), cap + 1)
            return out if len(out) <= cap else None
        raw = st.read_raw_bytes()
        if len(raw) > cap // 8:  # other/chained filters: cannot bound the inflation
            return None
        out = st.read_bytes()
        return out if len(out) <= cap else None
    except Exception:
        return None


def _resources_have_raster(res, seen, depth=0) -> bool:
    """True if a resource dict reaches an image, pattern or shading (recurses into Forms)."""
    if res is None:
        return False
    if "/Pattern" in res or "/Shading" in res:
        return True  # may paint images / big gradients: be conservative
    xobjs = res.get("/XObject")
    if xobjs is None:
        return False
    for _name, xo in xobjs.items():
        try:
            key = xo.objgen
            if key != (0, 0):
                if key in seen:
                    continue
                seen.add(key)
            sub = xo.get("/Subtype")
            if sub == pikepdf.Name.Image:
                return True
            if sub == pikepdf.Name.Form:
                body = _capped_stream_bytes(xo)
                if depth > 8 or body is None or _INLINE_IMAGE_RE.search(body):
                    return True
                if _resources_have_raster(xo.get("/Resources"), seen, depth + 1):
                    return True
        except Exception:
            return True  # unreadable: let the full evaluation decide
    return False


def _annot_has_appearance(ann) -> bool:
    """Any annotation with an appearance stream may paint images/stamps: any doubt -> True,
    except plain text-like appearances without XObject/Pattern/Shading/inline images."""
    try:
        ap = ann.get("/AP")
        if ap is None:
            return False
        seen: set = set()
        stack = [ap]
        for _ in range(256):
            if not stack:
                return False
            o = stack.pop()
            if isinstance(o, pikepdf.Dictionary) and not isinstance(o, pikepdf.Stream):
                stack.extend(v for _k, v in o.items())
                continue
            if isinstance(o, pikepdf.Stream):
                if o.objgen != (0, 0):
                    if o.objgen in seen:
                        continue
                    seen.add(o.objgen)
                body = _capped_stream_bytes(o)
                if body is None or _INLINE_IMAGE_RE.search(body):
                    return True
                if _resources_have_raster(o.get("/Resources"), seen):
                    return True
        return True  # too deep/wide: doubt
    except Exception:
        return True


def is_text_only_pdf(pdf_bytes: bytes) -> bool:
    """Cheap structural check (no rendering): no images (XObject / inline / pattern / shading)
    anywhere and a small file per page. Any doubt or parse failure -> False (full evaluation)."""
    try:
        with pikepdf.open(io.BytesIO(pdf_bytes), suppress_warnings=True) as pdf:
            n = len(pdf.pages)
            if n == 0 or len(pdf_bytes) / n > _TEXT_ONLY_MAX_BYTES_PER_PAGE:
                return False
            seen: set = set()
            seen_streams: set = set()
            total = 0
            for page in pdf.pages:
                if _resources_have_raster(_inherited(page.obj, "/Resources"), seen):
                    return False
                for ann in page.obj.get("/Annots") or []:
                    if _annot_has_appearance(ann):
                        return False
                contents = page.obj.get("/Contents")
                if contents is not None:
                    streams = list(contents) if isinstance(contents, pikepdf.Array) else [contents]
                    for st in streams:
                        key = st.objgen
                        if key != (0, 0):
                            if key in seen_streams:
                                continue
                            seen_streams.add(key)
                        body = _capped_stream_bytes(st)
                        if body is None:
                            return False
                        total += len(body)
                        if total > _DECODE_TOTAL_CAP or _INLINE_IMAGE_RE.search(body):
                            return False
            return True
    except Exception:
        _log.debug("text-only check failed; evaluating fully", exc_info=True)
        return False


class RealEngine:
    """Production engine: pypdf for structure, compress_pdf_bytes for compression.

    Memoises ``compress_all_methods`` per (content, dpi) so re-selecting a node
    doesn't recompute its compressions. Keyed by a hash of the bytes, so it stays
    valid as long as the node's bytes are unchanged and invalidates automatically
    when they change (rotate/compress/import). Bounded LRU to cap memory.
    """

    def __init__(self):
        self._mcache: "OrderedDict[tuple, dict]" = OrderedDict()
        self._mcache_max = 16
        self._mcache_lock = threading.Lock()
        self._forget_epoch = 0  # bumped by forget(): work that started before it must not memoise afterwards
        self._tls = threading.local()  # epoch captured by work_epoch() BEFORE a caller reads its bytes
        # in-flight compress_all_methods per key, so concurrent callers share one run (C-7)
        self._inflight: dict = {}
        # variants loaded from a .belegtool (persisted): NOT LRU-bounded, so every
        # node's saved variants stay available after reopening. Keyed like _mcache.
        # Guarded by _mcache_lock too — seed_variants writes it during open() while
        # variants_for/evaluated iterate it on other pywebview threads.
        self._persisted: dict = {}
        self._shrinks: set = set()  # digests with a smaller version at some DPI, for known_smaller
        # PF-2: digest -> {dpi: True} index over _persisted (ordered), so variants_for /
        # evaluated are O(1) per leaf instead of scanning every persisted entry.
        # Guarded by _mcache_lock like _persisted itself.
        self._pidx: dict = {}
        # identity-memoised sha1 (the model's bytes are immutable, so a given bytes
        # object hashes once) — _doc_response_locked calls variants_for/evaluated per
        # leaf on EVERY edit while holding the CoreApi lock; without the memo each
        # call re-hashes the document's full bytes. Same pattern as CoreApi._version_of.
        # The strong ref to the bytes is what makes id-keying safe; evicting only by
        # entry count could pin 256 FULL leaf byte-strings (incl. closed sessions'),
        # so eviction is ALSO byte-budgeted. An evicted entry simply re-hashes.
        self._dcache: "OrderedDict[int, tuple]" = OrderedDict()
        self._dcache_lock = threading.Lock()
        self._dcache_bytes = 0
        self._dcache_max_entries = 256
        self._dcache_budget = 64 * 1024 * 1024
        # PF-1: identity memo WITHOUT a count/byte cap. The documents' own leaf bytes
        # are alive anyway, so the memo adds no copies; what it must not do is pin
        # bytes nobody else holds (closed sessions). Entries whose only remaining
        # referrers are the memo itself are evicted LRU under a byte budget (no refcount
        # tricks; see set_live_bytes / _evict_dlive). The
        # small budgeted LRU above stays as the second layer (unchanged semantics).
        self._dlive: "OrderedDict[int, tuple]" = OrderedDict()
        # R10-4: pinned BYTES are bounded too — a sweep also runs once the memo pins more
        # than max(64 MiB, 2x the bytes that were still live after the last sweep).
        self._dlive_bytes = 0
        self._dlive_budget = 64 * 1024 * 1024

    @contextmanager
    def work_epoch(self):
        """Capture the forget epoch now, before the caller reads the bytes it will evaluate; results
        computed inside are memoised only if no ``forget`` ran meanwhile."""
        with self._mcache_lock:
            epoch = self._forget_epoch
        prev = getattr(self._tls, "epoch", None)
        self._tls.epoch = epoch
        try:
            yield
        finally:
            self._tls.epoch = prev

    def forget(self, *sources: bytes) -> None:
        """Drop every cached trace of the given source byte strings (variant memo, persisted
        variants, digest memos) — used after an irreversible redaction so the old version is no
        longer reachable from this engine. Hashes directly (never re-pins the source)."""
        drop = {hashlib.sha1(b).digest() for b in sources if b}
        if not drop:
            return
        with self._mcache_lock:
            self._forget_epoch += 1
            for key in [k for k in self._mcache if k[0] in drop]:
                del self._mcache[key]
            for key in [k for k in self._persisted if k[0] in drop]:
                del self._persisted[key]
            self._shrinks -= drop
            for dg in drop:
                self._pidx.pop(dg, None)
        with self._dcache_lock:
            for key, (old, dg) in [(k, v) for k, v in self._dcache.items() if v[1] in drop]:
                del self._dcache[key]
                self._dcache_bytes -= len(old)
            for key, (old, dg) in [(k, v) for k, v in self._dlive.items() if v[1] in drop]:
                del self._dlive[key]
                self._dlive_bytes -= len(old)

    def redact(self, pdf_bytes: bytes, regions, rasterize_all: bool = False, markers=()) -> bytes:
        from formats.redact_pdf import redact_pdf
        return redact_pdf(pdf_bytes, regions, rasterize_all, markers)

    def release_all(self) -> None:
        """SK-1: drop every cached byte string (variant memo, persisted variants, digest
        memos). Called when the last document is closed so an idle app pins nothing from
        closed documents. In-flight computations keep their own references and re-memoise."""
        with self._mcache_lock:
            self._mcache.clear()
            self._persisted.clear()
            self._shrinks.clear()
            self._pidx.clear()
        with self._dcache_lock:
            self._dcache.clear()
            self._dcache_bytes = 0
            self._dlive.clear()
            self._dlive_bytes = 0

    def set_live_bytes(self, nbytes: int) -> None:
        """Hint from the caller: total bytes of the leaf sources of all open documents.
        The identity memo keeps up to max(64 MiB, 2x this) pinned (LRU by last use), so a
        large open document is never re-hashed. No refcount semantics involved."""
        with self._dcache_lock:
            self._dlive_budget = max(64 * 1024 * 1024, 2 * max(0, int(nbytes)))
            self._evict_dlive()

    def _evict_dlive(self) -> None:
        """Caller holds _dcache_lock. LRU eviction (least recently used first)."""
        while self._dlive and self._dlive_bytes > self._dlive_budget:
            _k, (old, _d) = self._dlive.popitem(last=False)
            self._dlive_bytes -= len(old)

    def _digest(self, pdf_bytes: bytes) -> bytes:
        key = id(pdf_bytes)
        with self._dcache_lock:
            ent = self._dlive.get(key)
            if ent is not None and ent[0] is pdf_bytes:
                self._dlive.move_to_end(key)
                return ent[1]
            ent = self._dcache.get(key)
            if ent is not None and ent[0] is pdf_bytes:
                self._dcache.move_to_end(key)
                return ent[1]
        d = hashlib.sha1(pdf_bytes).digest()
        with self._dcache_lock:
            old = self._dlive.pop(key, None)
            if old is not None:
                self._dlive_bytes -= len(old[0])
            self._dlive[key] = (pdf_bytes, d)
            self._dlive_bytes += len(pdf_bytes)
            self._evict_dlive()
        if len(pdf_bytes) > self._dcache_budget:
            # a single object larger than the whole budget can't stay in the LRU layer —
            # caching it would just drain every other entry, then evict itself.
            return d
        with self._dcache_lock:
            # the cache holds the bytes, so a live id can't be reused for other bytes
            old = self._dcache.pop(key, None)
            if old is not None:  # defensive — a live entry's id can't actually collide
                self._dcache_bytes -= len(old[0])
            self._dcache[key] = (pdf_bytes, d)
            self._dcache_bytes += len(pdf_bytes)
            while self._dcache and (len(self._dcache) > self._dcache_max_entries
                                    or self._dcache_bytes > self._dcache_budget):
                _k, (old_bytes, _d) = self._dcache.popitem(last=False)
                self._dcache_bytes -= len(old_bytes)
        return d

    def variants_for(self, pdf_bytes: bytes) -> dict:
        """All known variants for this source as ``{dpi: {method: bytes}}`` — both
        freshly computed (hot cache) and loaded from file — for persistence on save."""
        digest = self._digest(pdf_bytes)
        out: dict = {}
        with self._mcache_lock:
            # _mcache is capped at _mcache_max (16) entries: a scan is O(1). The
            # persisted layer is unbounded → looked up through the digest index (PF-2).
            for (d, dpi), result in self._mcache.items():
                if d == digest and result:
                    out.setdefault(dpi, {}).update(result)
            for dpi in self._pidx.get(digest, ()):
                result = self._persisted.get((digest, dpi))
                if result:
                    out.setdefault(dpi, {}).update(result)
        return out

    def known_smaller(self, pdf_bytes: bytes) -> bool:
        """Whether a smaller version was found at ANY dpi, also after its bytes left the hot cache."""
        return self._digest(pdf_bytes) in self._shrinks or bool(self.variants_for(pdf_bytes))

    def evaluated(self, pdf_bytes: bytes, max_dpi: float = float("inf")) -> bool:
        """True if this source has been run through compress_all_methods at least once
        (at ``max_dpi`` or lower) — hot or persisted. Distinguishes 'not yet checked' from 'checked,
        nothing smaller found' (both yield empty variants_for), which the UI needs for
        the 'compression undecided' marker."""
        digest = self._digest(pdf_bytes)
        with self._mcache_lock:
            return (any(d == digest and dpi <= max_dpi for (d, dpi) in self._mcache)
                    or any(dpi <= max_dpi for dpi in self._pidx.get(digest, ())))

    def seed_variants(self, pdf_bytes: bytes, variants: dict) -> None:
        """Load persisted variants (``{dpi: {method: bytes}}``) so re-selecting the
        node is instant — no recompute. The layer is unbounded while its documents
        are open; ``prune_persisted`` frees it when they close."""
        digest = self._digest(pdf_bytes)
        try:
            src_pages = self.page_count(pdf_bytes)
        except Exception:
            src_pages = None  # unreadable source: nothing to compare against

        def _ok(vb) -> bool:
            if len(vb) >= len(pdf_bytes):
                return False  # saving packs the original too: found smaller before, larger now
            # same guard as fresh candidates (SV-4): a variant whose page count
            # differs from the source would shift every following node on reload
            if src_pages is None:
                return True
            try:
                return self.page_count(vb) == src_pages
            except Exception:
                return True  # unparseable: not a count mismatch (opaque/test blobs); Compress surfaces it

        for dpi, methods in (variants or {}).items():
            kept = {m: vb for m, vb in (methods or {}).items() if _ok(vb)}
            if kept:
                with self._mcache_lock:
                    self._persisted[(digest, int(dpi))] = kept
                    self._pidx.setdefault(digest, {})[int(dpi)] = True

    def prune_persisted(self, closed_sources, live_sources) -> None:
        """Drop the persisted variants of the CLOSED document's sources, keeping
        any that another open document still shares. Without this, every opened
        .belegtool's variant bytes stayed pinned for the whole app run (audit
        2026-11-03, L6). Scoped to closed−live (not "everything not live"): open()
        seeds variants BEFORE registering the session, so a concurrent close must
        not sweep those fresh seeds away. Hashing is id-memoised → cheap."""
        drop = {self._digest(b) for b in closed_sources if b}
        drop -= {self._digest(b) for b in live_sources if b}
        if not drop:
            return
        with self._mcache_lock:
            self._shrinks -= drop
            for dg in drop:
                for dpi in self._pidx.pop(dg, ()):
                    self._persisted.pop((dg, dpi), None)

    def _all_methods(self, pdf_bytes: bytes, dpi: int, cancel=None) -> dict:
        key = (self._digest(pdf_bytes), dpi)
        with self._mcache_lock:
            persisted = self._persisted.get(key)
        if persisted is not None:
            return persisted
        with self._mcache_lock:
            hit = self._mcache.get(key)
            if hit is not None:
                self._mcache.move_to_end(key)
                return hit
        with self._mcache_lock:
            waiter = self._inflight.get(key)
            if waiter is None:
                self._inflight[key] = threading.Event()
        if waiter is not None:
            waiter.wait()  # another thread computes the same key — reuse its result
            with self._mcache_lock:
                hit = self._mcache.get(key) or self._persisted.get(key)
            if hit is not None:
                return hit
            return self._all_methods(pdf_bytes, dpi, cancel)  # it was cancelled/failed: retry
        epoch = getattr(self._tls, "epoch", None)
        if epoch is None:
            with self._mcache_lock:
                epoch = self._forget_epoch
        try:
            from formats.compress_pdf_bytes import compress_all_methods, CompressionCancelled
            try:
                kwargs = {}
                if is_text_only_pdf(pdf_bytes):
                    # CP-4: no raster content -> only the cheap structural method can win
                    from formats.compress_pdf_bytes import DEFAULT_CONFIG
                    import dataclasses
                    kwargs["config"] = dataclasses.replace(DEFAULT_CONFIG, methods=("pikepdf",))
                # strict: a failure raises (CompressionFailed) instead of looking like "nothing smaller",
                # so it is never memoised
                result = compress_all_methods(pdf_bytes, dpi=dpi, cancel=cancel, strict=True,
                                              **kwargs)  # smaller-than-original
            except CompressionCancelled:
                return {}  # node was removed mid-compress → don't memoise a partial/empty result
            with self._mcache_lock:
                if epoch != self._forget_epoch:
                    return result  # a redaction purged the sources meanwhile: answer, but never re-memoise
                self._mcache[key] = result
                if result:
                    self._shrinks.add(key[0])
                if len(self._mcache) > self._mcache_max:
                    self._mcache.popitem(last=False)  # evict the least-recently-used
            return result
        finally:
            with self._mcache_lock:
                ev = self._inflight.pop(key, None)
            if ev is not None:
                ev.set()

    def page_count(self, pdf_bytes: bytes) -> int:
        try:  # the count imports and the preview go by; pypdf differs on a damaged page tree
            with pikepdf.open(io.BytesIO(pdf_bytes), suppress_warnings=True) as pdf:
                return len(pdf.pages)
        except pikepdf.PdfError:
            return len(PdfReader(io.BytesIO(pdf_bytes)).pages)

    def compress(self, pdf_bytes: bytes, dpi: int, method=None, cancel=None) -> Optional[bytes]:
        results = self._all_methods(pdf_bytes, dpi, cancel)
        if not results:
            return None
        if method is not None:
            return results.get(method)  # None if that method wasn't smaller
        return min(results.values(), key=len)  # best (smallest)

    def compress_methods(self, pdf_bytes: bytes, dpi: int, cancel=None) -> dict:
        return {m: len(b) for m, b in self._all_methods(pdf_bytes, dpi, cancel).items()}

    def rotate(self, pdf_bytes: bytes, angle: int) -> bytes:
        # pikepdf (like split_chunks): keeps the whole catalog (/AcroForm survives, C-6) and
        # does not depend on a trailer /Size (a qpdf-repaired file has none — CP-1).
        with pikepdf.open(io.BytesIO(pdf_bytes)) as pdf:
            # never carry document-level active content (OpenAction / additional actions / JS names)
            root = pdf.Root
            for key in ("/OpenAction", "/AA"):
                if key in root:
                    del root[key]
            names = root.get("/Names")
            if names is not None and "/JavaScript" in names:
                del names["/JavaScript"]
            for page in pdf.pages:
                # /Rotate may be inherited from the page tree; read the effective value
                node, cur = page.obj, 0
                seen = set()  # R13-1: a cyclic /Parent chain must not hang
                for _ in range(64):
                    if node is None or id(node) in seen:
                        break
                    seen.add(id(node))
                    if "/Rotate" in node:
                        cur = int(node["/Rotate"])
                        break
                    node = node.get("/Parent")
                page.obj["/Rotate"] = (cur + int(angle)) % 360
            buf = io.BytesIO()
            pdf.save(buf)
            return buf.getvalue()

    def split(self, pdf_bytes: bytes) -> List[bytes]:
        return [part for part, _ in self.split_chunks(pdf_bytes, 1)]

    def split_chunks(self, pdf_bytes: bytes, size: int) -> List[tuple]:
        # Direct page-range copy via pikepdf: one source parse instead of N (the old
        # per-page split + merge re-parsed per page). Inherited page-tree attributes
        # (MediaBox/Rotate/CropBox/Resources) are materialised by qpdf's page copy.
        # Deliberate limit (like the export path): internal link/GoTo annotations are
        # dropped (their targets live in other chunks); URI links stay. Outlines are not
        # carried; a form is (formats.pdf_forms).
        size = max(1, int(size))
        out: List[tuple] = []
        if has_form(pdf_bytes):
            return split_every(pdf_bytes, size)
        with pikepdf.open(io.BytesIO(pdf_bytes), suppress_warnings=True) as src:
            _cut_page_cross_references(src)
            keep_own_resources(src)
            n = len(src.pages)
            for i in range(0, n, size):
                last = min(i + size, n)
                with pikepdf.Pdf.new() as dst:
                    dst.pages.extend(src.pages[i:last])
                    buf = io.BytesIO()
                    dst.save(buf)
                out.append((buf.getvalue(), last - i))
        return out

    def merge(self, parts: List[bytes]) -> bytes:
        if any_form(parts):
            return concat_pages([(part, None) for part in parts])
        writer = PdfWriter()
        for part in parts:
            append_document(writer, part)
        buf = io.BytesIO()
        writer.write(buf)
        return buf.getvalue()
