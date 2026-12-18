# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Copy of the UNAFFECTED pages of a redaction, built by reachability from that page only.

Nothing is copied wholesale: every kept page is rebuilt as a fresh dictionary in the new
document with its *effective* (inherited, flattened) resources reduced to the names its content
streams actually use; objects are cloned by our own walker, which never follows a back reference
(``/P /Parent /IRT /Popup /Dest /SD /SE /Pg /Obj /StructParents …``) except to an annotation or
field node that belongs to a KEPT page, and replaces any page/pages/catalog object it meets by
nothing. Document-level carriers (names, outline, struct tree, optional-content properties,
attachments, XMP, JavaScript, XFA) are never copied: the destination is a new document.

Decisions (stated, not hidden): shared FONTS are copied when a kept page uses them even if the
font program is a document-wide subset that also holds glyphs of the burned text (we do not
re-subset; listed in CLAUDE.md Known Limitations); a shared form XObject keeps its own
/Resources whole; a kept page whose content cannot be analysed (undecodable stream) is
RASTERISED like a burned page instead of being copied unproven.

Proof (``prove``): the objects reachable from the burned pages by a maximal traversal but NOT by
the strict traversal of the kept pages are recorded; none of them may have been copied, and no
output stream may have the decoded bytes of such an object (checked in ``redact_pdf.verify``)."""

from __future__ import annotations

import hashlib
import re

import pikepdf
from pikepdf import Array, Dictionary, Name, Stream

from core.redaction import RedactionError

_PAGE_KEEP = ("/MediaBox", "/CropBox", "/BleedBox", "/TrimBox", "/ArtBox", "/Rotate", "/UserUnit",
              "/Group", "/Tabs", "/Trans", "/Dur")
_PAGE_INHERIT = ("/MediaBox", "/CropBox", "/Rotate")
_PRUNED = ("/XObject", "/Font", "/ExtGState", "/ColorSpace", "/Pattern", "/Shading", "/Properties")
_DROP_KEYS = frozenset({"/P", "/Dest", "/SD", "/SE", "/StructParent", "/StructParents", "/Pg", "/Obj",
                        "/Thumb", "/Metadata", "/PieceInfo"})
_COND_KEYS = frozenset({"/Parent", "/Popup", "/IRT"})
_STRICT_SKIP = _DROP_KEYS | _COND_KEYS | {"/Kids"}
_GUARD_NAMES = (Name.Page, Name.Pages, Name.Catalog)
_DROP = object()

_NAME_RE = re.compile(rb"/([^\x00\t\n\x0c\r \[\]()<>{}/%]+)")
_HEX_RE = re.compile(rb"#([0-9A-Fa-f]{2})")


class Doubt(Exception):
    """A kept page cannot be analysed: it is rasterised instead of copied."""


def _names_in(data: bytes) -> set:
    out = set()
    for m in _NAME_RE.finditer(data):
        raw = _HEX_RE.sub(lambda h: bytes([int(h.group(1), 16)]), m.group(1))
        out.add("/" + raw.decode("utf-8", "replace"))
        out.add("/" + raw.decode("latin-1"))
    return out


def _decoded(stream) -> bytes:
    try:
        return stream.read_bytes()
    except Exception as e:
        raise Doubt(str(e)) from e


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
    blobs = []
    for rd in (stream.read_raw_bytes, stream.read_bytes):
        try:
            blobs.append(rd())
        except Exception:
            pass
    return digests_of(*blobs)


class Forbidden:
    """Digests of streams that only a burned page had; ``kept()`` = digests of the kept pages' streams."""

    def __init__(self, digests, kept):
        self.digests = set(digests)
        self._kept_fn = kept
        self._kept = None

    def kept(self) -> set:
        if self._kept is None:
            self._kept = set(self._kept_fn())
        return self._kept


# --- planning -------------------------------------------------------------------------------------

class PagePlan:
    def __init__(self, index, page):
        self.index, self.page = index, page
        self.keep, self.contents, self.contents_single = {}, [], True
        self.resources = []   # (key, "sub", {name: obj}) | (key, "plain", obj)
        self.annots, self.widgets = [], []

    def roots(self):
        out = list(self.keep.values()) + list(self.contents) + list(self.annots)
        for _key, kind, payload in self.resources:
            out.extend(payload.values() if kind == "sub" else [payload])
        return out


def _inherit_names(cat, obj) -> set:
    """Names a resource object looks up in the PAGE's resources (it has none of its own)."""
    try:
        if cat in ("/XObject", "/Pattern") and isinstance(obj, Stream) and "/Resources" not in obj:
            return _names_in(_decoded(obj))
        if cat == "/Font" and isinstance(obj, Dictionary) and obj.get("/Subtype") == Name.Type3 \
                and "/Resources" not in obj:
            out = set()
            procs = obj.get("/CharProcs")
            for k in (procs.keys() if procs is not None else []):
                out |= _names_in(_decoded(procs[k]))
            return out
    except Doubt:
        raise
    except Exception as e:
        raise Doubt(str(e)) from e
    return set()


