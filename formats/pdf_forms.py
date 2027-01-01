# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Copy PDF pages without losing form fields and the state of layers.

A page copy takes the widgets along but never the catalog ``/AcroForm``; without it viewers
(pdfium, i.e. the preview and Chrome/Edge) show the fields empty and rasterising compression
burns the blanks in. Every page-copying path asks :func:`has_form` and, for a document with a
form, builds its pages with :func:`concat_pages` (or :func:`split_every`). Nothing is flattened. Documents without a
form keep the code path they always had.

Across sources, a top-level field name already used by an earlier source gets a ``_n`` suffix
(equal names are ONE field to a viewer, so values would bleed), and a ``/DR`` resource name
that means something else in a later source is renamed together with the ``/DA`` using it.

Layers (optional content) work the same way: the pages name them, but only the catalog's
``/OCProperties`` says which are switched off. Without it a hidden watermark or draft shows, so a
document with layers takes this path too (:func:`has_form` answers for both).
"""
import hashlib
import io
import re

import pikepdf
from pikepdf import Array, Dictionary, Name, String

from formats.own_resources import keep_own_resources
from infra.log_config import logger
from infra.pdf_pages import NameObject, resolve_links, written_name

_MAX_DEPTH = 64  # bound against cyclic /Parent and /Kids chains
_NAME = re.compile(rb"/[^\s/\[\]()<>{}%]*")  # a resource name in a /DA


def has_form(data) -> bool:
    """Whether the catalog carries something the pages need: an ``/AcroForm`` or the state of
    layers. Unreadable input counts as "no"."""
    if not data:
        return False
    try:
        with pikepdf.open(io.BytesIO(data), suppress_warnings=True) as pdf:
            return "/AcroForm" in pdf.Root or "/OCProperties" in pdf.Root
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


class _FieldTree:
    """The ``/Kids`` below one top-level field, read once; a part then only touches the nodes
    that lead to the widgets it shows (a whole-tree walk per part is quadratic)."""

    def __init__(self, pdf, top):
        self.kids = {}     # objgen -> (node, sub-fields, widgets)
        self.parents = {}  # objgen of a sub-field -> objgens of the nodes listing it
        self.owners = {}   # objgen of a widget -> objgens of the fields listing it
        stack, seen = [(top, 0)], set()
        while stack:
            node, depth = stack.pop()
            kids = node.get("/Kids")
            if node.objgen in seen or kids is None or depth >= _MAX_DEPTH:
                continue
            seen.add(node.objgen)
            fields, widgets = [], []
            for i in range(len(kids)):
                kid = kids[i]
                if "/T" not in kid:
                    widgets.append(kid)
                    self.owners.setdefault(kid.objgen, []).append(node.objgen)
                    continue
                if not kid.is_indirect:
                    kids[i] = kid = pdf.make_indirect(kid)
                fields.append(kid)
                self.parents.setdefault(kid.objgen, []).append(node.objgen)
                stack.append((kid, depth + 1))
            self.kids[node.objgen] = (node, fields, widgets)

    def needed(self, kept_widgets) -> set:
        """The kept fields and everything listing them or their widgets."""
        stack = list(kept_widgets)
        stack += [owner for w in kept_widgets for owner in self.owners.get(w, ())]
        found = set()
        while stack:
            key = stack.pop()
            if key not in found:
                found.add(key)
                stack += self.parents.get(key, ())
        return found


def _prune(entry, needed, kept_widgets):
    """Drop sub-fields without a widget on a kept page, so a page selection does not carry the
    values of fields it does not show. The widgets of one field stay together (radio groups
    index their options by position). Returns ``(node, former /Kids)``."""
    node, fields, widgets = entry
    former = node["/Kids"]
    if not any(w.objgen in kept_widgets for w in widgets):
        widgets = []
    node["/Kids"] = Array([f for f in fields if f.objgen in needed] + widgets)
    return node, former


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


def default_look(da) -> bytes:
    """The text of a ``/DA`` of pikepdf or pypdf as it stands in the file (audit round 87: as text, the
    bytes of a font name with an umlaut were other letters than in the list of the fonts)."""
    if not isinstance(da, String) and not hasattr(da, "original_bytes"):
        return b""  # no text at all
    raw = bytes(da) if isinstance(da, String) else da.original_bytes
    return str(da).encode("utf-8") if raw.startswith((b"\xfe\xff", b"\xff\xfe")) else raw


def _plain(name: bytes) -> str:
    """A name as pikepdf and pypdf give it: ``#69`` in the file is an ``i``."""
    return NameObject.unnumber(name).decode("utf-8", "surrogateescape")


