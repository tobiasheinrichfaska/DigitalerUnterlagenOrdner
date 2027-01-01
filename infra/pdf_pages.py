# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Copy pages from a pypdf reader into a pypdf writer without following their links.

``PdfWriter.add_page`` clones a page with everything it refers to. A link annotation refers to
its target page, so a document whose pages link to each other is cloned recursively: past
roughly 150 pages Python's recursion limit aborts the copy, and a selection of pages drags the
linked pages along unseen. Here the bare pages are copied first; the annotations follow, when
every page they may lead to already has its copy.

:func:`open_reader` prepares a whole document for that: links by name or page number become links
to the page itself (the copy has no table of names and other page numbers), and a page tree pypdf reads differently is written anew.
:func:`resolve_links` does the first part for the callers that copy with pikepdf.
"""
import codecs
import io
import re

import pikepdf
from pypdf import PdfReader
from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject, NameObject

from infra.log_config import logger

# pypdf reads a name that is no UTF-8 as Chinese or Latin-1 and writes it back as UTF-8, and a "#1" as
# a control character: the contents of the page then name a picture, font or layer its list no longer
# knows, and it is gone (a layer switched off appears). Here a name keeps its bytes; a "#" that starts
# no code is held as a zero and written as it was, as qpdf does (audit round 86).
_ESCAPE = re.compile(rb"#([0-9A-Fa-f]{2})?")
_KEEP_BYTES = "pdf-name"


def _name_codec(name):
    if name.replace("_", "-") != _KEEP_BYTES:
        return None
    return codecs.CodecInfo(lambda text, _="": text.encode("utf-8", "surrogateescape"),
                            lambda data, _="": (bytes(data).decode("utf-8", "surrogateescape"), len(data)), name=_KEEP_BYTES)


def written_name(name) -> bytes:
    """``name`` as pikepdf and pypdf give it here, as it stands in a file."""
    return b"/" + b"".join(bytes([c]) if 33 <= c <= 126 and c not in b"#()<>[]{}/%" else b"#%02X" % c if c else b"#"
                           for c in name[1:].encode("utf-8", "surrogateescape"))


codecs.register(_name_codec)
NameObject.CHARSETS = (_KEEP_BYTES,)
NameObject.unnumber = staticmethod(lambda raw: _ESCAPE.sub(lambda code: bytes([int(code[1], 16)]) if code[1] else b"\0", raw))
NameObject.renumber = written_name

# Left out at the first level of the page: its annotations (added below), article threads and
# the page's open/close actions, which may lead to other pages as well.
_LATER = (1, "/B", 1, "/Annots", 1, "/AA")


def _destination_table(pdf) -> dict:
    """name (raw bytes) -> destination array, from the name tree and the old /Dests dictionary."""
    table = {}

    def add(key, value):
        if isinstance(value, pikepdf.Dictionary):
            value = value.get("/D")
        if isinstance(value, pikepdf.Array) and len(value):
            table.setdefault(key, value)

    names = pdf.Root.get("/Names")
    todo = [names.get("/Dests")] if isinstance(names, pikepdf.Dictionary) else []
    seen = set()  # against cycles; a direct object cannot be part of one
    while todo:
        node = todo.pop()
        if not isinstance(node, pikepdf.Dictionary) or (node.is_indirect and node.objgen in seen):
            continue
        seen.add(node.objgen)
        entries, kids = node.get("/Names"), node.get("/Kids")
        if isinstance(entries, pikepdf.Array):
            entries = list(entries)
            for key, value in zip(entries[::2], entries[1::2]):
                if isinstance(key, pikepdf.String):
                    add(bytes(key), value)
        if isinstance(kids, pikepdf.Array):
            todo.extend(kids)
    old = pdf.Root.get("/Dests")
    if isinstance(old, pikepdf.Dictionary):
        for key in old.keys():
            add(key[1:].encode("utf-8", "surrogateescape"), old[key])
    return table


def name_bytes(name) -> bytes:
    """What a pikepdf name consists of, without its slash; ``str()`` refuses one that is no UTF-8 (audit round 87)."""
    return NameObject.unnumber(name.unparse()[1:])


def _named(dest):
    if isinstance(dest, pikepdf.String):
        return bytes(dest)
    return name_bytes(dest) if isinstance(dest, pikepdf.Name) else None


def resolve_links(pdf) -> bool:
    """Replace the names and page numbers internal links of ``pdf`` use by the pages meant."""
    table, changed = None, False
    pages = [page.obj for page in pdf.pages]
    for page in pages:
        try:
            for link in page.get("/Annots") or ():
                if not isinstance(link, pikepdf.Dictionary) or link.get("/Subtype") != "/Link":
                    continue
                holder, key = link, "/Dest"
                action = link.get("/A")
                if "/Dest" not in link and isinstance(action, pikepdf.Dictionary) and action.get("/S") == "/GoTo":
                    holder, key = action, "/D"
                dest = holder.get(key)
                name = _named(dest)
                if name is not None:
                    if table is None:
                        table = _destination_table(pdf)
                    dest = table.get(name)
                if not isinstance(dest, pikepdf.Array) or not len(dest):
                    continue
                target, *position = list(dest)
                if isinstance(target, int) and 0 <= target < len(pages):
                    target = pages[target]
                elif name is None:
                    continue  # leads to the page itself already
                holder[key] = pikepdf.Array([target, *position])
                changed = True
        except Exception as e:  # the links of one page must not cost the document
            logger.warning("Links einer Seite nicht aufgelöst: %s", type(e).__name__)
    return changed


def _same_pages(reader, pdf) -> bool:
    """Whether pypdf sees the pages everything else (page counts, preview) goes by."""
    try:
        return (len(reader.pages) == len(pdf.pages)
                and all(page.get("/Type") == "/Page" for page in reader.pages))
    except Exception:
        return False


def _reader_as_is(data, pdf):
    """The reader of the unchanged bytes, or None when pypdf sees other pages (or cannot read them)."""
    try:
        reader = PdfReader(io.BytesIO(data))
    except Exception:
        return None
    return reader if _same_pages(reader, pdf) else None


def open_reader(data: bytes, rewrite: bool = False) -> PdfReader:
    """A pypdf reader for copying every page of ``data``; ``rewrite`` = always from bytes written anew."""
    try:
        with pikepdf.open(io.BytesIO(data), suppress_warnings=True) as pdf:
            changed = resolve_links(pdf)
            if not changed and not rewrite:
                reader = _reader_as_is(data, pdf)
                if reader is not None:
                    return reader
                logger.warning("Seitenbaum ungewöhnlich – vor dem Kopieren neu geschrieben")
            buf = io.BytesIO()
            pdf.save(buf)  # reading .pages has put the page tree right
        data = buf.getvalue()
    except Exception as e:  # unreadable for pikepdf: the page count comes from pypdf as well then
        logger.warning("Vorbereitung zum Seitenkopieren nicht möglich: %s", type(e).__name__)
    return PdfReader(io.BytesIO(data))


class _Targets:
    """Finds the copy of the page an internal link of ``reader`` leads to."""

    def __init__(self, reader, copies):
        self.reader, self.copies, self._named = reader, copies, None

    def array(self, dest):
        """The destination array of ``dest``; a name is looked up in the document, because the
        copy has no table of names (and two documents may use the same ones)."""
        dest = dest.get_object() if dest is not None else None
        if isinstance(dest, (str, bytes)):
            if self._named is None:
                self._named = self.reader.named_destinations
            found = self._named.get(dest)
            dest = found.dest_array if found is not None else None
        return dest if isinstance(dest, ArrayObject) and dest else None

    def page(self, page):
        """The reference to the copy, or None when that page is not copied."""
        if isinstance(page, int):  # a page number instead of a reference
            if not 0 <= page < len(self.reader.pages):
                return None
            page = self.reader.pages[page].indirect_reference
        if not isinstance(page, IndirectObject):
            return None
        return self.copies.get((page.idnum, page.generation))


def _reference(writer, copy):
    # an annotation written into the page itself (fpdf2 does so) has no reference of its own
    return getattr(copy, "indirect_reference", None) or writer._add_object(copy)


def _copy_annotation(writer, ref, targets):
    """The copy of one annotation as a reference, or None for a link to a page left out."""
    annotation = ref.get_object()
    if not isinstance(annotation, DictionaryObject):
        return None
    action, dest = None, None
    if annotation.get("/Subtype") == "/Link":
        dest = targets.array(annotation.get("/Dest"))
        if dest is None and "/A" in annotation:
            action = annotation["/A"].get_object()
            if isinstance(action, DictionaryObject) and action.get("/S") == "/GoTo":
                dest = targets.array(action.get("/D"))
    if dest is None:
        return _reference(writer, annotation.clone(writer))
    page, *position = list.__iter__(dest)  # the references, not what they point to
    page = targets.page(page)
    if page is None:
        return None
    target = ArrayObject([page, *[item.clone(writer) for item in position]])
    # each name is left out at the first level only: /D also is a dash pattern and an appearance
    if action is None:
        copy = annotation.clone(writer, ignore_fields=(1, "/Dest", 1, "/PA"))
        copy[NameObject("/Dest")] = target
    else:
        copy = annotation.clone(writer, ignore_fields=(1, "/A", 1, "/PA"))
        # the structure destination (/SD) of a tagged PDF would lead to the whole document
        new_action = action.clone(writer, ignore_fields=(1, "/D", 1, "/SD"))
        new_action[NameObject("/D")] = target
        copy[NameObject("/A")] = getattr(new_action, "indirect_reference", None) or new_action
    return _reference(writer, copy)


def copy_pages(writer, reader, indices=None) -> None:
    """Append the pages ``indices`` (default: all) of ``reader`` to ``writer``. Links between
    copied pages keep working; a link to a page that is not copied is left out."""
    if indices is None:
        indices = range(len(reader.pages))
    copied, copies = [], {}
    for i in indices:
        page = reader.pages[i]
        copy = writer.add_page(page, _LATER)
        copied.append((page, copy))
        ref = page.indirect_reference
        if ref is not None:
            copies[(ref.idnum, ref.generation)] = copy.indirect_reference
    targets = _Targets(reader, copies)
    for page, copy in copied:
        try:
            annotations = page.get("/Annots")
            annotations = annotations.get_object() if annotations is not None else None
        except Exception as e:  # a broken list must not cost the page
            logger.warning("Anmerkungen einer Seite nicht lesbar: %s", type(e).__name__)
            continue
        if not isinstance(annotations, ArrayObject):
            continue
        kept = ArrayObject()
        for ref in annotations:
            try:
                new = _copy_annotation(writer, ref, targets)
            except Exception as e:  # unusual structure: take it over as it is
                logger.warning("Anmerkung unverändert übernommen: %s", type(e).__name__)
                try:
                    new = _reference(writer, ref.get_object().clone(writer))
                except Exception as e2:  # one broken annotation must not cost the page
                    logger.warning("Anmerkung nicht übernommen: %s", type(e2).__name__)
                    continue
            if new is not None:
                kept.append(new)
        if kept:
            copy[NameObject("/Annots")] = kept


def append_document(writer, data) -> PdfReader:
    """Append every page of ``data``; returns the reader used. pypdf reads an object only when it
    copies it and stops at damage every viewer copes with (a missing ``endstream``): then the file
    is written anew by pikepdf and copied once more. A failed copy leaves nothing in ``writer``."""
    pages, objects = len(writer.pages), len(writer._objects)
    for rewrite in (False, True):
        reader = open_reader(data, rewrite)
        try:
            copy_pages(writer, reader)
            return reader
        except Exception as e:
            while len(writer.pages) > pages:
                del writer.pages[len(writer.pages) - 1]
            del writer._objects[objects:]
            writer._id_translated.pop(id(reader), None)
            if rewrite:
                raise
            logger.warning("Seiten nicht kopierbar – Datei neu geschrieben: %s", type(e).__name__)


def _slots(root, read, pages: int, expected: int):
    """Walk a page tree. ``read(node)`` answers (identity, kids) for a branch, "page" or None (damaged)."""
    slots, found, ancestors = [], 0, []
    stack = [(root, 0)]
    while stack:
        node, depth = stack.pop()
        del ancestors[depth:]
        kind = read(node)
        if kind == "page":
            slots.append(found)
            found += 1
        elif kind is None:
            slots.append(None)
        else:
            identity, kids = kind
            if identity in ancestors or len(slots) + len(stack) > 2 * expected + 1000:
                return None
            ancestors.append(identity)
            stack.extend((kid, depth + 1) for kid in reversed(kids))
    if found != pages:
        return None
    if slots.count(None) == 1:  # one damaged spot: a whole branch there may have held several pages
        at = slots.index(None)
        slots[at:at + 1] = [None] * (expected - found)
    return slots if len(slots) == expected else None


def page_slots(reader, expected: int):
    """The page numbers of ``reader`` in the order of the page tree, with None for every entry that holds
    no page any more: pypdf leaves those out, and all later pages move up. Answers None unless exactly
    ``expected`` places are found or only one spot is damaged; where pages are missing then cannot be told."""
    def read(node):
        node = node.get_object() if node is not None else None
        if not node or not isinstance(node, DictionaryObject):  # pypdf passes over an empty one as well
            return None
        kind = node["/Type"] if "/Type" in node else "/Pages" if "/Kids" in node else "/Page"
        if kind != "/Pages":
            return "page" if kind == "/Page" else None
        kids = node.get("/Kids")
        kids = kids.get_object() if kids is not None else None
        return (id(node), list(list.__iter__(kids))) if isinstance(kids, ArrayObject) else None
    return _slots(reader.root_object.get("/Pages"), read, len(reader.pages), expected)


def repaired_slots(data: bytes, pages: int, expected: int):
    """:func:`page_slots` for the ``pages`` pages pikepdf keeps when it writes the damaged ``data`` anew:
    the new file no longer shows where one is missing."""
    def read(node):
        if not isinstance(node, pikepdf.Dictionary):
            return None
        if "/Kids" not in node:
            return "page"
        return (node.objgen, list(node.Kids)) if isinstance(node.Kids, pikepdf.Array) else None
    try:
        with pikepdf.open(io.BytesIO(data), suppress_warnings=True, inherit_page_attributes=False) as pdf:
            return _slots(pdf.Root.get("/Pages"), read, pages, expected)
    except Exception as e:
        logger.warning("Plätze der Seiten nicht feststellbar: %s", type(e).__name__)
        return None


def missing_pages(pdf) -> int:
    """Entries of the page tree that hold no page any more. Open with
    ``inherit_page_attributes=False`` and ask before ``pdf.pages``: both drop them silently."""
    lost, seen, todo = 0, set(), [pdf.Root.get("/Pages")]
    while todo:
        node = todo.pop()
        if not isinstance(node, pikepdf.Dictionary):
            lost += 1
            continue
        if node.is_indirect:
            if node.objgen in seen:
                continue
            seen.add(node.objgen)
        kids = node.get("/Kids")
        if isinstance(kids, pikepdf.Array):
            todo.extend(kids)
    return lost


def _seen_from(page, key):
    """An inherited value as pdfium finds it: up the /Parent entries."""
    for _ in range(64):
        if not isinstance(page, pikepdf.Dictionary):
            return None
        if key in page:
            return page[key]
        page = page.get("/Parent")
    return None


def _stray_pages(pdf):
    """(page, the node listing it, size/crop/rotation as pdfium finds them) where those differ from the page list."""
    keys, seen, todo = ("/MediaBox", "/CropBox", "/Rotate"), set(), [(pdf.Root.get("/Pages"), None, {})]
    while todo:
        node, lister, above = todo.pop()
        if not isinstance(node, pikepdf.Dictionary) or (node.is_indirect and node.objgen in seen):
            continue
        seen.add(node.objgen)
        values = {**above, **{key: node[key] for key in keys if key in node}}
        kids = node.get("/Kids")
        if isinstance(kids, pikepdf.Array):
            todo.extend((kid, node, values) for kid in kids)
            continue
        found = {key: _seen_from(node, key) for key in keys}
        if any(repr(values.get(key)) != repr(found[key]) for key in keys):
            yield node, lister, found


def strays(pdf) -> bool:
    """Whether a page names another parent than the one listing it and takes another size or rotation
    from there: the preview shows that, a page copy goes by the list (audit round 84). Open and ask
    as for :func:`missing_pages`."""
    return any(True for _ in _stray_pages(pdf))


def settle_strays(pdf) -> None:
    """Every page names the parent listing it and keeps the size and rotation the preview showed
    (audit round 85). Open as for :func:`strays`."""
    for page, lister, found in list(_stray_pages(pdf)):
        # what pdfium takes where it finds nothing; left out, the page would inherit from the list again
        box = found["/MediaBox"] or pikepdf.Array([0, 0, 612, 792])
        neutral = {"/MediaBox": box, "/CropBox": box, "/Rotate": 0}
        for key, value in found.items():
            page[key] = neutral[key] if value is None else value
        if lister is not None:
            page["/Parent"] = lister


def dropped_pages(warnings) -> int:
    """Pages qpdf dropped from the tree itself. With a broken cross-reference table it does so while
    opening, and ``missing_pages`` then sees a tidy tree; only its warnings still tell."""
    return sum("Pages tree includes non-dictionary object" in str(w) or "ignoring page" in str(w)
               for w in warnings)
