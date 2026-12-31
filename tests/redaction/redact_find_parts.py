# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Building blocks of the test PDFs for the pattern search: pages, form XObjects, content operators."""
import io

import pikepdf
from pikepdf import Array, Dictionary, Name


def save_undecoded(pdf) -> bytes:
    buf = io.BytesIO()
    pdf.save(buf, stream_decode_level=pikepdf.StreamDecodeLevel.none)
    return buf.getvalue()


def a4_page(pdf, ops=b""):
    pdf.add_blank_page(page_size=(595, 842))
    pg = pdf.pages[-1]
    f = pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))
    pg.Resources = Dictionary(Font=Dictionary(F1=f))
    pg.Contents = pdf.make_stream(ops)
    return pg, f


def text_op(t, x=50, y=750):
    t = t.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    return f"BT /F1 12 Tf {x} {y} Td ({t}) Tj ET\n".encode("latin-1")


def form_with_keys(pdf, ops, **extra):
    s = pdf.make_stream(ops)
    s.Type, s.Subtype, s.BBox = Name.XObject, Name.Form, Array([0, 0, 300, 20])
    for k, v in extra.items():
        s[Name("/" + k)] = v
    return s


def save_raw(pdf) -> bytes:
    buf = io.BytesIO()
    pdf.save(buf, compress_streams=False, stream_decode_level=pikepdf.StreamDecodeLevel.none,
             recompress_flate=False)
    return buf.getvalue()


def letter_page(pdf, ops=b""):
    pdf.add_blank_page(page_size=(612, 792))
    pg = pdf.pages[-1]
    font = pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))
    pg.Resources = Dictionary(Font=Dictionary(F1=font))
    pg.Contents = pdf.make_stream(ops)
    return pg, font


def line_op(t, x=72, y=700):
    return f"BT /F1 12 Tf {x} {y} Td ({t}) Tj ET\n".encode("latin-1")


def form_with_resources(pdf, ops, resources=None, box=(0, 0, 300, 20)):
    s = pdf.make_stream(ops)
    s.Type, s.Subtype, s.BBox = Name.XObject, Name.Form, Array(list(box))
    if resources is not None:
        s.Resources = resources
    return s
