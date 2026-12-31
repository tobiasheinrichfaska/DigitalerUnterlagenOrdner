# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Building blocks of the redaction test PDFs (pages, forms, images, secrets) and the checks they share."""
import io
import random
import zlib

import pikepdf
import pypdfium2 as pdfium
from pikepdf import Array, Dictionary, Name, Stream, String

from core.engine import RealEngine
from helpers import pdfium_locked
from redact_support import leaks

ENGINE = RealEngine()
BOX = [(0, 0.05, 0.05, 0.95, 0.95)]
SECRET_PX = bytes((x * 7 + y * 13 + c * 29 + 5) % 256 for y in range(40) for x in range(40) for c in range(3))
S_TEXT, S_FORM = "SECRETPAGETEXT-91", "SECRETFORMTEXT-91"
S_NOTE0, S_POP0 = "SECRETNOTE0-91", "SECRETPOPUP0-91"
S_KIDV, S_KIDT = "SECRETKIDV-91", "SECRETKIDNAME-91"
S_STRUCT, S_OCG = "SECRETSTRUCT-91", "SECRETOCG-91"
SECRETS = [S_TEXT, S_FORM, S_NOTE0, S_POP0, S_KIDV, S_KIDT, S_STRUCT, S_OCG]


def helvetica(pdf):
    return pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))


def text_form(pdf, text, font, own_resources=True):
    s = pdf.make_stream(f"BT /F1 12 Tf 10 10 Td ({text}) Tj ET".encode())
    s.Type, s.Subtype, s.BBox = Name.XObject, Name.Form, Array([0, 0, 300, 50])
    if own_resources:
        s.Resources = Dictionary(Font=Dictionary(F1=font))
    return s


def secret_image(pdf):
    s = pdf.make_stream(zlib.compress(SECRET_PX))
    s.Type, s.Subtype, s.Width, s.Height = Name.XObject, Name.Image, 40, 40
    s.ColorSpace, s.BitsPerComponent, s.Filter = Name.DeviceRGB, 8, Name.FlateDecode
    return s


def save_pdf(pdf):
    b = io.BytesIO()
    pdf.save(b)
    return b.getvalue()


def build_shared(mode):
    """3 pages; ImSecret/FmSecret are used by page 1 only, FmShared by pages 1 and 2."""
    pdf = pikepdf.new()
    font = helvetica(pdf)
    entries = dict(ImSecret=secret_image(pdf), FmSecret=text_form(pdf, S_FORM, font), FmShared=text_form(pdf, "KEEP-SHARED-FORM", font))
    contents = [
        f"q 200 0 0 60 50 600 cm /ImSecret Do Q /FmSecret Do /FmShared Do BT /F1 12 Tf 50 500 Td ({S_TEXT}) Tj ET",
        "/FmShared Do BT /F1 12 Tf 50 500 Td (KEEP-PAGE-ONE) Tj ET",
        "BT /F1 12 Tf 50 500 Td (KEEP-PAGE-TWO) Tj ET",
    ]
    shared = pdf.make_indirect(Dictionary(Font=Dictionary(F1=font), XObject=Dictionary(**entries)))
    for text in contents:
        pg = Dictionary(Type=Name.Page, MediaBox=[0, 0, 612, 792], Contents=pdf.make_stream(text.encode()))
        if mode == "shared_indirect":
            pg.Resources = shared
        elif mode == "direct_each":  # control: every page lists only what it uses
            used = [k for k in entries if f"/{k} " in text + " "]
            pg.Resources = Dictionary(Font=Dictionary(F1=font),
                                      XObject=Dictionary(**{k: entries[k] for k in used}))
        pdf.pages.append(pikepdf.Page(pg))
    if mode == "inherited":
        pdf.Root.Pages.Resources = shared
    return save_pdf(pdf)


def all_stream_bytes(data):
    out = []
    with pikepdf.open(io.BytesIO(data)) as pdf:
        for o in pdf.objects:
            if isinstance(o, pikepdf.Stream):
                for rd in (o.read_bytes, o.read_raw_bytes):
                    try:
                        out.append(rd())
                    except Exception:
                        pass
    return out


def assert_clean(out, texts=SECRETS):
    assert leaks(out, texts) == {}
    assert not any(b == SECRET_PX for b in all_stream_bytes(out)), "the secret image pixels are still in the file"


