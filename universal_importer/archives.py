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


def _note_encrypted(data: bytes, name: str) -> None:
    sink = _notice_sink.get()
    if sink is None or b"/Encrypt" not in data:
        return
    try:
        import pikepdf
        with pikepdf.open(io.BytesIO(data), suppress_warnings=True) as pk:
            enc = pk.is_encrypted
    except Exception:
        return
    if enc:
        msg = (f"{os.path.basename(str(name)) or 'PDF'}: verschlüsseltes PDF – Einschränkungen des "
               "Eigentümers (Drucken/Kopieren) gehen beim Bearbeiten verloren")
        if msg not in sink:
            sink.append(msg)


def _convert_member(content: bytes, name: str):
    """The injected converter: image / Office / HTML / ... -> PDF (BytesIO)."""
    out = UniversalImporter.convert(content, name=name).data
    if os.path.splitext(str(name))[1].lower() == ".pdf":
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


# S-5 (r20): a deflate member declaring 400 MB of zeros (398 KB zip) is within the 500 MB
# bomb cap but costs ~30 s and ~1.5 GiB RSS. A big member with an absurd compression ratio is
# never a legitimate PDF/image/mail, so refuse the archive up front (host-side guard; the
# package itself is a separate repo). Installed over the package's own function so the
# recursive calls for NESTED zips are covered too.
ZIP_SUSPECT_MEMBER_BYTES = 100 * 1024 * 1024
ZIP_SUSPECT_RATIO = 200


def _zip_ratio_guard(fn):
    @functools.wraps(fn)
    def wrapper(path_or_bytes, *args, **kwargs):
        import zipfile
        if isinstance(path_or_bytes, str):
            with open(path_or_bytes, "rb") as f:
                path_or_bytes = f.read()
        elif isinstance(path_or_bytes, io.BytesIO):
            path_or_bytes = path_or_bytes.read()
        if isinstance(path_or_bytes, (bytes, bytearray)):
            try:
                with zipfile.ZipFile(io.BytesIO(path_or_bytes)) as zf:
                    for info in zf.infolist():
                        if (info.file_size > ZIP_SUSPECT_MEMBER_BYTES
                                and info.file_size > ZIP_SUSPECT_RATIO * max(info.compress_size, 1)):
                            raise ValueError(
                                "ZIP-Archiv enthält einen Eintrag mit unplausibler Kompressionsrate")
            except (zipfile.BadZipFile, NotImplementedError):    # unsupported "version needed to extract" (R5-5)
                pass  # the real extractor reports it
        return fn(path_or_bytes, *args, **kwargs)
    return wrapper


if not getattr(_impl.extract_zip_to_structure, "_ratio_guarded", False):
    _impl.extract_zip_to_structure = _zip_ratio_guard(_impl.extract_zip_to_structure)
    _impl.extract_zip_to_structure._ratio_guarded = True

extract_zip_to_structure = _sanitized(_with_converter(_impl.extract_zip_to_structure))
extract_tar_to_structure = _sanitized(_with_converter(_impl.extract_tar_to_structure))
extract_email_to_structure = _sanitized(_with_converter(_impl.extract_email_to_structure))
