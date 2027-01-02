# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Copy of the UNAFFECTED pages of a redaction: a WHITELIST, not a blacklist (audit round 2, 2026-12-18).

Every kept page is rebuilt as a fresh dictionary in the new document. Nothing is copied by "everything
except these keys": each object kind has a table of the keys that are copied (``KINDS``), every other key
is dropped, and a value is followed only through the kind its key is declared with.

* Page: geometry keys, ``/Group``, ``/Trans``, ``/Tabs``, ``/Dur``, contents, the effective resources reduced
  to the names the content streams use, and annotations. Nothing else (no ``/AA``, ``/B``, ``/Thumb`` ...).
* Annotations: only the subtypes in ``ANNOT_SUBTYPES`` with their listed keys. ``/A`` is rebuilt from
  scratch out of exactly two action types (URI, GoTo a KEPT page, remapped to the new page object; ``/Next``
  chains of those). JavaScript, ResetForm, Hide, SetOCGState, Rendition, Thread ... are not copied, so
  ``/Fields``, ``/T``, ``/AN`` ... can never name an object of a burned page. ``/Popup /IRT /Parent /Kids``
  are followed only to annotations/field nodes of KEPT pages.
* ``plain`` data never crosses an indirect dictionary or stream (a dictionary-valued key points either to a
  direct dictionary or to a typed kind with its own whitelist).
* A reference into ``cut`` (every page, content stream, annotation and field node of the source, plus
  whatever is reachable only from document-level carriers) is never followed except by the explicit
  copy of a kept page's own annotation / field chain / contents.

Independent proof (``prove``): the objects reachable from the burned pages by a maximal traversal are
computed on their own; if any of them ends up in the output, or any output stream has the decoded bytes
of one, unless it is shared by design, the redaction fails closed. Shared by design = what a kept page
uses through its resources (fonts and their descriptors/font files/ToUnicode, colour spaces/ICC/functions,
ExtGState, patterns, shadings, images and forms it names in its content, optional-content groups it uses),
its own contents and annotations incl. their appearance streams, and the AcroForm default resources the
kept widgets name. A shared document-wide font subset is NOT re-subset (Known Limitations).