def _used_names(res, used: set) -> set:
    used, seen, changed = set(used), set(), True
    while changed and isinstance(res, Dictionary):
        changed = False
        for cat in ("/XObject", "/Font", "/Pattern"):
            sub = res.get(cat)
            if not isinstance(sub, Dictionary):
                continue
            for k in list(sub.keys()):
                if k in used and (cat, k) not in seen:
                    seen.add((cat, k))
                    extra = _inherit_names(cat, sub[k])
                    if not extra <= used:
                        used |= extra
                        changed = True
    return used


def plan_page(src, index) -> PagePlan:
    page = src.pages[index].obj
    plan = PagePlan(index, page)
    for k in _PAGE_KEEP:
        v = _inherited(page, k) if k in _PAGE_INHERIT else page.get(k)
        if v is not None:
            plan.keep[k] = v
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
    used = _used_names(res, _names_in(data))
    if isinstance(res, Dictionary):
        for key in res.keys():
            v = res[key]
            if key in _PRUNED:
                if isinstance(v, Dictionary):
                    entries = {k: v[k] for k in v.keys() if k in used}
                    if entries:
                        plan.resources.append((key, "sub", entries))
            else:
                plan.resources.append((key, "plain", v))
    arr = page.get("/Annots")
    if isinstance(arr, Array):
        for i in range(len(arr)):
            a = arr[i]
            if not isinstance(a, Dictionary):
                continue
            if not a.is_indirect:
                arr[i] = a = src.make_indirect(a)
            act = a.get("/A")
            if "/Dest" in a or (isinstance(act, Dictionary) and act.get("/S") == Name.GoTo):
                continue  # dead after the copy (the target page is not in the new file the same way)
            plan.annots.append(a)
            if a.get("/Subtype") == Name.Widget:
                plan.widgets.append(a)
    return plan


class FormPlan:
    def __init__(self):
        self.tops, self.owned_objs, self.dr_entries, self.scalars = [], [], [], {}


def plan_form(src, plans) -> tuple:
    """``(FormPlan, owned objgen set)``: annotations of kept pages + the field chains above their widgets."""
    form, owned, seen_tops = FormPlan(), set(), set()
    for plan in plans:
        for a in plan.annots:
            owned.add(a.objgen)
            form.owned_objs.append(a)
        for w in plan.widgets:
            node, top = w, w
            for _ in range(64):
                parent = node.get("/Parent")
                if not isinstance(parent, Dictionary):
                    break
                if not parent.is_indirect:
                    node["/Parent"] = parent = src.make_indirect(parent)
                owned.add(parent.objgen)
                form.owned_objs.append(parent)
                node = top = parent
            if top.objgen not in seen_tops and ("/FT" in top or "/T" in top):
                seen_tops.add(top.objgen)
                form.tops.append(top)
    srcform = src.Root.get("/AcroForm")
    if form.tops and isinstance(srcform, Dictionary):
        for k in ("/DA", "/Q", "/NeedAppearances"):
            if k in srcform:
                form.scalars[k] = srcform[k]
        da_names = set()
        for o in [srcform] + form.owned_objs:
            if "/DA" in o:
                da_names |= _names_in(str(o["/DA"]).encode("latin-1", "replace"))
        dr = srcform.get("/DR")
        if isinstance(dr, Dictionary):
            for cat in dr.keys():
                sub = dr[cat]
                if cat in _PRUNED and isinstance(sub, Dictionary):
                    for name in sub.keys():
                        if name in da_names:
                            form.dr_entries.append((cat, name, sub[name]))
    return form, owned


# --- cloning --------------------------------------------------------------------------------------

