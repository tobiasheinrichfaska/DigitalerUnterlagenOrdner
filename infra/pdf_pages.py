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


def _link_target(annotation):
    """``(holder key, destination array)`` of an internal link, else ``(None, None)``."""
    if annotation.get("/Subtype") != "/Link":
        return None, None
    dest = annotation.get("/Dest")
    key = "/Dest"
    if dest is None:
        action = annotation.get("/A")
        action = action.get_object() if action is not None else None
        if not isinstance(action, DictionaryObject) or action.get("/S") != "/GoTo":
            return None, None
        dest, key = action.get("/D"), "/A"
    dest = dest.get_object() if dest is not None else None
    return (key, dest) if isinstance(dest, ArrayObject) and dest else (None, None)


def _reference(writer, copy):
    # an annotation written into the page itself (fpdf2 does so) has no reference of its own
    return getattr(copy, "indirect_reference", None) or writer._add_object(copy)


def _copy_annotation(writer, ref, copies):
    """The copy of one annotation as a reference, or None for a link to a page left out."""
    annotation = ref.get_object()
    if not isinstance(annotation, DictionaryObject):
        return None
    key, dest = _link_target(annotation)
    if key is None:
        copy = annotation.clone(writer)
    else:
        page, *position = list.__iter__(dest)  # the references, not what they point to
        if isinstance(page, IndirectObject):
            page = copies.get((page.idnum, page.generation))
            if page is None:
                return None
        # the structure destination (/SD) of a tagged PDF would lead to the whole document
        copy = annotation.clone(writer, ignore_fields=("/Dest", "/D", "/SD", "/PA"))
        target = ArrayObject([page, *[item.clone(writer) for item in position]])
        holder = copy if key == "/Dest" else copy["/A"].get_object()
        holder[NameObject("/Dest" if key == "/Dest" else "/D")] = target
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
    for page, copy in copied:
        annotations = page.get("/Annots")
        annotations = annotations.get_object() if annotations is not None else None
        if not isinstance(annotations, ArrayObject):
            continue
        kept = ArrayObject()
        for ref in annotations:
            try:
                new = _copy_annotation(writer, ref, copies)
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
