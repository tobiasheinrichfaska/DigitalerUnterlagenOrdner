# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Test-only helpers for the redaction ("Schwärzung") tests: a PDF that carries a
distinct marker string in every place a leak could hide, and INDEPENDENT leak checks
(pdfium text, pypdf text, raw bytes, every decompressed stream / object, UTF-16BE and
hex spellings) that do not share code with the product's own self-check."""

import io
import zlib

import pikepdf
from pikepdf import Array, Dictionary, Name, String
from PIL import Image

M = {
    "text": "MARK-TEXT-7f3a",
    "outline": "MARK-OUTLINE-7f3a",
    "info": "MARK-INFO-7f3a",
    "info16": "MARK-INFO16-7f3a",
    "xmp": "MARK-XMP-7f3a",
    "annot": "MARK-ANNOT-7f3a",
    "form": "MARK-FORM-7f3a",
    "attach": "MARK-ATTACH-7f3a",
    "image": "MARK-IMAGE-7f3a",
    "pagemeta": "MARK-PAGEMETA-7f3a",
}
ALL_MARKERS = tuple(M.values())
KEEP_TEXT = "KEEP-TEXT-PAGE-TWO"
KEEP_FORM = "KEEP-FORM-VALUE"

# Letter page, the secret text sits at baseline y=700 pt, 24 pt Helvetica.
# Box as fractions of the visible page (top-left origin) that covers it.
TEXT_BOX = (0.10, 0.08, 0.60, 0.14)


def _font(pdf):
    return pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))


def _field(pdf, font, name, value, rect, page):
    ap = pikepdf.Stream(pdf, f"/Tx BMC BT /Helv 12 Tf 2 4 Td ({value}) Tj ET EMC".encode())
    ap["/Type"] = Name.XObject
    ap["/Subtype"] = Name.Form
    ap["/BBox"] = Array([0, 0, rect[2] - rect[0], rect[3] - rect[1]])
    ap["/Resources"] = Dictionary(Font=Dictionary(Helv=font))
    w = pdf.make_indirect(Dictionary(
        Type=Name.Annot, Subtype=Name.Widget, FT=Name.Tx, T=String(name), V=String(value),
        DA=String("/Helv 12 Tf 0 g"), Rect=Array(rect), F=4, P=page.obj,
        AP=Dictionary(N=pdf.make_indirect(ap))))
    return w


