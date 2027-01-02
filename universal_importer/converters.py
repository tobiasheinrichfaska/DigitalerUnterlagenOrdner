# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Stateless per-format converters: each turns one file (path or text/bytes)
into a single PDF (`ConvertedPDF`). No detection/dispatch logic lives here — the
`UniversalImporter` class decides *which* converter to call.
"""

import base64
import bisect
import codecs
import contextlib
import ctypes
import gc
import html as html_entities
import io
import math
import os
import re
import struct
import tempfile
import threading
import unicodedata
import uuid
import zipfile
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Optional, Union

import pikepdf
import pythoncom
import win32com.client
from PIL import Image, ImageChops, ImageOps, UnidentifiedImageError
from pi_heif import register_heif_opener
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from reportlab.lib.utils import ImageReader
from reportlab.platypus.doctemplate import BaseDocTemplate
from reportlab.platypus.flowables import CondPageBreak, HRFlowable, KeepTogether, PageBreak, Spacer
from reportlab.platypus.paraparser import ABag
from reportlab.platypus.tables import Table
from xhtml2pdf import pisa
from xhtml2pdf import parser as pisa_parser
from xhtml2pdf import reportlab_paragraph as pisa_paragraph
from xhtml2pdf import tables as pisa_tables
from xhtml2pdf import tags as pisa_tags
from xhtml2pdf import util as pisa_util
from xhtml2pdf.builders import block as pisa_block
from xhtml2pdf.builders import flex as pisa_flex
from xhtml2pdf.builders.flex import table_column_widths
from xhtml2pdf.builders.position import PageArea, PositionAnchor
from xhtml2pdf.builders.printmarks import MarkedCanvas
from xhtml2pdf.util import _coverage as font_coverage
from xhtml2pdf.default import DEFAULT_CSS
from xhtml2pdf.reportlab_paragraph import Paragraph, _handleBulletWidth
from xhtml2pdf.xhtml2pdf_reportlab import PmlBaseDoc, PmlFlowingCell, PmlKeepInFrame, PmlTable

from infra.latin_text import NOT_CP1252, to_cp1252
from infra.limits import BOMB_CAP_BYTES, unsupported_zip_member
from infra.log_config import logger
from . import office_process
from .html_fields import show_fields
from .html_styles import printed_styles


@dataclass
class ConvertedPDF:
    name: str
    data: io.BytesIO
    warning: Optional[str] = None  # content imported only partly: shown to the user


def passthrough(path: str) -> ConvertedPDF:
    with open(path, "rb") as f:
        return ConvertedPDF(name=os.path.basename(path), data=io.BytesIO(f.read()))


# S-2 (r20): Pillow's own bomb limit is 178 MP (89 MP only warns) — a 13000x13000 PNG
# (~500 KB) would still decode to ~2.3 GiB RSS. Check the header size BEFORE decoding.
MAX_IMAGE_PIXELS = 100_000_000


def _clear_pixels_16(img: Image.Image) -> Optional[Image.Image]:
    """Mask of the pixels a 16-bit grey PNG declares transparent (one grey value), compared in all 16 bits."""
    value = img.info.get("transparency")
    if img.mode != "I;16" or not isinstance(value, int):
        return None
    raw = img.tobytes()
    low, high = (Image.frombytes("L", img.size, raw[i::2]).point([255 * (v == byte) for v in range(256)])
                 for i, byte in enumerate(divmod(value, 256)[::-1]))
    return ImageChops.darker(low, high)


def _read_16_bit_planes(img: Image.Image) -> None:
    """Pillow reads the colours of an uncompressed TIFF that keeps them in separate planes ("R", "G", "B") as 8 bit
    even if they have 16: the picture came striped and shifted, without a word (audit 95). Before the first load."""
    if img.format != "TIFF" or set(img.tag_v2.get(258) or ()) != {16}:
        return
    order = "B" if img.tag_v2.prefix == b"MM" else "L"
    planes = [tile for tile in img.tile if tile.codec_name == "raw" and tile.args[0] in tuple("RGBACMYK")]
    if planes and img.mode == "CMYK":
        raise SyntaxError("no 16-bit reader for planes of CMYK")
    img.tile = [tile._replace(args=(f"{tile.args[0]};16{order}", *tile.args[1:])) if tile in planes else tile
                for tile in img.tile]


def _to_rgb(img: Image.Image) -> Image.Image:
    """Apply EXIF orientation and flatten transparency onto WHITE (a plain
    convert("RGB") shows the colour stored under alpha=0, often black)."""
    negative = img.format == "TIFF" and img.mode == "I;16" and img.tag_v2.get(262) == 0  # zero is white
    _read_16_bit_planes(img)
    img = ImageOps.exif_transpose(img)
    if img.mode in ("I;16", "I;16L", "I;16B", "I;16N", "I"):
        # R3N-5 / Y-3: 16-bit grey (scanner PNG/TIFF) must be SCALED to 8 bit; convert("RGB")
        # clips (40000 -> white, 200 -> ~black). 32-bit "I" is scaled the same way when it
        # exceeds 8 bit.
        clear = _clear_pixels_16(img)
        if img.mode == "I;16B":
            img = img.convert("I").point(lambda v: v * (1 / 256), "L")  # Pillow cannot scale this mode itself
        elif img.mode != "I" or img.getextrema()[1] > 255:
            img = img.point(lambda v: v * (1 / 256), "L")
        img = img.convert("RGB")
        if negative:
            img = ImageOps.invert(img)
        if clear:
            img.paste((255, 255, 255), mask=clear)
        return img
    if img.mode in ("RGBA", "LA", "PA", "RGBa", "La") or "transparency" in img.info:
        rgba = (img.convert("LA") if img.mode == "La" else img).convert("RGBA")  # Pillow knows no direct way
        bg = Image.new("RGB", rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.getchannel("A"))
        return bg
    return img.convert("RGB")


_A4_W, _A4_H = 595.28, 841.89


def _pixel_ratio(img: Image.Image, turned: bool) -> float:
    """Height of one pixel in pixel widths: a fax has 204 dpi across but 98 dpi down."""
    try:
        across, down = (float(v) for v in img.info["dpi"])
        ratio = across / down
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        return 1.0
    if not 0.2 < ratio < 5 or abs(ratio - 1) < 0.02:  # implausible, or a rounding of square pixels
        return 1.0
    return 1 / ratio if turned else ratio


# EXIF orientation -> how the picture as stored lies in its upright box (PDF matrix of the unit square)
_TURNED = {2: (-1, 0, 0, 1, 1, 0), 3: (-1, 0, 0, -1, 1, 1), 4: (1, 0, 0, -1, 0, 1), 5: (0, -1, -1, 0, 1, 1),
           6: (0, -1, 1, 0, 0, 1), 7: (0, 1, 1, 0, 0, 0), 8: (0, 1, -1, 0, 1, 0)}
_UPRIGHT = (1, 0, 0, 1, 0, 0)


def _jpeg_bytes(path: str, img: Image.Image) -> bytes:
    """The file; of one with several pictures (MPO, written by many phones) the first."""
    with open(path, "rb") as f:
        data = f.read()
    if img.format != "MPO":
        return data
    try:
        first = data[:int(img.mpinfo[0xB002][0]["Size"])]
    except (AttributeError, KeyError, IndexError, TypeError, ValueError):
        return data
    # the size is stale once a program added metadata: never cut inside the picture
    return first if first.rstrip(b"\0").endswith(b"\xff\xd9") else data


@contextlib.contextmanager
def _damage_in_german():
    """A picture cut off while copying: Pillow's own message is English. A disk that fails keeps its error."""
    try:
        yield
    except (OSError, SyntaxError) as exc:
        if getattr(exc, "errno", None) is not None:
            raise
        raise ValueError("beschädigte oder ungültige Datei") from None


def _image_to_a4_pdf(path: str) -> io.BytesIO:
    """One A4 page (portrait/landscape by image shape) with the image fitted
    and centred, never distorted/cropped. Lossless sources stay Flate;
    a JPEG keeps its original DCT bytes and is turned on the page as its EXIF tag says:
    unpacked, one phone photo takes 15 times the room."""
    # never by its name: Pillow maps such a file, for a turned TIFF with width and height already exchanged
    with open(path, "rb") as file:
        return _a4_page(path, file)


def _a4_page(path: str, file) -> io.BytesIO:
    import zlib

    try:
        src = Image.open(file)  # lazy: reads the header only
    except Image.DecompressionBombError:
        raise ValueError("Bild zu groß (Pixel)")
    except UnidentifiedImageError:
        raise ValueError("beschädigte oder ungültige Datei") from None
    if src.size[0] * src.size[1] > MAX_IMAGE_PIXELS:
        src.close()
        raise ValueError("Bild zu groß (mehr als 100 Megapixel)")
    with _damage_in_german():
        orientation = src.getexif().get(0x0112, 1)  # of a PNG it reads the whole picture
    raw_jpeg = None
    stored = src.size
    if src.format in ("JPEG", "MPO") and src.mode in ("RGB", "L"):
        raw_jpeg = _jpeg_bytes(path, src)
    ratio = _pixel_ratio(src, turned=orientation in (5, 6, 7, 8))
    grey = src.mode in ("L", "1", "I;16", "I", "LA")
    with _damage_in_german():
        img = _to_rgb(src)
    if grey:
        img = img.convert("L")
    w, h = img.size
    shown_h = h * ratio
    pw, ph = (_A4_W, _A4_H) if shown_h >= w else (_A4_H, _A4_W)
    scale = min(pw / w, ph / shown_h)
    dw, dh = w * scale, shown_h * scale
    x, y = (pw - dw) / 2, (ph - dh) / 2

    pdf = pikepdf.new()
    if raw_jpeg is not None:
        stream = pikepdf.Stream(pdf, raw_jpeg)
        stream.Filter = pikepdf.Name.DCTDecode
    else:
        stream = pikepdf.Stream(pdf, zlib.compress(img.tobytes(), 6))
        stream.Filter = pikepdf.Name.FlateDecode
    stream.Type = pikepdf.Name.XObject
    stream.Subtype = pikepdf.Name.Image
    stream.Width, stream.Height = stored if raw_jpeg is not None else (w, h)
    stream.ColorSpace = pikepdf.Name.DeviceGray if img.mode == "L" else pikepdf.Name.DeviceRGB
    stream.BitsPerComponent = 8
    page = pdf.add_blank_page(page_size=(pw, ph))
    page.Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary(Im0=stream))
    a, b, c, d, e, f = _TURNED.get(orientation, _UPRIGHT) if raw_jpeg is not None else _UPRIGHT
    page.Contents = pikepdf.Stream(
        pdf, f"q {dw:.4f} 0 0 {dh:.4f} {x:.4f} {y:.4f} cm {a} {b} {c} {d} {e} {f} cm /Im0 Do Q".encode())
    buffer = io.BytesIO()
    pdf.save(buffer)
    buffer.seek(0)
    return buffer


def standard_image(path: str) -> ConvertedPDF:
    return ConvertedPDF(name=os.path.basename(path) + ".pdf", data=_image_to_a4_pdf(path))


def modern_image(path: str) -> ConvertedPDF:
    register_heif_opener()
    return ConvertedPDF(name=os.path.basename(path) + ".pdf", data=_image_to_a4_pdf(path))


# Text/HTML are rendered line by line (reportlab/xhtml2pdf) — far costlier per byte
# than archive extraction — so they get their own, much lower budget plus a page cap.
TEXT_CAP_BYTES = 20 * 1024 * 1024
MAX_TEXT_PAGES = 2000


def _exceeds_byte_cap(data: Union[str, bytes]) -> bool:
    """True if a text/HTML payload is over the decoded BYTE budget. Bytes are
    measured directly; a str is measured by its UTF-8 byte length — a str's char
    count is a unit mismatch against a byte cap (a multibyte str of N chars can be
    several N bytes). The char count short-circuits the encode: chars > cap already
    implies bytes > cap (UTF-8 is ≥ 1 byte/char), so the encode only runs when the
    string is already within the cap by characters (bounded work)."""
    _cap = min(BOMB_CAP_BYTES, TEXT_CAP_BYTES)
    if isinstance(data, (bytes, bytearray)):
        return len(data) > _cap
    return len(data) > _cap or len(data.encode("utf-8")) > _cap


_META_CHARSET = re.compile(rb"<meta[^>]+charset\s*=\s*[\"']?\s*([\w.:-]+)", re.I)


codecs.register_error("beleg.cp1252", lambda e: (e.object[e.start:e.end].decode("cp1252", "replace"), e.end))


