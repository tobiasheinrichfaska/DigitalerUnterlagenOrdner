# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""PDFs, mails and archives for the tests, and what a page shows afterwards."""
import io
import re
import zipfile
from email.message import EmailMessage

import pikepdf
import pypdfium2 as pdfium
from pikepdf import Array, Dictionary, Name, String
from pypdf import PdfReader
from reportlab.pdfgen import canvas

from core.api import CoreApi
from core.bridge import save_belegtool
from core.model import Document, Node
from tests.helpers import pdfium_locked
from services.render import render_pdf_to_images


def pages_pdf(pages=3):
    out = io.BytesIO()
    c = canvas.Canvas(out)
    for i in range(1, pages + 1):
        c.drawString(100, 700, f"SEITE {i}")
        c.showPage()
    c.save()
    return out.getvalue()


def pdf_file(tmp_path, data):
    path = tmp_path / "b.pdf"
    path.write_bytes(data)
    return path


def pdf_in_a_zip(tmp_path, data):
    path = tmp_path / "b.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("b.pdf", data)
    return path


def import_files(path, good=None):
    api = CoreApi()
    sid = api.open()["session"]
    return api, sid, api.import_paths(sid, [str(p) for p in (good, path) if p])


def zip_bytes(members):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in members.items():
            z.writestr(name, data)
    return "post.zip", buf.getvalue()


def import_bytes(tmp_path, name, data):
    path = tmp_path / name
    path.write_bytes(data)
    api = CoreApi()
    sid = api.open()["session"]
    resp = api.import_paths(sid, [str(path)])
    assert resp["ok"], resp
    names = []

    def walk(node):
        names.append(node["name"])
        for child in node["children"]:
            walk(child)
    walk(resp["tree"])
    return api, sid, resp, names


def without_page(data, page):
    kids = re.search(rb"/Kids \[([^\]]*)\]", data)[1].split(b"R")
    number = kids[page - 1].split()[0]
    damaged = data.replace(b"\n" + number + b" 0 obj", b"\n" + number + b" 0 oXj")
    assert damaged != data
    return damaged


def current_document(api, sid):
    return api.session_token(sid).document


def first_entry(api, sid):
    return next(n for n in current_document(api, sid).root.iter() if not n.is_folder)


def layered_pdf(pages=2, base_off=False, shown=False, automatic=False, linked=False, twins=0):
    """A black square on every page in one shared layer (switched off unless ``shown``)."""
    pdf = pikepdf.open(io.BytesIO(pages_pdf(pages)))
    layer = pdf.make_indirect(Dictionary(Type=Name.OCG, Name=String("Entwurf")))
    state = Dictionary(Order=Array([layer]))
    if base_off:
        state.BaseState = Name.OFF
    elif not shown:
        state.OFF = Array([layer])
    others = [pdf.make_indirect(Dictionary(Type=Name.OCG, Name=String("Entwurf"))) for _ in range(twins)]
    if others:
        state.ON = Array(others)
    if automatic:  # what Acrobat writes for watermarks and headers
        state.AS = Array([Dictionary(Event=Name.Print, Category=Array([Name.Print]), OCGs=Array([layer]))])
    pdf.Root.OCProperties = Dictionary(OCGs=Array([layer, *others]), D=state)
    for page in pdf.pages:
        page.obj.Resources.Properties = Dictionary({f"/MC{i}": o for i, o in enumerate([layer, *others])})
        page.obj.Contents = Array([page.obj.Contents, pdf.make_stream(
            b"/OC /MC0 BDC 0 g 100 100 300 300 re f EMC")])
    if linked:  # "next page" on every page
        all_pages = [p.obj for p in pdf.pages]
        for page, following in zip(all_pages, all_pages[1:]):
            page.Annots = Array([Dictionary(Type=Name.Annot, Subtype=Name.Link, Rect=[0, 0, 9, 9],
                                            Dest=Array([following, Name.Fit]))])
    out = io.BytesIO()
    pdf.save(out)
    return out.getvalue()


def dark_pages(data):
    """Per page: is the square drawn?"""
    return [sum(im.convert("L").histogram()[:128]) > 20000 for im in render_pdf_to_images(data, 50)]


def counted_leaf(name, data):
    with pikepdf.open(io.BytesIO(data)) as pdf:
        return Node(name=name, original_data=data, pdf_length=len(pdf.pages))


def node_folder(name, *children):
    return Node(name=name, is_folder=True, children=tuple(children))


def saved_bytes(path, *children):
    save_belegtool(Document(node_folder("root", *children)), str(path))
    return path.read_bytes()