def make_marker_pdf() -> bytes:
    """3 pages: [0] secret text + image + annotation + form field, [1] keep text + form
    field + page-level /Metadata /PieceInfo /Thumb, [2] keep text + a dead-after-copy GoTo link."""
    pdf = pikepdf.Pdf.new()
    font = _font(pdf)
    form_fields = []
    for i in range(3):
        pdf.add_blank_page(page_size=(612, 792))
    p0, p1, p2 = pdf.pages

    # --- page 0 ---------------------------------------------------------
    im = Image.new("RGB", (60, 60))
    im.putdata([(x * 4 % 256, y * 4 % 256, 128) for y in range(60) for x in range(60)])
    buf = io.BytesIO()
    im.save(buf, "JPEG", comment=M["image"].encode())
    img = pikepdf.Stream(pdf, buf.getvalue())
    img.Type, img.Subtype, img.Width, img.Height = Name.XObject, Name.Image, 60, 60
    img.ColorSpace, img.BitsPerComponent, img.Filter = Name.DeviceRGB, 8, Name.DCTDecode
    p0.obj.Resources = Dictionary(Font=Dictionary(F1=font), XObject=Dictionary(Im1=img))
    p0.obj.Contents = pdf.make_stream(
        f"BT /F1 24 Tf 72 700 Td ({M['text']}) Tj ET "
        f"q 144 0 0 144 72 400 cm /Im1 Do Q "
        f"BT /F1 14 Tf 72 300 Td (page one body) Tj ET".encode())
    annot = pdf.make_indirect(Dictionary(
        Type=Name.Annot, Subtype=Name.Text, Rect=Array([400, 700, 420, 720]),
        Contents=String(M["annot"]), T=String("annotator"), P=p0.obj, F=4))
    w0 = _field(pdf, font, "secret", M["form"], [72, 600, 272, 620], p0)
    p0.obj.Annots = Array([annot, w0])
    p0.obj.PieceInfo = Dictionary(App=Dictionary(Private=String(M["pagemeta"])))
    form_fields.append(w0)

    # --- page 1 ---------------------------------------------------------
    p1.obj.Resources = Dictionary(Font=Dictionary(F1=font))
    p1.obj.Contents = pdf.make_stream(f"BT /F1 24 Tf 72 700 Td ({KEEP_TEXT}) Tj ET".encode())
    w1 = _field(pdf, font, "keep", KEEP_FORM, [72, 600, 272, 620], p1)
    p1.obj.Annots = Array([w1])
    form_fields.append(w1)
    p1.obj.Metadata = pikepdf.Stream(pdf, f"<x:xmpmeta>{M['pagemeta']}</x:xmpmeta>".encode())
    p1.obj.PieceInfo = Dictionary(App=Dictionary(Private=String(M["pagemeta"])))
    thumb = pikepdf.Stream(pdf, f"{M['pagemeta']}".encode().ljust(12, b" "))
    thumb.Type, thumb.Subtype, thumb.Width, thumb.Height = Name.XObject, Name.Image, 2, 2
    thumb.ColorSpace, thumb.BitsPerComponent = Name.DeviceGray, 8
    p1.obj.Thumb = thumb

    # --- page 2 ---------------------------------------------------------
    p2.obj.Resources = Dictionary(Font=Dictionary(F1=font))
    p2.obj.Contents = pdf.make_stream(b"BT /F1 24 Tf 72 700 Td (PAGE-THREE) Tj ET")
    link = pdf.make_indirect(Dictionary(
        Type=Name.Annot, Subtype=Name.Link, Rect=Array([72, 690, 200, 720]),
        A=Dictionary(S=Name.GoTo, D=Array([p0.obj, Name.Fit]))))
    uri = pdf.make_indirect(Dictionary(
        Type=Name.Annot, Subtype=Name.Link, Rect=Array([72, 650, 200, 680]),
        A=Dictionary(S=Name.URI, URI=String("https://example.org/"))))
    p2.obj.Annots = Array([link, uri])

    pdf.Root.AcroForm = pdf.make_indirect(Dictionary(
        Fields=Array(form_fields), DA=String("/Helv 12 Tf 0 g"),
        DR=Dictionary(Font=Dictionary(Helv=font))))

    # --- document level -------------------------------------------------
    with pdf.open_metadata(set_pikepdf_as_editor=False, update_docinfo=False) as meta:
        meta["dc:title"] = M["xmp"]
    with pdf.open_outline() as outline:
        outline.root.append(pikepdf.OutlineItem(M["outline"], 0))
    pdf.attachments[M["attach"] + ".txt"] = pikepdf.AttachedFileSpec(
        pdf, (M["attach"] + " secret attachment payload").encode(), mime_type="text/plain")

    pdf.docinfo["/Title"] = String(M["info"])
    pdf.docinfo["/Author"] = String(b"\xfe\xff" + M["info16"].encode("utf-16-be"))
    out = io.BytesIO()
    # object streams on: strings in dictionaries are NOT visible to a plain byte search
    pdf.save(out, object_stream_mode=pikepdf.ObjectStreamMode.generate)
    return out.getvalue()


# --------------------------------------------------------------------------- #
# independent leak checks
# --------------------------------------------------------------------------- #

def _needles(marker: str):
    spellings = {
        marker.encode("utf-8"),
        marker.encode("utf-16-be"), b"\xfe\xff" + marker.encode("utf-16-be"),
        marker.encode("utf-16-le"),
    }
    out = set(spellings)
    for s in spellings:
        out.add(s.hex().upper().encode())
        out.add(s.hex().lower().encode())
    return out


