# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
import io
from pathlib import Path
import pytest
from pypdf import PdfReader, PdfWriter


SAMPLE_PDF = Path(__file__).resolve().parent / "data" / "input" / "sample.pdf"


def create_valid_pdf(pages=1) -> bytes:
    """Erste `pages` Seiten der Fixture sample.pdf. Kein stiller Blank-PDF-Fallback (R9-T2):
    fehlt die Datei oder ist sie noch ein Git-LFS-Pointer, schlaegt der Test laut fehl."""
    try:
        reader = PdfReader(str(SAMPLE_PDF))
        writer = PdfWriter()
        for i, page in enumerate(reader.pages):
            writer.add_page(page)
            if i + 1 >= pages:
                break
        buffer = io.BytesIO()
        writer.write(buffer)
        return buffer.getvalue()
    except Exception as e:
        head = b""
        try:
            head = SAMPLE_PDF.read_bytes()[:40]
        except OSError:
            pass
        why = "ein Git-LFS-Pointer" if head.startswith(b"version https://git-lfs") else f"nicht lesbar ({e})"
        pytest.fail(f"Fixture {SAMPLE_PDF} ist {why} - bitte 'git lfs pull' ausfuehren.", pytrace=False)