def _damaged_utf8(data: bytes) -> Optional[str]:
    """UTF-8 with a few bytes that are none (cut off, a line of another program pasted in): only these are
    read as cp1252. None if most of the non-ASCII characters are damaged: then it never was UTF-8."""
    text = data.decode("utf-8", "replace")
    bad = text.count("\ufffd")
    if len(text) - len(text.encode("ascii", "ignore")) <= 2 * bad:
        return None
    return data.decode("utf-8", "beleg.cp1252")


def _utf16_without_bom(data: bytes) -> Optional[str]:
    """The codec if at least every second character has a zero as its upper byte and next to none as its lower one.
    Zeros in both are an 8-bit text padded with them (cut off by a crash, fixed fields)."""
    data = data.rstrip(b"\0")
    for codec, upper, lower in (("utf-16-le", data[1::2], data[::2]), ("utf-16-be", data[::2], data[1::2])):
        if upper.count(0) * 2 > len(upper) and lower.count(0) * 10 <= upper.count(0):
            return codec
    return None


def _decode_text(data: bytes, html: bool = False) -> str:
    """BOM (UTF-8/UTF-16) -> that; HTML: non-ASCII bytes that are valid UTF-8, else the
    declared <meta charset> (a mail body arrives re-encoded as UTF-8 with its old <meta>,
    and legacy 8-bit text is practically never valid UTF-8); else UTF-8, also with single
    damaged bytes; else cp1252 (typical German Windows .txt). Cyrillic/CJK stay unsupported
    (Helvetica/WinAnsi only)."""
    data = bytes(data)
    if data.startswith(b"\xef\xbb\xbf"):
        return data.decode("utf-8-sig", errors="replace")
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    utf16 = _utf16_without_bom(data) if b"\0" in data else None
    if utf16:
        return data.decode(utf16, errors="replace")
    if html:
        if not data.isascii():
            try:
                return data.decode("utf-8")
            except UnicodeDecodeError:
                damaged = _damaged_utf8(data)
                if damaged is not None:
                    return damaged
        m = _META_CHARSET.search(data[:4096])
        if m:
            try:
                label = codecs.lookup(m.group(1).decode("ascii")).name
                # as browsers do (WHATWG): Latin-1/ASCII labels mean Windows-1252, and a <meta>
                # that is readable as ASCII proves that the file is not UTF-16/32
                if label in ("iso8859-1", "ascii"):
                    return data.decode("cp1252", errors="replace")
                if not label.startswith(("utf-16", "utf-32")):
                    return data.decode(label)
            except (LookupError, UnicodeDecodeError):
                pass
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return _damaged_utf8(data) or data.decode("cp1252", errors="replace")


def _decode_html(b: bytes) -> str:
    return _decode_text(b, html=True)


# Control / bidi-override / zero-width characters removed from imported text and names.
# A translate table (not a regex range) keeps the intent explicit and is faster.
_BIDI_AND_ZW = list(range(0x200B, 0x2010)) + list(range(0x202A, 0x202F)) + list(range(0x2066, 0x206A)) + [0xFEFF]
_CTRL_DELETE = dict.fromkeys(
    [c for c in range(0x20) if c not in (0x09, 0x0A, 0x0D)] + [0x7F, 0xAD] + _BIDI_AND_ZW)  # 0xAD: a soft hyphen, only where a word may be divided
# Vertical tab, form feed, NEL and the Unicode separators end a line or a page: "A\fB" must not become "AB".
_CTRL_DELETE.update(dict.fromkeys((0x0B, 0x0C, 0x85, 0x2028, 0x2029), "\n"))
_NAME_CTRL_DELETE = dict.fromkeys(list(range(0x20)) + [0x7F] + _BIDI_AND_ZW)
_TXT_MAX_CHARS = 1_000_000   # layout is O(n) per char in Python: ~3 s per MB
_HTML_MAX_BYTES = 2 * 1024 * 1024
_HTML_MAX_DEPTH = 200        # xhtml2pdf is quadratic in nesting depth / element count
_HTML_MAX_TAGS = 50_000       # ~0.3 ms/tag in xhtml2pdf: worst case measured < ~25 s
_HTML_VOID = frozenset("br hr img input meta link area base col embed param source track wbr".split())
# R10-1: the payload alphabet can never contain markup ('<', '>', quotes, whitespace), so
# stripping a data: payload can not swallow tags the converter would still see.
_DATA_URI_RE = re.compile(r"data:[a-z0-9+/.;=_-]{0,100},[A-Za-z0-9+/=%._-]{64,}", re.I)
_RAW_TAG_RE = re.compile(r"<(/?)([A-Za-z][A-Za-z0-9:_-]*)")
# Implied end tags (HTML parsing model): a start tag of the key closes an open element of
# the values (searched from the top of the stack, stopping at a scope barrier).
_P_CLOSERS = frozenset(
    "address article aside blockquote center details dir div dl fieldset figure footer form "
    "h1 h2 h3 h4 h5 h6 header hr li main menu nav ol p pre section table ul dd dt".split())
_IMPLIED = {
    "li": ({"li"}, {"ul", "ol", "menu", "dir"}),
    "dt": ({"dt", "dd"}, {"dl"}),
    "dd": ({"dt", "dd"}, {"dl"}),
    "tr": ({"tr", "td", "th"}, {"table", "thead", "tbody", "tfoot"}),
    "td": ({"td", "th"}, {"table", "tr"}),
    "th": ({"td", "th"}, {"table", "tr"}),
    "thead": ({"thead", "tbody", "tfoot", "tr", "td", "th", "caption", "colgroup"}, {"table"}),
    "tbody": ({"thead", "tbody", "tfoot", "tr", "td", "th", "caption", "colgroup"}, {"table"}),
    "tfoot": ({"thead", "tbody", "tfoot", "tr", "td", "th", "caption", "colgroup"}, {"table"}),
    "caption": ({"colgroup", "caption"}, {"table"}),
    "colgroup": ({"colgroup", "caption"}, {"table"}),
    "option": ({"option"}, {"select"}),
    "optgroup": ({"option", "optgroup"}, {"select"}),
}


class _DepthChecker(HTMLParser):
    """Counts tags and the REAL nesting depth (optional end tags auto-close)."""

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.stack = []
        self.tags = 0

    def _count(self):
        self.tags += 1
        if self.tags > _HTML_MAX_TAGS:
            raise ValueError("HTML-Datei zu komplex (zu groß)")

    def _pop_to(self, targets, barriers):
        # Close down to the OUTERMOST matching open element inside the scope (a new <tr>
        # closes the open <td> AND its <tr>), stopping at a scope barrier.
        low = None
        for i in range(len(self.stack) - 1, -1, -1):
            t = self.stack[i]
            if t in targets:
                low = i
            elif t in barriers:
                break
        if low is not None:
            del self.stack[low:]

    def handle_starttag(self, tag, attrs):
        self._count()
        if tag in _HTML_VOID:
            return
        if tag in _P_CLOSERS and self.stack and self.stack[-1] == "p":
            self.stack.pop()
        rule = _IMPLIED.get(tag)
        if rule:
            self._pop_to(*rule)
        self.stack.append(tag)
        if len(self.stack) > _HTML_MAX_DEPTH:
            raise ValueError("HTML-Datei zu tief verschachtelt (zu groß)")

    def handle_startendtag(self, tag, attrs):
        self._count()

    def handle_endtag(self, tag):
        self._count()
        if tag in self.stack:
            while self.stack.pop() != tag:
                pass


def _strip_data_uris(html: str) -> str:
    """Inline ``data:`` payloads (images in e-mail bodies) are neutralised by the link guard
    and are not markup: exclude them from the size / complexity measurement."""
    return _DATA_URI_RE.sub("data:,", html)


def sanitize_node_name(name, strip_path: bool = True, max_len: int = 200) -> str:
    """A safe display name: basename (both separators), no control/bidi chars, <=200 chars."""
    n = str(name or "")
    if strip_path:
        n = n.replace("\\", "/").rsplit("/", 1)[-1]
    n = n.translate(_NAME_CTRL_DELETE).strip()
    if n in ("", ".", ".."):
        return "Datei"
    return n[:max_len]


def _check_html_complexity(html: str) -> None:
    checker = _DepthChecker()
    checker.feed(html)
    checker.close()
    # R10-1: html.parser treats <script>/<style>/<textarea> as CDATA while html5lib (SVG
    # foreign content) does not. Second, context-free pass over the raw markup — the
    # stricter of both verdicts wins.
    raw = _DepthChecker()
    for m in _RAW_TAG_RE.finditer(html):
        tag = m.group(2).lower()
        if m.group(1):
            raw.handle_endtag(tag)
        else:
            gt = html.find(">", m.end(), m.end() + 4096)
            if gt > 0 and html[gt - 1] == "/":
                raw.handle_startendtag(tag, ())
            else:
                raw.handle_starttag(tag, ())


_LOST_CHARS_NOTE = "Einige Zeichen sind im PDF nicht darstellbar und erscheinen als „?“"
_CUT_NOTE = "Text gekürzt – die Datei ist zu lang für den Import"
_UNSEEN_NOTE = "Ein Teil des Textes ist nicht lesbar – bitte mit der Originaldatei vergleichen"
_PICTURES_NOTE = "Bilder aus eigenen Dateien fehlen – die Seite bei Bedarf im Browser als PDF drucken und importieren"
_READABLE_PT = 4
_HTML_CHAR_RE = re.compile(r"&(?:#\d{1,7}|#[xX][0-9a-fA-F]{1,6}|[a-zA-Z][a-zA-Z0-9]{1,31});|" + NOT_CP1252)


# Greek, mathematical signs, arrows, ticks: xhtml2pdf draws them in the two built-in symbol fonts.
_HTML_DRAWABLE = frozenset(map(chr, font_coverage("Symbol") | font_coverage("ZapfDingbats")))


def _printable_html(html: str) -> tuple:
    """`to_cp1252` for a page: characters written as entities (&minus;, &#305;) included, and a
    stand-in such as "[x]" never becomes markup."""

    def fold(match) -> str:
        char = html_entities.unescape(match.group())
        if char in _HTML_DRAWABLE:
            return match.group()
        shown, _ = to_cp1252(char, match.string[match.start() - 1:match.start()])
        if shown == char:
            return match.group()  # drawable (or markup such as &lt;): stays an entity
        return html_entities.escape(shown)

    text = _HTML_CHAR_RE.sub(fold, unicodedata.normalize("NFC", html).expandtabs(4))
    shown = "".join(c for c in _html_plain_text(html) if c not in _HTML_DRAWABLE)
    return text, to_cp1252(shown)[1]  # only a loss the reader sees counts


def _notes(**shown) -> Optional[str]:
    """The warning made of the notes that apply (the UI splits it at "; ")."""
    texts = {"cut": _CUT_NOTE, "unseen": _UNSEEN_NOTE, "pictures": _PICTURES_NOTE, "lost": _LOST_CHARS_NOTE}
    return "; ".join(texts[key] for key, applies in shown.items() if applies) or None


def txt_to_pdf(text: Union[str, bytes], name: str = "text.pdf") -> ConvertedPDF:
    # Cap before decode/render: an oversized text file would otherwise pin the
    # worker (the wrap + per-page canvas work is linear but unbounded). Mirrors
    # the archive/email bomb cap so a single huge .txt can't DoS the import.
    if _exceeds_byte_cap(text):
        raise ValueError("Textdatei zu groß")
    if isinstance(text, bytes):
        text = _decode_text(bytes(text))
    text = text.translate(_CTRL_DELETE)
    truncated = len(text) > _TXT_MAX_CHARS
    if truncated:
        text = text[:_TXT_MAX_CHARS] + "\n\n[Text gekürzt: Datei zu groß für den Import]"
    text, lost = to_cp1252(text.expandtabs(4))

    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4
    margin = 50
    font_name, font_size = "Helvetica", 10
    max_width = width - 2 * margin
    c.setFont(font_name, font_size)
    y = height - margin
    pages = 1

    def _wrap(line: str) -> list:
        # Wrap by MEASURED width, not a fixed character count — a long line (e.g. a
        # plain-text e-mail body) must neither be truncated nor run off the page edge
        # (off-page glyphs are clipped → effectively lost). An empty line stays one
        # blank row. Width is accumulated PER CHARACTER (Helvetica has no kerning in
        # reportlab's canvas, so stringWidth is additive) — O(n), not the O(n²) of
        # re-measuring the whole prefix each step.
        if not line:
            return [""]
        # The break goes to the last space of the row; only a word longer than a row is cut.
        out, cur, cur_w = [], "", 0.0
        space, space_w = 0, 0.0  # end of the last space after a word: position and width up to there
        for ch in line:
            ch_w = c.stringWidth(ch, font_name, font_size)
            if cur and cur_w + ch_w > max_width:
                if ch == " ":
                    out.append(cur)
                    cur, cur_w, space = "", 0.0, 0
                    continue
                if space:
                    out.append(cur[:space])
                    cur, cur_w = cur[space:], cur_w - space_w
                else:
                    out.append(cur)
                    cur, cur_w = "", 0.0
                space = 0
            cur += ch
            cur_w += ch_w
            if ch == " " and not cur.isspace():
                space, space_w = len(cur), cur_w
        out.append(cur)
        return out

    for line in text.rstrip().splitlines():
        for chunk in _wrap(line):
            if y < margin:
                pages += 1
                if pages > MAX_TEXT_PAGES:
                    raise ValueError("Textdatei zu groß")
                c.showPage()
                c.setFont(font_name, font_size)  # font resets on a new page
                y = height - margin
            c.drawString(margin, y, chunk)
            y -= 14

    c.save()
    buffer.seek(0)
    return ConvertedPDF(name=name, data=buffer, warning=_notes(cut=truncated, lost=lost))