# --- leak 2: annotation chains -------------------------------------------------------------------
def build_annots():
    pdf = pikepdf.new()
    font = helvetica(pdf)
    for _ in range(3):
        pdf.pages.append(pikepdf.Page(Dictionary(
            Type=Name.Page, MediaBox=[0, 0, 612, 792], Resources=Dictionary(Font=Dictionary(F1=font)),
            Contents=pdf.make_stream(b"BT /F1 12 Tf 50 500 Td (page) Tj ET"))))
    p0, p1, p2 = (p.obj for p in pdf.pages)

    def annot(contents, page, **kw):
        return pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Text, Rect=[10, 10, 30, 30],
                                            Contents=String(contents), P=page, **kw))

    a0 = annot(S_NOTE0, p0)
    pop0 = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Popup, Rect=[40, 10, 90, 60],
                                        Contents=String(S_POP0), Parent=a0, P=p0))
    a0.Popup = pop0
    p0.Annots = Array([a0, pop0])
    a1 = annot("KEEP-REPLY", p1, IRT=a0, RT=Name.R)                       # reply to a note on the burned page
    a2 = annot("KEEP-NOTE2", p1)
    pop2 = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Popup, Rect=[40, 10, 90, 60],
                                        Contents=String("KEEP-POPUP2"), Parent=a2, P=p1))
    a2.Popup = pop2
    stray = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Popup, Rect=[1, 1, 2, 2],
                                         Contents=String("KEEP-STRAY"), Parent=a0, P=p0))  # popup of a burned note
    p1.Annots = Array([a1, a2, pop2, stray])
    a3 = annot("KEEP-REPLY2", p2, IRT=a1, RT=Name.R)                       # reply chain among kept pages
    p2.Annots = Array([a3])
    return save_pdf(pdf)


SEC_V, SEC_T, SEC_A, SEC_P = "SECRETVAL-ABC123", "SECRETNAME-ABC", "SECRETANNOT-ABC", "SECRETPOPUP-ABC"
SEC_D, SEC_IMG, SEC_FORM, SEC_TXT = "SECRETDICT-ABC", "SECRETIMG-ABC", "SECRETFORM-ABC", "SECRETTEXT-ABC"
GRAPH_SECRETS = [SEC_V, SEC_T, SEC_A, SEC_P, SEC_D, SEC_IMG, SEC_FORM, SEC_TXT]


class World:
    """3 tiny pages; page 0 (burned) owns every secret object, pages 1 and 2 are kept."""

    def __init__(self, size=100):
        pdf = self.pdf = pikepdf.new()
        self.font = helvetica(pdf)
        mb = [0, 0, size, size]
        self.p = []
        for i in range(3):
            res = Dictionary(Font=Dictionary(F1=self.font))
            pg = Dictionary(Type=Name.Page, MediaBox=mb, Resources=res,
                            Contents=pdf.make_stream(f"BT /F1 8 Tf 5 50 Td ({SEC_TXT if i == 0 else 'keep%d' % i}) Tj ET".encode()))
            pdf.pages.append(pikepdf.Page(pg))
        p0, p1, p2 = (x.obj for x in pdf.pages)
        self.page0, self.page1, self.page2 = p0, p1, p2
        self.widget = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, FT=Name.Tx, T=String(SEC_T),
                                                   V=String(SEC_V), Rect=[5, 5, 50, 20], F=4, P=p0))
        self.note = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Text, Rect=[60, 5, 70, 15],
                                                 Contents=String(SEC_A), P=p0))
        self.popup = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Popup, Rect=[60, 20, 90, 40],
                                                  Contents=String(SEC_P), Parent=self.note, P=p0))
        self.note.Popup = self.popup
        self.extra = pdf.make_indirect(Dictionary(Foo=String(SEC_D)))
        img = pdf.make_stream(SEC_IMG.encode() * 4)
        img.Type, img.Subtype, img.Width, img.Height = Name.XObject, Name.Image, 4, 4
        img.ColorSpace, img.BitsPerComponent = Name.DeviceGray, 8
        self.img = img
        form = pdf.make_stream(f"BT /F1 6 Tf 1 1 Td ({SEC_FORM}) Tj ET".encode())
        form.Type, form.Subtype, form.BBox = Name.XObject, Name.Form, Array([0, 0, 50, 50])
        self.form = form
        p0.Annots = Array([self.widget, self.note, self.popup])
        p0.Foo = self.extra
        p0.Resources.XObject = Dictionary(Im1=img, Fm1=form)
        p0.Contents = pdf.make_stream(f"BT /F1 8 Tf 5 50 Td ({SEC_TXT}) Tj ET /Im1 Do /Fm1 Do".encode())
        pdf.Root.AcroForm = pdf.make_indirect(Dictionary(Fields=Array([self.widget])))
        self.targets = [self.widget, self.note, self.popup, self.extra, img, form, p0, p0.Contents]

    def link(self, action=None, **kw):
        d = Dictionary(Type=Name.Annot, Subtype=Name.Link, Rect=[1, 1, 30, 10], F=4, **kw)
        if action is not None:
            d.A = action
        return self.pdf.make_indirect(d)

    def keep_annots(self, *annots, page=1):
        (self.page1 if page == 1 else self.page2).Annots = Array(list(annots))

    def data(self):
        return save_pdf(self.pdf)


