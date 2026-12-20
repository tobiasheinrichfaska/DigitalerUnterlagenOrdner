# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""How a directly opened file starts (owner decision 2026-12-13): a plain PDF with more than
one page belongs in the organizer, as a new unsaved document. Pure; no UI, no datev import."""
from __future__ import annotations

import io

from core import save_policy

NEW_DOCUMENT_NOTICE = ("Mehrseitiges PDF als neues, noch nicht gespeichertes Dokument geöffnet. "
                       "Die Originaldatei wurde nicht verändert.")


def page_count(data: bytes) -> int:
    """0 when it cannot be told (password, unreadable): such a file keeps the old routing."""
    import pikepdf
    try:
        with pikepdf.open(io.BytesIO(data), suppress_warnings=True) as pdf:
            return len(pdf.pages)
    except Exception:
        return 0


def opens_as_new_document(path: str, data: bytes, structured: bool) -> bool:
    return save_policy.is_plain_original(path, structured) and page_count(data) > 1


def file_opens_as_new_document(path: str) -> bool:
    """For a file already sniffed as a plain PDF (command line)."""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return False
    return opens_as_new_document(path, data, structured=False)