# Harmloser Ersatz für jede blockierte Ressource: ein 1×1-transparentes PNG als data:-URI.
# WICHTIG: ``None`` zurückzugeben blockiert in xhtml2pdf NICHTS — ``pisaFileObject`` fällt bei
# falsy Callback-Ergebnis auf die ORIGINAL-URI zurück (Sicherheitsreview 2026-11-25, H-1:
# Remote-Abruf + Einbetten lokaler Dateien trotz „Blockade"). Darum liefern wir einen
# self-contained Platzhalter, der nie ein Netzwerk-/Dateisystemziel hat.
_BLOCKED_PLACEHOLDER = (
    "data:image/png;base64,"
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4//8/AwAI/AL+p5qgoAAAAABJRU5ErkJggg=="
)


def _picture_to_show(picture: Image.Image) -> Optional[str]:
    """The picture as a browser shows it, if reportlab would draw it white (16 bit) or lying on its side."""
    deep = picture.mode.startswith("I")
    if not deep and picture.getexif().get(0x0112, 1) not in _TURNED:
        return None
    kind = "JPEG" if picture.format in ("JPEG", "MPO") else "PNG"
    out = io.BytesIO()
    shown = _to_rgb(picture)
    (shown.convert("L") if deep else shown).save(out, kind, quality=95)
    return f"data:image/{kind.lower()};base64,{base64.b64encode(out.getvalue()).decode()}"


def block_remote_link(uri: str, rel: str):
    """link_callback für xhtml2pdf: erlaubt NUR selbst-enthaltene Inline-
    Ressourcen (``data:`` / ``cid:``); alles andere wird durch einen inerten
    ``data:``-Platzhalter ersetzt (nie ``None`` — siehe ``_BLOCKED_PLACEHOLDER``).

    Blockiert damit zwei Klassen von Angriffen aus einer importierten
    HTML-/E-Mail-Datei:
      1. Remote-URLs (``http(s)://``, ``//``) → kein Netzwerkaufruf, keine
         Tracking-Pixel / SSRF.
      2. **Lokale Pfade** (``file://``, absolute/relative Pfade) → eine
         bösartige Mail mit ``<img src="file:///C:/.../geheim.pdf">`` kann
         keine lokale Datei laden und in das erzeugte PDF einbetten
         (Local File Inclusion / Datenabfluss beim Teilen des Exports).
    """
    u = (uri or "").strip().lower()
    if u.startswith("data:") and ";base64," in u:
        # Pixel cap for EVERY base64 data: URI, whatever MIME it claims (R3N-4: the loader
        # sniffs the content, so octet-stream / empty MIME bypassed the image/* check).
        # Size is read lazily, no decode.
        try:
            raw = base64.b64decode(uri.strip().split(",", 1)[1], validate=False)
            with Image.open(io.BytesIO(raw)) as im:
                if im.size[0] * im.size[1] > MAX_IMAGE_PIXELS:
                    return _BLOCKED_PLACEHOLDER
                return _picture_to_show(im) or uri
        except Image.DecompressionBombError:
            return _BLOCKED_PLACEHOLDER
        except Exception:
            pass  # not a Pillow-readable raster (e.g. svg) -> unchanged behaviour
        return uri
    if u.startswith(("data:", "cid:")):
        return uri  # self-contained inline content only
    return _BLOCKED_PLACEHOLDER  # block remote + local/file/relative


class _TooManyPages(Exception):
    pass