def _brings_letters(font) -> bool:
    return hasattr(font, "keys") and any(key in font for key in ("/FontDescriptor", "/DescendantFonts", "/CharProcs"))


def font_needed(name: str, font, defaults) -> bool:
    """Whether a font of ``/DR`` goes along with fields whose ``/DA`` texts are ``defaults``. One that
    brings its letters along only if they name it: every entry would otherwise carry the letters of
    all entries of the document, and each save would multiply them (audit round 84). ``font`` may
    come from pikepdf or pypdf."""
    return not _brings_letters(font) or any(_plain(found) == name for text in defaults for found in _NAME.findall(text))


def _content(obj, depth=0):
    """What a font consists of, comparable across files."""
    if depth > 12:
        raise ValueError("zu tief")  # never equal
    if isinstance(obj, (Dictionary, pikepdf.Stream)):
        entries = tuple((key, _content(obj[key], depth + 1)) for key in sorted(obj.keys()) if key != "/Length")
        return entries + ((hashlib.sha256(obj.read_raw_bytes()).digest(),) if isinstance(obj, pikepdf.Stream) else ())
    if isinstance(obj, Array):
        return tuple(_content(item, depth + 1) for item in obj)
    return repr(obj)


def _same_resource(a, b) -> bool:
    """Two fonts that mean the same thing: the usual /Helv, /ZaDb, or the same letters brought along."""
    try:
        if _brings_letters(a) or _brings_letters(b):
            return _content(a) == _content(b)
        return all(repr(a.get(k)) == repr(b.get(k)) for k in ("/Subtype", "/BaseFont", "/Encoding"))
    except Exception:
        return False


def _asks_for_redraw(pdf):
    """``/NeedAppearances`` of a source with form fields (listed or only on a page); None without."""
    form = pdf.Root.get("/AcroForm")
    if isinstance(form, Dictionary) and form.get("/NeedAppearances", False):
        return True
    fields = form.get("/Fields") if isinstance(form, Dictionary) else None
    if (isinstance(fields, Array) and len(fields)) or any(a.get("/Subtype") == Name.Widget for page in pdf.pages
                     for a in page.obj.get("/Annots", []) if isinstance(a, Dictionary)):
        return False
    return None


def _keep_drawn(data, pdf):
    """Give the fields of ``pdf`` (opened from ``data``) the look the preview draws for them, so the
    source no longer needs ``/NeedAppearances``. The flag counts for a whole file: it would make
    viewers redraw the fields of every other source from their raw values, too. Returns the file the
    looks come from: to be closed only after saving."""
    import pypdfium2
    import pypdfium2.raw as pdfium_c
    from belegtool_compress import cpu, raster
    drawn = None
    try:
        with raster._pdfium_call(cpu.is_background_thread()):
            doc = pypdfium2.PdfDocument(data)
            try:
                doc.init_forms()
                for i in range(len(doc)):
                    page = doc[i]
                    bitmap = pypdfium2.PdfBitmap.new_native(8, 8, pdfium_c.FPDFBitmap_BGRA)
                    try:  # the preview's own way: pdfium writes the looks it draws into the document
                        if doc.formenv is not None:
                            pdfium_c.FPDF_FFLDraw(doc.formenv, bitmap, page, 0, 0, 8, 8, 0, pdfium_c.FPDF_ANNOT)
                    finally:
                        bitmap.close()
                        page.close()
                buf = io.BytesIO()
                doc.save(buf)
            finally:
                doc.close()
        drawn = pikepdf.open(buf, suppress_warnings=True)
        if len(drawn.pages) != len(pdf.pages):
            raise ValueError("Seitenzahl")
        for page, twin in zip(pdf.pages, drawn.pages):
            for widget, look in zip(page.obj.get("/Annots", []), twin.obj.get("/Annots", [])):
                if look.get("/Subtype") == Name.Widget and "/AP" in look:
                    widget["/AP"] = _foreign(pdf, drawn, look["/AP"])
                    states = widget["/AP"].get("/N")
                    if "/AS" not in widget and isinstance(states, Dictionary) \
                            and not isinstance(states, pikepdf.Stream):
                        widget["/AS"] = Name.Off  # one look per state: say which one was drawn
        del pdf.Root.AcroForm["/NeedAppearances"]
    except Exception as e:
        logger.warning("Formularfelder nicht vorgezeichnet: %s", type(e).__name__)
    return drawn


