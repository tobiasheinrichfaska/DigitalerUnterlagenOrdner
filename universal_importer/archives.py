# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Compatibility shim: container extraction lives in the separable package
``belegtool_archives`` (packages/belegtool-archives). This module re-exports its public
and test-visible surface and injects :class:`UniversalImporter` as the member converter,
so all former import paths keep working unchanged.
"""

import contextlib
import contextvars
import functools
import os

import belegtool_archives.archives as _impl
from belegtool_archives.archives import (  # noqa: F401  (re-exports)
    _ARCHIVE_MAX_DEPTH,
    _ARCHIVE_MAX_MEMBERS,
    _ARCHIVE_MAX_UNCOMPRESSED_BYTES,
    _MAX_PATH_DEPTH,
    _MAX_TOTAL_FOLDER_DEPTH,
    _Budget,
    _new_budget,
    _not_importable,
    _split_member_path,
)

from core import sniff
from infra.tools import attachments_text, lost_pages_text, prepare_import

from .importer import UniversalImporter


# Notices collected while a container is extracted (e.g. an encrypted PDF member). The
# importing caller opens `collect_notices(list)` around the extract call; no sink -> no-op.
_notice_sink: contextvars.ContextVar = contextvars.ContextVar("archive_notice_sink", default=None)


@contextlib.contextmanager
def collect_notices(sink: list):
    tok = _notice_sink.set(sink)
    try:
        yield sink
    finally:
        _notice_sink.reset(tok)


# Same pattern for members that lost content (failed HTML conversion): a warning, not a hint.
_warning_sink: contextvars.ContextVar = contextvars.ContextVar("archive_warning_sink", default=None)


@contextlib.contextmanager
def collect_warnings(sink: list):
    tok = _warning_sink.set(sink)
    try:
        yield sink
    finally:
        _warning_sink.reset(tok)


def _warn(name: str, what) -> None:
    sink = _warning_sink.get()
    msg = f"{name}: {what}"
    if sink is not None and msg not in sink:
        sink.append(msg)


_ENCRYPTED = ("verschlüsseltes PDF – Einschränkungen des Eigentümers (Drucken/Kopieren) "
              "gehen beim Bearbeiten verloren")


def _note(name: str, what: str) -> None:
    sink = _notice_sink.get()
    msg = f"{os.path.basename(str(name)) or 'PDF'}: {what}"
    if sink is not None and msg not in sink:
        sink.append(msg)


_PDF_MEMBER_EXTENSIONS = sniff.PDF_EXTENSIONS + tuple(UniversalImporter.CUSTOM_EXTENSIONS)


def _check_pdf_member(content: bytes, name: str) -> bytes:
    """The checks of a single-file import, for a PDF inside a container: a damaged or ambiguous
    one is repaired or refused (the package shows the reason on the member). Harmless blank
    lines or a BOM before the header are cut, as the converter wants "%PDF" first."""
    found = sniff.sniff_bytes(content, ".pdf")
    if found.kind not in (sniff.PDF, sniff.BELEGTOOL):
        return content  # not a PDF at all: the importer's own signature check words that
    if found.defects:
        raise ValueError(sniff.DEFECT_TEXT[found.defects[0]])
    ready = prepare_import(content[content.find(b"%PDF-"):])
    if ready.encrypted:
        _note(name, _ENCRYPTED)
    if ready.attachments:
        _note(name, attachments_text(ready.attachments))
    if ready.lost_pages:
        _warn(name, lost_pages_text(ready.lost_pages))
    return ready.data


def _convert_member(content: bytes, name: str):
    """The injected converter: image / Office / HTML / ... -> PDF (BytesIO)."""
    ext = os.path.splitext(str(name))[1].lower()
    if ext in _PDF_MEMBER_EXTENSIONS:
        content = _check_pdf_member(content, str(name))
    try:
        result = UniversalImporter.convert(content, name=name)
    except Exception as e:
        if ext in UniversalImporter.HTML_EXTENSIONS:  # the package drops the reason of a mail body
            _warn(str(name), e)
        raise
    if result.warning:
        _warn(str(name), result.warning)
    return result.data


def _with_converter(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        kwargs.setdefault("convert_member", _convert_member)
        return fn(*args, **kwargs)
    return wrapper


def _clean_names(nodes):
    """Sanitise node names coming out of the (external) archive package: leaves lose any
    path/control/bidi chars and are capped; folders keep '/' (depth fold) but lose control chars."""
    from .converters import sanitize_node_name
    for n in nodes or []:
        if isinstance(n, dict):
            n["name"] = sanitize_node_name(n.get("name"), strip_path="children" not in n)
            _clean_names(n.get("children"))
    return nodes


def _sanitized(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        return _clean_names(fn(*args, **kwargs))
    return wrapper


extract_zip_to_structure = _sanitized(_with_converter(_impl.extract_zip_to_structure))
extract_tar_to_structure = _sanitized(_with_converter(_impl.extract_tar_to_structure))
extract_email_to_structure = _sanitized(_with_converter(_impl.extract_email_to_structure))