class Walker:
    """Clones source objects into ``dst`` under the back-reference policy (see module docstring)."""

    def __init__(self, dst, owned):
        self.dst, self.owned = dst, owned
        self.memo, self._queue = {}, []

    def _cond_ok(self, val) -> bool:
        return isinstance(val, (Dictionary, Stream)) and val.is_indirect and val.objgen in self.owned

    def value(self, obj):
        if isinstance(obj, (Stream, Dictionary, Array)):
            return self._ref(obj) if obj.is_indirect else self._direct(obj)
        if isinstance(obj, pikepdf.Object):  # Name/String/...: a fresh object, never one owned by the source
            return pikepdf.Object.parse(obj.unparse())
        return obj

    def _ref(self, obj):
        key = obj.objgen
        if key in self.memo:
            return self.memo[key]
        if isinstance(obj, (Stream, Dictionary)) and obj.get("/Type") in _GUARD_NAMES:
            self.memo[key] = _DROP
            return _DROP
        if isinstance(obj, Stream):
            new = self.dst.make_stream(obj.read_raw_bytes())
        elif isinstance(obj, Dictionary):
            new = self.dst.make_indirect(Dictionary())
        else:
            new = self.dst.make_indirect(Array())
        self.memo[key] = new
        self._queue.append((obj, new))
        return new

    def _direct(self, obj):
        if isinstance(obj, Array):
            out = Array()
            self._fill_array(obj, out)
            return out
        out = Dictionary()
        self._fill_dict(obj, out)
        return out

    def _fill_array(self, src, target):
        for el in src:
            v = self.value(el)
            target.append(None if v is _DROP else v)

    def _fill_dict(self, src, target, stream=False):
        for key in list(src.keys()):
            if key in _DROP_KEYS or (stream and key == "/Length"):
                continue
            val = src[key]
            if key == "/D" and src.get("/S") == Name.GoTo:
                continue
            if key == "/Kids":
                if isinstance(val, Array):
                    kids = Array()
                    for el in val:
                        if isinstance(el, Dictionary) and el.is_indirect and el.objgen in self.owned:
                            v = self._ref(el)
                            if v is not _DROP:
                                kids.append(v)
                    target[key] = kids
                continue
            if key in _COND_KEYS and not self._cond_ok(val):
                continue
            v = self.value(val)
            if v is not _DROP:
                target[key] = v

    def drain(self):
        while self._queue:
            src, new = self._queue.pop()
            if isinstance(src, Array):
                self._fill_array(src, new)
            else:
                self._fill_dict(src, new, stream=isinstance(src, Stream))

    @property
    def copied(self) -> set:
        return {k for k, v in self.memo.items() if v is not _DROP}


def build_page(walker: Walker, plan: PagePlan):
    d = Dictionary(Type=Name.Page)
    for k, v in plan.keep.items():
        x = walker.value(v)
        if x is not _DROP:
            d[k] = x
    if plan.contents:
        cs = [walker.value(s) for s in plan.contents]
        d["/Contents"] = cs[0] if plan.contents_single else Array(cs)
    res = Dictionary()
    for key, kind, payload in plan.resources:
        if kind == "sub":
            sub = Dictionary()
            for name, obj in payload.items():
                v = walker.value(obj)
                if v is not _DROP:
                    sub[name] = v
            res[key] = sub
        else:
            v = walker.value(payload)
            if v is not _DROP:
                res[key] = v
    d["/Resources"] = res
    annots = [v for v in (walker.value(a) for a in plan.annots) if v is not _DROP]
    if annots:
        d["/Annots"] = Array(annots)
    return pikepdf.Page(d)


def build_acroform(walker: Walker, dst, form: FormPlan):
    if not form.tops:
        return
    out = Dictionary(Fields=Array([v for v in (walker.value(t) for t in form.tops) if v is not _DROP]))
    for k, v in form.scalars.items():
        out[k] = walker.value(v)
    if form.dr_entries:
        dr = Dictionary()
        for cat, name, obj in form.dr_entries:
            if cat not in dr:
                dr[cat] = Dictionary()
            v = walker.value(obj)
            if v is not _DROP:
                dr[cat][name] = v
        out["/DR"] = dr
    dst.Root.AcroForm = dst.make_indirect(out)


# --- proof ----------------------------------------------------------------------------------------

def _reach(roots, skip) -> dict:
    seen, stack = {}, list(roots)
    while stack:
        o = stack.pop()
        if isinstance(o, (Stream, Dictionary)):
            if o.is_indirect:
                k = o.objgen
                if k in seen or o.get("/Type") in _GUARD_NAMES:
                    continue
                seen[k] = o
            for key in o.keys():
                if key in skip or (skip and key == "/D" and o.get("/S") == Name.GoTo):
                    continue
                stack.append(o[key])
        elif isinstance(o, Array):
            if o.is_indirect:
                k = o.objgen
                if k in seen:
                    continue
                seen[k] = o
            stack.extend(list(o))
    return seen


def prove(src, burned_pages, plans, form: FormPlan, copied: set) -> Forbidden:
    """Raise unless nothing that only a burned page reaches was copied; return the stream digests
    of that burned-only material for the output-level check."""
    burned_roots = []
    for i in burned_pages:
        page = src.pages[i].obj
        burned_roots += [page[k] for k in page.keys() if k != "/Parent"]
        res = _inherited(page, "/Resources")
        if res is not None:
            burned_roots.append(res)
    b_max = _reach(burned_roots, frozenset())
    kept_roots = [r for p in plans for r in p.roots()] + list(form.owned_objs) + [e[2] for e in form.dr_entries]
    u_strict = _reach(kept_roots, _STRICT_SKIP)
    only = {k: o for k, o in b_max.items() if k not in u_strict}
    if copied & only.keys():
        raise RedactionError("Selbstprüfung: ein Objekt, das nur eine geschwärzte Seite erreicht, wurde kopiert.")
    digests = set()
    for o in only.values():
        if isinstance(o, Stream):
            digests.update(stream_digests(o))

    kept = set()  # eager: the source is closed before verify runs
    if digests:
        for o in u_strict.values():
            if isinstance(o, Stream):
                kept.update(stream_digests(o))
    return Forbidden(digests, lambda: kept)