def _decompressed_blobs(pdf_bytes: bytes):
    """Everything inside the file, once with every stream inflated and every object unparsed."""
    blobs = [pdf_bytes]
    with pikepdf.open(io.BytesIO(pdf_bytes)) as pdf:
        for obj in pdf.objects:
            try:
                blobs.append(obj.unparse())
            except Exception:
                pass
            if isinstance(obj, pikepdf.Stream):
                for reader in (obj.read_bytes, obj.read_raw_bytes):
                    try:
                        blobs.append(reader())
                    except Exception:
                        pass
        try:
            for name, spec in pdf.attachments.items():
                blobs.append(name.encode("utf-8"))
                blobs.append(spec.get_file().read_bytes())
        except Exception:
            pass
    return blobs


def pdfium_text(pdf_bytes: bytes) -> str:
    import pypdfium2 as pdfium
    from belegtool_compress import raster
    with raster._pdfium_call(False):  # pdfium is not thread safe; the API's prefetch threads use it too
        doc = pdfium.PdfDocument(pdf_bytes)
        try:
            parts = []
            for i in range(len(doc)):
                page = doc[i]
                tp = page.get_textpage()
                parts.append(tp.get_text_range())
                tp.close()
                page.close()
            return "\n".join(parts)
        finally:
            doc.close()


def pypdf_text(pdf_bytes: bytes) -> str:
    from pypdf import PdfReader
    return "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(pdf_bytes)).pages)


def leaks(pdf_bytes: bytes, markers=ALL_MARKERS) -> dict:
    """``{channel: [markers found]}`` — empty dict when nothing leaks."""
    found = {}
    t1, t2 = pdfium_text(pdf_bytes), pypdf_text(pdf_bytes)
    hit = [m for m in markers if m in t1]
    if hit:
        found["pdfium_text"] = hit
    hit = [m for m in markers if m in t2]
    if hit:
        found["pypdf_text"] = hit
    blobs = _decompressed_blobs(pdf_bytes)
    raw = [m for m in markers if any(n in blobs[0] for n in _needles(m))]
    if raw:
        found["raw_bytes"] = raw
    deep = [m for m in markers if any(n in b for b in blobs[1:] for n in _needles(m))]
    if deep:
        found["decompressed"] = deep
    return found


def naive_overlay(pdf_bytes: bytes, page: int, box) -> bytes:
    """What a careless tool does: paint a black rectangle ON TOP, leave everything underneath."""
    x0, y0, x1, y1 = box
    with pikepdf.open(io.BytesIO(pdf_bytes)) as pdf:
        pg = pdf.pages[page]
        mb = [float(v) for v in pg.obj.MediaBox]
        w, h = mb[2] - mb[0], mb[3] - mb[1]
        rect = (x0 * w, (1 - y1) * h, (x1 - x0) * w, (y1 - y0) * h)
        extra = pdf.make_stream(("q 0 g %f %f %f %f re f Q" % rect).encode())
        old = pg.obj.Contents
        pg.obj.Contents = Array([old, extra]) if not isinstance(old, Array) else Array(list(old) + [extra])
        out = io.BytesIO()
        pdf.save(out)
        return out.getvalue()


def render(pdf_bytes: bytes, page: int, dpi: int = 200):
    from belegtool_compress import raster
    with raster.open_pdf(pdf_bytes) as doc:
        return doc.render(page, dpi)


def page_sizes(pdf_bytes: bytes):
    from belegtool_compress import raster
    with raster.open_pdf(pdf_bytes) as doc:
        return [doc.page_size(i) for i in range(doc.page_count)]


def rd(api, session, node_id, regions, mode="replace", rasterize_all=False, markers=(), confirmed=False):
    """Test helper: the two-step confirmation of the public API (``confirmed=True`` = the user clicked)."""
    r = api._redact_entry(session, node_id, regions, mode, rasterize_all, markers)
    if confirmed is True and r.get("code") == "needs_confirmation" and r.get("confirmation"):
        r = api._redact_entry(session, node_id, regions, mode, rasterize_all, markers, r["confirmation"])
    return r