Malformed page trees (the same page twice, a null/foreign kid, a wrong ``/Count``, a cycle, pikepdf and
pdfium counting differently) are refused up front (``check_page_tree``): which page a user box means is
not defined for them, so nothing is half-redacted."""

from __future__ import annotations

import functools
import hashlib
from decimal import Decimal
from collections import Counter
import re
import threading

import pikepdf
from pikepdf import Array, Dictionary, Name, Stream, String

from core.redaction import RedactionError
from formats import redact_budget as rb
from formats import redact_content as rcont
from infra.pdf_pages import name_bytes

# --- vocabulary (data) ----------------------------------------------------------------------------

P = "plain"
_MAX_CLONE_DEPTH = 120
_GUARD_NAMES = (Name.Page, Name.Pages, Name.Catalog)

# Global work budget: every visited node of every walk counts; a file that needs more is refused (never a hang).
_WORK_LIMIT = 2_000_000
_work = threading.local()


_MAX_PAGES = 20_000       # more pages are refused up front
_MAX_ANNOTS = 50_000      # candidate annotations of the kept pages in one operation
_TOKENISE_LIMIT = 16 * 2 ** 20   # the (pure Python) tokeniser never sees a stream longer than this
_TOKENISE_TOTAL = 64 * 2 ** 20   # ... nor more than this in one operation
_REFUSALS = {
    "struct": "Datei nicht unterstützt: Die Struktur der Seiten (Ressourcen, Anmerkungen oder Ebenen) ist ungültig "
              "oder ungewöhnlich und kann nicht sicher übernommen werden. Es wurde nichts geschwärzt.",
    "deep": "Datei zu komplex: Der Inhalt ist zu tief verschachtelt, um ihn sicher zu schwärzen. "
            "Es wurde nichts geschwärzt.",
    "ve": "Datei nicht unterstützt: Die Sichtbarkeitsbedingung einer Ebene (OCMD /VE) ist ungültig oder zu "
          "komplex. Es wurde nichts geschwärzt.",
    "pages": "Datei zu groß: Das PDF hat mehr als %d Seiten und kann nicht sicher geschwärzt werden. "
             "Es wurde nichts geschwärzt." % _MAX_PAGES,
    "annots": "Datei zu komplex: Das PDF hat mehr als %d Anmerkungen auf den unveränderten Seiten und kann nicht "
              "sicher geschwärzt werden. Es wurde nichts geschwärzt; mit „Ganze Datei rastern“ oder in Teilen ist "
              "es möglich." % _MAX_ANNOTS,
}


def _refuse(code: str) -> RedactionError:
    return RedactionError(_REFUSALS[code])


def reset_work() -> None:
    _work.n = 0
    _work.annots = 0
    _work.tokenised = 0
    _work.drawings = {}
    rb.start()


def _tick(n: int = 1) -> None:
    _work.n = getattr(_work, "n", 0) + n
    rb.check_time()
    if _work.n > _WORK_LIMIT:
        raise RedactionError("Datei zu komplex: Die Struktur der PDF-Datei ist zu umfangreich oder zu stark "
                             "verschachtelt, um sie sicher zu schwärzen. Es wurde nichts geschwärzt.")


def _direct(obj):
    """A direct copy of a scalar (name, string, number, ...), also when ``obj`` is an indirect object: ``unparse()``
    alone would give the reference ``N 0 R``."""
    return pikepdf.Object.parse(obj.unparse(resolved=True))


def _scalars_only(arr) -> bool:
    return not any(isinstance(e, (Array, Dictionary, Stream)) for e in arr)

_PAGE_PLAIN = ("/MediaBox", "/CropBox", "/BleedBox", "/TrimBox", "/ArtBox", "/Rotate", "/UserUnit", "/Tabs", "/Dur")
_PAGE_INHERIT = ("/MediaBox", "/CropBox", "/Rotate")
_PAGE_TYPED = {"/Group": "group", "/Trans": "trans"}

CATEGORIES = {"/Font": "font", "/XObject": "xobject", "/ExtGState": "extgstate", "/ColorSpace": "cs",
              "/Pattern": "pattern", "/Shading": "shading", "/Properties": "prop"}

_SD = {"/Filter": P, "/DecodeParms": "dp", "/Length1": P, "/Length2": P, "/Length3": P, "/Subtype": P,
       "/Type": P, "/DL": P}

KINDS = {
    "sdata": dict(_SD),
    "icc": {**_SD, "/N": P, "/Alternate": "cs", "/Range": P},
    "dpd": {"*": P, "/JBIG2Globals": "sdata"},
    "func": {**_SD, "/FunctionType": P, "/Domain": P, "/Range": P, "/C0": P, "/C1": P, "/N": P, "/Bounds": P,
             "/Encode": P, "/Decode": P, "/Size": P, "/BitsPerSample": P, "/Order": P, "/Functions": ["func"]},
    "font": {"/Type": P, "/Subtype": P, "/BaseFont": P, "/FirstChar": P, "/LastChar": P, "/Widths": P, "/Name": P,
             "/FontDescriptor": "fdesc", "/Encoding": "enc", "/ToUnicode": "sdata", "/DescendantFonts": ["font"],
             "/CIDSystemInfo": "cidinfo", "/CIDToGIDMap": "cidmap", "/W": P, "/DW": P, "/W2": P, "/DW2": P,
             "/FontBBox": P, "/FontMatrix": P, "/CharProcs": "charprocs", "/Resources": "resources"},
    "fdesc": {"/Type": P, "/FontName": P, "/FontFamily": P, "/FontStretch": P, "/FontWeight": P, "/Flags": P,
              "/FontBBox": P, "/ItalicAngle": P, "/Ascent": P, "/Descent": P, "/Leading": P, "/CapHeight": P,
              "/XHeight": P, "/StemV": P, "/StemH": P, "/AvgWidth": P, "/MaxWidth": P, "/MissingWidth": P,
              "/FontFile": "sdata", "/FontFile2": "sdata", "/FontFile3": "sdata", "/CharSet": P, "/Lang": P},
    "cidinfo": {"/Registry": P, "/Ordering": P, "/Supplement": P},
    "encd": {"/Type": P, "/BaseEncoding": P, "/Differences": P},
    "cmap": {**_SD, "/CMapName": P, "/CIDSystemInfo": "cidinfo", "/WMode": P, "/UseCMap": "cmap"},
    "charprocs": {"*": "sdata"},
    "image": {**_SD, "/Width": P, "/Height": P, "/ColorSpace": "cs", "/BitsPerComponent": P, "/Intent": P,
              "/ImageMask": P, "/Mask": "mask", "/Decode": P, "/Interpolate": P, "/SMask": "image",
              "/SMaskInData": P, "/Matte": P, "/Name": P, "/OC": "oc"},
    "form": {**_SD, "/FormType": P, "/BBox": P, "/Matrix": P, "/Resources": "resources", "/Group": "group",
             "/OC": "oc", "/Name": P},
    "group": {"/Type": P, "/S": P, "/CS": "cs", "/I": P, "/K": P},
    "trans": {"*": P},
    "extgstate": {"/Type": P, "/LW": P, "/LC": P, "/LJ": P, "/ML": P, "/D": P, "/RI": P, "/OP": P, "/op": P,
                  "/OPM": P, "/FL": P, "/SM": P, "/SA": P, "/BM": P, "/CA": P, "/ca": P, "/AIS": P, "/TK": P,
                  "/Font": "gsfont", "/SMask": "smask", "/BG": "func", "/BG2": "func", "/UCR": "func",
                  "/UCR2": "func", "/TR": "func", "/TR2": "func"},
    "smaskd": {"/Type": P, "/S": P, "/BC": P, "/TR": "func", "/G": "form"},
    "tiling": {**_SD, "/PatternType": P, "/PaintType": P, "/TilingType": P, "/BBox": P, "/XStep": P, "/YStep": P,
               "/Matrix": P, "/Resources": "resources"},
    "shpattern": {"/Type": P, "/PatternType": P, "/Matrix": P, "/Shading": "shading", "/ExtGState": "extgstate"},
    "shadingk": {**_SD, "/ShadingType": P, "/Background": P, "/BBox": P, "/AntiAlias": P, "/Domain": P,
                 "/Matrix": P, "/Coords": P, "/Extend": P, "/BitsPerCoordinate": P, "/BitsPerComponent": P,
                 "/BitsPerFlag": P, "/Decode": P, "/VerticesPerRow": P, "/ColorSpace": "cs", "/Function": "func"},
    "ocg": {"/Type": P, "/Name": P, "/Intent": P, "/Usage": P},
    "ocmd": {"/Type": P, "/OCGs": "ocgs", "/P": P, "/VE": "ve"},
    "propd": {"*": P},
    "bs": {"/Type": P, "/W": P, "/S": P, "/D": P},
    "be": {"/S": P, "/I": P},
    "mk": {"/R": P, "/BC": P, "/BG": P, "/CA": P, "/RC": P, "/AC": P, "/TP": P},
    # annotations / field nodes (Parent, Popup, IRT, Kids, A, Dest are handled by the walker itself)
    "node": {"/Type": P, "/Subtype": P, "/Rect": P, "/Contents": P, "/NM": P, "/M": P, "/F": P, "/C": P,
             "/Border": P, "/BS": "bs", "/BE": "be", "/CA": P, "/T": P, "/Subj": P, "/CreationDate": P, "/RC": P,
             "/AS": P, "/H": P, "/QuadPoints": P, "/Name": P, "/Open": P, "/State": P, "/StateModel": P,
             "/RT": P, "/IT": P, "/DA": P, "/Q": P, "/DS": P, "/CL": P, "/RD": P, "/L": P, "/LE": P, "/IC": P,
             "/LL": P, "/LLE": P, "/Cap": P, "/LLO": P, "/CP": P, "/Vertices": P, "/InkList": P, "/Sy": P,
             "/AP": "ap", "/FT": P, "/Ff": P, "/V": P, "/DV": P, "/Opt": P, "/TI": P, "/I": P, "/MaxLen": P,
             "/TU": P, "/TM": P, "/MK": "mk", "/OC": "oc"},
}

ANNOT_SUBTYPES = frozenset({"/Link", "/Text", "/FreeText", "/Line", "/Square", "/Circle", "/Polygon", "/PolyLine",
                            "/Highlight", "/Underline", "/Squiggly", "/StrikeOut", "/Stamp", "/Caret", "/Ink",
                            "/Popup", "/Widget"})


PAGE_TREE_MESSAGES = {
    "empty": "Der Seitenbaum des PDFs ist fehlerhaft: ein Eintrag ist leer oder keine Seite. Es wurde nichts geschwärzt.",
    "dup": "Der Seitenbaum des PDFs ist fehlerhaft: dieselbe Seite oder derselbe Knoten kommt mehrfach vor. Es wurde nichts geschwärzt.",
    "count": "Der Seitenbaum des PDFs ist fehlerhaft: die angegebene Seitenzahl stimmt nicht. Es wurde nichts geschwärzt.",
    "viewers": "Der Seitenbaum des PDFs ist fehlerhaft: PDF-Programme zählen unterschiedlich viele Seiten. Es wurde nichts geschwärzt.",
    "deep": "Der Seitenbaum des PDFs ist fehlerhaft: zu tief verschachtelt. Es wurde nichts geschwärzt.",
}


Doubt = rb.Doubt  # a kept page cannot be analysed: it is rasterised instead of copied
TooLarge = rb.TooLarge


def _decoded(stream) -> bytes:
    """Decoded bytes with a hard size limit (a Flate bomb is never inflated): ``Doubt`` -> the page is rasterised."""
    return rb.decode_limited(stream)


def _inherited(page, key):
    node = page
    for _ in range(64):
        if node is None or not isinstance(node, Dictionary):
            return None
        if key in node:
            return node[key]
        node = node.get("/Parent")
    return None


def digests_of(*blobs) -> tuple:
    return tuple(dict.fromkeys(hashlib.sha256(b).hexdigest() for b in blobs if b))


def stream_digests(stream) -> tuple:
    """SHA-256 of the raw bytes and of the decoded bytes (streamed, never held whole; a stream that cannot be bounded
    counts by its raw bytes only)."""
    return tuple(dict.fromkeys(d for d in (rb.raw_digest(stream), rb.decoded_digest(stream)) if d))


class Forbidden:
    """Digests of streams that only a burned page had; ``kept()`` = digests of the streams a kept page may have."""

    def __init__(self, digests, kept):
        self.digests = set(digests)
        self._kept_fn = kept
        self._kept = None

    def kept(self) -> set:
        if self._kept is None:
            self._kept = set(self._kept_fn())
        return self._kept


# --- page tree ------------------------------------------------------------------------------------

def check_page_tree(src, pdfium_count: int, pdf_bytes: bytes) -> int:
    """Walk ``/Pages`` and refuse a tree whose pages are not unambiguous; returns the page count.

    The walk runs on a SEPARATE open of ``pdf_bytes`` with ``inherit_page_attributes=False``: pikepdf's default open
    pushes inherited attributes onto the pages and thereby gives a page listed twice its own copy, so a walk over
    ``src`` would see two distinct pages and never refuse."""
    import io
    try:
        raw = pikepdf.open(io.BytesIO(pdf_bytes), suppress_warnings=True, inherit_page_attributes=False)
    except Exception:
        raise RedactionError(PAGE_TREE_MESSAGES["empty"]) from None
    with raw:
        total = _walk_page_tree(raw)
    if total != len(src.pages) or total != pdfium_count:
        raise RedactionError(PAGE_TREE_MESSAGES["viewers"])
    return total


def _walk_page_tree(src) -> int:
    root = src.Root.get("/Pages")
    seen, leaves = set(), []

    def fail(code):
        raise RedactionError(PAGE_TREE_MESSAGES[code])

    def walk(node, depth) -> int:
        if depth > 64:
            fail("deep")
        if not isinstance(node, Dictionary):
            fail("empty")
        if node.is_indirect:
            if node.objgen in seen:
                fail("dup")
            seen.add(node.objgen)
        if "/Kids" not in node:
            if node.get("/Type") == Name.Pages:
                fail("empty")
            leaves.append(node)
            return 1
        kids = node["/Kids"]
        if not isinstance(kids, Array):
            fail("empty")
        n = sum(walk(k, depth + 1) for k in kids)
        try:
            count = int(node.get("/Count"))
        except (TypeError, ValueError):
            fail("count")
        if count != n:
            fail("count")
        return n

    return walk(root, 0)


# --- planning -------------------------------------------------------------------------------------

class PagePlan:
    def __init__(self, index, page):
        self.index, self.page = index, page
        self.plain, self.typed = {}, {}
        self.contents, self.contents_single = [], True
        self.resources = []   # (key, {name: obj}) for the categories, ("/ProcSet", obj)
        self.cand, self.annots, self.widgets = [], [], []

    def shared_roots(self):
        """What a kept page uses by design: geometry, contents, used resources, appearance streams."""
        out = list(self.typed.values()) + list(self.contents)
        for key, payload in self.resources:
            out.extend(payload.values() if isinstance(payload, dict) else [payload])
        out += [a["/AP"] for a in self.annots if "/AP" in a]
        out += [a["/OC"] for a in self.annots if "/OC" in a]
        return out


class _UsageCache:
    """Result cache of the tokeniser keyed by the SHA-256 of the data (never the bytes themselves). The same resource
    streams are analysed again by the planner, the dry run, the copy and the proof (measured: ~5x per stream).
    Shared by every thread (two windows may redact at once, a purge clears it): every access to the dict holds
    ``_lock`` (audit 2026-12-21 #13: an eviction raced a ``cache_clear`` into ``StopIteration``)."""

    def __init__(self, maxsize=4096):
        self._d, self._max = {}, maxsize
        self._lock = threading.Lock()

    def __call__(self, data: bytes) -> tuple:
        key = hashlib.sha256(data).hexdigest()
        with self._lock:
            hit = self._d.get(key)
        if hit is not None:
            return hit
        _work.tokenised = getattr(_work, "tokenised", 0) + len(data)
        if _work.tokenised > _TOKENISE_TOTAL:
            raise TooLarge("tokeniser budget")
        out = tuple((c, frozenset(n)) for c, n in rcont.used_resources(data).items())
        with self._lock:
            while self._d and len(self._d) >= self._max:
                self._d.pop(next(iter(self._d)))
            self._d[key] = out
        return out

    def cache_clear(self):
        with self._lock:
            self._d.clear()

    def cache_info(self):
        from collections import namedtuple
        with self._lock:
            size = len(self._d)
        return namedtuple("CacheInfo", "hits misses maxsize currsize")(0, 0, self._max, size)

    def keys(self):
        with self._lock:
            return list(self._d)


_tokenised_usage = _UsageCache()


def _content_usage(data: bytes) -> dict:
    if len(data) > _TOKENISE_LIMIT:
        raise Doubt("content stream too long to analyse")
    try:
        return {c: set(n) for c, n in _tokenised_usage(data)}
    except rcont.Unparseable as e:
        raise Doubt(str(e)) from e


def _is_content_stream(cat, obj) -> bool:
    """Only a form XObject and a tiling pattern carry a content stream; an image, a shading or anything else
    is binary data and must never be tokenised."""
    if not isinstance(obj, Stream):
        return False
    if cat == "/XObject":
        return obj.get("/Subtype") == Name.Form
    if cat == "/Pattern":
        return obj.get("/PatternType") == 1
    return False


def _inherit_usage(cat, obj) -> dict:
    """What a resource object looks up in the PAGE's resources (it has none of its own), by category."""
    out = {c: set() for c in rcont.CATS}
    try:
        blobs = []
        if _is_content_stream(cat, obj) and "/Resources" not in obj:
            blobs.append(_decoded(obj))
        elif cat == "/Font" and isinstance(obj, Dictionary) and obj.get("/Subtype") == Name.Type3 \
                and "/Resources" not in obj:
            procs = obj.get("/CharProcs")
            for k in (procs.keys() if isinstance(procs, Dictionary) else []):
                if isinstance(procs[k], Stream):
                    blobs.append(_decoded(procs[k]))
        elif cat == "/ExtGState" and isinstance(obj, Dictionary) and isinstance(obj.get("/SMask"), Dictionary):
            group = obj["/SMask"].get("/G")  # audit round 72: the picture that says what shows through
            if isinstance(group, Stream) and "/Resources" not in group:
                blobs.append(_decoded(group))
        for blob in blobs:
            for c, names in _content_usage(blob).items():
                out[c] |= names
    except Doubt:
        raise
    except Exception as e:
        raise Doubt(str(e)) from e
    return out


def content_of(owner) -> bytes:
    """The decoded content an object with its own ``/Resources`` looks them up with: a form / tiling pattern stream,
    or the glyph procedures of a Type3 font. Anything else has no content (nothing is looked up)."""
    if isinstance(owner, Stream) and (owner.get("/PatternType") == 1 or "/PatternType" not in owner
                                      and owner.get("/Subtype", Name.Form) == Name.Form):  # an appearance may name none
        return _decoded(owner)
    if isinstance(owner, Dictionary) and owner.get("/Subtype") == Name.Type3:
        procs = owner.get("/CharProcs")
        return b"\n".join(_decoded(procs[k]) for k in (procs.keys() if isinstance(procs, Dictionary) else [])
                          if isinstance(procs[k], Stream))
    return b""


def usage(res, data: bytes) -> dict:
    """``{category: names}`` a page's content ``data`` looks up in ``res``, tokenised (never a name in a string
    or comment, never a name of another category), plus - transitively - what its forms, patterns, soft
    masks and Type3 fonts without own ``/Resources`` look up in the same dictionary, plus what the dictionary sets
    for DeviceRGB and its kin, which no operator names (audit round 96)."""
    used = _content_usage(data)
    used["/ColorSpace"] |= {"/DefaultGray", "/DefaultRGB", "/DefaultCMYK"}
    seen, changed = set(), True
    while changed and isinstance(res, Dictionary):
        changed = False
        for cat in ("/XObject", "/Font", "/Pattern", "/ExtGState"):
            sub = res.get(cat)
            if not isinstance(sub, Dictionary):
                continue
            for k in list(used[cat]):
                if k in sub and (cat, k) not in seen:
                    seen.add((cat, k))
                    for c, names in _inherit_usage(cat, sub[k]).items():
                        if not names <= used[c]:
                            used[c] |= names
                            changed = True
    return used


def _drawing(entry):
    """What a resource object or an appearance draws itself: (the owner of its resources, the names it looks up); None
    for a picture, a shading ... Read once per redaction: pages that share a form must not use up the budget."""
    if isinstance(entry, Dictionary) and isinstance(entry.get("/SMask"), Dictionary):
        entry = entry["/SMask"].get("/G")
        if not isinstance(entry, Stream):
            return None
    if not entry.is_indirect:
        return entry, _content_usage(content_of(entry))
    known = _work.__dict__.setdefault("drawings", {})
    if entry.objgen not in known:
        known[entry.objgen] = _content_usage(content_of(entry))
    return entry, known[entry.objgen]


def check_own_resources(page, res, data) -> None:
    """A viewer looks a name up in the list of the form (pattern, appearance) that draws, and if it is missing there in
    the list of the PAGE. The copy of a form takes only its own list along, so what it found in that of the page would
    be gone without a word (audit round 96): ``Doubt``, such a page is rasterised."""
    if not isinstance(res, Dictionary):
        return
    # (which list: its number or that of its owner, or the way to an owner without one; the list; the names looked up in it)
    todo, seen = [(page.objgen, res, _content_usage(data))], set()
    annots = page.get("/Annots")
    for a in annots if isinstance(annots, Array) else ():
        look = a.get("/AP") if isinstance(a, Dictionary) else None
        for v in [look[k] for k in look.keys()] if isinstance(look, Dictionary) else ():
            for s in [v] if isinstance(v, Stream) else [v[k] for k in v.keys()] if isinstance(v, Dictionary) else ():
                if isinstance(s, Stream):
                    try:
                        its = s.get("/Resources")
                        todo.append((s.objgen, its if isinstance(its, Dictionary) else Dictionary(), _drawing(s)[1]))
                    except Doubt:
                        pass  # a damaged look is left to the copy of the annotations, as before
    while todo:
        where, own, used = todo.pop()
        for cat, names in used.items():
            here, there = own.get(cat), res.get(cat)
            for name in names:
                # each name of a list once (audit round 97: a mask that names the state leading to it went round for 100 s)
                if (where, cat, name) in seen:
                    continue
                seen.add((where, cat, name))
                if not isinstance(here, Dictionary) or name not in here:
                    if isinstance(there, Dictionary) and name in there:
                        raise Doubt("a form draws with the resources of the page")
                    continue
                entry = here[name]
                if not isinstance(entry, (Dictionary, Stream)):
                    continue
                _tick()
                drawing = _drawing(entry)
                if drawing:
                    its = drawing[0].get("/Resources")
                    if isinstance(its, Dictionary):
                        # the list's own number first: a font written directly into the list it names went on for ever;
                        # what has no number goes by its place, in a list that has one if possible (audit round 99)
                        place = (here.objgen, name) if here.is_indirect else (where, cat, name)
                        owner = next((o.objgen for o in (its, drawing[0]) if o.is_indirect), place)
                        todo.append((owner, its, drawing[1]))
                    else:
                        todo.append((where, own, drawing[1]))


_PLAN_USAGE = usage  # the planner's seam; ``prove`` always calls ``usage`` itself


def plan_page(src, index, verified=None) -> PagePlan:
    """``verified``: optional set shared by the pages of one run; the resource entries (src objgens) the dry run has
    already cloned without ``Doubt`` need no second dry run on the next page."""
    page = src.pages[index].obj
    plan = PagePlan(index, page)
    for k in _PAGE_PLAIN:
        v = _inherited(page, k) if k in _PAGE_INHERIT else page.get(k)
        if v is not None:
            plan.plain[k] = v
    for k in _PAGE_TYPED:
        if k in page:
            plan.typed[k] = page[k]
    c = page.get("/Contents")
    if isinstance(c, Stream):
        plan.contents = [c]
    elif isinstance(c, Array):
        plan.contents, plan.contents_single = list(c), False
        if not all(isinstance(s, Stream) for s in plan.contents):
            raise Doubt("contents")
    elif c is not None:
        raise Doubt("contents")
    data = b"\n".join(_decoded(s) for s in plan.contents)
    res = _inherited(page, "/Resources")
    used = _PLAN_USAGE(res, data)
    check_own_resources(page, res, data)
    if isinstance(res, Dictionary):
        if "/ProcSet" in res:
            plan.resources.append(("/ProcSet", res["/ProcSet"]))
        for key in CATEGORIES:
            v = res.get(key)
            if isinstance(v, Dictionary):
                entries = {k: v[k] for k in used.get(key, ()) if k in v}
                if entries:
                    plan.resources.append((key, entries))
    _dry_run(plan, verified)
    arr = page.get("/Annots")
    if isinstance(arr, Array):
        for i in range(len(arr)):
            a = arr[i]
            if not isinstance(a, Dictionary):
                continue
            if not a.is_indirect:
                arr[i] = a = src.make_indirect(a)
            plan.cand.append(a)
            _work.annots = getattr(_work, "annots", 0) + 1
            if _work.annots > _MAX_ANNOTS:
                raise _refuse("annots")
            _tick()
    return plan


def _dry_run(plan, verified=None) -> None:
    """Clone the page's resources into a scratch document: content that cannot be tokenised anywhere below
    (a form or pattern with its own resources) raises ``Doubt`` HERE, while the page can still be rasterised."""
    import pikepdf as _pk
    scratch = _pk.new()
    try:
        walker = Walker(scratch, frozenset(), {})
        walker.dry = True
        for key, payload in plan.resources:
            if key == "/ProcSet":
                continue
            for obj in payload.values():
                og = obj.objgen if isinstance(obj, (Dictionary, Stream)) and obj.is_indirect else None
                if verified is not None and og in verified:
                    continue
                walker.clone(CATEGORIES[key], obj)
                if verified is not None and og is not None:
                    verified.add(og)
    finally:
        scratch.close()


class KeptPages(dict):
    """``{page objgen: index}`` of the kept pages, plus ``named`` = the source's named destinations by name."""
    named = None


_NAMED_LIMIT = 100_000


def named_dests(src) -> dict:
    """``{name: destination}`` of the source (``/Names /Dests`` name tree and the old ``/Dests`` dictionary)."""
    out = {}

    def walk(node, depth, seen):
        if depth > 32 or not isinstance(node, Dictionary) or len(out) >= _NAMED_LIMIT:
            return
        if node.is_indirect:
            if node.objgen in seen:
                return
            seen.add(node.objgen)
        names = node.get("/Names")
        if isinstance(names, Array):
            for i in range(0, len(names) - 1, 2):
                try:
                    out.setdefault(str(names[i]), names[i + 1])
                except Exception:
                    continue
        kids = node.get("/Kids")
        for k in (kids if isinstance(kids, Array) else []):
            walk(k, depth + 1, seen)

    names = src.Root.get("/Names")
    if isinstance(names, Dictionary):
        walk(names.get("/Dests"), 0, set())
    old = src.Root.get("/Dests")
    if isinstance(old, Dictionary):
        for k in old.keys():
            out.setdefault(str(k)[1:], old[k])
    return out


def dest_spec(d, kept_pages):
    """``(page objgen, [scalar rest])`` for a destination on a KEPT page (explicit, or a name resolved through the
    source's named destinations), else None."""
    named = getattr(kept_pages, "named", None)
    if named and isinstance(d, (pikepdf.String, Name)):
        d = named.get(name_bytes(d).decode("utf-8", "surrogateescape") if isinstance(d, Name) else str(d))
        if isinstance(d, Dictionary):
            d = d.get("/D")
    if not isinstance(d, Array) or len(d) < 1:
        return None
    page = d[0]
    if not isinstance(page, Dictionary) or not page.is_indirect or page.objgen not in kept_pages:
        return None
    rest = []
    for el in list(d)[1:]:
        if isinstance(el, (Dictionary, Array, Stream)):
            rest.append(None)
        elif isinstance(el, pikepdf.Object):
            rest.append(_direct(el))
        else:
            rest.append(el)
    return page.objgen, rest


def clean_action(act, kept_pages, depth=0):
    """A pure spec of the only two actions we copy, or None. Nothing else of ``act`` survives."""
    if not isinstance(act, Dictionary) or depth > 6:
        return None
    s = act.get("/S")
    if s == Name.URI:
        u = act.get("/URI")
        if not isinstance(u, pikepdf.String):
            return None
        spec = ["URI", _direct(u), []]
    elif s == Name.GoTo:
        d = dest_spec(act.get("/D"), kept_pages)
        if d is None:
            return None
        spec = ["GoTo", d, []]
    else:
        return None
    nxt = act.get("/Next")
    items = list(nxt) if isinstance(nxt, Array) else [nxt] if isinstance(nxt, Dictionary) else []
    for it in items[:4]:
        sub = clean_action(it, kept_pages, depth + 1)
        if sub is not None:
            spec[2].append(sub)
    return spec


def annot_ok(a, kept_pages) -> bool:
    sub = a.get("/Subtype")
    if not isinstance(sub, Name) or str(sub) not in ANNOT_SUBTYPES:
        return False
    if sub == Name.Link:
        return clean_action(a.get("/A"), kept_pages) is not None or dest_spec(a.get("/Dest"), kept_pages) is not None
    return True


def screen(plans, kept_pages) -> None:
    """Decide which candidate annotations of the kept pages survive (needs the final kept page set)."""
    for plan in plans:
        plan.annots = [a for a in plan.cand if annot_ok(a, kept_pages)]
        plan.widgets = [a for a in plan.annots if a.get("/Subtype") == Name.Widget]


# Keys that carry a field's value or free text. A field that also has a widget on a burned page loses them
# on every kept node of that field (fail closed: the shared node cannot be told apart from the burned widget).
VALUE_KEYS = ("/V", "/DV", "/TU", "/TM", "/Opt", "/Contents", "/RV", "/DS", "/I", "/MK", "/RC", "/AS")


def keeps_symbol_look(node) -> bool:
    """A radio button / check box node (``/FT /Btn``, not a push button; type and flags inherited along ``/Parent``).
    Its appearance states and caption are symbols (a tick, a dot), never a field value: they stay when the field
    shares a burned widget. Only the selection (``/V``, ``/AS``) goes. Text and choice fields and push buttons
    (whose caption is a value) are not covered."""
    ft = ff = None
    n = node
    for _ in range(64):
        if not isinstance(n, Dictionary):
            break
        if ft is None and "/FT" in n:
            ft = n["/FT"]
        if ff is None and "/Ff" in n:
            ff = n["/Ff"]
        n = n.get("/Parent")
    try:
        flags = int(ff) if ff is not None else 0
    except (TypeError, ValueError):
        return False
    return ft == Name.Btn and not flags & (1 << 16)


_STATE_NAME = re.compile(r"(Off|Yes|On|True|False|Choice[0-9]{1,2}|[0-9]{1,2}|[A-Z]{1,2})")
_CAPTION_OK = frozenset("lnu48ChcsqFfx✓✔●")
_MK_NUMERIC = ("/BC", "/BG", "/R", "/TP")
_LOOK_STREAMS, _LOOK_DEPTH, _LOOK_OPS = 64, 6, 20000
_ZA_CHARS = frozenset(b"lnu48ChcsqFfx")


def _is_num(v) -> bool:
    return isinstance(v, (int, float, Decimal)) and not isinstance(v, bool) and v == v and abs(v) != float("inf")


# A symbol look is REBUILT from this grammar, never copied: numbers, path/colour/state operators, `/Name Do`
# (renamed), one fixed ZapfDingbats glyph and `/Tx BMC ... EMC`. Comments, strings, hex strings, dictionaries, other
# names, inline images and every other operator make the look "not provable".
_ARITY = {b"q": 0, b"Q": 0, b"h": 0, b"f": 0, b"F": 0, b"f*": 0, b"S": 0, b"s": 0, b"B": 0, b"B*": 0, b"b": 0,
          b"b*": 0, b"W": 0, b"W*": 0, b"n": 0, b"cm": 6, b"re": 4, b"m": 2, b"l": 2, b"c": 6, b"v": 4, b"y": 4,
          b"w": 1, b"J": 1, b"j": 1, b"M": 1, b"i": 1, b"g": 1, b"G": 1, b"rg": 3, b"RG": 3, b"k": 4, b"K": 4,
          b"BT": 0, b"ET": 0, b"Td": 2, b"EMC": 0}
_WS = b"\x00\t\n\x0c\r "
_TOK = re.compile(
    rb"[\x00\t\n\x0c\r ]*(?:(?P<num>[+-]?(?:[0-9]{1,12}(?:\.[0-9]{0,12})?|\.[0-9]{1,12}))"
    rb"|(?P<name>/[A-Za-z0-9_.+-]{0,32})|(?P<str>\([A-Za-z0-9]\))|(?P<br>[\[\]])|(?P<op>[A-Za-z][A-Za-z*]{0,2}))")
_DELIM = frozenset(b"\x00\t\n\x0c\r []/(")


def _symbol_content(data: bytes):
    """``(normalised content, [original XObject names in order of use])`` or None when the content is not provably a
    symbol. The output is serialised from the parsed operations only."""
    out, stack, used, arr, i, ops = [], [], [], None, 0, 0
    while True:
        m = _TOK.match(data, i)
        if m is None:
            return (b"\n".join(out), used) if not data[i:].strip(_WS) and arr is None and not stack else None
        i = m.end()
        kind = m.lastgroup
        tok = m.group(kind)
        if kind in ("num", "name", "op") and i < len(data) and data[i] not in _DELIM:
            return None
        if kind == "num":
            (arr if arr is not None else stack).append(("n", tok) if arr is None else tok)
        elif kind == "br":
            if tok == b"[":
                if arr is not None:
                    return None
                arr = []
            else:
                if arr is None:
                    return None
                stack.append(("a", arr))
                arr = None
        elif arr is not None:
            return None
        elif kind == "name":
            stack.append(("name", tok))
        elif kind == "str":
            stack.append(("s", tok))
        else:
            ops += 1
            if ops > _LOOK_OPS or len(stack) > 8:
                return None
            kinds = [k for k, _ in stack]
            if tok in _ARITY:
                if kinds != ["n"] * _ARITY[tok]:
                    return None
            elif tok == b"d":
                if kinds != ["a", "n"]:
                    return None
            elif tok == b"Do":
                if kinds != ["name"]:
                    return None
                if stack[0][1] not in used:
                    used.append(stack[0][1])
                stack = [("name", b"/X%d" % used.index(stack[0][1]))]
            elif tok == b"Tf":
                if kinds != ["name", "n"] or stack[0][1] != b"/ZaDb":
                    return None
            elif tok == b"Tj":
                if kinds != ["s"] or stack[0][1][1] not in _ZA_CHARS:
                    return None
            elif tok == b"BMC":
                if kinds != ["name"] or stack[0][1] != b"/Tx":
                    return None
            else:
                return None
            parts = []
            for k, v in stack:
                parts.append(b"[" + b" ".join(v) + b"]" if k == "a" else v)
            parts.append(tok)
            out.append(b" ".join(parts))
            stack = []
            if arr is not None:
                return None


def _num_list(v, n):
    if not isinstance(v, Array) or len(v) != n or not all(_is_num(x) for x in v):
        return None
    return [float(x) for x in v]


_FORM_KEYS = frozenset({"/Type", "/Subtype", "/BBox", "/Matrix", "/Resources", "/Length", "/Filter"})


def _zadb_font_ok(f) -> bool:
    return (isinstance(f, Dictionary) and set(f.keys()) <= {"/Type", "/Subtype", "/BaseFont"}
            and f.get("/Type") in (None, Name.Font) and f.get("/Subtype") in (None, Name.Type1)
            and f.get("/BaseFont") in (None, Name.ZapfDingbats))


def _strict_form_dict(st) -> bool:
    """What the copy writes and nothing else: no foreign key, no string anywhere (the proof re-checks the result)."""
    if any(k not in _FORM_KEYS for k in st.keys()):
        return False
    if st.get("/Type") not in (None, Name.XObject) or st.get("/Filter") not in (None, Name.FlateDecode):
        return False
    res = st.get("/Resources")
    if res is None:
        return True
    if not isinstance(res, Dictionary) or any(k not in ("/XObject", "/Font") for k in res.keys()):
        return False
    font = res.get("/Font")
    if font is not None and (not isinstance(font, Dictionary) or set(font.keys()) > {"/ZaDb"}
                             or not all(_zadb_font_ok(v) for v in font.values())):
        return False
    xo = res.get("/XObject")
    return xo is None or (isinstance(xo, Dictionary) and all(re.fullmatch(r"/X[0-9]{1,3}", k) for k in xo.keys()))


def _form_plan(st, budget, depth=0, strict=False):
    """A pure plan ``{bbox, matrix, content, xo, font}`` for one symbol stream, or None. The stream dictionary is
    never carried over; only /BBox and /Matrix as numbers survive, the content is re-serialised."""
    if not isinstance(st, Stream) or depth > _LOOK_DEPTH or budget[0] <= 0:
        return None
    budget[0] -= 1
    _tick()
    if st.get("/Subtype") != Name.Form or (strict and not _strict_form_dict(st)):
        return None
    bbox = _num_list(st.get("/BBox"), 4)
    mx = st.get("/Matrix")
    matrix = None if mx is None else _num_list(mx, 6)
    if bbox is None or (mx is not None and matrix is None):
        return None
    got = _symbol_content(_decoded(st))
    if got is None:
        return None
    content, used = got
    xo = {}
    if used:
        res = st.get("/Resources")
        xos = res.get("/XObject") if isinstance(res, Dictionary) else None
        if not isinstance(xos, Dictionary):
            return None
        for idx, nm in enumerate(used):
            hit = xos.get(nm.decode("ascii"))
            sub = _form_plan(hit, budget, depth + 1, strict)
            if sub is None:
                return None
            xo["/X%d" % idx] = sub
    return {"bbox": bbox, "matrix": matrix, "content": content, "xo": xo, "font": b"/ZaDb" in content}


def _make_form(dst, plan):
    s = dst.make_stream(plan["content"])
    s["/Type"], s["/Subtype"] = Name.XObject, Name.Form
    s["/BBox"] = Array(plan["bbox"])
    if plan["matrix"] is not None:
        s["/Matrix"] = Array(plan["matrix"])
    res = Dictionary()
    if plan["xo"]:
        res["/XObject"] = Dictionary({k: _make_form(dst, p) for k, p in plan["xo"].items()})
    if plan["font"]:
        res["/Font"] = Dictionary(ZaDb=dst.make_indirect(
            Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.ZapfDingbats)))
    s["/Resources"] = res
    return s


