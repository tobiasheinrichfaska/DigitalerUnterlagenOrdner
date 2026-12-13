# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Copy PDF pages without losing form fields.

A page copy takes the widgets along but never the catalog ``/AcroForm``; without it viewers
(pdfium, i.e. the preview and Chrome/Edge) show the fields empty and rasterising compression
burns the blanks in. Every page-copying path asks :func:`has_form` and, for a document with a
form, builds its pages with :func:`concat_pages`. Nothing is flattened. Documents without a
form keep the code path they always had.

Across sources, a top-level field name already used by an earlier source gets a ``_n`` suffix
(equal names are ONE field to a viewer, so values would bleed), and a ``/DR`` resource name
that means something else in a later source is renamed together with the ``/DA`` using it.
"""
import io
import re

import pikepdf
from pikepdf import Array, Dictionary, Name, String

_MAX_DEPTH = 64  # bound against cyclic /Parent and /Kids chains
_NAME_END = r"(?![^\s/\[\]()<>{}%])"


def has_form(data) -> bool:
    """Whether the catalog carries an ``/AcroForm``. Unreadable input counts as "no form"."""
    if not data:
        return False
    try:
        with pikepdf.open(io.BytesIO(data), suppress_warnings=True) as pdf:
            return "/AcroForm" in pdf.Root
    except Exception:
        return False


def any_form(datas) -> bool:
    return any(has_form(d) for d in datas)


def _passes_through(pdf) -> bool:
    """A lone, complete source may be returned byte for byte unless it carries something a
    page copy would have removed (encryption, document-level actions, an embedded tree)."""
    root = pdf.Root
    names = root.get("/Names")
    return not (pdf.is_encrypted or "/OpenAction" in root or "/AA" in root
                or (names is not None and "/JavaScript" in names)
                or "/JSONStructure" in pdf.docinfo)


def _indirect_widgets(pdf, page):
    """The page's widget annotations, direct dictionaries made indirect in place."""
    annots = page.obj.get("/Annots")
    widgets = []
    for i in range(len(annots) if annots is not None else 0):
        a = annots[i]
        if not isinstance(a, Dictionary) or a.get("/Subtype") != Name.Widget:
            continue
        if not a.is_indirect:
            annots[i] = a = pdf.make_indirect(a)
        widgets.append(a)
    return widgets


def _top_field(widget):
    node = widget
    for _ in range(_MAX_DEPTH):
        parent = node.get("/Parent")
        if parent is None:
            break
        node = parent
    return node


def _prune(node, kept_widgets, depth=0) -> bool:
    """Drop sub-fields without a widget on a kept page, so a page selection does not carry the
    values of fields it does not show. The widgets of one field stay together (radio groups
    index their options by position). Returns whether ``node`` is still needed."""
    kids = node.get("/Kids")
    if kids is None or depth >= _MAX_DEPTH:
        return node.objgen in kept_widgets
    fields = [k for k in kids if "/T" in k and _prune(k, kept_widgets, depth + 1)]
    widgets = [k for k in kids if "/T" not in k]
    if not any(w.objgen in kept_widgets for w in widgets):
        widgets = []
    node["/Kids"] = Array(fields + widgets)
    return bool(fields or widgets)


def _field_tree(top):
    """``top`` and every dictionary below it, each once."""
    stack, seen = [top], set()
    while stack:
        node = stack.pop()
        if node.is_indirect:
            if node.objgen in seen:
                continue
            seen.add(node.objgen)
        yield node
        stack.extend(node.get("/Kids", []))


def _foreign(dst, src, obj):
    """``obj`` of ``src`` as an object of ``dst`` (scalars are returned unchanged)."""
    if not isinstance(obj, (Dictionary, Array, pikepdf.Stream)):
        return obj
    if not obj.is_indirect:
        obj = src.make_indirect(obj)
    return dst.copy_foreign(obj)


def _same_resource(a, b) -> bool:
    """Two non-embedded fonts that mean the same thing (the usual /Helv, /ZaDb)."""
    try:
        if "/FontDescriptor" in a or "/FontDescriptor" in b:
            return False
        return all(repr(a.get(k)) == repr(b.get(k)) for k in ("/Subtype", "/BaseFont", "/Encoding"))
    except Exception:
        return False