class _PlainText(HTMLParser):
    """The readable text of an HTML page: no scripts/styles, one line per block."""

    _SKIP = frozenset(("script", "style", "title"))
    _BREAKS = _P_CLOSERS | {"br", "tr", "body"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self._skipping = 0

    def handle_starttag(self, tag, attrs):
        if tag in self._SKIP:
            self._skipping += 1
        elif tag in self._BREAKS:
            self.parts.append("\n")
        elif tag in ("td", "th"):
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in self._SKIP:
            self._skipping = max(0, self._skipping - 1)
        elif tag in self._BREAKS:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self._skipping:
            self.parts.append(data)


class _ShownText(_PlainText):
    """... without what a mail hides (preview text, a second copy for phones) or no page shows."""

    _HIDDEN = re.compile(r"display\s*:\s*none|visibility\s*:\s*(?:hidden|collapse)", re.I)
    _HIDDEN_CLASS = re.compile(r"\.([\w-]+)\s*\{[^{}]*display\s*:\s*none", re.I)
    _SKIP = _PlainText._SKIP | {"select", "noscript", "template"}

    def __init__(self):
        super().__init__()
        self._classes = set()  # hidden by a style sheet
        self._hidden = None  # [tag, how many of it are open]

    def handle_starttag(self, tag, attrs):
        if self._hidden:
            self._hidden[1] += tag == self._hidden[0]
        elif tag not in _HTML_VOID and self._hides(dict(attrs)):
            self._hidden = [tag, 1]
        super().handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        super().handle_endtag(tag)
        if self._hidden and tag == self._hidden[0]:
            self._hidden[1] -= 1
            if not self._hidden[1]:
                self._hidden = None

    def _hides(self, attrs) -> bool:
        return bool("hidden" in attrs or self._HIDDEN.search(attrs.get("style") or "")
                    or self._classes.intersection((attrs.get("class") or "").split()))

    def handle_data(self, data):
        if self.lasttag == "style":
            self._classes.update(self._HIDDEN_CLASS.findall(data))
        if not self._hidden:
            super().handle_data(data)


def _html_plain_text(html: str, reader=_PlainText) -> str:
    parser = reader()
    parser.feed(html)
    parser.close()
    lines = (" ".join(line.split()) for line in "".join(parser.parts).split("\n"))
    return "\n".join(line for line in lines if line)


_PLAIN_TEXT_NOTE = "[Die HTML-Ansicht konnte nicht erstellt werden – nur der Text, ohne Formatierung und Bilder.]"


def _text_fallback(html: str, name: str, reason: str, lost: bool) -> ConvertedPDF:
    """A page that cannot be laid out keeps its TEXT; without any text it is refused (the
    caller then keeps the original) instead of being replaced by a placeholder page."""
    text = _html_plain_text(html)
    if not text:
        raise ValueError(f"HTML konnte nicht dargestellt werden ({reason})")
    result = txt_to_pdf(f"{_PLAIN_TEXT_NOTE}\n\n{text}", name=name)
    notes = [result.warning or _notes(lost=lost)]
    result.warning = (f"HTML konnte nicht dargestellt werden ({reason}) – nur der Text wurde "
                      "übernommen, ohne Formatierung und Bilder")
    result.warning = "; ".join(filter(None, [result.warning, *notes]))
    return result


# A line that cannot be broken (<pre>, white-space:nowrap, a long link) ran off the page.
# xhtml2pdf knows none of the newer blocks: taken as part of a line, they lost their ground (white text on
# white paper) and stuck together.
# The last rule matches nothing: xhtml2pdf gives an element the style of a brother that differs only in an
# attribute no rule names, so one coloured cell had coloured its whole row, or lost its colour.
_HTML_CSS = DEFAULT_CSS + """
html { overflow-wrap: break-word; }
header, footer, nav, main, article, section, aside, figure, figcaption, details, summary, hgroup, search, dialog { display: block; }
[hidden], template { display: none; }
none[bgcolor][type] { color: black; }
"""
# A style attribute that would switch this off again (xhtml2pdf knows no !important here).
_NO_BREAK_RE = re.compile(r"(<[^<>]*?\b(?:overflow|word)-wrap\s*:\s*)normal\b", re.I)

_PAGE_LINK_RE = re.compile(r"""(<a\b(?:[^<>"']|"[^"]{0,4000}"|'[^']{0,4000}')*?\s)href\s*=\s*"""
                           r"""(?:"\s*(?:#|&#35;)[^"]*"|'\s*(?:#|&#35;)[^']*'|(?:#|&#35;)[^\s>]*)""", re.I)

_INLINE_BLOCK_RE = re.compile(r"(\bdisplay\s*:\s*)inline-block\b", re.I)

_cells = threading.local()


def _cell_content(content) -> list:
    """Without page breaks (one inside a cell made xhtml2pdf drop the whole cell) and without what is to be
    kept together: a cell with such a part could not be cut, and the page was refused."""
    return [part for item in content if not isinstance(item, (PageBreak, CondPageBreak))
            for part in (_cell_content(item._content) if isinstance(item, KeepTogether) else [item])]


class _TallCell(PmlFlowingCell):
    """Goes on over pages, but only in a row that fits no page."""


_ROW_FITS_PT = 780
_NARROW_PERCENT = 3


class _AtLeast(float):
    """A row height as the page names it: the least, as in a browser. Taken as the exact one (Word and Outlook
    write it into every cell) the text ran over the rows below. A measured row has a plain number."""


_NOTHING_TO_SEE = re.compile(r"[\s\u00ad\u034f\u200b-\u200f\u2060\ufeff]*")


def _needs_more(content, height) -> bool:
    """May this part of a cell be seen beyond `height`? Blank spacer rows keep the height they were given."""
    if isinstance(content, (list, tuple)):
        return any(_needs_more(part, height) for part in content)
    if isinstance(content, Table):
        return any(_needs_more(row, height) for row in content._cellvalues)
    if hasattr(content, "_content"):
        return _needs_more(content._content, height)
    if isinstance(content, Paragraph):
        return any(not _NOTHING_TO_SEE.fullmatch(getattr(frag, "text", "") or "")
                   or (getattr(getattr(frag, "cbDefn", None), "height", None) or 0) > height
                   for frag in content.frags)
    if isinstance(content, str) or content is None:
        return not _NOTHING_TO_SEE.fullmatch(content or "")
    return not isinstance(content, (HRFlowable, Spacer))


def _only_text(content) -> bool:
    """No picture, which gives way if it takes half of the table: it can be drawn smaller."""
    if isinstance(content, (list, tuple)):
        return all(_only_text(part) for part in content)
    if isinstance(content, Table):
        return _only_text(content._cellvalues)
    if hasattr(content, "_content"):
        return _only_text(content._content)
    if isinstance(content, Paragraph):
        return not any(getattr(getattr(frag, "cbDefn", None), "width", None) for frag in content.frags)
    return isinstance(content, (str, Spacer, HRFlowable)) or content is None


def _has_table(content) -> bool:
    """Unlike a picture, a table in a cell does not give way: its columns would stand beside the sheet."""
    if isinstance(content, (list, tuple)):
        return any(_has_table(part) for part in content)
    return isinstance(content, Table) or _has_table(getattr(content, "_content", ()))


class _Table(PmlTable):
    """xhtml2pdf's table, with only the row cut that has to be, and the other rows left as they are.

    A column of a few percent means "as narrow as its content" and gets the room of its longest word;
    taken literally it held one letter a line. One no wider than its padding, for which the whole page
    was refused, gets the same."""

    def _calc(self, availWidth, availHeight):  # noqa: N803
        self._spanRects = {}  # else a table with spans is drawn at the places of its first layout
        asked = self._argH
        least = {i: float(h) for i, h in enumerate(asked)
                 if isinstance(h, _AtLeast) and _needs_more(self._cellvalues[i], h)}
        if not least:
            super()._calc(availWidth, availHeight)
            return
        self._argH = [None if i in least else h for i, h in enumerate(asked)]
        self._minRowHeights = [least.get(i, 0) for i in range(len(asked))]
        try:
            super()._calc(availWidth, availHeight)
        finally:
            self._argH, self._minRowHeights = asked, None
        # the rows behind the end of the page were not measured: what is left of the table still has to know
        self._rowHeights = [asked[i] if h is None else h for i, h in enumerate(self._rowHeights)]

    def _wrapInside(self, availWidth, availHeight):  # noqa: N802,N803
        if not hasattr(self, "_asked"):
            self._asked = list(self._colWidths), getattr(self, "totalWidth", availWidth)
        elif availWidth != self._laid_out_at:
            # reportlab computes the places of the columns once, xhtml2pdf keeps the widths of the first time,
            # and that is often a trial at another width: amounts stood beside their column or the sheet
            self._argW[:], self.totalWidth = self._asked
            self._colWidths, self._width_calculated_once = self._argW, None
        self._laid_out_at = availWidth
        return super()._wrapInside(self._widen_narrow_columns(availWidth), availHeight)

    def _widen_narrow_columns(self, available) -> float:
        """The room the table then needs: more than `available` if the padding alone is wider."""
        widths = self._colWidths  # changed in place, as xhtml2pdf does
        narrow = [i for i, w in enumerate(widths) if isinstance(w, str) and float(w[:-1]) <= _NARROW_PERCENT]
        total = self._normWidth(getattr(self, "totalWidth", None), available)
        declared = [None if w is None else self._normWidth(w, total) for w in widths]
        padding = [max((style.leftPadding + style.rightPadding for value, style in zip(values, styles)
                        if value and not isinstance(value, str)), default=-1)
                   for values, styles in zip(zip(*self._cellvalues), zip(*self._cellStyles))]

        def below(points, least) -> set:
            unset = points.count(None)
            share = max(total / 100, (total - sum(w for w in points if w is not None)) / unset) if unset else 0
            return {i for i, w in enumerate(points) if (share if w is None else w) < least[i]}

        def crushed(points) -> set:
            return below(points, [each + 0.02 for each in padding])

        def widened(wide) -> list:
            points = [needed[i] + spare if i in wide else w for i, w in enumerate(declared)]
            rest = sum(w for i, w in enumerate(points) if w is not None and i not in wide)
            room = total - sum(points[i] for i in wide)
            if rest > room > 0:  # the others give way
                points = [w if w is None or i in wide else w * room / rest for i, w in enumerate(points)]
            return points

        wide = crushed(declared)
        needed = table_column_widths(self, self.canv, [w if isinstance(w, str) else None for w in widths], spans=True)[0]
        self._make_room_beside_pictures(needed, total)
        left = total - sum(needed)  # a table in a table was given half a point for all of its columns
        spare = min(0.5, left / len(needed)) if left > 0 else 0.5  # against rounding
        # as in a browser, no column is narrower than its longest word, if there is room for all of them
        words, more = set(), below(declared, needed)
        while more:
            words |= more
            points = widened(words)
            more = below(points, needed) - words
        if words and sum(w or 0 for w in points) <= total + 0.01 and all(
                needed[i] < total / 2 or self._text_column(i) or any(_has_table(row[i]) for row in self._cellvalues)
                for i in words):
            share = (total - sum(w or 0 for w in points)) / max(1, points.count(None))
            # an empty column would be given a hundredth of the table, for which the words had to give way
            widths[:] = [max(0.01, share) if w is None and share < total / 100 else w for w in points]
            return available
        wide.update(i for i in narrow if declared[i] < needed[i] < total / 2)
        while wide:
            points = widened(wide)
            if crushed(points) <= wide:
                widths[:] = points
                taken = sum(total / 100 if w is None else w for w in points)
                if taken <= total + 0.01:
                    break
                self.totalWidth = taken
                return max(available, taken)
            wide |= crushed(points)
        return available

    def _text_column(self, i) -> bool:
        return all(_only_text(row[i]) for row in self._cellvalues)

    def _make_room_beside_pictures(self, needed, total) -> None:
        """Columns with pictures take less than asked for (changed in `needed`) if the words of the others do not
        fit beside them: a letterhead beside a picture as wide as the page had one letter a line."""
        pictures = {i for i in range(len(needed)) if not self._text_column(i)}
        wanted = sum(needed[i] for i in pictures)
        room = total - sum(needed) + wanted - len(needed) / 2
        if total / 2 <= room < wanted:
            for i in pictures:
                needed[i] *= room / wanted

    def _flowsAt(self, availHeight) -> bool:  # noqa: N802,N803 - xhtml2pdf's names
        if not super()._flowsAt(availHeight):
            return False
        row = self._getFirstPossibleSplitRowPosition(availHeight, ignoreSpans=1)
        cells = [item for cell in self._cellvalues[row]
                 for item in (cell if isinstance(cell, (list, tuple)) else [cell])]
        return (self._rowHeights[row] > _ROW_FITS_PT
                or any(isinstance(c, PmlFlowingCell) and not isinstance(c, _TallCell) for c in cells))

    def _splitInsideRow(self, availWidth, availHeight) -> list:  # noqa: N802,N803
        cut = self._getFirstPossibleSplitRowPosition(availHeight, ignoreSpans=1)
        by_row, self.splitByRow = self.splitByRow, 0  # else it splits before the row: a second head on this page
        try:
            parts = super()._splitInsideRow(availWidth, availHeight)
        finally:
            self.splitByRow = by_row
        for part in parts:
            part.splitByRow = by_row
        if len(parts) == 2:  # every row was aligned at the top, not only the one that is cut
            repeated = self._repeatCount()
            if parts[0]._nrows == cut:  # cut between two rows, yet both were to be measured anew
                parts[0]._argH[-1], parts[1]._argH[repeated] = self._argH[cut - 1], self._argH[cut]
            rest = [*range(repeated), *range(cut, self._nrows)]
            for part, rows in zip(parts, (range(cut + 1), rest)):
                for styles, row in zip(part._cellStyles, rows):
                    if row != cut:
                        for style, own in zip(styles, self._cellStyles[row]):
                            style.valign = own.valign
        return parts


def _table_cell(maxWidth=0, maxHeight=0, mode="shrink", content=()):  # noqa: N803 - reportlab's names
    """What xhtml2pdf puts a table cell in. Its own choice shrinks a cell taller than the page
    until it fits (a mail in one layout table: 2 pt print); a tall cell goes on over pages."""
    content = _cell_content(content)
    if getattr(_cells, "flowing", False):
        return _TallCell(content)
    return PmlKeepInFrame(maxWidth=maxWidth, maxHeight=maxHeight, mode=mode, content=content)


def _table_in_cell(content):
    """What xhtml2pdf puts a cell in that holds a table: this way the page breaks beside it stayed, and with a
    `rowspan` the whole cell was gone (audit round 101)."""
    return PmlFlowingCell(_cell_content(content))


# The page is 785 pt high inside its margins; a taller picture cannot be cut, so its cell with all
# the text in it would be shrunk instead (a phone screenshot: 1.5 pt print).
_MAX_PICTURE_PT = 700


def _inline_picture(**attrs):
    """The fragment xhtml2pdf puts an inline picture in, no taller than a page."""
    image = attrs.get("image")
    if image is None:
        return ABag(**attrs)
    if image.drawHeight > _MAX_PICTURE_PT:
        image.drawWidth *= _MAX_PICTURE_PT / image.drawHeight
        image.drawHeight = _MAX_PICTURE_PT
        attrs.update(width=image.drawWidth, height=image.drawHeight, fontSize=image.drawHeight)
    return ABag(**attrs)


class _PictureTag(pisa_tags.pisaTagIMG):
    def start(self, c):
        for side in ("width", "height"):
            # xhtml2pdf reads a percentage of a style as 0 pt: the other side or the picture itself decides
            if str(getattr(c.frag, side, None)).endswith("%"):
                setattr(c.frag, side, None)
        if getattr(self.attr.src, "uri", None) == _BLOCKED_PLACEHOLDER:
            if not (self.attr.height or c.frag.height):
                c.frag.height = "1px"  # else a square as wide as the missing banner
            source = self.node.getAttribute("src").strip().lower()
            if source and not source.startswith(("http:", "https:", "//", "data:", "#", "about:", "blob:")):
                _cells.file_picture = True
        super().start(c)


class _Rule(HRFlowable):
    """The line of an <hr>, whose width may be written as in a style ("600px", "auto")."""

    def __init__(self, width="100%", **look):
        width = str(width).strip()
        if not re.fullmatch(r"\d*\.?\d+%?", width):
            width = pisa_util.getSize(width) or "100%"
        super().__init__(width=width, **look)

    def minWidth(self):  # noqa: N802 - reportlab's name; its own answer is the text "100%"
        return 0


class _TableTag(pisa_tables.pisaTagTABLE):
    def start(self, c):
        """The foot belongs below the rows, wherever it is written: HTML 4 wanted it in front of them."""
        for foot in [child for child in self.node.childNodes if getattr(child, "tagName", "") == "tfoot"]:
            self.node.appendChild(foot)
        super().start(c)

    def end(self, c):
        """Without the columns behind the last one a cell starts in: a colspan of 99 is how mails say "all of
        them", and the 95 nobody filled took the room of the others."""
        table = c.tableData
        reached = {}
        for x, y in table.span:
            reached.setdefault(y, set()).add(x)
        last = max((i for i, width in enumerate(table.colw) if width is not None), default=0)
        for y, row in enumerate(table.data):
            x = -1
            for _cell in row:
                x += 1
                while x in reached.get(y, ()):
                    x += 1
            last = max(last, x)
        table.span = [(x, y) for x, y in table.span if x <= last]
        del table.colw[last + 1:]
        table.col_empty_width = {x: width for x, width in table.col_empty_width.items() if x <= last}
        table.styles = [(name, (min(first[0], last), first[1]), (min(end[0], last), end[1]), *rest)
                        for name, first, end, *rest in table.styles]
        super().end(c)


def _row_height(value=None):
    """A share of a height nobody named is no height: as a text it made reportlab refuse the page."""
    height = None if str(value).strip().endswith("%") else _xhtml2pdf_height(value)
    if height is None or getattr(_cells, "no_heights", False):
        return None
    _cells.named_height = True
    return _AtLeast(height)


def _keep_with_next(doc, flowables):
    """What nothing follows cannot be kept with the next: taller than a page, it was moved on for ever."""
    flowables[-1].keepWithNext = 0
    BaseDocTemplate.handle_keepWithNext(doc, flowables)


def _paragraph_widths(paragraph, style) -> tuple:
    """Least and best width of a paragraph with its marker and its indented first line: without them an
    <li> in a row (flex, inline-block) was too narrow for its words and amounts, which then broke."""
    room = [0.0]
    _handleBulletWidth(getattr(paragraph, "bulletText", None), style, room)
    more = max(0, style.firstLineIndent) - room[0]
    return tuple(width + more for width in _xhtml2pdf_paragraph_widths(paragraph, style))


def _content_widths(content, canv) -> tuple:
    """Least and best width of what stands below each other. xhtml2pdf laid a box with a padding out "without
    an end" for it, and the table in the box kept that: its amounts were drawn millions of points aside."""
    sizes = [item.content_widths(canv) if hasattr(item, "content_widths") else
             _xhtml2pdf_content_widths([item], canv) for item in content] or [(0, 0)]
    low, high = map(max, zip(*sizes))
    return min(low, high), high


def _stack_flowables(content, width, canv, *height) -> tuple:
    """With the marks that say where a "position:absolute" or "relative" box stands: they have no height
    and were left out, and a label in the corner of a card (flex, inline-block) was never painted."""
    entries, total = _xhtml2pdf_stack_flowables(content, width, canv, *height)
    if not any(isinstance(item, PositionAnchor) for item in content):
        return entries, total
    for anchor in content[::-1]:  # the last line of the box stays the one it stands on in its row
        if not isinstance(anchor, PositionAnchor):
            break
        anchor.above = entries[-1].flowable if entries else None
    left = {id(entry.flowable): entry for entry in entries}
    return [pisa_flex.StackEntry(item, 0, 0, 0, 0) if isinstance(item, PositionAnchor) else left[id(item)]
            for item in content if isinstance(item, PositionAnchor) or id(item) in left], total


def _last_baseline(flowable):
    return _xhtml2pdf_last_baseline(getattr(flowable, "above", flowable))


def _flex_item_content(item):
    """What is to be kept together has no width of its own here and cost the whole page its layout."""
    item.content = _cell_content(item.content)
    _xhtml2pdf_flex_item(item)


def _inline_box_wrap(box, width, height):
    """Asked for its best width ("without an end"), a box of "width:100%" took that as its basis and lay
    millions of points beside the sheet. A browser takes such a percentage as "auto"; laid out, the box then is
    a share of its own words, which stand out of it there. Here it gets the room of the longest one."""
    box.content = _cell_content(box.content)
    named = box.css_width
    if width > pisa_flex.LARGE / 2 and named.kind == "percent":
        box.css_width, box.follows_content = pisa_flex.AUTO, True
    elif named.kind == "percent" and getattr(box, "follows_content", False) and _only_text(box.content):
        least = pisa_flex.content_widths(box.content, getattr(box, "canv", None))[0]
        if named.resolve(width) < least:
            box.css_width = pisa_flex.CSSLength("length", least)
    try:
        return _xhtml2pdf_inline_box_wrap(box, width, height)
    finally:
        box.css_width = named


def _add_empty(table, x, y):
    """In the order of the columns, in which xhtml2pdf puts them in: a rowspan right of a colspan had pushed
    the amount behind it out of the table. And once: where two of them cross, one place is taken."""
    at = bisect.bisect_left(table.span, (x, y))
    if table.span[at:at + 1] != [(x, y)]:
        table.span.insert(at, (x, y))


_MAX_ADDED_PAGES = 50


def _shows_something(entry, canvas, area) -> bool:
    """An empty box and one pushed off the sheet ("left:-9999px", to hide it) ask for no page of their own.
    Laid out by the painting itself, only without the ink: a table keeps the columns of its first layout."""
    box, seen = entry.box, []
    box.drawOn = lambda _canvas, x, _y: seen.append(area.x - box.width < x < area.x + area.width)
    try:
        entry.paint(canvas, 0, area, 0)
    finally:
        del box.drawOn
    return all(seen) and any(
        item.height > 2 or isinstance(item.flowable, PositionAnchor) for item in box._entries)


def _end_build(doc):
    """Pages behind the end of the text for the boxes that stand further down ("position:absolute;
    top:1100px"): xhtml2pdf paints each on the page it falls on, and a page that never came was no loss to it."""
    first = getattr(doc, "pisaInitialBlock", None) or PageArea.of_template(doc.pageTemplate)
    missing = [(1 + int((entry._length("top", first.height) or 0) // first.height), entry)
               for entry in getattr(doc, "pisaPositioned", ())
               if entry.box is not None and entry.mode == "absolute" and entry.container is None]
    wanted = [page for page, entry in missing if page > doc.page and _shows_something(entry, doc.canv, first)]
    limit = max(doc.page, 1) + _MAX_ADDED_PAGES
    _cells.too_far = any(page > limit for page in wanted)
    pages = max((page for page in wanted if page <= limit), default=0)
    doc.canv._doctemplate = doc  # reportlab takes it away when the text ends, but the boxes ask for it
    try:
        while doc.page < pages:
            if not doc._hanging:
                doc.handle_pageBreak()
            doc._emptyPages = 0  # not the endless layout reportlab looks for
            doc.clean_hanging()
        BaseDocTemplate._endBuild(doc)
    finally:
        del doc.canv._doctemplate


# A picture smaller than this is repeated as a bigger one: a dot took hundreds of thousands of steps.
_TILE_PX = 256
_TILE_MAX_PX = 4_000_000  # of the bigger one: a strip of 1 x 2 million pixels took 7 GB


def _background_reader(source):
    return None if str(getattr(source, "uri", "")) == _BLOCKED_PLACEHOLDER else _xhtml2pdf_background_reader(source)


def _draw_background(canvas, reader, *box, natural, repeat="repeat", **place):
    kind = str(repeat).strip().lower()
    size = reader.getSize()
    times = [max(1, -(-_TILE_PX // max(1, side))) if kind in ("repeat", f"repeat-{axis}") else 1
             for side, axis in zip(size, "xy")]
    if times != [1, 1] and size[0] * times[0] * size[1] * times[1] <= _TILE_MAX_PX:
        if not hasattr(reader, "_beleg_tiles"):
            reader._beleg_tiles = {}
        if kind not in reader._beleg_tiles:
            tile = reader._image.convert("RGBA")
            sheet = Image.new("RGBA", (size[0] * times[0], size[1] * times[1]))
            for left in range(0, sheet.width, size[0]):
                for top in range(0, sheet.height, size[1]):
                    sheet.paste(tile, (left, top))
            reader._beleg_tiles[kind] = ImageReader(sheet)
        reader = reader._beleg_tiles[kind]
        natural = tuple(side * count for side, count in zip(natural, times))
    _xhtml2pdf_draw_background(canvas, reader, *box, natural=natural, repeat=repeat, **place)


class _ObjectWord(str):
    """What a picture or a box writes into its line: nothing, and yet a word."""

    def __bool__(self):
        return True


def _bookmark_page(canvas, *args, **more) -> None:
    """What shows through (or lies under the text) is drawn as a form, in which reportlab sets no bookmark: a
    faded heading cost the whole page its layout (audit round 101). The place meant is the page in either case."""
    if canvas._formData:
        canvas._doc.inObject = None
    _xhtml2pdf_bookmark_page(canvas, *args, **more)


def _line_words(frags) -> list:
    """Only text counted as a word, and a line is broken behind a word: pictures and the columns of a newsletter
    (inline-block) went on beside the sheet; in a centred block the first of them was gone (audit round 89)."""
    words = _xhtml2pdf_line_words(frags)
    behind_object = False
    for word in words:
        frag = word[1][0]
        is_object = bool(getattr(getattr(frag, "cbDefn", None), "width", 0))
        if is_object:
            word[1] = (frag, _ObjectWord())
            if behind_object:  # the space counted between two words is not there: two halves fill the line
                word[0] -= pisa_paragraph.stringWidth(" ", frag.fontName, frag.fontSize) + 0.01
        behind_object = is_object
    return words


_xhtml2pdf_bookmark_page = MarkedCanvas.bookmarkPage
_xhtml2pdf_line_words = pisa_paragraph._getFragWords
_xhtml2pdf_height = pisa_tables._height
_xhtml2pdf_paragraph_widths = pisa_flex._paragraph_widths
_xhtml2pdf_content_widths = pisa_flex.content_widths
_xhtml2pdf_stack_flowables = pisa_flex.stack_flowables
_xhtml2pdf_flex_item = pisa_flex.FlexItem.__post_init__
_xhtml2pdf_inline_box_wrap = pisa_flex.InlineBox.wrap
_xhtml2pdf_last_baseline = pisa_flex.flowable_last_baseline
_xhtml2pdf_background_reader = pisa_util.getBackgroundImageReader
_xhtml2pdf_draw_background = pisa_util.drawBackgroundImage

pisa_paragraph._getFragWords = _line_words
pisa_tags.ABag = _inline_picture
pisa_tags.HRFlowable = _Rule
pisa_parser.pisaTagIMG = _PictureTag
pisa_parser.pisaTagTABLE = _TableTag
pisa_tables.PmlKeepInFrame = _table_cell
pisa_tables.PmlFlowingCell = _table_in_cell
pisa_tables.PmlTable = _Table
pisa_tables._height = _row_height
pisa_util.getBackgroundImageReader = _background_reader
pisa_util.drawBackgroundImage = _draw_background
pisa_flex._paragraph_widths = _paragraph_widths
pisa_flex.content_widths = pisa_block.content_widths = _content_widths
pisa_flex.stack_flowables = _stack_flowables
pisa_flex.flowable_last_baseline = _last_baseline
pisa_flex.FlexItem.__post_init__ = _flex_item_content
pisa_flex.InlineBox.wrap = _inline_box_wrap
pisa_tables.TableData.add_empty = _add_empty
PmlBaseDoc.handle_keepWithNext = _keep_with_next
PmlBaseDoc._endBuild = _end_build
MarkedCanvas.bookmarkPage = _bookmark_page


def _overprinted(boxes) -> bool:
    """Does a text lie over another one? `boxes`: (left, bottom, right, top) of the texts of one page."""
    active: list = []
    for left, bottom, right, top in sorted(boxes, key=lambda box: box[1]):
        active = [box for box in active if box[3] > bottom]
        for other in active:
            width = min(right, other[2]) - max(left, other[0])
            height = min(top, other[3]) - bottom
            smaller = min((right - left) * (top - bottom), (other[2] - other[0]) * (other[3] - other[1]))
            if width > 0 and height > 0 and width * height > smaller * 0.3:
                return True
        active.append((left, bottom, right, top))
    return False


_CLEAN, _OVERPRINTED, _UNSEEN = range(3)


def _text_state(data: bytes, shown_html: str) -> int:
    """_UNSEEN: text of the page did not arrive where it can be read: beyond the right or lower edge, just
    beyond the left one (mails hide preview text far beyond it or the upper one on purpose), shrunk to nothing,
    or missing.
    _OVERPRINTED: a text is printed over another one (which the page itself may ask for)."""
    import pypdfium2
    import pypdfium2.raw as pdfium_c
    from belegtool_compress import cpu, raster

    def call():
        return raster._pdfium_call(cpu.is_background_thread())

    def unreadable(obj, width) -> bool:
        left, bottom, right, top = obj.get_bounds()
        matrix = obj.get_matrix()
        scale = math.hypot(matrix.c, matrix.d)  # 1 unless xhtml2pdf shrank the text to fit
        if top - bottom <= 0.1 or right <= left:
            return scale < 0.01  # shrunk until nothing was left; else nothing but spaces
        if right > width + 2 or bottom < -2 or -width < left < -2:
            return True
        size = ctypes.c_float()
        pdfium_c.FPDFTextObj_GetFontSize(obj, size)
        return 0 < scale < 0.9 and size.value * scale < _READABLE_PT

    letters = 0
    state = _CLEAN
    with call():
        doc = pypdfium2.PdfDocument(data)
        count = len(doc)
    try:
        for index in range(count):
            with call():
                page = doc[index]
                try:
                    width = page.get_width()
                    boxes = []
                    for obj in page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_TEXT]):
                        if unreadable(obj, width):
                            return _UNSEEN
                        box = obj.get_bounds()
                        if box[3] - box[1] > 2 and box[2] > box[0]:
                            boxes.append(box)
                    if state == _CLEAN and _overprinted(boxes):
                        state = _OVERPRINTED
                    text = page.get_textpage()
                    try:
                        letters += sum(map(str.isalnum, text.get_text_range()))
                    finally:
                        text.close()
                finally:
                    page.close()
    finally:
        with call():
            doc.close()
    # Half: a mail may carry a second copy of its text for phones, hidden by a style sheet.
    if letters < sum(map(str.isalnum, _html_plain_text(shown_html, _ShownText))) / 2:
        return _UNSEEN
    return state


def _shows_nothing(data: bytes) -> bool:
    """No letter and no picture on any page (a ground or a line may be there)."""
    import pypdfium2
    import pypdfium2.raw as pdfium_c
    from belegtool_compress import cpu, raster

    with raster._pdfium_call(cpu.is_background_thread()):
        doc = pypdfium2.PdfDocument(data)
        try:
            for index in range(len(doc)):
                page = doc[index]
                text = page.get_textpage()
                try:
                    if text.get_text_range().strip() or next(page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_IMAGE]), None):
                        return False
                finally:
                    text.close()
                    page.close()
            return True
        finally:
            doc.close()


# a ground that may not have been drawn: a picture that is not loaded, a gradient of variables, a newer colour notation
_GROUND_RE = re.compile(r"gradient\(|\b(?:ok)?l(?:ab|ch)\(|\bhwb\(|\bcolor(?:-mix)?\(|background(?:-image)?\s{0,9}:[^;{}\"'<>]{0,200}(?:url|var)\(|\sbackground\s{0,9}=", re.I)
_MAX_GROUND_PAGES = 50


def _ground_missing(data: bytes, shown_html: str) -> bool:
    """Does text stand on a ground of its own colour, because the real one was not drawn?"""
    import pypdfium2
    import pypdfium2.raw as pdfium_c
    from belegtool_compress import cpu, raster

    if not _GROUND_RE.search(shown_html):
        return False

    def call():
        return raster._pdfium_call(cpu.is_background_thread())

    def box(obj):
        size = ctypes.c_float()
        pdfium_c.FPDFTextObj_GetFontSize(obj, size)
        left, bottom, right, top = obj.get_bounds()
        # a tiny one is hidden on purpose
        return (left, bottom, right, top) if size.value >= 6 and right - left > 3 and top - bottom > 3 else None

    with call():
        doc = pypdfium2.PdfDocument(data)
        count = len(doc)
    try:
        for index in range(min(count, _MAX_GROUND_PAGES)):
            with call():
                page = doc[index]
                try:
                    boxes = list(filter(None, map(box, page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_TEXT]))))
                    image = page.render(scale=1).to_pil().convert("L")
                finally:
                    page.close()
            for left, bottom, right, top in boxes:
                area = image.crop((int(left), int(image.height - top), int(right), int(image.height - bottom)))
                dark, light = area.getextrema()
                if light - dark < 25:
                    return True
    finally:
        with call():
            doc.close()
    return False


