# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit 2 import findings: mail charset, failed HTML conversion, .belegtool inside a
container, decomposed (NFD) umlauts."""

import io
import unicodedata
import zipfile
from email.message import EmailMessage

import pytest
from pypdf import PdfReader

from core.api import CoreApi
from core.bridge import save_belegtool
from core.model import Document, Node
from tests.helpers import create_valid_pdf
from universal_importer import UniversalImporter

# a spacer column with more padding than width: xhtml2pdf raises a LayoutError on it
_UNRENDERABLE = ("<table width='600' cellpadding='10'><tr><td width='15'>&nbsp;</td>"
                 "<td>{}</td></tr></table>")


def _text(data: bytes) -> str:
    return " ".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(data)).pages)


def _import(path):
    api = CoreApi()
    sid = api.open()["session"]
    resp = api.import_paths(sid, [str(path)])
    return resp, api._sessions[sid].document


def _leaf_texts(doc) -> str:
    return " ".join(_text(n.current_data or n.original_data)
                    for n in doc.root.iter() if not n.is_folder)


def _write_eml(tmp_path, html: bytes, charset: str, attachment=None):
    head = ("From: a@example.org\r\nSubject: Test\r\nMIME-Version: 1.0\r\n"
            f"Content-Type: text/html; charset={charset}\r\nContent-Transfer-Encoding: 8bit\r\n\r\n")
    path = tmp_path / "mail.eml"
    if attachment is None:
        path.write_bytes(head.encode("ascii") + html)
        return path
    msg = EmailMessage()
    msg["From"], msg["Subject"] = "a@example.org", "Test"
    msg.set_content("siehe Anhang")
    msg.add_attachment(attachment[1], maintype="application", subtype="octet-stream",
                       filename=attachment[0])
    path.write_bytes(msg.as_bytes())
    return path


# --- 1: stale <meta charset> in a mail body ------------------------------------

def _meta_html(charset: str, body: str) -> str:
    return (f'<html><head><meta http-equiv="Content-Type" content="text/html; charset={charset}">'
            f"</head><body><p>{body}</p></body></html>")


@pytest.mark.parametrize("charset", ["iso-8859-1", "windows-1252"])
def test_mail_body_with_meta_charset_keeps_umlauts(tmp_path, charset):
    html = _meta_html(charset, "Müller Überweisung").encode(charset)
    resp, doc = _import(_write_eml(tmp_path, html, charset))
    assert resp["ok"]
    assert "Müller Überweisung" in _leaf_texts(doc)


@pytest.mark.parametrize("charset", ["iso-8859-1", "windows-1252"])
def test_html_file_in_its_declared_charset_still_decodes(tmp_path, charset):
    path = tmp_path / "brief.html"
    path.write_bytes(_meta_html(charset, "Müller Überweisung").encode(charset))
    _, doc = _import(path)
    assert "Müller Überweisung" in _leaf_texts(doc)


# --- 2: failed HTML conversion ---------------------------------------------------

def test_failed_mail_html_keeps_text_and_warns(tmp_path):
    html = ("<html><head><style>p{color:red}</style></head><body>"
            + _UNRENDERABLE.format("Rechnung 4711 über 1.234,56 EUR") + "</body></html>")
    resp, doc = _import(_write_eml(tmp_path, html.encode("utf-8"), "utf-8"))
    assert resp["ok"]
    text = _leaf_texts(doc)
    assert "Rechnung 4711 über 1.234,56 EUR" in text
    assert "color:red" not in text
    assert "HTML konnte nicht dargestellt werden" in resp.get("warning", "")


def test_failed_html_file_keeps_text_and_warns(tmp_path):
    path = tmp_path / "Rechnung.html"
    path.write_bytes(_UNRENDERABLE.format("Rechnung 4711").encode("utf-8"))
    resp, doc = _import(path)
    assert resp["ok"]
    assert "Rechnung 4711" in _leaf_texts(doc)
    assert "Rechnung.html: HTML konnte nicht dargestellt werden (" in resp.get("warning", "")


def test_failed_html_without_text_is_refused_not_replaced(tmp_path):
    path = tmp_path / "leer.html"
    path.write_bytes(_UNRENDERABLE.format("").replace("&nbsp;", "").encode("utf-8"))
    resp, _ = _import(path)
    assert not resp["ok"]
    assert "HTML konnte nicht dargestellt werden" in resp["error"]


def test_failed_html_attachment_without_text_warns(tmp_path):
    html = _UNRENDERABLE.format("").replace("&nbsp;", "").encode("utf-8")
    resp, doc = _import(_write_eml(tmp_path, b"", "utf-8", ("leer.html", html)))
    assert resp["ok"]
    assert any(n.name.startswith("leer.html – nicht importierbar") for n in doc.root.iter())
    assert "leer.html" in resp.get("warning", "")


# --- 3: .belegtool inside a container ----------------------------------------------

def _belegtool(tmp_path) -> bytes:
    doc = Document(Node(name="root", is_folder=True, children=(
        Node(name="Bank", is_folder=True, children=(
            Node(name="Auszug", original_data=create_valid_pdf(pages=1), pdf_length=1,
                 status="erfasst", tags=("x",)),)),
        Node(name="Spende", original_data=create_valid_pdf(pages=2), pdf_length=2))))
    path = tmp_path / "src.belegtool"
    save_belegtool(doc, path)
    return path.read_bytes()


def _zip(tmp_path, *members):
    path = tmp_path / "paket.zip"
    with zipfile.ZipFile(path, "w") as z:
        for name, data in members:
            z.writestr(name, data)
    return path


def _assert_structured(doc):
    by_name = {n.name: n for n in doc.root.iter()}
    assert {"Bank", "Auszug", "Spende"} <= set(by_name)
    assert by_name["Bank"].is_folder
    assert [c.name for c in by_name["Bank"].children] == ["Auszug"]
    assert by_name["Auszug"].status == "erfasst"
    assert by_name["Auszug"].tags == ("x",)
    assert by_name["Spende"].pdf_length == 2


def test_belegtool_in_zip_keeps_structure(tmp_path):
    resp, doc = _import(_zip(tmp_path, ("Mappe.belegtool", _belegtool(tmp_path))))
    assert resp["ok"]
    _assert_structured(doc)


def test_belegtool_as_mail_attachment_keeps_structure(tmp_path):
    path = _write_eml(tmp_path, b"", "utf-8", ("Mappe.belegtool", _belegtool(tmp_path)))
    resp, doc = _import(path)
    assert resp["ok"]
    _assert_structured(doc)


def test_belegtool_in_nested_zip_keeps_structure(tmp_path):
    inner = _zip(tmp_path, ("Mappe.belegtool", _belegtool(tmp_path))).read_bytes()
    resp, doc = _import(_zip(tmp_path, ("innen.zip", inner)))
    assert resp["ok"]
    _assert_structured(doc)


@pytest.mark.parametrize("limit", ["_ARCHIVE_MAX_MEMBERS", "_ARCHIVE_MAX_UNCOMPRESSED_BYTES",
                                   "_MAX_TOTAL_FOLDER_DEPTH"])
def test_belegtool_over_a_container_limit_stays_one_leaf_with_a_warning(tmp_path, monkeypatch, limit):
    import belegtool_archives.archives as impl
    data = _belegtool(tmp_path)
    path = _zip(tmp_path, ("Mappe.belegtool", data))
    value = {"_ARCHIVE_MAX_MEMBERS": 2, "_ARCHIVE_MAX_UNCOMPRESSED_BYTES": len(data) + 10,
             "_MAX_TOTAL_FOLDER_DEPTH": 1}[limit]
    monkeypatch.setattr(impl, limit, value)
    resp, doc = _import(path)
    assert resp["ok"]
    assert [n.name for n in doc.root.iter() if not n.is_folder] == ["Mappe.belegtool"]
    assert "Mappe.belegtool: Struktur nicht übernommen" in resp.get("warning", "")


# --- 4: decomposed umlauts ----------------------------------------------------------

_NFD = unicodedata.normalize("NFD", "Müller Grüße")


def test_text_import_renders_nfd_umlauts():
    out = UniversalImporter.convert(_NFD.encode("utf-8"), name="notiz.txt")
    assert "Müller Grüße" in _text(out.data.getvalue())


def test_toc_and_index_render_nfd_umlauts(tmp_path):
    from formats.pdf_node import PDFNode
    from formats.toc_export import export_pdf
    node = PDFNode(name=_NFD)
    node.set_original_and_current_data(create_valid_pdf(pages=1), None, None, None, False)
    node.tags = [_NFD]
    target = tmp_path / "out.pdf"
    export_pdf([node], str(target), {"toc": True, "tag_index": True})
    front = _text(target.read_bytes())
    assert "M?" not in front and "u?" not in front
    assert front.count("Müller Grüße") >= 3  # TOC line, index heading, index entry


@pytest.mark.parametrize("name", ["Belege MÜLLER 2024.ZIP", "Belege MÜLLER 2024.TAR", "Mail Frau Müller.EML"])
def test_a_container_keeps_the_spelling_of_its_file_name(tmp_path, name):
    """Audit round 31: the folder got the lower-case copy meant for comparing the extension."""
    import tarfile
    pdf = create_valid_pdf()
    path = tmp_path / name
    if name.endswith("ZIP"):
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("a.pdf", pdf)
    elif name.endswith("TAR"):
        with tarfile.open(path, "w") as t:
            info = tarfile.TarInfo("a.pdf")
            info.size = len(pdf)
            t.addfile(info, io.BytesIO(pdf))
    else:
        msg = EmailMessage()
        msg["Subject"] = "x"
        msg.set_content("Hallo")
        path.write_bytes(msg.as_bytes())
    _resp, doc = _import(path)
    assert [c.name for c in doc.root.children] == [name]


def test_the_import_dialog_offers_tar_gz():
    import host
    from webview.util import parse_file_type
    label = host._import_file_types()[0]
    assert "*.tar.gz" in parse_file_type(label)[1].split(";")


@pytest.mark.parametrize("declared", ["iso-8859-1", "latin1", "us-ascii", "ISO_8859-1"])
def test_latin1_label_means_windows_1252_like_in_browsers(tmp_path, declared):
    """Audit round 32: euro sign, quotes and dashes became „?“ (C1 controls in real Latin-1)."""
    path = tmp_path / "brief.html"
    path.write_bytes(_meta_html(declared, "Betrag: 100 € „Miete“ – Müller").encode("cp1252"))
    _, doc = _import(path)
    assert "Betrag: 100 € „Miete“ – Müller" in _leaf_texts(doc)


@pytest.mark.parametrize("pad", ["", "x"])
def test_a_readable_utf16_label_cannot_be_true(tmp_path, pad):
    path = tmp_path / "brief.html"
    path.write_bytes(_meta_html("utf-16", "Rechnung 4711" + pad).encode("ascii"))
    _, doc = _import(path)
    assert "Rechnung 4711" in _leaf_texts(doc)