def _look_group_plan(entry, budget, strict):
    if isinstance(entry, Stream):
        p = _form_plan(entry, budget, 0, strict)
        return None if p is None else ("s", p)
    if not isinstance(entry, Dictionary):
        return None
    states = {}
    for state, st in entry.items():
        if not _STATE_NAME.fullmatch(str(state).lstrip("/")):
            return None
        p = _form_plan(st, budget, 0, strict)
        if p is None:
            return None
        states[str(state)] = p
    return ("d", states)


def _mk_ok(mk) -> bool:
    if not isinstance(mk, Dictionary):
        return False
    for k, v in mk.items():
        if k in _SYMBOL_DROP:
            continue  # removed on copy, absent in the result
        if k == "/CA":
            if not isinstance(v, String) or not (len(str(v)) == 0 or (len(str(v)) == 1 and str(v) in _CAPTION_OK)):
                return False
        elif k in _MK_NUMERIC:
            if not (_is_num(v) or (isinstance(v, Array) and all(_is_num(x) for x in v))):
                return False
        else:
            return False
    return True


def look_plan(node, strict=False):
    """``{"/N": plan, ...}`` (maybe empty) when the look of a radio / check box node is provably a symbol: /AP only
    /N /D /R with short state names and re-buildable streams, /MK only numbers plus a one-character caption.
    Judged on the node itself, never on its declared type. None otherwise. ``strict`` (the proof, on the result)
    also demands that the stream dictionaries hold nothing but what the copy writes."""
    try:
        plans = {}
        ap = node.get("/AP")
        if ap is not None:
            if not isinstance(ap, Dictionary) or any(k not in ("/N", "/D", "/R") for k in ap.keys()):
                return None
            budget = [_LOOK_STREAMS]
            for k, v in ap.items():
                g = _look_group_plan(v, budget, strict)
                if g is None:
                    return None
                plans[k] = g
        mk = node.get("/MK")
        return plans if mk is None or _mk_ok(mk) else None
    except RedactionError:
        raise
    except Exception:  # unreadable, too large, tokeniser doubt: not provable
        return None