class _Form:
    """The /AcroForm being assembled for the destination."""

    def __init__(self, dst):
        self.dst = dst
        self.fields = []
        self.resources = Dictionary()
        self.defaults = {}
        self.need_appearances = False
        self.claimed = set()  # top-level field names of earlier sources

    def _merge_resources(self, src, source_dr) -> dict:
        renames = {}
        for category in list(source_dr.keys()):
            entries = source_dr[category]
            if not isinstance(entries, Dictionary):
                continue
            target = self.resources.get(category)
            if target is None:
                self.resources[category] = target = Dictionary()
            for key in list(entries.keys()):
                value = _foreign(self.dst, src, entries[key])
                name, n = key, 2
                while name in target and not _same_resource(target[name], value):
                    name, n = f"{key}_{n}", n + 1
                if name not in target:
                    target[name] = value
                if name != key and category == "/Font":
                    renames[key] = name
        return renames

    def add(self, src, tops):
        source = src.Root.get("/AcroForm")
        if source is None:
            return
        source_dr = source.get("/DR")
        renames = self._merge_resources(src, source_dr) if source_dr is not None else {}

        def renamed(da):
            text = str(da)
            for old, new in renames.items():
                text = re.sub(re.escape(old) + _NAME_END, lambda _m, new=new: new, text)
            return String(text)

        defaults = {}
        if "/DA" in source:
            defaults["/DA"] = renamed(source["/DA"])
        if "/Q" in source:
            defaults["/Q"] = source["/Q"]
        for key, value in defaults.items():
            self.defaults.setdefault(key, value)
        if bool(source.get("/NeedAppearances", False)):
            self.need_appearances = True
        own = set()
        for top in tops:
            if renames:
                for node in _field_tree(top):
                    if "/DA" in node:
                        node["/DA"] = renamed(node["/DA"])
            for key, value in defaults.items():  # the source's defaults travel with its fields
                if key not in top:
                    top[key] = value
            if "/T" in top:
                title = str(top["/T"])
                if title in self.claimed:
                    n = 2
                    while f"{title}_{n}" in self.claimed or f"{title}_{n}" in own:
                        n += 1
                    title = f"{title}_{n}"
                    top["/T"] = String(title)
                own.add(title)
            self.fields.append(top)
        self.claimed |= own

    def attach(self):
        if not self.fields:
            return
        form = Dictionary(Fields=Array(self.fields))
        if len(self.resources.keys()):
            form["/DR"] = self.resources
        for key, value in self.defaults.items():
            form[key] = value
        if self.need_appearances:
            form["/NeedAppearances"] = True
        self.dst.Root.AcroForm = self.dst.make_indirect(form)


def _append(dst, form, src, indices):
    total = len(src.pages)
    indices = list(range(total)) if indices is None else list(indices)
    widgets = [_indirect_widgets(src, p) for p in src.pages]
    if len(set(indices)) < total:
        from core.engine import _cut_page_cross_references
        _cut_page_cross_references(src, keep_field_parents=True)
        kept = {w.objgen for i in indices for w in widgets[i]}
        source = src.Root.get("/AcroForm")
        if source is not None:
            tops = {}
            for i in indices:
                for w in widgets[i]:
                    top = _top_field(w)
                    tops[top.objgen] = top
            for top in tops.values():
                _prune(top, kept)
    start = len(dst.pages)
    dst.pages.extend([src.pages[i] for i in indices])
    tops = {}
    for i in range(start, len(dst.pages)):
        for w in _indirect_widgets(dst, dst.pages[i]):
            top = _top_field(w)
            tops.setdefault(top.objgen, top)
    form.add(src, list(tops.values()))


def concat_pages(selections, *, passthrough: bool = False, on_error=None) -> bytes:
    """One PDF from ``[(pdf_bytes, page_indices or None), ...]``, forms included.

    ``passthrough`` returns a single complete source unchanged where that is equivalent.
    ``on_error(position, exception)`` skips an unreadable source instead of raising.
    Returns ``b""`` when no page was copied."""
    selections = list(selections)
    opened = []
    try:
        with pikepdf.new() as dst:
            form = _Form(dst)
            for position, (data, indices) in enumerate(selections):
                try:
                    src = pikepdf.open(io.BytesIO(data), suppress_warnings=True)
                    opened.append(src)  # stays open: stream data is read at save time
                    if passthrough and len(selections) == 1 and indices is None and _passes_through(src):
                        return data
                    _append(dst, form, src, indices)
                except Exception as exc:
                    if on_error is None:
                        raise
                    on_error(position, exc)
            if not len(dst.pages):
                return b""
            form.attach()
            buf = io.BytesIO()
            dst.save(buf, deterministic_id=True)  # equal input -> equal bytes (render cache key)
            return buf.getvalue()
    finally:
        for src in opened:
            src.close()