def _better_layout(flowed: bytes, html: str, shrink) -> tuple:
    """(PDF, whether text in it cannot be read). A flowing cell of a nested table with uneven columns
    can leave the page or cover other text: xhtml2pdf's own way (`shrink`) is taken where it is better."""
    state = _text_state(flowed, html)
    if state == _CLEAN:
        return flowed, False
    shrunk = shrink()
    shrunk_state = _text_state(shrunk, html) if shrunk else _UNSEEN
    if shrunk_state < state:
        return shrunk, state == _UNSEEN and shrunk_state == _OVERPRINTED
    # both alike: the page itself is made that way (texts over each other are then on purpose)
    return flowed, max(state, shrunk_state) == _UNSEEN


def _without_svg_pictures(html: str) -> str:
    end = html.rfind(">") + 1  # so every "<img" has its end: linear also for a hostile page
    return re.sub(r"<img\b[^>]*>", lambda tag: "" if "data:image/svg" in tag[0].lower() else tag[0],
                  html[:end], flags=re.I) + html[end:]


def html_to_pdf(html: Union[str, bytes], name: str = "html.pdf") -> ConvertedPDF:
    if _exceeds_byte_cap(html):  # bound the parse/render like txt_to_pdf (byte-accurate)
        raise ValueError("HTML-Datei zu groß")
    if isinstance(html, bytes):
        html = _decode_text(bytes(html), html=True)

    html = html.translate(_CTRL_DELETE)
    # R9-1: the size/complexity caps measure the MARKUP — inline data: payloads (e-mail
    # images, already neutralised by the link guard) are excluded; they stay in the render.
    probe = _strip_data_uris(html)
    if len(probe.encode("utf-8", "replace")) > _HTML_MAX_BYTES:
        raise ValueError("HTML-Datei zu groß")
    _check_html_complexity(probe)
    html, lost = _printable_html(show_fields(html))
    html = printed_styles(html)
    html = _NO_BREAK_RE.sub(r"\1break-word", html)

    def _render(src: str, flowing: bool = True):
        _cells.named_height = _cells.too_far = False
        status, out = _try(src, flowing)
        if status is None and _cells.named_height:  # rows that fit no page (or not below the repeated head)
            _cells.no_heights = True
            try:
                status, out = _try(src, flowing)
            finally:
                _cells.no_heights = False
        return status, out

    def _try(src: str, flowing: bool):
        out = io.BytesIO()
        _cells.flowing = flowing
        try:
            return pisa.CreatePDF(src=src, dest=out, link_callback=block_remote_link,
                                  default_css=_HTML_CSS), out
        except Exception as e:  # e.g. ZeroDivisionError on an empty SVG data-URI
            failures.append(type(e).__name__)
            return None, out
        finally:
            _cells.flowing = False

    failures: list = []
    _cells.file_picture = False

    def _shrunk() -> Optional[bytes]:
        status, out = _render(html, flowing=False)
        return None if status is None or status.err else out.getvalue()

    pisa_status, buffer = _render(html)
    flowed = pisa_status is not None
    if pisa_status is None and failures[-1:] == ["LayoutError"]:  # a cell that cannot be cut: shrink it
        pisa_status, buffer = _render(html, flowing=False)
    if pisa_status is None:  # a link within the page that leads nowhere, e.g. a button with "#"
        unlinked = _PAGE_LINK_RE.sub(r"\1", html)
        if unlinked != html:
            html = unlinked
            pisa_status, buffer = _render(html)
            flowed = pisa_status is not None
    if pisa_status is None:  # retry once without the (SVG) data-URI images
        stripped = _without_svg_pictures(html)
        if stripped != html:
            pisa_status, buffer = _render(stripped)

    if pisa_status is None or pisa_status.err:
        reason = ("Inhalt passt nicht auf die Seite" if failures[-1:] == ["LayoutError"]
                  else "Fehler beim Setzen")
        logger.warning("HTML-Konvertierung fehlgeschlagen (%s)", failures[-1:] or "pisa.err")
        return _text_fallback(html, name, reason, lost)

    buffer.seek(0)
    raw = buffer.read()
    try:
        # what only a script would have shown, or nobody at all: an empty sheet would say nothing about it
        if _shows_nothing(raw) and not re.search("<svg|image/svg", html, re.I) and _html_plain_text(html):
            return _text_fallback(html, name, "die Seite blendet ihren ganzen Text aus", lost)
        if flowed:
            raw, unseen = _better_layout(raw, html, _shrunk)
        else:
            unseen = _text_state(raw, html) == _UNSEEN
        if unseen and _INLINE_BLOCK_RE.search(html):  # columns of a newsletter: below each other
            status, out = _render(_INLINE_BLOCK_RE.sub(r"\1block", html))
            if status is not None and not status.err and _text_state(out.getvalue(), html) == _CLEAN:
                raw, unseen = out.getvalue(), False
        unseen = unseen or _cells.too_far or _ground_missing(raw, html)
        with pikepdf.open(io.BytesIO(raw)) as pdf:
            if len(pdf.pages) > MAX_TEXT_PAGES:  # page cap for HTML too (NF-03)
                raise _TooManyPages()
            normalized = io.BytesIO()
            pdf.save(normalized, compress_streams=True)
        normalized.seek(0)
        return ConvertedPDF(name=name, data=normalized,
                            warning=_notes(unseen=unseen, pictures=_cells.file_picture, lost=lost))
    except _TooManyPages:
        raise ValueError("HTML-Datei zu groß")
    except Exception:
        return ConvertedPDF(name=name, data=io.BytesIO(raw), warning=_notes(pictures=_cells.file_picture, lost=lost))