def symbol_look_ok(node, strict=False) -> bool:
    return look_plan(node, strict) is not None


def build_look(dst, plans):
    ap = Dictionary()
    for k, (kind, p) in plans.items():
        if kind == "s":
            ap[k] = _make_form(dst, p)
        else:
            ap[k] = Dictionary({s: _make_form(dst, pp) for s, pp in p.items()})
    return ap


# --- shared (tainted) field nodes: a whitelist of keys with typed values, never a blacklist ------------------------
_TAINT_FREE = ("/Type", "/Subtype", "/Rect", "/F", "/Ff", "/FT", "/T", "/DA", "/Q", "/Border", "/BS", "/H", "/MaxLen")
_TAINT_LOOK = ("/AP", "/AS", "/MK")
_TAINT_STRUCT = ("/Parent", "/Kids")
_DA_NUM = r"-?[0-9]{1,6}(?:\.[0-9]{1,6})?"
_DA_RE = re.compile(r"(/[A-Za-z0-9.\-]{1,40}) " + _DA_NUM + r" Tf(?: (?:" + _DA_NUM + r" g|(?:" + _DA_NUM + r" ){2}" + _DA_NUM
                    + r" rg|(?:" + _DA_NUM + r" ){3}" + _DA_NUM + r" k))?")
_DA_FONT = re.compile(r"/(?:Helv|HeBo|HeOb|HeBO|TiRo|TiBo|TiIt|TiBI|Cour|CoBo|CoOb|CoBO|ZaDb|Symb|F[0-9]{1,3})")


def _taint_value(key, v, strict=False):
    """A clean copy of the value of a whitelisted key on a shared field node, or None (the key is then dropped, or
    the proof refuses). Only numbers, short names from fixed sets and a default-appearance string of the form
    ``/<Font> <size> Tf [colour]``; the field name ``/T`` is the one free string (it is the field's identity)."""
    try:
        if key == "/Type":
            return Name.Annot if v == Name.Annot else None
        if key == "/Subtype":
            return Name(str(v)) if isinstance(v, Name) and str(v) in ANNOT_SUBTYPES else None
        if key == "/FT":
            return Name(str(v)) if isinstance(v, Name) and str(v) in ("/Btn", "/Tx", "/Ch", "/Sig") else None
        if key in ("/F", "/Ff", "/MaxLen"):
            return v if _is_num(v) else None
        if key == "/Q":
            return v if _is_num(v) and 0 <= v <= 2 else None
        if key == "/Rect":
            n = _num_list(v, 4)
            return None if n is None else Array(n)
        if key == "/T":
            return _direct(v) if isinstance(v, String) else None
        if key == "/DA":
            if not isinstance(v, String):
                return None
            text = str(v)
            m = _DA_RE.fullmatch(text)
            return String(text) if m and _DA_FONT.fullmatch(m.group(1)) else None
        if key == "/Border":
            return Array(list(v)) if isinstance(v, Array) and len(v) <= 3 and all(_is_num(x) for x in v) else None
        if key == "/BS":
            if not isinstance(v, Dictionary) or (strict and not set(v.keys()) <= {"/W", "/S"}):
                return None
            out = Dictionary()
            if "/W" in v:
                if not _is_num(v["/W"]):
                    return None
                out["/W"] = v["/W"]
            if "/S" in v:
                if not (isinstance(v["/S"], Name) and str(v["/S"]) in ("/S", "/D", "/B", "/I", "/U")):
                    return None
                out["/S"] = Name(str(v["/S"]))
            return out
        if key == "/H":
            return Name(str(v)) if isinstance(v, Name) and str(v) in ("/N", "/I", "/O", "/P", "/T") else None
    except RedactionError:
        raise
    except Exception:
        return None
    return None


_SYMBOL_DROP = ("/RC", "/AC")  # rollover / alternate caption of a button: free text, not a symbol


class _Burned:
    """What the burned pages show, to tell a widget there from one that lies on no page at all (splitting
    leaves the widgets of the other parts in their field)."""

    def __init__(self, src, plans):
        kept = {plan.index for plan in plans}
        self._objects, self._above, self._stray = set(), set(), {}
        for index, page in enumerate(src.pages):
            if index in kept:
                continue
            self._objects.add(page.obj.objgen)
            annots = page.obj.get("/Annots")
            for node in (annots if isinstance(annots, Array) else []):
                for depth in range(64):
                    if not isinstance(node, Dictionary):
                        break
                    _tick()
                    if node.is_indirect:
                        (self._above if depth else self._objects).add(node.objgen)
                    node = node.get("/Parent")
        self._shown = self._objects | self._above

    def has_none_below(self, field, kid) -> bool:
        """``kid`` of ``field`` provably lies on no burned page. A field with a widget there that is not listed
        among its kids (a copy) is not told apart."""
        if not kid.is_indirect or (field.is_indirect and field.objgen in self._above):
            return False
        if kid.objgen not in self._stray:
            self._stray[kid.objgen] = not any(self._shows(n) for n in _subtree(kid))
        return self._stray[kid.objgen]

    def _shows(self, node) -> bool:
        page = node.get("/P") if isinstance(node, Dictionary) else None
        return (node.is_indirect and node.objgen in self._shown
                or isinstance(page, Dictionary) and page.is_indirect and page.objgen in self._objects)


def _taint(node, owned, depth=0, burned=None) -> set:
    """Kept field nodes that share their field with a burned widget: every kept node ABOVE a node that has a burned
    (not owned) kid - up to the top field, so a value inherited from the named field is covered too - and the
    ``/T``-less kids (widgets of the same field) below every such node, at any depth. A kid with its own ``/T`` is
    its own field and keeps its value (unless it sits above a burned kid itself)."""
    out = set()
    up_memo, down_seen = {}, set()

    def up(n, d) -> bool:
        if d > 64 or not isinstance(n, Dictionary):
            return False
        _tick()
        if n.is_indirect:
            if n.objgen in up_memo:
                return up_memo[n.objgen]
            up_memo[n.objgen] = False  # a cycle counts as "nothing burned below" on re-entry
        raw = n.get("/Kids")
        kids = [k for k in (raw if isinstance(raw, Array) else []) if isinstance(k, Dictionary)]
        hit = any((not k.is_indirect or k.objgen not in owned)
                  and not (burned and burned.has_none_below(n, k)) for k in kids)
        for k in kids:
            if k.is_indirect and k.objgen in owned and up(k, d + 1):
                hit = True
        if hit and n.is_indirect and n.objgen in owned:
            out.add(n.objgen)
        if n.is_indirect:
            up_memo[n.objgen] = hit
        return hit

    def down(n, d) -> None:
        if d > 64 or not isinstance(n, Dictionary):
            return
        _tick()
        if n.is_indirect:
            key = (n.objgen, n.objgen in out)
            if key in down_seen:
                return
            down_seen.add(key)
        raw = n.get("/Kids")
        for k in (raw if isinstance(raw, Array) else []):
            if isinstance(k, Dictionary) and k.is_indirect and k.objgen in owned:
                if "/T" not in k and n.is_indirect and n.objgen in out:
                    out.add(k.objgen)
                down(k, d + 1)

    up(node, depth)
    down(node, depth)
    return out


