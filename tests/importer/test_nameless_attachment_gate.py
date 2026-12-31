# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Host gate vs. the package's names for nameless mail attachments (belegtool-archives v0.2.0):
'namenloser Anhang <time>.<ext>' (spaces, hyphens, ' (2)') must survive the host's extension + magic gate
and name sanitiser; refused content must stay visible under that name with its reason.
"""

import io
import re
from email.message import EmailMessage

from PIL import Image

from helpers import create_valid_pdf
from universal_importer import extract_email_to_structure

STAMP = "namenloser Anhang 2025-01-15 10-30-00"


def _image(fmt):
    buf = io.BytesIO()
    Image.new("RGB", (64, 48), (200, 30, 30)).save(buf, format=fmt)
    return buf.getvalue()


def _mail(*parts, date="Wed, 15 Jan 2025 10:30:00 +0100"):
    msg = EmailMessage()
    msg["Subject"] = "Belege"
    if date:
        msg["Date"] = date
    msg.set_content("Hallo")
    for ctype, data in parts:
        maintype, subtype = ctype.split("/")
        msg.add_attachment(data, maintype=maintype, subtype=subtype)  # no filename
    return msg.as_bytes()


def _attachments(raw):
    nodes = extract_email_to_structure(raw)
    return [n for n in nodes if n["name"].startswith("namenloser Anhang")]


def _imported(node):
    return "nicht importierbar" not in node["name"] and node["content"].getvalue().startswith(b"%PDF")


def test_generated_names_pass_the_gate_and_import():
    pdf = create_valid_pdf(pages=1)
    nodes = _attachments(_mail(("application/pdf", pdf), ("application/pdf", pdf), ("image/png", _image("PNG")),
                               ("image/jpeg", _image("JPEG")), ("image/gif", _image("GIF")),
                               ("image/tiff", _image("TIFF")), ("image/bmp", _image("BMP")),
                               ("text/plain", b"Notiz")))
    names = [n["name"] for n in nodes]
    assert names[:2] == [f"{STAMP}.pdf", f"{STAMP} (2).pdf"]
    assert [n.rsplit(".", 1)[1] for n in names[2:]] == ["png", "jpg", "gif", "tif", "bmp", "txt"], names
    assert all(_imported(n) for n in nodes), names


def test_nameless_executable_is_refused_visibly():
    (node,) = _attachments(_mail(("application/pdf", b"MZ" + bytes(80))))
    assert node["name"].startswith(f"{STAMP}.pdf – nicht importierbar (")
    assert "Windows-Programm" in node["name"]


def test_nameless_content_contradicting_its_type_is_refused_visibly():
    (node,) = _attachments(_mail(("image/png", _image("JPEG"))))
    assert node["name"].startswith(f"{STAMP}.png – nicht importierbar (")
    assert "beginnt nicht wie ein .png" in node["name"]


def test_nameless_unknown_type_is_listed_as_unsupported_bin():
    (node,) = _attachments(_mail(("application/x-unbekannt", b"irgendwas")))
    assert node["name"] == f"{STAMP}.bin – nicht importierbar (Nicht unterstützter Dateityp: .bin)"


def test_without_date_header_the_import_time_is_used_and_has_no_colon():
    (node,) = _attachments(_mail(("application/pdf", create_valid_pdf(pages=1)), date=None))
    assert re.fullmatch(r"namenloser Anhang \d{4}-\d\d-\d\d \d\d-\d\d-\d\d\.pdf", node["name"])
    assert _imported(node)


def test_inline_image_without_filename_gets_the_same_scheme():
    msg = EmailMessage()
    msg["Subject"] = "Logo"
    msg["Date"] = "Wed, 15 Jan 2025 10:30:00 +0100"
    msg.set_content("<p>x</p>", subtype="html")
    msg.add_related(_image("JPEG"), maintype="image", subtype="jpeg", cid="<logo@example.com>")
    (node,) = _attachments(msg.as_bytes())
    assert node["name"] == f"{STAMP}.jpg"
    assert _imported(node)


def test_text_after_an_attachment_is_imported_as_a_nameless_text_node():
    # belegtool-archives v0.2.2: Apple-Mail-style text behind an attachment used to get the stub 'kein Dateiname'
    msg = EmailMessage()
    msg["Subject"] = "Belege"
    msg["Date"] = "Wed, 15 Jan 2025 10:30:00 +0100"
    msg.set_content("Hallo")
    msg.add_attachment(create_valid_pdf(pages=1), maintype="application", subtype="pdf", filename="rechnung.pdf")
    msg.add_attachment("Nachtrag nach dem Anhang", subtype="plain")  # nameless text part behind the attachment
    nodes = extract_email_to_structure(msg.as_bytes())
    texts = [n for n in nodes if n["name"] == f"{STAMP}.txt"]
    assert len(texts) == 1, [n["name"] for n in nodes]
    assert not any("kein Dateiname" in n["name"] for n in nodes)