class _Form:
    """The /AcroForm being assembled for the destination."""

    def __init__(self, dst):
        self.dst = dst
        self.layers = _Layers(dst)
        self.fields = []
        self.resources = Dictionary()
        self.defaults = {}
        self.need_appearances = False
        self.claimed = set()  # top-level field names of earlier sources

    def _merge_resources(self, src, source_dr, defaults) -> dict:
        renames = {}
        for category in sorted(source_dr.keys()):
            entries = source_dr[category]
            if not isinstance(entries, Dictionary):
                continue
            target = self.resources.get(category)
            if target is None:
                self.resources[category] = target = Dictionary()
            for key in sorted(entries.keys()):
                if category == "/Font" and not font_needed(key, entries[key], defaults):
                    continue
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
        nodes = [node for top in tops for node in _field_tree(top) if "/DA" in node]
        texts = [default_look(node["/DA"]) for node in (source, *nodes) if "/DA" in node]
        renames = self._merge_resources(src, source_dr, texts) if source_dr is not None else {}

        def renamed(da):  # each name once: the new name of one font may be the old one of another
            return String(_NAME.sub(
                lambda m: written_name(renames[_plain(m[0])]) if _plain(m[0]) in renames else m[0], default_look(da)))

        defaults = {}
        if "/DA" in source:
            defaults["/DA"] = renamed(source["/DA"])
        if "/Q" in source:
            defaults["/Q"] = source["/Q"]
        for key, value in defaults.items():
            self.defaults.setdefault(key, value)
        if bool(source.get("/NeedAppearances", False)):
            self.need_appearances = True
        own = {str(top["/T"]) for top in tops if "/T" in top}  # also the names still to come
        for node in nodes if renames else ():
            node["/DA"] = renamed(node["/DA"])
        for top in tops:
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
        self.layers.attach()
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


def _identity(layer):
    """Which object it is: two layers may have the same content (pikepdf's ``==`` compares that)."""
    return getattr(layer, "objgen", None) or getattr(layer, "idnum", None)


def layer_state(properties):
    """``(all, hidden, automatic)`` of an ``/OCProperties`` read with pikepdf or pypdf: the layers,
    those switched off, and ``(event, category, layers)`` of the usage rules (print/view)."""
    layers = list(properties.get("/OCGs") or [])
    config = properties.get("/D") or {}
    if config.get("/BaseState") == "/OFF":
        shown = {_identity(o) for o in config.get("/ON") or []}
        hidden = [o for o in layers if _identity(o) not in shown]
    else:
        hidden = list(config.get("/OFF") or [])
    automatic = [(a.get("/Event"), a.get("/Category"), list(a.get("/OCGs") or []))
                 for a in config.get("/AS") or []]
    return layers, hidden, automatic


class _Layers:
    """The /OCProperties being assembled: only layers the copied pages use, each in the state its
    own source gave it."""

    def __init__(self, dst):
        self.dst = dst
        self.sources = []

    def add(self, src):
        if "/OCProperties" in src.Root:
            self.sources.append(src)

    def attach(self):
        if not self.sources:
            return
        used = {o.objgen for o in self.dst.objects
                if isinstance(o, Dictionary) and o.get("/Type") == Name.OCG}
        every, off, rules = [], [], []

        def copied(src, layers):
            return [c for c in (_foreign(self.dst, src, o) for o in layers
                                if isinstance(o, Dictionary)) if c.objgen in used]

        for src in self.sources:
            try:
                layers, hidden, automatic = layer_state(src.Root.OCProperties)
                every += copied(src, layers)
                off += copied(src, hidden)
                rules += [Dictionary(Event=Name(str(event)), Category=Array([Name(str(c)) for c in category]),
                                     OCGs=Array(copied(src, own)))
                          for event, category, own in automatic if event is not None and category is not None]
            except Exception as e:  # never lose the pages over it
                logger.warning("Ebenen nicht übernommen: %s", type(e).__name__)
        if every:
            state = Dictionary(OFF=Array(off), Order=Array(every))
            if rules:
                state["/AS"] = Array(rules)
            self.dst.Root.OCProperties = self.dst.make_indirect(Dictionary(OCGs=Array(every), D=state))