class FormPlan:
    def __init__(self):
        self.tops, self.owned_objs, self.dr_entries, self.scalars = [], [], [], {}
        self.tainted = set()  # objgens of kept field nodes whose field also has a widget on a burned page
        self.keep_empty = False  # write an (empty) /AcroForm although no field is kept
        self.listed = True  # the source has an /AcroForm; without one a viewer shows no field at all


def _subtree(node, depth=0, seen=None):
    """Every node below ``node`` (Kids), ``node`` included; direct (non-indirect) kids yield ``None`` keys."""
    seen = set() if seen is None else seen
    _tick()
    out = [node]
    kids = node.get("/Kids") if isinstance(node, Dictionary) else None
    if depth < 64 and isinstance(kids, Array):
        for k in kids:
            if isinstance(k, Dictionary):
                if k.is_indirect:
                    if k.objgen in seen:
                        continue
                    seen.add(k.objgen)
                out += _subtree(k, depth + 1, seen)
    return out


def _is_field_node(node) -> bool:
    """A /Parent counts only when it can be a field node: a dictionary with /T, /FT or /Kids (an unrelated
    dictionary - a thread, a page - is never followed nor copied through the whitelist of field nodes)."""
    return isinstance(node, Dictionary) and ("/T" in node or "/FT" in node or isinstance(node.get("/Kids"), Array))


def plan_form(src, plans) -> tuple:
    """``(FormPlan, owned objgen set)``: annotations of kept pages + the field chains above their widgets."""
    form, owned, seen_tops = FormPlan(), set(), set()
    top_of = {}  # objgen of a node on a parent chain -> the top of its chain (shared chains are walked once)
    for plan in plans:
        for a in plan.annots:
            if a.objgen not in owned:
                owned.add(a.objgen)
                form.owned_objs.append(a)
        for w in plan.widgets:
            _tick()
            node, top, path = w, w, [w]
            for _ in range(64):
                parent = node.get("/Parent")
                if not _is_field_node(parent):
                    break
                if not parent.is_indirect:
                    node["/Parent"] = parent = src.make_indirect(parent)
                if parent.objgen not in owned:
                    owned.add(parent.objgen)
                    form.owned_objs.append(parent)
                node = top = parent
                if parent.objgen in top_of:
                    top = top_of[parent.objgen]
                    break
                path.append(parent)
            for n in path:
                if n.is_indirect:
                    top_of[n.objgen] = top
            if top.objgen not in seen_tops and ("/FT" in top or "/T" in top):
                seen_tops.add(top.objgen)
                form.tops.append(top)
    burned = _Burned(src, plans) if form.tops else None
    for top in form.tops:
        form.tainted |= _taint(top, owned, burned=burned)
    srcform = src.Root.get("/AcroForm")
    form.listed = isinstance(srcform, Dictionary)
    # pdfium draws a kept annotation that has no /AP (FreeText, Text, Square, Stamp ...) only when the catalog has an
    # /AcroForm (its /NeedAppearances, /DA, /DR): keep an empty one even without a kept field
    form.keep_empty = isinstance(srcform, Dictionary) and any("/AP" not in a for p in plans for a in p.annots)
    if (form.tops or form.keep_empty) and isinstance(srcform, Dictionary):
        for k in ("/DA", "/Q", "/NeedAppearances"):
            if k in srcform:
                form.scalars[k] = srcform[k]
        da_names = set()
        for o in [srcform] + form.owned_objs:
            if "/DA" in o:
                try:
                    da_names |= rcont.used_resources(str(o["/DA"]).encode("latin-1", "replace"))["/Font"]
                except rcont.Unparseable:
                    pass  # no font from this string: the widget falls back to its own appearance
        dr = srcform.get("/DR")
        if isinstance(dr, Dictionary):
            sub = dr.get("/Font")  # a default appearance string only ever names a font (Tf)
            if isinstance(sub, Dictionary):
                for name in sub.keys():
                    if name in da_names:
                        form.dr_entries.append(("/Font", name, sub[name]))
    return form, owned


# --- reachability, roles --------------------------------------------------------------------------

def _reach(roots, stop=frozenset()) -> dict:
    """Maximal traversal: every key, every reference; ``stop`` objects are neither entered nor recorded,
    page / pages / catalog objects never."""
    seen, stack = {}, list(roots)
    while stack:
        o = stack.pop()
        _tick()
        if isinstance(o, (Stream, Dictionary)):
            if o.is_indirect:
                k = o.objgen
                if k in seen or k in stop or o.get("/Type") in _GUARD_NAMES:
                    continue
                seen[k] = o
            for key in o.keys():
                stack.append(o[key])
        elif isinstance(o, Array):
            if o.is_indirect:
                k = o.objgen
                if k in seen or k in stop:
                    continue
                seen[k] = o
            stack.extend(list(o))
    return seen


def _reach_used(roots, stop=frozenset()) -> dict:
    """``_reach`` for the proof of what a KEPT page may share: the same maximal traversal, except that a form, tiling
    pattern or Type3 font with its own ``/Resources`` is entered only through the entries ITS content looks up
    (computed here with the tokeniser, independent of the copier). A shared resource dictionary therefore does not
    make everything in it "shared by design"."""
    seen, stack = {}, list(roots)
    while stack:
        o = stack.pop()
        _tick()
        if isinstance(o, (Stream, Dictionary)):
            if o.is_indirect:
                k = o.objgen
                if k in seen or k in stop or o.get("/Type") in _GUARD_NAMES:
                    continue
                seen[k] = o
            own = o.get("/Resources") if isinstance(o.get("/Resources"), Dictionary) else None
            reduce = own is not None and (isinstance(o, Stream) or o.get("/Subtype") == Name.Type3) \
                and (isinstance(o, Dictionary) or o.get("/Subtype", Name.Form) == Name.Form or o.get("/PatternType") == 1)
            for key in o.keys():
                if key == "/Resources" and reduce:
                    try:
                        used = usage(own, content_of(o))
                    except Doubt as e:
                        raise RedactionError("Selbstprüfung: Inhalt eines Formulars nicht auswertbar.") from e
                    if "/ProcSet" in own:
                        stack.append(own["/ProcSet"])
                    for cat in CATEGORIES:
                        sub = own.get(cat)
                        if isinstance(sub, Dictionary):
                            stack.extend(sub[n] for n in used.get(cat, ()) if n in sub)
                    continue
                stack.append(o[key])
        elif isinstance(o, Array):
            if o.is_indirect:
                k = o.objgen
                if k in seen or k in stop:
                    continue
                seen[k] = o
            stack.extend(list(o))
    return seen


def compute_cut(src) -> frozenset:
    """Objects no typed traversal may follow into: every page, content stream, annotation, annotation
    back-reference target and field node of the source (page-private roles, kept AND burned), plus what only
    document-level carriers (names, outline, struct tree, optional-content properties ...) reach."""
    private = set()
    chain_done = set()

    def add(o):
        if isinstance(o, (Dictionary, Stream)) and o.is_indirect:
            private.add(o.objgen)

    def field_tree(node, depth=0):
        if not isinstance(node, Dictionary) or depth > 64:
            return
        if node.is_indirect:
            if node.objgen in private:
                return
            add(node)
        kids = node.get("/Kids")
        if isinstance(kids, Array):
            for k in kids:
                field_tree(k, depth + 1)

    for page in src.pages:
        p = page.obj
        add(p)
        c = p.get("/Contents")
        for s in ([c] if isinstance(c, Stream) else list(c) if isinstance(c, Array) else []):
            add(s)
        annots = p.get("/Annots")
        for a in (list(annots) if isinstance(annots, Array) else []):
            if not isinstance(a, Dictionary):
                continue
            add(a)
            _tick()
            for key in ("/Popup", "/IRT", "/Parent"):
                add(a.get(key))
            node = a
            for _ in range(64):
                parent = node.get("/Parent")
                if not isinstance(parent, Dictionary):
                    break
                if parent.is_indirect and parent.objgen in chain_done:
                    break  # its own chain was walked already
                add(parent)
                if parent.is_indirect:
                    chain_done.add(parent.objgen)
                node = parent
    acro = src.Root.get("/AcroForm")
    if isinstance(acro, Dictionary):
        fields = acro.get("/Fields")
        for f in (list(fields) if isinstance(fields, Array) else []):
            field_tree(f)
    doc_roots = []
    for k in src.Root.keys():
        if k == "/Pages":
            continue
        v = src.Root[k]
        if k == "/AcroForm" and isinstance(v, Dictionary):
            doc_roots += [v[kk] for kk in v.keys() if kk != "/Fields"]
        else:
            doc_roots.append(v)
    res_roots, res_done = [], set()
    for page in src.pages:
        r = _inherited(page.obj, "/Resources")
        if r is not None:
            res_roots.append(r)
        # what a page copy reads besides its resources: /Group (colour space), the appearance streams and the
        # optional-content membership of its annotations and of their field chains
        if page.obj.get("/Group") is not None:
            res_roots.append(page.obj["/Group"])
        annots = page.obj.get("/Annots")
        for a in (list(annots) if isinstance(annots, Array) else []):
            node = a
            _tick()
            for _ in range(65):
                if not isinstance(node, Dictionary):
                    break
                if node.is_indirect:
                    if node.objgen in res_done:
                        break  # the chain above was collected already
                    res_done.add(node.objgen)
                for key in ("/AP", "/OC"):
                    if node.get(key) is not None:
                        res_roots.append(node[key])
                node = node.get("/Parent")
    if isinstance(acro, Dictionary) and isinstance(acro.get("/DR"), Dictionary):
        res_roots.append(acro["/DR"])
    doc_only = set(_reach(doc_roots, private)) - set(_reach(res_roots, private))
    return frozenset(private | doc_only)


# --- cloning --------------------------------------------------------------------------------------