# --- forms: one source's /NeedAppearances must not redraw the fields of another ---
def form_with_looks(need, value="Müller"):
    pdf = pikepdf.new()
    pdf.add_blank_page(page_size=(400, 200))
    page = pdf.pages[0].obj
    helv = pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica,
                                        Encoding=Name.WinAnsiEncoding))
    fields = []
    for y, name, kind in ((130, "a", Name.Tx), (80, "b", Name.Tx), (30, "c", Name.Btn)):
        field = pdf.make_indirect(Dictionary(
            Type=Name.Annot, Subtype=Name.Widget, T=String(name), Rect=Array([20, y, 380, y + 30]), F=4,
            P=page, FT=kind, DA=String("/Helv 16 Tf 0 g")))
        if name == "a":
            field.V = String(value)
        if kind == Name.Btn:
            field.Ff = 65536
        if not need:
            look = pdf.make_stream(b"/Tx BMC BT /Helv 16 Tf 0 g 4 8 Td (Betrag 1.234,50 EUR) Tj ET EMC")
            look.Type, look.Subtype, look.BBox = Name.XObject, Name.Form, Array([0, 0, 360, 30])
            look.Resources = Dictionary(Font=Dictionary(Helv=helv))
            field.AP = Dictionary(N=look)
        fields.append(field)
    page.Annots = Array(fields)
    pdf.Root.AcroForm = Dictionary(Fields=Array(fields), DR=Dictionary(Font=Dictionary(Helv=helv)),
                                   DA=String("/Helv 0 Tf 0 g"), NeedAppearances=need)
    out = io.BytesIO()
    pdf.save(out)
    return out.getvalue()


def changed_pdf(data, change):
    with pikepdf.open(io.BytesIO(data)) as pdf:
        change(pdf, pdf.pages[0].Annots[0])
        out = io.BytesIO()
        pdf.save(out)
    return out.getvalue()


# --- saved variants ---
def saved_with_variants(tmp_path):
    from PIL import Image, ImageFilter
    api = CoreApi()
    sid = api.open(None, None)["session"]
    for i in range(3):
        noise = Image.effect_noise((900, 1200), 40).filter(ImageFilter.GaussianBlur(3)).convert("RGB")
        noise.save(tmp_path / f"b{i}.pdf", resolution=100, quality=95)
    resp = api.import_paths(sid, [str(tmp_path / f"b{i}.pdf") for i in range(3)])
    for child in resp["tree"]["children"]:
        assert api.compress_options(sid, child["id"])["options"]
    target = tmp_path / "Mappe.belegtool"
    assert api.save(sid, str(target))["ok"]
    with pikepdf.open(target) as pdf:
        assert len(pdf.attachments) == 3
    return target


def lines_pdf(pages: int, compressed: bool = False) -> bytes:
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pageCompression=1 if compressed else 0)
    for i in range(pages):
        for ln in range(40):
            c.drawString(40, 800 - ln * 18, f"Seite {i} Zeile {ln} lorem ipsum dolor sit amet")
        c.showPage()
    c.save()
    return buf.getvalue()


def numbered_pdf(pages=5):
    b = io.BytesIO()
    c = canvas.Canvas(b)
    for i in range(pages):
        c.drawString(100, 700, f"Seite {i}")
        c.showPage()
    c.save()
    return b.getvalue()


def blank_pages(pages=1, width=200, **save):
    pdf = pikepdf.new()
    for _ in range(pages):
        pdf.add_blank_page(page_size=(width, 200))
    out = io.BytesIO()
    pdf.save(out, **save)
    return out.getvalue()


def write_file(path, data):
    with open(path, "wb") as f:
        f.write(data)
    return str(path)


def repaired_copy(tmp_path, name="dmg.pdf"):
    """A repaired copy of a damaged file: ``(api, session, damaged path, damaged bytes)``."""
    damaged = b"junk-lead\n" + blank_pages()
    path = write_file(tmp_path / name, damaged)
    api = CoreApi()
    refused = api.open(None, path)
    copy = api.repair(refused["repair"][0]["token"])["path"]
    return api, api.open(None, copy)["session"], path, damaged


def words_of(data: bytes) -> str:
    return " ".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(data)).pages)


def import_one(path):
    api = CoreApi()
    sid = api.open()["session"]
    resp = api.import_paths(sid, [str(path)])
    return resp, api._sessions[sid].document


def leaf_texts(doc) -> str:
    return " ".join(words_of(n.current_data or n.original_data)
                    for n in doc.root.iter() if not n.is_folder)


def write_eml(tmp_path, html: bytes, charset: str, attachment=None):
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


@pdfium_locked
def visible_text(data: bytes) -> str:
    """Characters whose box lies on the page, without white space."""
    out = []
    doc = pdfium.PdfDocument(data)
    for page in doc:
        text, (w, h) = page.get_textpage(), page.get_size()
        for i in range(text.count_chars()):
            left, bottom, right, top = text.get_charbox(i)
            if left >= -1 and right <= w + 1 and bottom >= -1 and top <= h + 1:
                out.append(text.get_text_range(i, 1))
    return "".join("".join(out).split())