class _Source:
    """One opened source, analysed once however many parts are cut out of it."""

    def __init__(self, pdf):
        self.pdf = pdf
        self.total = len(pdf.pages)
        resolve_links(pdf)
        self.widgets = [_indirect_widgets(pdf, p) for p in pdf.pages]
        self._cut = False
        self._trees = {}

    def narrow(self, indices) -> list:
        """Prepare the source for copying only ``indices``; returns the ``/Kids`` to put back."""
        if not self._cut:
            from core.engine import _cut_page_cross_references
            _cut_page_cross_references(self.pdf, keep_field_parents=True)
            keep_own_resources(self.pdf)
            self._cut = True
        source = self.pdf.Root.get("/AcroForm")
        if source is None:
            return []
        tops = {}
        for i in indices:
            for w in self.widgets[i]:
                top = _top_field(w)
                _, kept, chain = tops.setdefault(top.objgen, (top, set(), set()))
                kept.add(w.objgen)
                node = w
                for _ in range(_MAX_DEPTH):  # a /Parent the /Kids do not list is copied too
                    node = node.get("/Parent")
                    if node is None:
                        break
                    chain.add(node.objgen)
        former = []
        for key, (top, kept, chain) in tops.items():
            tree = self._trees.get(key)
            if tree is None:
                tree = _FieldTree(self.pdf, top)
                if top.is_indirect:  # direct dictionaries share the key (0, 0)
                    self._trees[key] = tree
            needed = tree.needed(kept)
            for node_key in needed | chain | {key}:
                if node_key in tree.kids:
                    former.append(_prune(tree.kids[node_key], needed, kept))
        return former


def _append(dst, form, source, indices) -> list:
    """Copy pages of ``source`` into ``dst``; returns the ``/Kids`` to restore after saving."""
    src = source.pdf
    indices = list(range(source.total)) if indices is None else list(indices)
    former = source.narrow(indices) if len(set(indices)) < source.total else []
    start = len(dst.pages)
    dst.pages.extend([src.pages[i] for i in indices])
    tops = {}
    for i in range(start, len(dst.pages)):
        for w in _indirect_widgets(dst, dst.pages[i]):
            top = _top_field(w)
            tops.setdefault(top.objgen, top)
    form.add(src, list(tops.values()))
    form.layers.add(src)
    return former


def _save(dst, form) -> bytes:
    form.attach()
    buf = io.BytesIO()
    dst.save(buf, deterministic_id=True)  # equal input -> equal bytes (render cache key)
    return buf.getvalue()


class Splitter:
    """One source, opened and analysed once however many parts are cut out of it."""

    def __init__(self, data):
        self._data = data
        self._source = None
        self.total = self._open().total

    def _open(self) -> _Source:
        if self._source is None:
            pdf = pikepdf.open(io.BytesIO(self._data), suppress_warnings=True)
            try:
                self._source = _Source(pdf)
            except BaseException:
                pdf.close()
                raise
        return self._source

    def cut(self, indices) -> bytes:
        """One part with the pages ``indices``, forms included."""
        source = self._open()
        try:
            with pikepdf.new() as dst:
                form = _Form(dst)
                former = _append(dst, form, source, indices)
                part = _save(dst, form)
        except BaseException:
            self.close()  # possibly left half narrowed: read it afresh next time
            raise
        for node, kids in former:  # the next part may show what this one dropped
            node["/Kids"] = kids
        return part

    def close(self):
        if self._source is not None:
            self._source.pdf.close()
            self._source = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def split_every(data, size: int) -> list:
    """``[(pdf_bytes, page_count), ...]``: ``size`` pages per part, forms included, from one
    parse of ``data``."""
    out = []
    with Splitter(data) as source:
        for start in range(0, source.total, size):
            indices = range(start, min(start + size, source.total))
            out.append((source.cut(indices), len(indices)))
    return out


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
            sources = []
            for position, (data, indices) in enumerate(selections):
                try:
                    src = pikepdf.open(io.BytesIO(data), suppress_warnings=True)
                    opened.append(src)  # stays open: stream data is read at save time
                    sources.append((position, src))
                    if passthrough and len(selections) == 1 and indices is None and _passes_through(src):
                        return data
                except Exception as exc:
                    if on_error is None:
                        raise
                    on_error(position, exc)
            redraw = {position: _asks_for_redraw(src) for position, src in sources}
            mixed = False in redraw.values()
            for position, src in sources:
                try:
                    data, indices = selections[position]
                    if mixed and redraw[position]:
                        drawn = _keep_drawn(data, src)
                        if drawn is not None:
                            opened.append(drawn)
                    _append(dst, form, _Source(src), indices)
                except Exception as exc:
                    if on_error is None:
                        raise
                    on_error(position, exc)
            if not len(dst.pages):
                return b""
            return _save(dst, form)
    finally:
        for src in opened:
            src.close()