class Walker:
    """Clones source objects into ``dst`` through the whitelist tables (see the module docstring)."""

    def __init__(self, dst, cut, kept_pages):
        self.dst, self.cut, self.kept_pages = dst, cut, kept_pages
        self.memo = {}          # src objgen -> dst object (only successful clones)
        self.kept_nodes = {}    # src objgen -> (src, dst placeholder) of kept annotations and field nodes
        self.fixups = []        # (dst array, src page objgen): destinations on kept pages
        self.strip = set()      # src objgens of field nodes that lose their value keys (FormPlan.tainted)
        self._depth = 0
        self.dry = False        # scratch run: streams are not copied, only the analysis runs
        self.burned_only_ocgs = frozenset()  # src objgens of OCGs no kept page uses itself but a burned page reaches
        self.stand_ins = {}     # src objgen of such a group -> nameless copy that keeps its place and state
        self._amemo = {}        # (kind, src objgen of a shared array) -> its indirect copy
        self.record = None      # dry run: src objgens of the OCGs the copy reaches outside an OCMD
        self._in_ocmd = 0

    # -- generic -------------------------------------------------------------------------------
    def _arr(self, kind, obj, build):
        """Copy of an array. An INDIRECT array with nested containers is copied once (memo) and written as an
        indirect object, so a document that shares it many times stays linear in time AND output size."""
        if obj.is_indirect:
            hit = self._amemo.get((kind, obj.objgen))
            if hit is not None:
                _tick()
                return hit
        _tick(len(obj) + 1)
        if not obj.is_indirect or _scalars_only(obj):
            return Array([build(e) for e in obj])
        key = (kind, obj.objgen)
        new = self.dst.make_indirect(Array())
        self._amemo[key] = new
        for e in obj:
            new.append(build(e))
        return new

    def plain(self, obj, depth=0):
        """Data only: never an indirect dictionary or stream, never a page/pages/catalog object."""
        if isinstance(obj, Stream):
            return None
        if depth > 24:
            raise _refuse("struct")
        _tick()
        if isinstance(obj, Dictionary):
            if obj.is_indirect or obj.get("/Type") in _GUARD_NAMES:
                return None
            out = Dictionary()
            for k in obj.keys():
                v = self.plain(obj[k], depth + 1)
                if v is not None:
                    out[k] = v
            return out
        if isinstance(obj, Array):
            return self._arr("plain", obj, lambda e: self.plain(e, depth + 1))
        if isinstance(obj, pikepdf.Object):
            return _direct(obj)
        return obj

    def clone(self, spec, obj):
        if obj is None:
            return None
        if self._depth > _MAX_CLONE_DEPTH:  # never drop silently: a lost resource would change the page
            raise _refuse("deep")
        if spec == P:
            return self.plain(obj)
        self._depth += 1
        try:
            if isinstance(spec, list):
                if not isinstance(obj, Array):
                    return None
                items = [self.clone(spec[0], e) for e in obj]
                if any(i is None for i in items):
                    raise _refuse("struct")
                return Array(items)
            handler = getattr(self, "_k_" + spec, None)
            return handler(obj) if handler else self._typed(spec, obj)
        finally:
            self._depth -= 1

    def _typed(self, kind, obj, force=False):
        _tick()
        if not isinstance(obj, (Dictionary, Stream)) or obj.get("/Type") in _GUARD_NAMES:
            return None
        if obj.is_indirect:
            key = obj.objgen
            if key in self.memo:
                return self.memo[key]
            if key in self.cut and not force:
                return None
            new = self.dst.make_stream(b"" if self.dry else obj.read_raw_bytes()) if isinstance(obj, Stream) \
                else self.dst.make_indirect(Dictionary())
            self.memo[key] = new
        else:
            new = Dictionary()
        schema = KINDS[kind]
        stream = isinstance(obj, Stream)
        for key in list(obj.keys()):
            if stream and key == "/Length":
                continue
            spec = schema.get(key, schema.get("*"))
            if spec is None:
                continue
            if spec == "resources":
                v = self._depth_guard(self._k_resources, obj[key], obj)
            else:
                v = self.clone(spec, obj[key])
            if v is not None:
                new[key] = v
        return new

    def _depth_guard(self, fn, *args):
        if self._depth > _MAX_CLONE_DEPTH:
            raise _refuse("deep")
        self._depth += 1
        try:
            return fn(*args)
        finally:
            self._depth -= 1

    # -- special kinds ---------------------------------------------------------------------------
    def _k_cs(self, obj):
        if isinstance(obj, Array):
            def one(e):
                if isinstance(e, Array):
                    return self._k_cs(e)
                if isinstance(e, Stream):
                    c = self._typed("icc" if "/N" in e else "func", e)
                    if c is None:  # an [/ICCBased null] would be a silent loss of the colour space
                        raise _refuse("struct")
                    return c
                if isinstance(e, Dictionary):
                    return self._k_func(e) if "/FunctionType" in e else self._generic(e)
                return self.plain(e)
            return self._arr("cs", obj, one)
        return self.plain(obj)

    def _generic(self, obj, depth=0):
        """A colour-space parameter dictionary (CalRGB/CalGray/Lab, DeviceN ``/Attributes`` ...): copied whole,
        direct or indirect, every nested dictionary/array/stream with it. Never nulled; a page/pages/catalog object
        or an object of the burned side refuses the redaction instead of being dropped."""
        if depth > 24:
            raise _refuse("struct")
        _tick()
        if isinstance(obj, Stream):
            kind = "func" if "/FunctionType" in obj else "icc" if "/N" in obj else "sdata"
            v = self._typed(kind, obj)
        elif isinstance(obj, Dictionary):
            if obj.get("/Type") in _GUARD_NAMES:
                raise _refuse("struct")
            if "/FunctionType" in obj:
                return self._k_func(obj)
            if obj.is_indirect:
                if obj.objgen in self.memo:
                    return self.memo[obj.objgen]
                if obj.objgen in self.cut:
                    raise _refuse("struct")
                v = self.memo[obj.objgen] = self.dst.make_indirect(Dictionary())
            else:
                v = Dictionary()
            for k in obj.keys():
                v[k] = self._generic(obj[k], depth + 1)
            return v
        elif isinstance(obj, Array):
            return self._arr("generic", obj, lambda e: self._generic(e, depth + 1))
        elif isinstance(obj, pikepdf.Object):
            return _direct(obj)
        else:
            return obj
        if v is None:
            raise _refuse("struct")
        return v

    def _k_func(self, obj):
        if isinstance(obj, Array):
            return self._arr("func", obj, self._k_func)
        if isinstance(obj, (Dictionary, Stream)):
            return self._typed("func", obj)
        return self.plain(obj)

    def _k_xobject(self, obj):
        if not isinstance(obj, Stream):
            return None
        sub = obj.get("/Subtype")
        if sub == Name.Image:
            return self._typed("image", obj)
        return self._typed("form", obj) if sub == Name.Form else None

    def _k_mask(self, obj):
        return self._typed("image", obj) if isinstance(obj, Stream) else self.plain(obj)

    def _k_enc(self, obj):
        if isinstance(obj, Stream):
            return self._typed("cmap", obj)
        if isinstance(obj, Dictionary):
            return self._typed("encd", obj)
        return self.plain(obj)

    def _k_cidmap(self, obj):
        return self._typed("sdata", obj) if isinstance(obj, Stream) else self.plain(obj)

    def _k_dp(self, obj):
        if isinstance(obj, Array):
            return self._arr("dp", obj, self._k_dp)
        if isinstance(obj, Dictionary):
            return self._typed("dpd", obj)
        return None

    def _k_gsfont(self, obj):
        if not isinstance(obj, Array) or len(obj) < 2:
            return None
        return Array([self._typed("font", obj[0]), self.plain(obj[1])])

    def _k_smask(self, obj):
        return self._typed("smaskd", obj) if isinstance(obj, Dictionary) else self.plain(obj)

    def _k_pattern(self, obj):
        if isinstance(obj, Stream):
            return self._typed("tiling", obj)
        return self._typed("shpattern", obj) if isinstance(obj, Dictionary) else None

    def _k_shading(self, obj):
        return self._typed("shadingk", obj) if isinstance(obj, (Dictionary, Stream)) else None

    def _ocg(self, obj, force=False):
        """A group of a kept page. One that only a burned page uses itself (a kept OCMD merely lists it) is
        replaced by a nameless stand-in: its /Name and /Usage are the burned page's, its state stays (also the one
        /Usage gives it for the screen, for printing and for an export)."""
        if self.record is not None and not self._in_ocmd and isinstance(obj, Dictionary) and obj.is_indirect:
            self.record.add(obj.objgen)
        if isinstance(obj, Dictionary) and obj.is_indirect and obj.objgen in self.burned_only_ocgs:
            if obj.objgen not in self.stand_ins:
                stand_in = Dictionary(Type=Name.OCG, Name=pikepdf.String("Ebene"))
                usage = obj.get("/Usage")
                states = {}
                for kind in ("/View", "/Print", "/Export") if isinstance(usage, Dictionary) else ():
                    part = usage.get(kind)
                    state = part.get(f"{kind}State") if isinstance(part, Dictionary) else None
                    for known in (Name.ON, Name.OFF):  # a name of our own: the source's may be an indirect object
                        if state == known:
                            states[kind] = Dictionary({f"{kind}State": known})
                if states:
                    stand_in.Usage = Dictionary(states)
                for known in (Name.View, Name.Design):
                    if obj.get("/Intent") == known:
                        stand_in.Intent = known
                self.stand_ins[obj.objgen] = self.dst.make_indirect(stand_in)
            return self.stand_ins[obj.objgen]
        return self._typed("ocg", obj, force=force)

    def _k_ve(self, obj, depth=0):
        """A visibility expression ``[/And|/Or|/Not elem ...]``: operators stay, every group is mapped to its copy
        (with its state in /OCProperties), sub-expressions recurse. An element that is neither is not guessed:
        dropping it would flip the visibility of the kept page."""
        if not isinstance(obj, Array) or depth > 16 or len(obj) < 1 or not isinstance(obj[0], Name):
            raise _refuse("ve")
        items = list(obj)

        def one(i, e):
            if i == 0:
                return self.plain(e)
            if isinstance(e, Array):
                return self._k_ve(e, depth + 1)
            if isinstance(e, Dictionary) and e.get("/Type") == Name.OCG:
                v = self._ocg(e, force=True)
                if v is None:
                    raise _refuse("ve")
                return v
            raise _refuse("ve")

        if not obj.is_indirect:
            _tick(len(items))
            return Array([one(i, e) for i, e in enumerate(items)])
        key = ("ve", obj.objgen)
        hit = self._amemo.get(key)
        if hit is not None:
            return hit
        new = self.dst.make_indirect(Array())
        self._amemo[key] = new
        _tick(len(items))
        for i, e in enumerate(items):
            new.append(one(i, e))
        return new

    def _k_oc(self, obj):
        if not isinstance(obj, Dictionary):
            return None
        t = obj.get("/Type")
        if t == Name.OCG:
            return self._ocg(obj)
        if t == Name.OCMD:
            self._in_ocmd += 1
            try:
                return self._typed("ocmd", obj)
            finally:
                self._in_ocmd -= 1
        return None

    def _k_ocgs(self, obj):
        if isinstance(obj, Array):
            return self._arr("ocgs", obj, self._k_oc)
        return self._k_oc(obj)

    def _k_prop(self, obj):
        if not isinstance(obj, Dictionary):
            return None
        if obj.get("/Type") in (Name.OCG, Name.OCMD):
            return self._k_oc(obj)
        return self._typed("propd", obj)

    def _k_resources(self, obj, owner=None):
        """A form's / pattern's / Type3 font's own resources, reduced to the entries ITS content looks up (the same
        tokeniser as for pages). The dictionary may be shared with a burned page (one document-wide dictionary): an
        entry nobody in this owner uses is not copied. Content that cannot be tokenised raises ``Doubt`` (the page is
        rasterised instead, see ``plan_page``)."""
        if not isinstance(obj, Dictionary):
            return None
        used = usage(obj, content_of(owner)) if owner is not None else None
        out = Dictionary()
        if "/ProcSet" in obj:
            out["/ProcSet"] = self.plain(obj["/ProcSet"])
        for cat, kind in CATEGORIES.items():
            sub = obj.get(cat)
            if isinstance(sub, Dictionary):
                d = Dictionary()
                for name in (sub.keys() if used is None else [n for n in used.get(cat, ()) if n in sub]):
                    v = self.clone(kind, sub[name])
                    if v is not None:
                        d[name] = v
                out[cat] = d
        return out

    def _k_ap(self, obj):
        if not isinstance(obj, Dictionary):
            return None
        out = Dictionary()
        for key in ("/N", "/R", "/D"):
            v = obj.get(key)
            if isinstance(v, Stream):
                c = self._typed("form", v)
            elif isinstance(v, Dictionary):
                c = Dictionary()
                for state in v.keys():
                    s = v[state]
                    if isinstance(s, Stream):
                        f = self._typed("form", s)
                        if f is not None:
                            c[state] = f
            else:
                c = None
            if c is not None:
                out[key] = c
        return out

    # -- kept annotations and field nodes ------------------------------------------------------------
    def register(self, owned_objs):
        for o in owned_objs:
            if o.objgen not in self.kept_nodes:
                new = self.dst.make_indirect(Dictionary())
                self.kept_nodes[o.objgen] = (o, new)
                self.memo[o.objgen] = new

    def _node_ref(self, val):
        """The copy of a kept annotation / field node, else None (never a node of a burned page)."""
        if isinstance(val, Dictionary) and val.is_indirect and val.objgen in self.kept_nodes:
            return self.kept_nodes[val.objgen][1]
        return None

    def _action(self, spec):
        kind, payload, nexts = spec
        d = Dictionary(S=Name.URI if kind == "URI" else Name.GoTo)
        if kind == "URI":
            d["/URI"] = payload
        else:
            d["/D"] = self._dest(payload)
        built = [self._action(n) for n in nexts]
        if built:
            d["/Next"] = built[0] if len(built) == 1 else Array(built)
        return d

    def _dest(self, payload):
        og, rest = payload
        arr = Array([None] + list(rest))
        self.fixups.append((arr, og))
        return arr

    def fill_nodes(self):
        for src, new in [v for v in self.kept_nodes.values()]:
            stripped = src.objgen in self.strip
            plan = look_plan(src) if stripped and keeps_symbol_look(src) else None
            symbol = plan is not None
            for key in list(src.keys()):
                if stripped and key not in _TAINT_FREE + _TAINT_LOOK + _TAINT_STRUCT:
                    continue  # a node that shares a field with a burned widget keeps a whitelist, nothing else
                if stripped and key in _TAINT_FREE:
                    v = _taint_value(key, src[key])
                    if v is not None:
                        new[key] = v
                    continue
                if key == "/A":
                    spec = clean_action(src["/A"], self.kept_pages)
                    if spec is not None and src.get("/Subtype") == Name.Link:
                        new["/A"] = self._action(spec)
                elif key == "/Dest":
                    d = dest_spec(src["/Dest"], self.kept_pages)
                    if d is not None and src.get("/Subtype") == Name.Link:
                        new["/Dest"] = self._dest(d)
                elif key in ("/Popup", "/IRT", "/Parent"):
                    ref = self._node_ref(src[key])
                    if ref is not None:
                        new[key] = ref
                elif key == "/Kids":
                    kids = src[key]
                    if isinstance(kids, Array):
                        new[key] = Array([r for r in (self._node_ref(k) for k in kids) if r is not None])
                else:
                    spec = KINDS["node"].get(key)
                    if key == "/AS" and symbol:  # the selection goes, the state names stay
                        new[key] = Name.Off
                        continue
                    if spec is None or (key in VALUE_KEYS and stripped and not (symbol and key == "/MK")):
                        continue
                    if key == "/AP" and stripped:
                        # The look of the field would carry its value. None at all shows the empty field it now is;
                        # /NeedAppearances would make viewers redraw every other field of the file as well.
                        if not symbol:
                            continue
                        new[key] = build_look(self.dst, plan)  # rebuilt from parsed operations, never copied
                        continue
                    v = self.clone(spec, src[key])
                    if v is not None:
                        if symbol and key == "/MK" and isinstance(v, Dictionary):
                            for k in _SYMBOL_DROP:
                                if k in v:
                                    del v[k]
                        new[key] = v

    def apply_fixups(self, dst_pages) -> None:
        for arr, og in self.fixups:
            arr[0] = dst_pages[self.kept_pages[og]].obj

    @property
    def copied(self) -> set:
        return set(self.memo)


