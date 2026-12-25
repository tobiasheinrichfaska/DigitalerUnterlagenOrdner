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
import io
import os

import belegtool_archives.archives as _impl
import pikepdf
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
from infra.log_config import logger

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


def _note_encrypted(data: bytes, name: str) -> None:
    sink = _notice_sink.get()
    if sink is None or b"/Encrypt" not in data:
        return
    try:
        with pikepdf.open(io.BytesIO(data), suppress_warnings=True) as pk:
            enc = pk.is_encrypted
    except Exception:
        return
    if enc:
        msg = (f"{os.path.basename(str(name)) or 'PDF'}: verschlüsseltes PDF – Einschränkungen des "
               "Eigentümers (Drucken/Kopieren) gehen beim Bearbeiten verloren")
        if msg not in sink:
            sink.append(msg)


_PDF_MEMBER_EXTENSIONS = sniff.PDF_EXTENSIONS + tuple(UniversalImporter.CUSTOM_EXTENSIONS)


def _check_pdf_member(content: bytes) -> bytes:
    """The content check of a single-file import, for a PDF inside a container: a damaged or
    ambiguous one is refused (the package shows the reason on the member). Harmless blank
    lines or a BOM before the header are cut, as the converter wants "%PDF" first."""
    found = sniff.sniff_bytes(content, ".pdf")
    if found.kind not in (sniff.PDF, sniff.BELEGTOOL):
        return content  # not a PDF at all: the importer's own signature check words that
    if found.defects:
        raise ValueError(sniff.DEFECT_TEXT[found.defects[0]])
    if b"/Encrypt" in content:  # one such entry (0 pages) kept the whole document from being saved
        try:
            pikepdf.open(io.BytesIO(content), suppress_warnings=True).close()
        except pikepdf.PasswordError:
            raise ValueError("Datei ist passwortgeschützt") from None
        except Exception as e:  # unreadable for another reason: judged as before
            logger.info("PDF im Container nicht lesbar: %s", type(e).__name__)
    return content[content.find(b"%PDF-"):]


def _convert_member(content: bytes, name: str):
    """The injected converter: image / Office / HTML / ... -> PDF (BytesIO)."""
    ext = os.path.splitext(str(name))[1].lower()
    is_pdf = ext in _PDF_MEMBER_EXTENSIONS
    if is_pdf:
        content = _check_pdf_member(content)
    try:
        result = UniversalImporter.convert(content, name=name)
    except Exception as e:
        if ext in UniversalImporter.HTML_EXTENSIONS:  # the package drops the reason of a mail body
            _warn(str(name), e)
        raise
    if result.warning:
        _warn(str(name), result.warning)
    out = result.data
    if is_pdf:
        _note_encrypted(content, name)
    return out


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