# --- OOXML remote-reference pre-scan ---------------------------------------
# COM kann den Abruf einer „angehängten Vorlage" (attachedTemplate) bzw. extern
# verknüpfter Inhalte beim Öffnen nicht vollständig blockieren — Word löst eine
# UNC-/HTTP-Vorlage schon beim Open auf (NTLMv2-Hash-Leak / SSRF-Callback), bevor
# unsere ReadOnly-/UpdateLinks-Guards greifen. Billige Gegenmaßnahme: die *.rels
# der OOXML-Datei VOR dem Öffnen auf externe Ziele prüfen und solche Dateien
# ablehnen. Hyperlinks bleiben erlaubt (werden beim Öffnen nicht abgerufen).
# Restrisiko (dokumentiert): Legacy-OLE-Formate (.doc/.xls/.ppt) sind kein ZIP
# und werden hier nicht erfasst; dort verbleibt der COM-seitige Schutz
# (AutomationSecurity=3, ReadOnly, UpdateLinks aus).
_RELS_EXTERNAL_PREFIXES = ("http://", "https://", "ftp://", "ftps://",
                           "file:", "\\\\", "//")
_RELS_EXTERNAL_NORM_PREFIXES = ("\\\\", "http:\\", "https:\\", "ftp:\\", "ftps:\\", "file:")
_RELS_MAX_BYTES = 4 * 1024 * 1024  # ein .rels ist winzig; Cap gegen Zip-Bomben
_RELS_MAX_ENTRIES = 10_000  # ein .docx hat Dutzende Einträge; Cap gegen Entry-Bomben

# Sentinel: die Datei IST ein ZIP, aber der Scan konnte sie nicht prüfen → der
# Aufrufer muss ABLEHNEN (fail closed). Words toleranter OPC-Parser könnte ein
# externes Ziel auflösen, das unser zipfile nicht lesen konnte (Bypass).
SCAN_UNREADABLE = "<.rels nicht prüfbar>"


def _has_dtd_declaration(xml: bytes) -> bool:
    """ST-1: DOCTYPE/ENTITY (entity expansion) — also in UTF-16 or other odd encodings."""
    needles = ("<!doctype", "<!entity")
    low = xml.lower()
    for n in needles:
        for enc in ("utf-8", "utf-16-le", "utf-16-be", "utf-32-le", "utf-32-be"):
            if n.encode(enc) in low or n.encode(enc) in xml:
                return True
    for enc in ("utf-8", "utf-16", "utf-16-le", "utf-16-be", "latin-1"):
        try:
            text = xml.decode(enc).lower()
        except Exception:
            continue
        if any(n in text for n in needles):
            return True
    return False


def scan_ooxml_external_targets(path: str) -> Optional[str]:
    """Erstes verdächtiges externes Ziel in den ``*.rels`` einer OOXML-Datei
    (sonst ``None``). Nur ``TargetMode="External"``-Beziehungen, Hyperlinks
    ausgenommen; geflaggt werden http(s)/ftp(s)-, file:- und UNC-Ziele.

    Fail-closed: Ist die Datei ein ZIP, aber der Scan schlägt fehl (defektes
    Local-Header, exotische Methode, Entry-Bombe), wird ``SCAN_UNREADABLE``
    zurückgegeben und der Aufrufer lehnt ab. Nur echtes Nicht-ZIP (Legacy-OLE
    .doc/.xls/.ppt — dort gibt es kein .rels) bleibt fail-open."""
    try:
        if not zipfile.is_zipfile(path):
            return None  # Legacy-OLE (.doc/.xls/.ppt) — kein .rels vorhanden
    except Exception:
        return None  # nicht mal lesbar → das COM-Open scheitert von selbst
    try:
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            if len(names) > _RELS_MAX_ENTRIES:
                return SCAN_UNREADABLE  # kein plausibles Office-Dokument
            if len(names) != len(set(names)):
                # A-1 (QS-Delta-Review 2026-11-04): bei Duplikatnamen liest CPythons
                # zipfile den LETZTEN Eintrag, Words OPC-Leser womöglich einen anderen —
                # der Scan darf nicht wetten, welchen. Kein legitimes Office-Werkzeug
                # erzeugt Duplikate → fail CLOSED.
                return SCAN_UNREADABLE
            for name in names:
                if not name.lower().endswith(".rels"):
                    continue
                # bzip2/LZMA inflate unbounded before the read cap (CPython zipfile);
                # no legitimate OOXML uses them → fail CLOSED like the other caps.
                if unsupported_zip_member(z.getinfo(name)):
                    return SCAN_UNREADABLE
                with z.open(name) as f:
                    xml = f.read(_RELS_MAX_BYTES)
                if len(xml) >= _RELS_MAX_BYTES:
                    # truncated read → ein externes Ziel könnte JENSEITS des Caps liegen
                    # und der Parser sähe es nie. Ein legitimes .rels ist winzig, also ist
                    # ein übergroßes selbst verdächtig → fail CLOSED (wie der Entry-Cap).
                    return SCAN_UNREADABLE
                # Echter XML-Parser statt Regex (Audit 2026-11-03, M5): der Regex ließ
                # sich mit einfachen Anführungszeichen, Zeichenreferenzen (&#92;) und
                # Präfix-Elementen (<r:Relationship>) umgehen — Word parst all das.
                # Elemente namensraum-unabhängig über den LOKALEN Namen; nicht parsebares
                # XML → fail CLOSED (Words toleranter Parser könnte es trotzdem auflösen).
                if _has_dtd_declaration(xml):
                    return SCAN_UNREADABLE  # ST-1: kein legitimes .rels hat eine DTD
                try:
                    from xml.etree import ElementTree as ET
                    root_el = ET.fromstring(xml)
                except Exception:
                    return SCAN_UNREADABLE
                for el in root_el.iter():
                    local = el.tag.rsplit("}", 1)[-1]
                    if local != "Relationship":
                        if local.lower() == "relationship":
                            # A-3: ein case-variantes <relationship> — nicht raten, ob
                            # Words Parser es auswertet → fail CLOSED (wie bei Attributen)
                            return SCAN_UNREADABLE
                        continue
                    # OPC-Attributnamen sind unqualifiziert und case-sensitiv — EXAKT so
                    # lesen wie Word. Ein qualifiziertes/case-variantes Duplikat
                    # (x:TargetMode, targetMode) ließe Scan und Word unterschiedliche
                    # Werte sehen (QS-Gegenprüfung 2026-11-04, M-1) → fail CLOSED.
                    for k in el.attrib:
                        if (k.rsplit("}", 1)[-1].lower() in ("targetmode", "type", "target")
                                and k not in ("TargetMode", "Type", "Target")):
                            return SCAN_UNREADABLE
                    # A-2: der WERT ist ein OPC-Enum (Internal/External, Default Internal).
                    # " External"/"External\t" usw. als „intern" zu werten wäre fail-OPEN,
                    # falls Words Parser trimmt — jeder nicht-exakte Wert → fail CLOSED.
                    mode = el.attrib.get("TargetMode", "Internal")
                    if mode not in ("Internal", "External"):
                        return SCAN_UNREADABLE
                    if mode != "External":
                        continue
                    if el.attrib.get("Type", "").lower().endswith("/hyperlink"):
                        continue  # nicht beim Öffnen aufgelöst → erlaubt
                    target = el.attrib.get("Target", "").strip()
                    # F-5: Windows treats "/" like "\\" — normalise before the prefix test
                    # so "/\\h\\s", "http:\\\\h" etc. are caught too.
                    norm = target.lower().replace("/", "\\")
                    if (target.lower().startswith(_RELS_EXTERNAL_PREFIXES)
                            or norm.startswith(_RELS_EXTERNAL_NORM_PREFIXES)):
                        return target
    except Exception:
        # ZIP, aber nicht prüfbar → fail CLOSED (sonst öffnet Word ungeprüft,
        # und sein toleranter Parser könnte die externe Vorlage doch auflösen).
        logger.warning("OOXML-.rels-Scan fehlgeschlagen für %s", path, exc_info=True)
        return SCAN_UNREADABLE
    return None


