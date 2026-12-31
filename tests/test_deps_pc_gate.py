# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Behaviour that the 2026-12 dependency updates (xhtml2pdf, reportlab, cryptography, ...) must not break.

Written against the previous pins first, then kept green on the new ones. PyMuPDF is the test oracle only.
"""
import base64
import io
import re
from email.message import EmailMessage
from pathlib import Path

import pikepdf
import pytest
from pypdf import PdfReader
from reportlab.pdfgen import canvas

from core.api import CoreApi
from formats.pdf_node import PDFNode
from formats.toc_export import export_pdf
from tests.importer.test_html_import_e2e import server  # noqa: F401  (local HTTP server fixture)
from universal_importer.converters import html_to_pdf
from universal_importer.importer import UniversalImporter

fitz = pytest.importorskip("fitz")
ROOT = Path(__file__).resolve().parent.parent


def _text_pdf(*pages: str) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    for text in pages:
        c.drawString(72, 700, text)
        c.showPage()
    c.save()
    return buf.getvalue()


def _text(data: bytes) -> str:
    with fitz.open(stream=data, filetype="pdf") as d:
        return "\n".join(p.get_text() for p in d)


# --- AES with an empty password --------------------------------------------------------------
# pypdf can decrypt AES only through ``cryptography``. That package used to arrive transitively
# (xhtml2pdf -> pyHanko); xhtml2pdf >= 0.2.2x made pyHanko optional.

def _aes_pdf(revision: int) -> bytes:
    out = io.BytesIO()
    with pikepdf.open(io.BytesIO(_text_pdf("GEHEIM eins", "GEHEIM zwei"))) as pdf:
        pdf.save(out, encryption=pikepdf.Encryption(user="", owner="owner", R=revision, aes=True))
    return out.getvalue()


def test_cryptography_is_pinned_directly():
    lines = (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
    assert [ln for ln in lines if re.match(r"cryptography==\d", ln)], "cryptography must be a direct pin"


@pytest.mark.parametrize("revision", [4, 6], ids=["aes128", "aes256"])
def test_pypdf_reads_aes_pdf_with_empty_password(revision):
    reader = PdfReader(io.BytesIO(_aes_pdf(revision)))
    assert reader.is_encrypted
    assert [p.extract_text().strip() for p in reader.pages] == ["GEHEIM eins", "GEHEIM zwei"]


@pytest.mark.parametrize("revision", [4, 6], ids=["aes128", "aes256"])
def test_aes_pdf_survives_import_and_export(tmp_path, revision):
    src = tmp_path / "aes.pdf"
    src.write_bytes(_aes_pdf(revision))
    api = CoreApi()
    sid = api.open()["session"]
    r = api.import_paths(sid, [str(src)])
    assert r["ok"] and "verschlüsseltes PDF" in r["notice"]
    out = tmp_path / "out.pdf"
    res = api.export(sid, str(out), options={"toc": True, "bookmarks": True, "index": False})
    assert res["ok"] and not res.get("warning"), res
    data = out.read_bytes()
    assert "GEHEIM eins" in _text(data) and "GEHEIM zwei" in _text(data)


# --- HTML / mail import with inline images ----------------------------------------------------

def _png(w: int, h: int, color) -> bytes:
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (w, h), color).save(b, "PNG")
    return b.getvalue()


def _data_uri(raw: bytes, mime: str = "image/png") -> str:
    return f"data:{mime};base64," + base64.b64encode(raw).decode()


def _image_sizes(data: bytes) -> list:
    with fitz.open(stream=data, filetype="pdf") as d:
        return sorted((i[2], i[3]) for p in d for i in p.get_images())


def test_html_with_several_data_images_and_a_dangling_cid():
    html = (f'<html><body><h1>Rechnung Müller</h1><img src="{_data_uri(_png(13, 7, (200, 0, 0)))}">'
            f'<table><tr><td><img src="{_data_uri(_png(5, 11, (0, 0, 200)))}"></td></tr></table>'
            '<img src="cid:fehlt@example"><p>Ende der Mail</p></body></html>')
    res = html_to_pdf(html, "m.pdf")
    assert res.name == "m.pdf"  # not the "nicht konvertierbar" fallback
    data = res.data.getvalue()
    assert (13, 7) in _image_sizes(data) and (5, 11) in _image_sizes(data)
    assert "Rechnung Müller" in _text(data) and "Ende der Mail" in _text(data)


def test_mail_with_cid_and_data_images_keeps_body_and_attachment(tmp_path):
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = "Test", "a@example.org", "b@example.org"
    msg.set_content("Textfassung")
    msg.add_alternative(
        f'<html><body><p>HTML-Fassung</p><img src="{_data_uri(_png(17, 3, (0, 120, 0)))}">'
        '<img src="cid:bild1@example"></body></html>', subtype="html")
    msg.get_payload()[1].add_related(_png(9, 9, (90, 0, 90)), "image", "png", cid="<bild1@example>",
                                     filename="inline.png")
    path = tmp_path / "mail.eml"
    path.write_bytes(bytes(msg))
    api = CoreApi()
    sid = api.open()["session"]
    r = api.import_paths(sid, [str(path)])
    assert r["ok"], r
    names = []

    def walk(n):
        names.append(n["name"])
        for c in n.get("children", []):
            walk(c)
    walk(r["tree"])
    assert any("inline" in n for n in names), names
    assert not any("nicht" in n for n in names), names
    out = tmp_path / "out.pdf"
    assert api.export(sid, str(out), options={"toc": False, "bookmarks": False, "index": False})["ok"]
    data = out.read_bytes()
    assert "HTML-Fassung" in _text(data)
    assert (17, 3) in _image_sizes(data)  # data: image rendered into the body
    assert any(9 in s for s in _image_sizes(data)) or len(_image_sizes(data)) >= 2  # inline part imported


@pytest.mark.parametrize("snippet", [
    '<style>@font-face{{font-family:x;src:url("{url}/f.ttf")}}p{{font-family:x}}</style><p>x</p>',
    '<img src="{svg}">',
    '<img src="cid:a@b"><img src="HTTP://127.0.0.1:{port}/upper.png">',
    '<pdf:template name="t" background="{url}/bg.pdf"></pdf:template><p>x</p>',
])
def test_html_import_never_contacts_the_network_through_newer_loaders(server, snippet):  # noqa: F811
    srv, hits = server
    url = f"http://127.0.0.1:{srv.server_port}"
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="20" height="20">'
           f'<image xlink:href="{url}/in-svg.png" width="10" height="10"/></svg>')
    html_to_pdf("<html><body>" + snippet.format(url=url, port=srv.server_port,
                                                svg=_data_uri(svg.encode(), "image/svg+xml")) + "</body></html>",
                "m.pdf")
    assert hits == [], f"importer fetched {hits}"


# --- TOC export (reportlab) -------------------------------------------------------------------

def _leaf(name, text, tags=()):
    n = PDFNode(name=name, pdf_data=_text_pdf(text))
    n.pdf_length = 1
    n.tags = list(tags)
    return n


def _link_targets(data: bytes, page: int) -> list:
    """0-based target page of every link annotation on ``page``."""
    with pikepdf.open(io.BytesIO(data)) as pdf:
        ids = [p.obj.objgen for p in pdf.pages]
        out = []
        for a in pdf.pages[page].obj.get("/Annots", []):
            dest = a["/Dest"] if "/Dest" in a else a["/A"]["/D"]
            out.append(ids.index(dest[0].objgen))
        return out


def test_toc_export_text_links_and_bookmarks(tmp_path):
    folder = PDFNode(name="Ordner Ärzte", is_folder=True)
    folder.add_child(_leaf("Beleg Straße 12 €", "INHALT-A", ["Steuer"]))
    out = tmp_path / "toc.pdf"
    export_pdf([folder, _leaf("Zweiter", "INHALT-B")], str(out), {"toc": True, "index": True, "bookmarks": True})
    data = out.read_bytes()
    with fitz.open(stream=data, filetype="pdf") as d:
        assert d.page_count == 4  # TOC, tag index, two content pages
        toc, index = d[0].get_text(), d[1].get_text()
        for expected in ("Ordner Ärzte", "Beleg Straße 12 €", "Zweiter", "S. 3", "S. 4"):
            assert expected in toc, toc
        assert "Steuer" in index and "Beleg Straße 12 €" in index
        assert [(lvl, t, p) for lvl, t, p in d.get_toc()] == [
            (1, "Ordner Ärzte", 3), (2, "Beleg Straße 12 €", 3), (1, "Zweiter", 4)]
        assert "INHALT-A" in d[2].get_text() and "INHALT-B" in d[3].get_text()
    assert _link_targets(data, 0) == [2, 3]  # folder rows are not linked
    assert _link_targets(data, 1) == [2]