def build_page(walker: Walker, plan: PagePlan):
    d = Dictionary(Type=Name.Page)
    for k, v in plan.plain.items():
        x = walker.plain(v)
        if x is not None:
            d[k] = x
    for k, v in plan.typed.items():
        x = walker.clone(_PAGE_TYPED[k], v)
        if x is not None:
            d[k] = x
    if plan.contents:
        cs = []
        for s in plan.contents:
            x = walker._typed("sdata", s, force=True)
            if x is None:
                raise _refuse("struct")
            cs.append(x)
        d["/Contents"] = cs[0] if plan.contents_single else Array(cs)
    res = Dictionary()
    for key, payload in plan.resources:
        if key == "/ProcSet":
            v = walker.plain(payload)
            if v is not None:
                res[key] = v
            continue
        sub = Dictionary()
        for name, obj in payload.items():
            v = walker.clone(CATEGORIES[key], obj)
            if v is not None:
                sub[name] = v
        res[key] = sub
    d["/Resources"] = res
    annots = [walker.kept_nodes[a.objgen][1] for a in plan.annots]
    if annots:
        d["/Annots"] = Array(annots)
    return pikepdf.Page(d)


def build_acroform(walker: Walker, dst, form: FormPlan):
    if not form.listed or not (form.tops or form.keep_empty):
        return
    tops = [walker.kept_nodes[t.objgen][1] for t in form.tops if t.objgen in walker.kept_nodes]
    out = Dictionary(Fields=Array(tops))
    for k, v in form.scalars.items():
        x = walker.plain(v)
        if x is not None:
            out[k] = x
    if form.dr_entries:
        dr = Dictionary()
        for cat, name, obj in form.dr_entries:
            v = walker.clone(CATEGORIES[cat], obj)
            if v is not None:
                if cat not in dr:
                    dr[cat] = Dictionary()
                dr[cat][name] = v
        out["/DR"] = dr
    dst.Root.AcroForm = dst.make_indirect(out)


def build_ocproperties(walker: Walker, dst, src) -> None:
    """Optional-content state of the layers kept pages use (positive list): a layer hidden in the source stays
    hidden. Layers only burned pages use, ``/Order`` / ``/RBGroups`` / ``/Locked`` and anything else are not carried."""
    oc = src.Root.get("/OCProperties")
    if not isinstance(oc, Dictionary):
        return
    ocgs = oc.get("/OCGs")
    if not isinstance(ocgs, Array):
        return

    def mapped(arr):
        out = []
        for g in (list(arr) if isinstance(arr, Array) else []):
            if isinstance(g, Dictionary) and g.is_indirect and g.get("/Type") == Name.OCG:
                if g.objgen in walker.stand_ins:
                    out.append(walker.stand_ins[g.objgen])
                elif g.objgen in walker.memo:
                    out.append(walker.memo[g.objgen])
        return out

    used = mapped(ocgs)
    if not used:
        return
    d = Dictionary()
    sd = oc.get("/D")
    if isinstance(sd, Dictionary):
        for k in ("/BaseState", "/Intent"):
            if k in sd:
                v = walker.plain(sd[k])
                if v is not None:
                    d[k] = v
        for k in ("/ON", "/OFF"):
            m = mapped(sd.get(k))
            if m:
                d[k] = Array(m)
        auto = []
        for a in (list(sd["/AS"]) if isinstance(sd.get("/AS"), Array) else []):
            if isinstance(a, Dictionary):
                m = mapped(a.get("/OCGs"))
                if m:
                    e = Dictionary(OCGs=Array(m))
                    for k in ("/Event", "/Category"):
                        if k in a:
                            v = walker.plain(a[k])
                            if v is not None:
                                e[k] = v
                    auto.append(e)
        if auto:
            d["/AS"] = Array(auto)
    dst.Root.OCProperties = Dictionary(OCGs=Array(used), D=d)


# --- document level (positive list) ---------------------------------------------------------------

_VIEWER_PREFS = ("/HideToolbar", "/HideMenubar", "/HideWindowUI", "/FitWindow", "/CenterWindow", "/DisplayDocTitle",
                 "/NonFullScreenPageMode", "/Direction", "/PrintScaling", "/Duplex", "/PickTrayByPDFSize",
                 "/NumCopies", "/ViewArea", "/ViewClip", "/PrintArea", "/PrintClip")
_OUTLINE_LIMIT = 20_000


def _outline_kind(node, kept_pages):
    """``(kind, payload)`` of an outline entry: ``kept`` (spec of a kept page), ``none`` (a pure group) or ``dead``
    (a burned/unresolvable target or any other action, URI included: its title may describe burned content with
    no page involved, so it is dropped like a dead target)."""
    d, act = node.get("/Dest"), node.get("/A")
    if d is None and act is not None:
        if not isinstance(act, Dictionary):
            return "dead", None
        if act.get("/S") == Name.GoTo:
            d = act.get("/D")
        else:
            return "dead", None
    if d is None:
        return "none", None
    spec = dest_spec(d, kept_pages)
    return ("kept", spec) if spec is not None else ("dead", None)


def _is_open(node) -> bool:
    try:
        return int(node.get("/Count", 0) or 0) > 0
    except (TypeError, ValueError):
        return False  # a non-numeric /Count is ignored; the real one is recomputed from the kept entries


def _outline_specs(src_root, kept_pages) -> list:
    """Pure specs of the outline entries that stay. An entry whose target is a burned page is dropped WITH its title;
    a group (no target) keeps its title only if NOTHING below it was dropped for that reason (a group title may
    describe what was burned) - otherwise it dissolves and its kept descendants move up."""
    budget = [_OUTLINE_LIMIT]

    def chain(parent, depth, seen):
        out, tainted, node = [], False, parent.get("/First")
        while isinstance(node, Dictionary):
            if depth >= 32 or budget[0] <= 0:
                tainted = True  # cut off: unknown what was below
                break
            if node.is_indirect:
                if node.objgen in seen:
                    tainted = True
                    break
                seen.add(node.objgen)
            budget[0] -= 1
            kids, kids_tainted = chain(node, depth + 1, seen)
            kind, payload = _outline_kind(node, kept_pages)
            tainted = tainted or kids_tainted or kind == "dead"
            if kind == "kept" or (kind == "none" and kids and not kids_tainted):
                title = node.get("/Title")
                item = {"title": _direct(title) if isinstance(title, pikepdf.String) else None,
                        "dest": payload if kind == "kept" else None,
                        "kids": kids, "open": _is_open(node)}
                for k in ("/C", "/F"):
                    if k in node:
                        item[k] = node[k]
                out.append(item)
            else:
                out.extend(kids)
            node = node.get("/Next")
        return out, tainted

    return chain(src_root, 0, set())[0]


def _visible(item) -> int:
    return 1 + (sum(_visible(k) for k in item["kids"]) if item["open"] else 0)


def build_outline(walker, dst, src, kept_pages) -> None:
    root = src.Root.get("/Outlines")
    if not isinstance(root, Dictionary):
        return
    specs = _outline_specs(root, kept_pages)
    if not specs:
        return

    def make(items, parent):
        nodes = [dst.make_indirect(Dictionary()) for _ in items]
        for i, (item, node) in enumerate(zip(items, nodes)):
            node["/Parent"] = parent
            if item["title"] is not None:
                node["/Title"] = item["title"]
            if i:
                node["/Prev"] = nodes[i - 1]
            if i < len(nodes) - 1:
                node["/Next"] = nodes[i + 1]
            if item["dest"] is not None:
                node["/Dest"] = walker._dest(item["dest"])
            for k in ("/C", "/F"):
                if k in item:
                    v = walker.plain(item[k])
                    if v is not None:
                        node[k] = v
            if item["kids"]:
                kids = make(item["kids"], node)
                node["/First"], node["/Last"] = kids[0], kids[-1]
                total = sum(_visible(k) for k in item["kids"])
                node["/Count"] = total if item["open"] else -total
        return nodes

    top = dst.make_indirect(Dictionary(Type=Name.Outlines))
    nodes = make(specs, top)
    top["/First"], top["/Last"] = nodes[0], nodes[-1]
    top["/Count"] = sum(_visible(k) for k in specs)
    dst.Root.Outlines = top


def _outline_allowed_titles(src_root, kept_pages) -> Counter:
    """Titles (as written) the result MAY contain, counted from the source by a second, independent walk: an entry
    with a kept target, and a group none of whose descendants is dead (burned target / other action /
    cut off); a URI entry is dead."""
    allowed, budget = Counter(), [_OUTLINE_LIMIT]

    def walk(node, depth, seen):
        """-> True when this subtree holds something dead or was not fully seen."""
        bad = False
        while isinstance(node, Dictionary):
            if depth >= 32 or budget[0] <= 0 or (node.is_indirect and node.objgen in seen):
                return True
            if node.is_indirect:
                seen.add(node.objgen)
            budget[0] -= 1
            below = walk(node.get("/First"), depth + 1, seen)
            kind = _outline_kind(node, kept_pages)[0]
            title = node.get("/Title")
            if isinstance(title, pikepdf.String) and (kind == "kept" or (kind == "none" and not below)):
                allowed[title.unparse(resolved=True)] += 1
            bad = bad or below or kind == "dead"
            node = node.get("/Next")
        return bad

    walk(src_root.get("/First"), 0, set())
    return allowed


def prove_outline(dst, burned, src=None, kept_pages=None) -> None:
    """Independent of the builder: no outline entry of the result points at a burned page, and (with ``src``) no
    title of the result belongs to an entry that was dead or had a dead descendant."""
    top = dst.Root.get("/Outlines")
    if not isinstance(top, Dictionary):
        return
    burned_pages = {dst.pages[i].obj.objgen for i in burned}
    seen, stack, titles = set(), [top.get("/First")], Counter()
    while stack:
        node = stack.pop()
        if not isinstance(node, Dictionary) or node.objgen in seen:
            continue
        seen.add(node.objgen)
        d = node.get("/Dest")
        if isinstance(d, Array) and len(d) and isinstance(d[0], Dictionary) and d[0].objgen in burned_pages:
            raise RedactionError("Selbstprüfung: ein Lesezeichen verweist auf eine geschwärzte Seite.")
        if "/A" in node:  # the builder writes /Dest only; any action (URI included) is refused on its own
            raise RedactionError("Selbstprüfung: ein Lesezeichen trägt eine Aktion.")
        if isinstance(node.get("/Title"), pikepdf.String):
            titles[node.Title.unparse(resolved=True)] += 1
        stack += [node.get("/First"), node.get("/Next")]
    src_root = src.Root.get("/Outlines") if src is not None else None
    if isinstance(src_root, Dictionary):
        allowed = _outline_allowed_titles(src_root, kept_pages)
        if any(c > allowed[t] for t, c in titles.items()):
            raise RedactionError("Selbstprüfung: ein Lesezeichen-Titel gehört zu einem entfernten Eintrag.")


def _number_tree(node, out, depth=0, seen=None):
    seen = set() if seen is None else seen
    if depth > 32 or not isinstance(node, Dictionary) or len(out) > 100_000:
        return
    if node.is_indirect:
        if node.objgen in seen:
            return
        seen.add(node.objgen)
    nums = node.get("/Nums")
    if isinstance(nums, Array):
        for i in range(0, len(nums) - 1, 2):
            try:
                out.append((int(nums[i]), nums[i + 1]))
            except Exception:
                continue
    kids = node.get("/Kids")
    for k in (kids if isinstance(kids, Array) else []):
        _number_tree(k, out, depth + 1, seen)


