# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Test-only helpers for the pattern search of the redaction: small text PDFs with controlled
placement (rotation, CropBox, UserUnit) and an independent ink measurement of rendered pages."""

import io

import pikepdf
from pikepdf import Array, Dictionary, Name

from redact_support import render

IBAN = "DE89 3704 0044 0532 0130 00"


def _esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def make_text_pdf(pages, rotate=0, crop=None, user_unit=None, size=(612, 792)) -> bytes:
    """``pages`` = list of pages, each a list of ``(text, x, y, font_size)`` in PDF user space.
    ``rotate``/``crop``/``user_unit`` apply to every page. A page given as ``None`` is a text-free page."""
    pdf = pikepdf.Pdf.new()
    font = pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))
    for lines in pages:
        pdf.add_blank_page(page_size=size)
        pg = pdf.pages[-1]
        pg.Resources = Dictionary(Font=Dictionary(F1=font))
        ops = "".join(f"BT /F1 {fs} Tf {x} {y} Td ({_esc(t)}) Tj ET\n" for t, x, y, fs in (lines or []))
        pg.Contents = pdf.make_stream(ops.encode("latin-1"))
        if rotate:
            pg.Rotate = rotate
        if crop:
            pg.CropBox = Array(crop)
        if user_unit:
            pg.UserUnit = user_unit
    buf = io.BytesIO()
    pdf.save(buf)
    return buf.getvalue()


def ink_bbox(pdf_bytes: bytes, page: int = 0, dpi: int = 100):
    """Bounding box of the dark pixels of a rendered page as fractions (x0, y0, x1, y1), or None if blank."""
    img = render(pdf_bytes, page, dpi).convert("L")
    box = img.point(lambda p: 255 if p < 128 else 0).getbbox()
    if box is None:
        return None
    w, h = img.size
    return (box[0] / w, box[1] / h, box[2] / w, box[3] / h)


def dark_fraction(pdf_bytes: bytes, region: dict, dpi: int = 100) -> float:
    """Share of pixels inside ``region`` that are dark (a burned bar is 1.0)."""
    img = render(pdf_bytes, region["page"], dpi).convert("L")
    w, h = img.size
    crop = img.crop((int(region["x0"] * w) + 1, int(region["y0"] * h) + 1,
                     int(region["x1"] * w) - 1, int(region["y1"] * h) - 1))
    px = crop.tobytes()  # mode L: one byte per pixel
    return sum(1 for p in px if p < 64) / max(1, len(px))