def _best_effort(fn, what: str) -> None:
    try:
        fn()
    except Exception:
        logger.warning("Office-COM: %s fehlgeschlagen", what, exc_info=True)


# Audit 2026-12-21 #4: a password-protected file must never leave Office waiting on an invisible
# password dialog. Three layers: refuse what we can recognise as encrypted before Office starts
# (Word/PowerPoint only), give Word/Excel a dummy password (a wrong password fails at once instead
# of prompting), and a watchdog that ends the Office process OUR call started (universal_importer/
# office_process.py) when a conversion still does not return.
# 300 s: a cold Office start on a loaded terminal server plus open + PDF export of a large workbook
# can take minutes; the limit is a last resort against a hang, not a performance budget.
OFFICE_TIMEOUT_S = 300.0
_DUMMY_PASSWORD = "BelegTool-kein-Kennwort"
_WORD_OPEN_KW = {"ReadOnly": True, "AddToRecentFiles": False,
                 "PasswordDocument": _DUMMY_PASSWORD, "WritePasswordDocument": _DUMMY_PASSWORD}
_EXCEL_OPEN_KW = {"UpdateLinks": 0, "ReadOnly": True, "Password": _DUMMY_PASSWORD,
                  "WriteResPassword": _DUMMY_PASSWORD, "IgnoreReadOnlyRecommended": True}
PASSWORD_REFUSAL = ("ist kennwortgeschützt – bitte ohne Kennwort speichern und erneut importieren")
TIMEOUT_REFUSAL = ("Office hat nicht innerhalb von {dauer} geantwortet – Import abgebrochen. Mögliche "
                   "Ursachen: ein Dialog in Office (z. B. eine Kennwortabfrage) oder eine sehr große Datei.")
# What happened to the Office process after the time limit (errors always reach the user)
TIMEOUT_OUTCOME = {
    "ended": " Das dafür gestartete Office wurde beendet.",
    "foreign": " Das bereits geöffnete {app} wurde nicht beendet – bitte dort nach offenen Dialogen sehen.",
    "unknown": (" Office konnte nicht beendet werden und läuft eventuell unsichtbar weiter "
                "(Task-Manager: {image})."),
    # PowerPoint is never ended by force: a presentation the user opened meanwhile lands in the same
    # (single) instance, so ending it could destroy the user's unsaved work
    "shared": (" PowerPoint wurde nicht beendet, weil darin auch eigene Präsentationen offen sein können – "
               "bitte PowerPoint prüfen und bei Bedarf selbst schließen (Task-Manager: POWERPNT.EXE)."),
    # our hidden Word/Excel shows a window: a file the user opened meanwhile may have landed in it
    "joined": (" {app} wurde nicht beendet, weil darin inzwischen ein Fenster offen ist (vielleicht eine "
               "eigene Datei) – bitte dort speichern und {app} selbst schließen (Task-Manager: {image})."),
}
PPT_BUSY = ("Eine andere PowerPoint-Umwandlung läuft noch – Import abgebrochen. Bitte warten und erneut "
            "importieren; hängt PowerPoint, erst eigene Präsentationen speichern, dann PowerPoint im "
            "Task-Manager (POWERPNT.EXE) beenden.")
PPT_HUNG = ("PowerPoint hängt noch an einer früheren Umwandlung – Import abgebrochen. Bitte erst eigene "
            "Präsentationen speichern, dann PowerPoint im Task-Manager (POWERPNT.EXE) beenden und erneut "
            "importieren.")
# PowerPoint conversions run one after another: two imports would share the one instance and the first
# to finish would quit it under the other. Released by the worker thread when its conversion returns.
_PPT_SERIAL = threading.Lock()
# Set while a PowerPoint conversion that ran into the time limit still has not returned: every further
# PowerPoint file is refused at once instead of waiting the full limit each (an import of many .pptx).
_PPT_STATE = threading.Lock()
_ppt_hung = [False]
_APP_NAMES = {"word": "Word", "excel": "Excel", "powerpoint": "PowerPoint"}
_KIND_OF_EXT = {".doc": "word", ".docx": "word", ".odt": "word",
                ".xls": "excel", ".xlsx": "excel", ".ods": "excel",
                ".ppt": "powerpoint", ".pptx": "powerpoint", ".odp": "powerpoint"}
# No up-front refusal for Excel: Excel 97-2003 also encrypts workbooks WITHOUT a password to open (only
# write/structure protection) under a built-in default password and opens them without asking; telling
# those apart needs the RC4/XOR verifiers. Excel's own ``Password`` argument refuses a real password
# file without a dialog, the watchdog covers the rest.
_PRECHECK_KINDS = ("word", "powerpoint")
# ODF always needs a real password (no default-password encryption): a ZIP with an encrypted ODF manifest
# is refused for every app and under every Office name
# DispatchEx starts a private Word/Excel, but attaches to a PowerPoint that is already open
_SINGLE_INSTANCE = ("powerpoint",)

_OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_OLE_ENCRYPTED_STREAMS = ("EncryptionInfo", "EncryptedPackage",  # encrypted OOXML (any app)
                          "EncryptedSummary")                    # encrypted PowerPoint 97-2003 [MS-PPT]
_FIB_FENCRYPTED = 0x0100     # [MS-DOC] FibBase flags at offset 10, bit F
_ODF_MANIFEST_CAP = 1 << 20


def _ole_encrypted(path: str) -> bool:
    import olefile
    with olefile.OleFileIO(path) as ole:
        if any(ole.exists(name) for name in _OLE_ENCRYPTED_STREAMS):
            return True
        if ole.exists("WordDocument"):
            fib = ole.openstream("WordDocument").read(12)
            if len(fib) >= 12 and struct.unpack_from("<H", fib, 10)[0] & _FIB_FENCRYPTED:
                return True
    return False


def encrypted_ooxml_container(source) -> bool:
    """True if ``source`` (path or the file's bytes) is an OLE compound file holding an encrypted OOXML
    package (what Office writes for a .docx/.xlsx/.pptx with a password to open). Such a file passes no
    `.rels` scan, so it is refused under every Office name, .xls included (audit 2026-12-23); anything
    unreadable is False."""
    try:
        import olefile
        # bytes go in as a stream: olefile reads short bytes as a FILE NAME
        with olefile.OleFileIO(io.BytesIO(source) if isinstance(source, (bytes, bytearray)) else source) as ole:
            return ole.exists("EncryptionInfo") and ole.exists("EncryptedPackage")
    except Exception:
        return False


def _odf_encrypted(path: str) -> bool:
    with zipfile.ZipFile(path) as z:
        try:
            info = z.getinfo("META-INF/manifest.xml")
        except KeyError:
            return False
        with z.open(info) as f:
            manifest = f.read(_ODF_MANIFEST_CAP)
    return b"encryption-data" in manifest


def office_password_protected(path: str, ext: str = ".doc") -> bool:
    """True if a file that Word or PowerPoint would open is recognisably encrypted (legacy .doc/.ppt,
    encrypted OOXML in its OLE container) or any encrypted ODF package under any Office name. By CONTENT, like
    Office itself; other Excel files are never refused here (see ``_PRECHECK_KINDS``). A file that
    cannot be read here counts as not encrypted (the dummy password and the watchdog still apply)."""
    ext = ext.lower()
    ole_check = _KIND_OF_EXT.get(ext) in _PRECHECK_KINDS
    if ext not in _KIND_OF_EXT:
        return False
    try:
        with open(path, "rb") as f:
            head = f.read(8)
        if head == _OLE_MAGIC:
            return ole_check and _ole_encrypted(path)
        if head.startswith(b"PK\x03\x04"):  # by content: an encrypted ODS renamed .xlsx too (audit round 5)
            return _odf_encrypted(path)
    except Exception:
        logger.warning("Office-Kennwortprüfung nicht möglich für %s", path, exc_info=True)
    return False


def _window_pid(app, kind: str):
    """Process id behind the Office application's main window (a hint for ``started_by_us``), or None.
    Excel/PowerPoint name their window; Word gets a unique caption its hidden "OpusApp" window carries."""
    try:
        import win32gui
        import win32process
    except ImportError:
        return None
    try:
        if kind == "excel":
            hwnd = int(app.Hwnd)
        elif kind == "powerpoint":
            hwnd = int(app.HWND)
        else:
            caption = f"BelegTool-{uuid.uuid4().hex}"
            app.Caption = caption
            hwnd = win32gui.FindWindow("OpusApp", caption)
        pid = int(win32process.GetWindowThreadProcessId(hwnd)[1]) if hwnd else 0
    except Exception:
        logger.debug("Office-COM: Prozess-ID nicht ermittelbar", exc_info=True)
        return None
    return pid if pid > 0 and pid != os.getpid() else None


class _Tracker:
    """What the watchdog may do with the Office process of one conversion: ``procs`` = handles on
    processes our call provably started, ``foreign`` = the app was already running (PowerPoint)."""

    def __init__(self):
        self.procs, self.foreign, self.kind = [], False, None
        self.joined = False  # the user works in our instance (visible window): never end it
        self._before = None

    def before_start(self, kind):
        self.kind = kind
        self._before = office_process.process_table()

    def started(self, app) -> None:
        image = office_process.IMAGES[self.kind]
        after = office_process.process_table()
        hinted = _window_pid(app, self.kind)
        if self.kind in _SINGLE_INSTANCE:
            # never a handle on a single-instance app: the user may join it while we convert
            if office_process.already_running(image, self._before) and (hinted is None or hinted in self._before):
                self.foreign = True
            return
        pid = office_process.started_by_us(image, self._before, after, hinted)
        proc = office_process.open_process(pid, image) if pid else None
        if proc is not None:
            self.procs.append(proc)

    def outcome(self, ended: bool) -> str:
        if ended:
            return TIMEOUT_OUTCOME["ended"]
        if self.joined:
            return TIMEOUT_OUTCOME["joined"].format(app=_APP_NAMES.get(self.kind, "Office"),
                                                    image=office_process.IMAGES.get(self.kind, "Office").upper())
        if self.foreign:
            return TIMEOUT_OUTCOME["foreign"].format(app=_APP_NAMES.get(self.kind, "Office"))
        if self.kind in _SINGLE_INSTANCE:
            return TIMEOUT_OUTCOME["shared"]
        image = office_process.IMAGES.get(self.kind, "Office").upper()
        return TIMEOUT_OUTCOME["unknown"].format(image=image)

    def end(self) -> bool:
        """Ends the processes this call started, unless one shows a window (then the user may work
        in it). An unknown answer ends nothing either: it is the only guard against ending an instance
        the user joined (the message then names the process for the Task Manager)."""
        seen = [office_process.main_window_visible(p.pid, self.kind) for p in self.procs]
        if any(v is not False for v in seen):
            self.joined = any(v is True for v in seen)
            return False
        return any([p.terminate() for p in list(self.procs)])

    def close(self) -> None:
        for p in self.procs:
            p.close()


