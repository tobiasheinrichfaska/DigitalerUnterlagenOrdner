# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Copy pages from a pypdf reader into a pypdf writer without following their links.

``PdfWriter.add_page`` clones a page with everything it refers to. A link annotation refers to
its target page, so a document whose pages link to each other is cloned recursively: past
roughly 150 pages Python's recursion limit aborts the copy, and a selection of pages drags the
linked pages along unseen. Here the bare pages are copied first; the annotations follow, when
every page they may lead to already has its copy.
"""
from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject, NameObject

from infra.log_config import logger

# Left out at the first level of the page: its annotations (added below), article threads and
# the page's open/close actions, which may lead to other pages as well.
_LATER = (1, "/B", 1, "/Annots", 1, "/AA")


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
        annotations = page.get("/Annots")
        annotations = annotations.get_object() if annotations is not None else None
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
