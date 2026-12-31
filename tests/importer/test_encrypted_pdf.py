# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""PDFs that open without a password but are encrypted: imported with a notice, never with a warning."""
import io
import zipfile

import pikepdf
import pytest
from pypdf import PdfReader
from reportlab.pdfgen import canvas

from core.api import CoreApi
from helpers import create_valid_pdf


# --- backend round 2026-11-28
# --- 5b ---------------------------------------------------------------------
def _encrypted_pdf(tmp_path):
    p = tmp_path / "geschuetzt.pdf"
    with pikepdf.open(io.BytesIO(create_valid_pdf(pages=1))) as pdf:
        pdf.save(str(p), encryption=pikepdf.Encryption(user="", owner="own", allow=pikepdf.Permissions(print_lowres=False, extract=False)))
    return p


def test_import_empty_password_encrypted_pdf_warns(tmp_path):
    p = _encrypted_pdf(tmp_path)
    api = CoreApi()
    sid = api.open()["session"]
    r = api.import_paths(sid, [str(p)])
    assert r["ok"] and len(r["tree"]["children"]) == 1
    assert r["notice"] == ("geschuetzt.pdf: verschlüsseltes PDF – Einschränkungen des Eigentümers "
                            "(Drucken/Kopieren) gehen beim Bearbeiten verloren")


def test_import_plain_pdf_has_no_warning(tmp_path):
    p = tmp_path / "plain.pdf"
    p.write_bytes(create_valid_pdf(pages=1))
    api = CoreApi()
    sid = api.open()["session"]
    assert "warning" not in api.import_paths(sid, [str(p)])


# --- audit R15/R16
def _enc_pdf(path):
    pdf = pikepdf.new()
    pdf.add_blank_page()
    pdf.save(path, encryption=pikepdf.Encryption(owner="o", user="", R=4))


def test_open_encrypted_pdf_notices_but_stays_bound(tmp_path):
    p = str(tmp_path / "enc.pdf")
    _enc_pdf(p)
    api = CoreApi()
    r = api.open(path=p)
    assert r["ok"] and "verschlüsselt" in (r.get("notice") or "")
    assert api._paths[r["session"]] == p and r["session"] not in api._degraded


def test_zip_member_encrypted_pdf_notices(tmp_path):
    p = str(tmp_path / "enc.pdf")
    _enc_pdf(p)
    z = str(tmp_path / "a.zip")
    with zipfile.ZipFile(z, "w") as f:
        f.write(p, "enc.pdf")
    api = CoreApi()
    sid = api.open()["session"]
    assert "verschlüsselt" in (api.import_paths(sid, [z]).get("notice") or "")


# ---- r16 ----
def test_r16_encrypted_open_uses_notice_not_warning(tmp_path):
    p = str(tmp_path / "enc.pdf")
    _enc_pdf(p)
    r = CoreApi().open(path=p)
    assert "verschlüsselt" in r.get("notice", "")
    assert "warning" not in r


def test_r16_encrypted_zip_member_notice_field(tmp_path):
    p = str(tmp_path / "enc.pdf")
    _enc_pdf(p)
    z = str(tmp_path / "a.zip")
    with zipfile.ZipFile(z, "w") as f:
        f.write(p, "enc.pdf")
    api = CoreApi()
    r = api.import_paths(api.open()["session"], [z])
    assert "verschlüsselt" in r.get("notice", "") and not r.get("warning")


# --- dependency updates 2026-12
fitz = pytest.importorskip("fitz")


def _text_pdf(*pages: str) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    for text in pages:
        c.drawString(72, 700, text)
        c.showPage()
    c.save()
    return buf.getvalue()


def _page_text(data: bytes) -> str:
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
    assert "GEHEIM eins" in _page_text(data) and "GEHEIM zwei" in _page_text(data)