def out_secrets(out, secrets=GRAPH_SECRETS):
    """Secrets found anywhere in the file: raw, every object's text form, decoded and raw stream bytes."""
    needles = [s.encode() for s in secrets]
    hits = set()
    with pikepdf.open(io.BytesIO(out)) as pdf:
        blobs = [out]
        for o in pdf.objects:
            try:
                blobs.append(o.unparse())
            except Exception:
                pass
            if isinstance(o, pikepdf.Stream):
                for rd in (o.read_bytes, o.read_raw_bytes):
                    try:
                        blobs.append(rd())
                    except Exception:
                        pass
    for s, n in zip(secrets, needles):
        if any(n in b for b in blobs):
            hits.add(s)
    return hits


def redact(data):
    return ENGINE.redact(data, BOX, False, ())  # NO markers: the normal UI path


CORNER = [(0, 0.05, 0.05, 0.5, 0.2)]
SEC = "SECRETMARK9x"


def redact_corner(data):
    return ENGINE.redact(data, CORNER, False, ())  # no markers: the normal UI path


def base_pages(n=2):
    pdf = pikepdf.Pdf.new()
    for _ in range(n):
        pdf.add_blank_page(page_size=(612, 792))
    font = pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))
    for p in pdf.pages:
        p.obj.Resources = Dictionary(Font=Dictionary(F1=font))
    return pdf


TOP = [(0, 0.0, 0.0, 1.0, 0.3)]


def redact_top(data, regions=TOP):
    return ENGINE.redact(data, regions, False, ())  # no markers: the normal UI path


def two_pages_with_text(n=2):
    pdf = pikepdf.Pdf.new()
    for _ in range(n):
        pdf.add_blank_page(page_size=(612, 792))
    return pdf


def random_image(pdf, kind, size=120):
    rnd = random.Random(7)
    raw = bytes(rnd.randrange(256) for _ in range(size * size * 3))
    if kind == "jpeg":
        from PIL import Image
        buf = io.BytesIO()
        Image.frombytes("RGB", (size, size), raw).save(buf, "JPEG")
        st = Stream(pdf, buf.getvalue())
        st.Filter = Name.DCTDecode
    else:
        st = Stream(pdf, zlib.compress(raw))
        st.Filter = Name.FlateDecode
    st.Type, st.Subtype = Name.XObject, Name.Image
    st.Width = st.Height = size
    st.ColorSpace, st.BitsPerComponent = Name.DeviceRGB, 8
    return pdf.make_indirect(st)


TITLE_SECRET = "ZQSECRETZQ"
BAR = [(0, 0.05, 0.05, 0.6, 0.12)]


def three_pages():
    pdf = pikepdf.Pdf.new()
    for _ in range(3):
        pdf.add_blank_page(page_size=(612, 792))
    return pdf


@pdfium_locked
def render_page(data, i, scale=1):
    d = pdfium.PdfDocument(data)
    try:
        return d[i].render(scale=scale).to_pil().convert("RGB")
    finally:
        d.close()


PAGE_2 = [(1, 0.0, 0.0, 1.0, 1.0)]  # burns page 1 of 5


def text_doc(n=5):
    pdf = pikepdf.Pdf.new()
    for _ in range(n):
        pdf.add_blank_page(page_size=(612, 792))
    return pdf


TOP_STRIP = [(0, 0.0, 0.0, 1.0, 0.2)]


def three_blank_pages(n=3):
    pdf = pikepdf.Pdf.new()
    for _ in range(n):
        pdf.add_blank_page(page_size=(300, 300))
    return pdf


PAGE_1 = [(0, 0.0, 0.0, 1.0, 1.0)]


def blank_pages(n=2):
    pdf = pikepdf.Pdf.new()
    for _ in range(n):
        pdf.add_blank_page(page_size=(300, 300))
    return pdf


def text_pages(n=2):
    pdf = pikepdf.Pdf.new()
    font = pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))
    for _ in range(n):
        pg = pdf.make_indirect(Dictionary(Type=Name.Page, MediaBox=Array([0, 0, 300, 300]),
                                          Contents=pdf.make_stream(b"BT /F1 12 Tf 10 10 Td (hello) Tj ET"),
                                          Resources=Dictionary(Font=Dictionary(F1=font))))
        pdf.pages.append(pikepdf.Page(pg))
    return pdf


def all_bytes(out: bytes) -> bytes:
    with pikepdf.open(io.BytesIO(out)) as p:
        b = io.BytesIO()
        p.save(b, object_stream_mode=pikepdf.ObjectStreamMode.disable,
               stream_decode_level=pikepdf.StreamDecodeLevel.generalized, compress_streams=False)
    return out + b.getvalue()