def _start(prog: str, kind: str, tracker):
    if tracker is None:
        return win32com.client.DispatchEx(prog)
    tracker.before_start(kind)
    app = win32com.client.DispatchEx(prog)
    try:
        tracker.started(app)
    except Exception:
        logger.warning("Office-COM: Prozess nicht zuordenbar", exc_info=True)
    return app


def _run_office(ext: str, path: str, out_path: str, tracker=None) -> None:
    """Die eigentliche COM-Konvertierung. Eigene Funktion + Locals in ``finally`` auf
    None, damit keine COM-Proxys (auch nicht über Traceback-Frames) bis nach
    ``CoUninitialize`` leben (W1). ``tracker`` merkt sich den Office-Prozess, den DIESER Aufruf
    gestartet hat (Watchdog). Ungetestet unter echtem Windows/Office."""
    if ext in [".doc", ".docx", ".odt"]:
        word = doc = None
        try:
            word = _start("Word.Application", "word", tracker)
            # Makros/DDE-Ausführung deaktivieren (msoAutomationSecurityForceDisable = 3)
            word.AutomationSecurity = 3
            # W3: keine (unsichtbaren) Dialoge, die den Thread blockieren (wdAlertsNone = 0)
            _best_effort(lambda: setattr(word, "DisplayAlerts", 0), "DisplayAlerts")
            # Externe Verknüpfungen beim Öffnen NICHT automatisch aktualisieren
            try:
                word.Options.UpdateLinksAtOpen = False
            except Exception:
                pass
            # Schreibgeschützt öffnen, nicht in „zuletzt verwendet" aufnehmen; Dummy-Kennwort
            # statt einer unsichtbaren Kennwortabfrage
            doc = word.Documents.Open(path, **_WORD_OPEN_KW)
            doc.SaveAs(out_path, FileFormat=17)  # 17 = PDF
        finally:
            own = path  # our file counts as still open until its Close returned
            try:
                if doc is not None:
                    doc.Close(SaveChanges=0)  # wdDoNotSaveChanges
                own = None
            finally:
                try:
                    # quit only an instance that holds nothing else: a document the user opened from
                    # Explorer can land in our instance, Quit(SaveChanges=0) would discard it
                    if word is not None and _holds_nothing_else(word, "word", own):
                        word.Quit(SaveChanges=0)  # sonst leakt WINWORD
                finally:
                    doc = word = None

    elif ext in [".xls", ".xlsx", ".ods"]:
        excel = wb = None
        try:
            excel = _start("Excel.Application", "excel", tracker)
            excel.AutomationSecurity = 3
            _best_effort(lambda: setattr(excel, "DisplayAlerts", False), "DisplayAlerts")
            try:
                excel.AskToUpdateLinks = False
            except Exception:
                pass
            # UpdateLinks=0 → externe Verknüpfungen nicht aktualisieren; schreibgeschützt;
            # Dummy-Kennwort statt einer unsichtbaren Kennwortabfrage
            wb = excel.Workbooks.Open(path, **_EXCEL_OPEN_KW)
            wb.ExportAsFixedFormat(0, out_path)  # 0 = PDF
        finally:
            own = path
            try:
                if wb is not None:
                    wb.Close(False)
                own = None
            finally:
                try:
                    if excel is not None and _holds_nothing_else(excel, "excel", own):
                        excel.Quit()
                finally:
                    wb = excel = None

    else:  # .ppt/.pptx/.odp
        powerpoint = ppt = None
        try:
            powerpoint = _start("PowerPoint.Application", "powerpoint", tracker)
            powerpoint.AutomationSecurity = 3
            # PowerPoint kennt kein UpdateLinks- und kein Kennwort-Argument beim Open; verknüpfte
            # Inhalte deckt der .rels-Pre-Scan ab (Restrisiko: Legacy .ppt), verschlüsselte
            # Dateien die Kennwortprüfung vorher, alles andere der Watchdog.
            ppt = powerpoint.Presentations.Open(path, ReadOnly=True, WithWindow=False)
            ppt.SaveAs(out_path, 32)  # 32 = PDF
        finally:
            own = path
            try:
                if ppt is not None:
                    _best_effort(lambda: setattr(ppt, "Saved", True), "Saved")
                    ppt.Close()
                own = None
            finally:
                try:
                    # PowerPoint is single-instance: DispatchEx attached to a PowerPoint the user
                    # already had open (or the user opened one in it meanwhile) -> close only our
                    # presentation, quit only an instance that holds nothing else
                    if (powerpoint is not None and not (tracker is not None and tracker.foreign)
                            and _holds_nothing_else(powerpoint, "powerpoint", own)):
                        powerpoint.Quit()
                finally:
                    ppt = powerpoint = None


_OPEN_COLLECTION = {"word": "Documents", "excel": "Workbooks", "powerpoint": "Presentations"}


_OWN_SCAN_MAX = 16


def _holds_nothing_else(app, kind: str, own=None) -> bool:
    """True only when the instance provably has nothing open but (if ``own`` is given: our Close
    failed) our own file; unreadable counts as busy (the instance then stays: better a hidden Office
    left over than a user's file lost)."""
    try:
        coll = getattr(app, _OPEN_COLLECTION[kind])
        left = int(coll.Count)
        if own is not None and 0 < left <= _OWN_SCAN_MAX:
            mine = os.path.normcase(os.path.normpath(own))
            left = sum(1 for i in range(1, left + 1)
                       if os.path.normcase(os.path.normpath(str(coll.Item(i).FullName))) != mine)
    except Exception:
        logger.warning("Office-COM: offene Dateien nicht lesbar – %s bleibt offen", kind, exc_info=True)
        return False
    if left:
        logger.warning("Office-COM: %s hält noch %s weitere Datei(en) – bleibt offen", kind, left)
    return left == 0


def office_via_com(path: str, ext: str) -> ConvertedPDF:
    ext = ext.lower()
    path = os.path.normpath(os.path.abspath(path))
    base_name = os.path.splitext(os.path.basename(path))[0]

    # ODF (.odt/.ods/.odp) is advertised in get_supported_extensions/the file dialog and
    # opens through the matching Office app (Word/Excel/PowerPoint) — route it like the OOXML
    # twin. The .rels external-target pre-scan below is a no-op for ODF (a ZIP without .rels →
    # scan returns None, fail-open like legacy OLE), so the COM guards (AutomationSecurity=3,
    # ReadOnly, UpdateLinks off) are the active protection for this format.
    if ext not in [".doc", ".docx", ".odt", ".xls", ".xlsx", ".ods", ".ppt", ".pptx", ".odp"]:
        raise ValueError(f"Nicht unterstützter Office-Typ: {ext}")

    # VOR dem Öffnen: OOXML mit externer Vorlage/Verknüpfung ablehnen (Office würde
    # das Ziel beim Open auflösen — Hash-Leak/SSRF; siehe scan_ooxml_external_targets).
    target = scan_ooxml_external_targets(path)
    if target:
        logger.warning("Office-Import abgelehnt, externes Ziel in .rels: %s", target)
        raise ValueError("verweist auf eine externe Vorlage/Quelle"
                         " – aus Sicherheitsgründen abgelehnt")

    # Verschlüsselte Dateien VOR dem Start von Office ablehnen (Office würde nach dem Kennwort fragen).
    if office_password_protected(path, ext):
        logger.warning("Office-Import abgelehnt, kennwortgeschützt: %s", os.path.basename(path))
        raise ValueError(PASSWORD_REFUSAL)

    buffer = _convert_with_watchdog(ext, path)
    if not buffer.getvalue().startswith(b"%PDF"):
        raise ValueError(f"Konvertiertes Dokument scheint kein gültiges PDF zu sein: {path}")

    return ConvertedPDF(name=base_name + ".pdf", data=buffer)


def _wait_for(done: threading.Event, timeout: float) -> bool:
    return done.wait(timeout)


def _duration(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 60} Minuten" if s >= 120 and s % 60 == 0 else f"{s} Sekunden"


def _remove_tmp(tmp_dir: str) -> bool:
    """Best effort; True when the directory is gone."""
    try:
        out_path = os.path.join(tmp_dir, "out.pdf")
        if os.path.exists(out_path):
            os.remove(out_path)
        if os.path.isdir(tmp_dir):
            os.rmdir(tmp_dir)
        return True
    except Exception as cleanup_err:
        logger.warning("Office-Temp-Datei konnte nicht gelöscht werden: %s", cleanup_err)
        return False


def _convert_with_watchdog(ext: str, path: str) -> io.BytesIO:
    """Runs the conversion on its own thread (own COM apartment) and waits at most
    ``OFFICE_TIMEOUT_S``. On timeout only an Office process THIS call provably started is ended
    (``_Tracker``); the import is refused with a reason that also says what became of Office, and the
    temp directory is removed as far as possible (the worker removes it again when it returns)."""
    serial = _PPT_SERIAL if _KIND_OF_EXT.get(ext) == "powerpoint" else None
    if serial is not None:
        with _PPT_STATE:
            if _ppt_hung[0]:
                raise ValueError(PPT_HUNG)
    box, done, tracker = {}, threading.Event(), _Tracker()
    finished = [False]
    # Sicheres temporäres Verzeichnis statt eines vorhersagbaren Pfads in %TEMP%; W17 (r9): fester
    # kurzer Name — Office-COM scheitert bei ~259 Zeichen; der Dokumentname steht in ConvertedPDF.name.
    tmp_dir = tempfile.mkdtemp(prefix="belegtool_office_")
    out_path = os.path.join(tmp_dir, "out.pdf")

    def work():
        try:
            box["data"] = _convert_in_apartment(ext, path, out_path, tracker)
        except BaseException as e:  # handed to the waiting caller
            box["error"] = e
        finally:
            tracker.close()  # the handles: a late terminate can no longer hit anything
            _remove_tmp(tmp_dir)
            if serial is not None:
                with _PPT_STATE:
                    finished[0] = True
                    _ppt_hung[0] = False
                serial.release()
            done.set()

    if serial is not None and not serial.acquire(timeout=OFFICE_TIMEOUT_S):
        _remove_tmp(tmp_dir)
        raise ValueError(PPT_BUSY)
    try:
        threading.Thread(target=work, name="belegtool-office", daemon=True).start()
    except BaseException:
        if serial is not None:
            serial.release()
        _remove_tmp(tmp_dir)
        raise
    if not _wait_for(done, OFFICE_TIMEOUT_S) and not done.is_set():
        ended = tracker.end()
        if ended:
            done.wait(10)  # the worker sees the dead server and cleans up itself
        if not done.is_set():
            _remove_tmp(tmp_dir)
        if serial is not None:
            with _PPT_STATE:
                if not finished[0]:
                    _ppt_hung[0] = True
        logger.warning("Office-Konvertierung nach %s s abgebrochen (%s), beendet: %s, fremd: %s",
                       OFFICE_TIMEOUT_S, os.path.basename(path), ended, tracker.foreign)
        raise ValueError(TIMEOUT_REFUSAL.format(dauer=_duration(OFFICE_TIMEOUT_S)) + tracker.outcome(ended))
    done.wait()
    if "error" in box:
        raise box.pop("error")
    return box["data"]


def _convert_in_apartment(ext: str, path: str, out_path: str, tracker) -> io.BytesIO:
    # COM nur pro Thread (STA) initialisieren — das genügt; die Konvertierung läuft auf
    # ihrem eigenen Watchdog-Thread.
    # W2 (r9): CoUninitialize nur, wenn CoInitialize auch gelungen ist (Balance).
    inited = False
    try:
        pythoncom.CoInitialize()
        inited = True
    except pythoncom.com_error:
        pass  # COM war bereits initialisiert – kein Problem

    try:
        _run_office(ext, path, out_path, tracker)

        with open(out_path, "rb") as f:
            return io.BytesIO(f.read())

    finally:
        # W1 (r9): COM-Proxys (Locals von _run_office sind bereits None bzw. mit dem
        # Frame weg) VOR dem Apartment-Abbau endgültig freigeben, auch Zyklen.
        gc.collect()
        # COM auf diesem (Worker-)Thread wieder freigeben, um die CoInitialize
        # oben auszugleichen.
        if inited:
            try:
                pythoncom.CoUninitialize()
            except Exception:
                pass
