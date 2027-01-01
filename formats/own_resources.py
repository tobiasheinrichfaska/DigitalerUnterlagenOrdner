# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Leave every page only the fonts, pictures, patterns and states it draws with (audit round 84).

Some programs write ONE list of resources for the whole file. A page cut out of such a file takes the
list along, and with it, unseen, the pictures of all other pages: a single receipt would be passed on
with the scans of the others, and a page blackened afterwards would live on in its neighbours."""
import copy
import io

import pikepdf
from pikepdf import Dictionary, Name

from formats.redact_budget import fits
from infra.log_config import logger

_MAX_CONTENT = 32 * 1024 * 1024  # unpacked; reading more than that costs more than it saves
_STATES = ("/Pattern", "/ExtGState")  # qpdf itself looks at fonts and XObjects only


def _entries(resources, category) -> list:
    found = resources.get(category)
    return [found[key] for key in found.keys()] if isinstance(found, Dictionary) else []


def _is_form(obj) -> bool:
    return isinstance(obj, pikepdf.Stream) and obj.get("/Subtype") == Name.Form


def _looks(page):
    """The appearance streams of the page's annotations."""
    for annotation in page.obj.get("/Annots") or ():
        look = annotation.get("/AP") if isinstance(annotation, Dictionary) else None
        for each in [look[key] for key in look.keys()] if isinstance(look, Dictionary) else ():
            if isinstance(each, pikepdf.Stream):
                yield each
            elif isinstance(each, Dictionary):
                yield from (each[key] for key in each.keys() if isinstance(each[key], pikepdf.Stream))


def _readable(page, forms) -> bool:
    contents = page.obj.get("/Contents")
    streams = [contents] if isinstance(contents, pikepdf.Stream) else list(contents or ())
    return all(fits(s, _MAX_CONTENT) for s in [*streams, *forms] if isinstance(s, pikepdf.Stream))


def _tidy(page) -> int:
    resources = page.obj.get("/Resources")
    if not isinstance(resources, Dictionary):
        return 0
    categories = ("/Font", "/XObject", *_STATES)
    before = sum(len(_entries(resources, c)) for c in categories)
    forms = [x for x in _entries(resources, "/XObject") if _is_form(x)]
    lenders = [*_looks(page), *(f for f in _entries(resources, "/Font") if f.get("/Subtype") == Name.Type3)]
    if not before or any("/Resources" not in each for each in lenders) or not _readable(page, forms):
        return 0  # nothing there, or something else on the page may use its list
    page.remove_unreferenced_resources()
    resources = page.obj["/Resources"]
    if any(_entries(resources, c) for c in _STATES) and all("/Resources" in form for form in forms):
        used = {str(operand) for operands, _ in pikepdf.parse_content_stream(page, "gs scn SCN")
                for operand in operands if isinstance(operand, Name)}
        resources = copy.copy(resources)  # the list may belong to other pages as well
        for category in _STATES:
            if isinstance(resources.get(category), Dictionary):
                own = copy.copy(resources[category])
                for key in set(own.keys()) - used:
                    del own[key]
                resources[category] = own
        page.obj["/Resources"] = resources
    return before - sum(len(_entries(resources, c)) for c in categories)


def keep_own_resources(pdf, pages=None) -> int:
    """Prepare ``pdf`` (a private parse) for copying single pages; returns how many entries went.
    A page that cannot be read for certain stays as it is."""
    dropped = 0
    for page in pdf.pages if pages is None else pages:
        try:
            dropped += _tidy(page)
        except Exception as e:
            logger.warning("Ressourcen einer Seite unverändert: %s", type(e).__name__)
    return dropped


def without_foreign_resources(data: bytes, least: int = 0) -> bytes:
    """``data`` with every page reduced to its own resources, unchanged if there is nothing to drop.
    ``least``: read only the pages that list at least so many XObjects."""
    try:
        with pikepdf.open(io.BytesIO(data), suppress_warnings=True) as pdf:
            pages = [p for p in pdf.pages
                     if len(_entries(p.obj.get("/Resources") or Dictionary(), "/XObject")) >= least]
            if not pages or not keep_own_resources(pdf, pages):
                return data
            out = io.BytesIO()
            pdf.save(out)
            return out.getvalue()
    except Exception as e:
        logger.warning("Ressourcen unverändert: %s", type(e).__name__)
        return data
