# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Leave every page only the fonts, pictures, patterns and states it draws with (audit rounds 84, 85).

Some programs write ONE list of resources for the whole file. A page cut out of such a file takes the
list along, and with it, unseen, the pictures of all other pages: a single receipt would be passed on
with the scans of the others, and a page blackened afterwards would live on in its neighbours.

An entry stays if its name stands anywhere in what the page draws: its contents, the looks of its fields
and notes, and the forms, patterns, masks and letters those name in turn. They may have a list of their
own, which is cut down the same way. Whatever has none is looked up in every list around it."""
import copy
import io
import re

import pikepdf
from pikepdf import Array, Dictionary, Name, Stream

from formats.redact_budget import fits
from infra.log_config import logger

_MAX_CONTENT = 32 * 1024 * 1024  # unpacked; reading more than that costs more than it saves
_MAX_STEPS = 50_000  # per page: lists that name each other in circles
_NAME = re.compile(rb"/([^\x00\t\n\x0c\r \[\]()<>{}/%]+)")
_ESCAPED = re.compile(rb"#([0-9A-Fa-f]{2})")
_CATEGORIES = ("/Font", "/XObject", "/Pattern", "/ExtGState")


def _names(content: bytes) -> set:
    """Every name in ``content``, also in texts and comments, spelled as pikepdf spells the keys of a list."""
    return {"/" + _ESCAPED.sub(lambda code: bytes([int(code[1], 16)]), name).decode("utf-8", "surrogateescape")
            for name in set(_NAME.findall(content))}


class _List:
    """The resource list of one owner (a page, form, pattern or font) and the entries found in use."""

    def __init__(self, owner):
        resources = owner.get("/Resources")
        resources = resources if isinstance(resources, Dictionary) else Dictionary()
        self.owner, self.used, self.whole = owner, set(), False
        self.entries = {c: resources[c] for c in _CATEGORIES if isinstance(resources.get(c), Dictionary)}

    def cut(self) -> int:
        """Drop what is not in use. The list may belong to others as well: this owner gets a new one."""
        unused = {c: [k for k in entries.keys() if (c, k) not in self.used] for c, entries in self.entries.items()}
        if self.whole or not any(unused.values()):
            return 0
        resources = copy.copy(self.owner["/Resources"])
        for category, keys in unused.items():
            own = copy.copy(self.entries[category])
            for key in keys:
                del own[key]
            resources[category] = own
        self.owner["/Resources"] = resources
        return sum(map(len, unused.values()))


def _looks(page):
    """The appearance streams of the page's annotations."""
    for annotation in page.get("/Annots") or ():
        look = annotation.get("/AP") if isinstance(annotation, Dictionary) else None
        for each in [look[key] for key in look.keys()] if isinstance(look, Dictionary) else ():
            if isinstance(each, Stream):
                yield each
            elif isinstance(each, Dictionary):
                yield from (each[key] for key in each.keys() if isinstance(each[key], Stream))


def _drawn(entry):
    """What an entry of a list draws itself: (the owner of its list, its contents), or None."""
    if isinstance(entry, Stream):  # a form or a tiling pattern
        return None if entry.get("/Subtype") == Name.Image else (entry, [entry])
    if not isinstance(entry, Dictionary):
        return None
    if entry.get("/Subtype") == Name.Type3:
        letters = entry.get("/CharProcs")
        return entry, [letters[key] for key in letters.keys()] if isinstance(letters, Dictionary) else []
    mask = entry.get("/SMask")
    group = mask.get("/G") if isinstance(mask, Dictionary) else None
    return (group, [group]) if isinstance(group, Stream) else None


class _Walk:
    def __init__(self):
        self.lists = {}  # objgen -> _List; lists of direct objects under a key of their own
        self.names = {}  # objgen -> the names in a stream

    def _mentioned(self, stream) -> set:
        found = self.names.get(stream.objgen)
        if found is None:
            if not fits(stream, _MAX_CONTENT):
                raise ValueError("too large")
            found = self.names[stream.objgen] = _names(stream.read_bytes())
        return found

    def _list(self, owner):
        key = owner.objgen if owner.is_indirect else len(self.lists)
        if key not in self.lists:
            self.lists[key] = _List(owner)
        return self.lists[key]

    def page(self, page) -> None:
        """Mark what ``page`` draws with. What cannot be read for certain keeps every list it touches whole."""
        own = self._list(page)
        contents = page.get("/Contents")
        contents = list(contents) if isinstance(contents, Array) else [contents]
        touched, seen = {own}, set()
        todo = [(page, contents), *((look, [look]) for look in _looks(page))]
        todo = [(owner, streams, [own]) for owner, streams in todo]
        try:
            while todo:
                owner, streams, around = todo.pop()
                listed = isinstance(owner.get("/Resources"), Dictionary)
                lists = ([self._list(owner)] + [own] * (owner is not page)) if listed else around
                mark = (owner.objgen, *map(id, lists))
                if owner.is_indirect and mark in seen:
                    continue
                seen.add(mark)
                touched.update(lists)
                if len(seen) > _MAX_STEPS:
                    raise ValueError("too many steps")
                names = set().union(*(self._mentioned(s) for s in streams if isinstance(s, Stream)))
                for category in _CATEGORIES:
                    missing = names
                    for each in lists:
                        entries = each.entries.get(category)
                        hits = missing.intersection(entries.keys()) if entries is not None else ()
                        for key in hits:
                            each.used.add((category, key))
                            drawn = _drawn(entries[key])
                            if drawn:
                                todo.append((*drawn, lists))
                        if listed and hits:
                            missing = missing - hits  # its own list comes first
        except Exception:
            for each in touched:
                each.whole = True
            raise


def keep_own_resources(pdf, pages=None) -> int:
    """Prepare ``pdf`` (a private parse) for copying single pages; returns how many entries went.
    A page that cannot be read for certain stays as it is."""
    walk = _Walk()
    for page in pdf.pages if pages is None else pages:
        try:
            walk.page(page.obj)
        except Exception as e:
            logger.warning("Ressourcen einer Seite unverändert: %s", type(e).__name__)
    return sum(each.cut() for each in walk.lists.values())


def without_foreign_resources(data: bytes, least: int = 0) -> bytes:
    """``data`` with every page reduced to its own resources, unchanged if there is nothing to drop.
    ``least``: read only the pages that list at least so many XObjects."""
    try:
        with pikepdf.open(io.BytesIO(data), suppress_warnings=True) as pdf:
            pages = [p for p in pdf.pages
                     if len((p.obj.get("/Resources") or Dictionary()).get("/XObject") or ()) >= least]
            if not pages or not keep_own_resources(pdf, pages):
                return data
            out = io.BytesIO()
            pdf.save(out)
            return out.getvalue()
    except Exception as e:
        logger.warning("Ressourcen unverändert: %s", type(e).__name__)
        return data