def build_page_labels(src, dst, burned) -> None:
    """Page labels per page, as runs. Pages stay in place (a burned page is an image page at the same index), so the
    numbering carries over; the PREFIX of a burned page is dropped (it may be its own text)."""
    labels = src.Root.get("/PageLabels")
    ranges = []
    _number_tree(labels, ranges)
    if not ranges:
        return
    ranges.sort(key=lambda r: r[0])
    n, nums, prev, ri = len(dst.pages), Array(), None, -1
    for i in range(n):
        while ri + 1 < len(ranges) and ranges[ri + 1][0] <= i:
            ri += 1
        start, spec = ranges[ri] if ri >= 0 else (0, None)
        spec = spec if isinstance(spec, Dictionary) else Dictionary()
        style = spec.get("/S")
        style = style if isinstance(style, Name) and str(style) in ("/D", "/R", "/r", "/A", "/a") else None
        prefix = spec.get("/P")
        # a prefix of a range that BEGINS on a burned page may be that page's own text: dropped for the whole range
        prefix = (_direct(prefix)
                  if isinstance(prefix, pikepdf.String) and i not in burned and start not in burned else None)
        try:
            st = int(spec.get("/St", 1)) + (i - start)
        except (TypeError, ValueError):
            st = 1 + (i - start)
        key = (str(style), str(prefix))
        if prev is not None and prev[0] == key and prev[1] + 1 == st:
            prev = (key, st)
            continue
        prev = (key, st)
        e = Dictionary()
        if style is not None:
            e["/S"] = style
        if prefix is not None:
            e["/P"] = prefix
        if st != 1:
            e["/St"] = st
        nums.append(i)
        nums.append(e)
    if len(nums):
        if int(nums[0]) != 0:
            nums.insert(0, Dictionary())
            nums.insert(0, 0)
        dst.Root.PageLabels = Dictionary(Nums=nums)


_LANG_TAG = re.compile(r"[A-Za-z]{2,3}(-[A-Za-z]{4})?(-([A-Za-z]{2}|[0-9]{3}))?")


def build_document_level(walker, dst, src, kept_pages, burned) -> None:
    """The few document-level keys that are safe by construction (positive list); everything else (struct tree,
    output intents, XMP, names, JavaScript ...) stays out."""
    root = src.Root
    lang = root.get("/Lang")
    if isinstance(lang, pikepdf.String):
        tag = str(lang)
        if _LANG_TAG.fullmatch(tag):  # only a short language tag; any other text could carry content
            dst.Root.Lang = pikepdf.String(tag)
    mi = root.get("/MarkInfo")
    if isinstance(mi, Dictionary) and isinstance(mi.get("/Marked"), bool):
        dst.Root.MarkInfo = Dictionary(Marked=mi["/Marked"])
    vp = root.get("/ViewerPreferences")
    if isinstance(vp, Dictionary):
        out = Dictionary()
        for k in _VIEWER_PREFS:
            v = vp.get(k)
            if isinstance(v, (bool, int, Name)) or (v is not None and isinstance(v, (float,)) ):
                out[k] = v
        if len(out):
            dst.Root.ViewerPreferences = out
    build_page_labels(src, dst, burned)
    build_outline(walker, dst, src, kept_pages)


# --- proof ----------------------------------------------------------------------------------------

def _burned_field_tops(src, burned_pages) -> list:
    tops = []
    for i in burned_pages:
        annots = src.pages[i].obj.get("/Annots")
        for a in (list(annots) if isinstance(annots, Array) else []):
            if not isinstance(a, Dictionary):
                continue
            node = a
            for _ in range(64):
                parent = node.get("/Parent")
                if not isinstance(parent, Dictionary):
                    break
                node = parent
            tops.append(node)
    return tops


def field_refusal(kind: str) -> str:
    """Refusal text of the field proof: names the kind of object, never its value."""
    if kind == "Formularfeld":
        return ("Selbstprüfung: Dasselbe Formularfeld erscheint auf einer geschwärzten und einer behaltenen Seite "
                "und hätte seinen Wert behalten. Es wurde nichts geschwärzt; mit „Ganze Datei rastern“ ist es möglich.")
    return ("Selbstprüfung: eine Anmerkung, die auch auf einer geschwärzten Seite steht, behielt ihren Wert oder Text. "
            "Es wurde nichts geschwärzt; mit „Ganze Datei rastern“ ist es möglich.")


def _prove_fields(src, burned_pages, nodes) -> None:
    """Independent of the planner: no kept node that IS a burned-page annotation, sits in the field chain of one, or
    shares a field with one may keep a value or text key. Decided by object identity: equal text on an independent
    object of a kept page (a stamp, a same-named field) is its own content and stays."""
    tainted, burned_objs = set(), set()

    def spread(n, depth=0):  # a node's own-field-less kids share its field
        for k in (list(n.get("/Kids")) if isinstance(n.get("/Kids"), Array) else []):
            if isinstance(k, Dictionary) and k.is_indirect and "/T" not in k and k.objgen not in tainted and depth < 64:
                tainted.add(k.objgen)
                spread(k, depth + 1)

    for i in burned_pages:
        annots = src.pages[i].obj.get("/Annots")
        for a in (list(annots) if isinstance(annots, Array) else []):
            if not isinstance(a, Dictionary):
                continue
            if a.is_indirect and (a.get("/Subtype") == Name.Widget or "/FT" in a or "/Parent" in a):
                burned_objs.add(a.objgen)  # a plain annotation object shared with a kept page is that page's own
            node = a
            for _ in range(64):
                parent = node.get("/Parent")
                if not isinstance(parent, Dictionary):
                    break
                node = parent
                if node.is_indirect:
                    tainted.add(node.objgen)
                spread(node)
    for og, (_s, new) in nodes.items():
        if og not in tainted and og not in burned_objs:
            continue
        symbol = (og in tainted and og not in burned_objs and keeps_symbol_look(_s) and keeps_symbol_look(new)
                  and symbol_look_ok(new, strict=True))
        if og in tainted:
            for k in new.keys():
                if k in _TAINT_LOOK or k in _TAINT_STRUCT:
                    continue
                if k not in _TAINT_FREE or _taint_value(k, new[k], True) is None:
                    kind = "Formularfeld" if "/FT" in new or "/Parent" in new or "/T" in new else "Anmerkung"
                    raise RedactionError(field_refusal(kind))
        for k in VALUE_KEYS + (("/AP",) if og in tainted else ()):
            if symbol and k in ("/AP", "/MK", "/AS"):
                if k == "/AS" and "/AS" in new and new["/AS"] != Name.Off:
                    raise RedactionError(field_refusal("Formularfeld"))
                if k == "/MK" and "/MK" in new and any(x in new["/MK"] for x in _SYMBOL_DROP):
                    raise RedactionError(field_refusal("Formularfeld"))
                continue
            if k in new:
                kind = "Formularfeld" if "/FT" in new or "/Parent" in new or "/T" in new else "Anmerkung"
                raise RedactionError(field_refusal(kind))


def _proof_roots(plan: PagePlan) -> list:
    """What a kept page may share with a burned one, recomputed from the page's own content with ``usage`` (not
    from the planner's resource selection): its typed keys, contents, annotation appearances, and only those
    resource entries its tokenised content really looks up. A resource the planner took along without a
    lookup is not in this list - if a burned page reaches it, ``prove`` refuses."""
    out = list(plan.typed.values()) + list(plan.contents) + [a["/AP"] for a in plan.annots if "/AP" in a]
    out += [a["/OC"] for a in plan.annots if "/OC" in a]
    res = _inherited(plan.page, "/Resources")
    if not isinstance(res, Dictionary):
        return out
    try:
        used = usage(res, b"\n".join(_decoded(s) for s in plan.contents))
    except Doubt as e:
        raise RedactionError("Selbstprüfung: Seiteninhalt nicht auswertbar.") from e
    if "/ProcSet" in res:
        out.append(res["/ProcSet"])
    for cat in CATEGORIES:
        sub = res.get(cat)
        if isinstance(sub, Dictionary):
            out.extend(sub[k] for k in used.get(cat, ()) if k in sub)
    return out


def _burned_roots(src, burned_pages) -> list:
    roots = []
    for i in burned_pages:
        page = src.pages[i].obj
        roots += [page[k] for k in page.keys() if k != "/Parent"]
        res = _inherited(page, "/Resources")
        if res is not None:
            roots.append(res)
    return roots


def _direct_ocgs(roots) -> set:
    """OCGs a set of roots uses itself: found anywhere except through an OCMD's /OCGs or /VE."""
    seen, found, stack = set(), set(), list(roots)
    while stack:
        o = stack.pop()
        _tick()
        if isinstance(o, (Stream, Dictionary)):
            if o.is_indirect:
                if o.objgen in seen:
                    continue
                seen.add(o.objgen)
            t = o.get("/Type")
            if t in _GUARD_NAMES or t == Name.OCMD:
                continue
            if t == Name.OCG:
                if o.is_indirect:
                    found.add(o.objgen)
                continue
            stack.extend(o[k] for k in o.keys())
        elif isinstance(o, Array):
            if o.is_indirect:
                if o.objgen in seen:
                    continue
                seen.add(o.objgen)
            stack.extend(list(o))
    return found


def direct_ocgs_of_copy(plans, form, cut, kept_pages) -> set:
    """Source objgens of the OCGs the COPY of the kept pages reaches itself (not through an OCMD's list): a dry run of
    the real copier, so a key the whitelist does not follow can never count as a use."""
    scratch = pikepdf.new()
    try:
        w = Walker(scratch, cut, kept_pages)
        w.dry, w.record = True, set()
        w.register(form.owned_objs)
        w.strip = set(form.tainted)
        for p in plans:
            build_page(w, p)
        w.fill_nodes()
        return w.record
    finally:
        scratch.close()


def burned_only_ocgs(src, burned_pages, plans, form=None, cut=frozenset(), kept_pages=None) -> frozenset:
    """OCGs a burned page reaches that no kept page uses by itself (a kept OCMD may only list them)."""
    reached = {k for k, o in _reach(_burned_roots(src, burned_pages)).items()
               if isinstance(o, Dictionary) and o.get("/Type") == Name.OCG}
    if form is not None:
        direct = direct_ocgs_of_copy(plans, form, cut, kept_pages if kept_pages is not None else KeptPages())
    else:
        direct = _direct_ocgs([r for p in plans for r in _proof_roots(p)])
    return frozenset(reached - direct)


def _named_layers_not_used(dst, memo, b_max) -> bool:
    """True when a layer a burned page reaches stands in the RESULT with its own name although no kept page of the
    result uses it itself (it is only listed by an OCMD or carried by OCProperties)."""
    roots = []
    for pg in dst.pages:
        o = pg.obj
        roots += [o[k] for k in o.keys() if k != "/Parent"]
    direct = _direct_ocgs(roots)
    for og, src_obj in b_max.items():
        if isinstance(src_obj, Dictionary) and src_obj.get("/Type") == Name.OCG and og in memo:
            new = memo[og]
            if getattr(new, "is_indirect", False) and new.objgen not in direct:
                return True
    return False


def prove(src, burned_pages, plans, form: FormPlan, copied: set, cut=frozenset(), nodes=None,
          dst=None, memo=None) -> Forbidden:
    """Raise unless nothing that only a burned page reaches was copied; return the stream digests
    of that burned-only material for the output-level check."""
    b_max = _reach(_burned_roots(src, burned_pages))
    if nodes:
        _prove_fields(src, burned_pages, nodes)
    roots = [r for p in plans for r in _proof_roots(p)] + [e[2] for e in form.dr_entries]
    allowed = _reach_used(roots, cut)
    for p in plans:  # their own contents, annotations and field chain are theirs by definition
        for o in list(p.contents) + list(p.annots):
            allowed[o.objgen] = o
    for o in form.owned_objs:
        allowed[o.objgen] = o
    ocg_leak = copied & burned_only_ocgs(src, burned_pages, plans)
    if not ocg_leak and dst is not None and memo is not None:  # independent: look at the result itself
        ocg_leak = _named_layers_not_used(dst, memo, b_max)
    if ocg_leak:
        raise RedactionError("Selbstprüfung: eine Ebene (OCG), die nur eine geschwärzte Seite selbst nutzt, "
                             "wurde mit Namen kopiert.")
    leaked = [k for k in copied if k in b_max and k not in allowed]
    if leaked:
        raise RedactionError("Selbstprüfung: ein Objekt, das nur eine geschwärzte Seite erreicht, wurde kopiert.")
    digests = set()
    for k, o in b_max.items():
        if k not in allowed and isinstance(o, Stream):
            digests.update(stream_digests(o))
    kept = set()  # eager: the source is closed before verify runs
    if digests:
        for o in allowed.values():
            if isinstance(o, Stream):
                kept.update(stream_digests(o))
    return Forbidden(digests, lambda: kept)
