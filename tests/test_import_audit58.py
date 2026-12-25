# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit round 58: a hole (disk or transfer error) over the end of a page's content went unnoticed:
the preview still showed the page, the saved file had it empty."""

import io

import pikepdf
from reportlab.pdfgen import canvas

from infra import tools


def _pdf(pages=4) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(595, 842), pageCompression=1)
    for i in range(pages):
        for j in range(40):
            c.drawString(50, 780 - j * 15, f"Seite {i + 1} Zeile {j} Betrag {i * 100 + j},00")
        c.showPage()
    c.save()
    out = io.BytesIO()
    with pikepdf.open(io.BytesIO(buf.getvalue())) as pdf:
        pdf.save(out, object_stream_mode=pikepdf.ObjectStreamMode.generate)
    return out.getvalue()


def _hole_over_the_end_of_a_page(data: bytes) -> bytes:
    with pikepdf.open(io.BytesIO(data)) as pdf:
        raw = pdf.pages[1].Contents.read_raw_bytes()
    at = data.index(raw) + len(raw) - 100
    return data[:at] + bytes(300) + data[at + 300:]


def test_a_page_whose_content_is_cut_by_a_hole_is_reported():
    data = _hole_over_the_end_of_a_page(_pdf())
    with pikepdf.open(io.BytesIO(data)) as pdf:  # the case: the length is stated, nothing is delivered
        page = pdf.pages[1].Contents
        assert int(page.Length) > 0 and page.read_raw_bytes() == b""
    assert tools.prepare_import(data).lost_pages >= 1


def test_healthy_files_stay_byte_for_byte_and_without_notice():
    data = _pdf()
    assert tools.prepare_import(data)[:3] == (data, False, 0)
    with pikepdf.open(io.BytesIO(data)) as pdf:  # pages that really are blank are no damage
        pdf.pages[0].Contents = pdf.make_stream(b"")
        del pdf.pages[1]["/Contents"]
        pdf.pages[2].Contents = pikepdf.Array([pdf.make_stream(b""), pdf.make_stream(b"q Q")])
        out = io.BytesIO()
        pdf.save(out)
    assert tools.prepare_import(out.getvalue())[:3] == (out.getvalue(), False, 0)


def test_a_blank_page_of_an_encrypted_file_is_no_damage():
    for revision, aes in ((3, False), (4, True), (6, True)):
        out = io.BytesIO()
        with pikepdf.open(io.BytesIO(_pdf())) as pdf:
            pdf.pages[0].Contents = pdf.make_stream(b"")
            pdf.save(out, encryption=pikepdf.Encryption(owner="o", user="", R=revision, aes=aes, metadata=aes))
        assert tools.prepare_import(out.getvalue())[1:3] == (True, 0), revision


def test_a_soft_hyphen_in_a_text_file_is_not_shown():
    """Audit round 60: it marks where a word MAY be divided; the page showed "Rechts-schutz"."""
    from pypdf import PdfReader
    from universal_importer.converters import txt_to_pdf
    pdf = txt_to_pdf("Rechts\u00adschutz, E-Mail".encode())
    text = PdfReader(pdf.data).pages[0].extract_text()
    assert "Rechtsschutz, E-Mail" in text
