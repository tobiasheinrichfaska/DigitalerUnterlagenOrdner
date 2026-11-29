# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Stateless per-format converters: each turns one file (path or text/bytes)
into a single PDF (`ConvertedPDF`). No detection/dispatch logic lives here — the
`UniversalImporter` class decides *which* converter to call.
"""

import base64
import codecs
import gc
import io
import os
import re
import tempfile
import zipfile
from dataclasses import dataclass
from typing import Optional, Union

import pikepdf
import pythoncom
import win32com.client
from PIL import Image, ImageOps
from pi_heif import register_heif_opener
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from xhtml2pdf import pisa

from infra.limits import BOMB_CAP_BYTES, unsupported_zip_member
from infra.log_config import logger


@dataclass
class ConvertedPDF:
    name: str
    data: io.BytesIO


def passthrough(path: str) -> ConvertedPDF:
    with open(path, "rb") as f:
        return ConvertedPDF(name=os.path.basename(path), data=io.BytesIO(f.read()))


# Pixel cap applied to Image.size BEFORE any decode (Pillow's own bomb error only fires
# above ~178 MP; a 13000x13000 1-bit PNG of 20 KB still costs ~900 MB RSS below that).
MAX_IMAGE_PIXELS_IMPORT = 100_000_000


def _check_pixels(img: "Image.Image") -> None:
    w, h = img.size
    if w * h > MAX_IMAGE_PIXELS_IMPORT:
        raise ValueError("Bild zu groß (Pixel)")


def _open_rgb(source) -> "Image.Image":
    """Open an image as RGB: pixel cap first (lazy size, no decode), EXIF orientation
    applied (phone photos), transparency flattened onto WHITE (not black)."""
    try:
        img = Image.open(source)
    except Image.DecompressionBombError:
        raise ValueError("Bild zu groß (Pixel)")
    _check_pixels(img)
    img = ImageOps.exif_transpose(img)
    if img.mode in ("I;16", "I;16L", "I;16B", "I;16N", "I"):
        # R3N-5: 16-bit grey (scanner PNG/TIFF) must be SCALED to 8 bit; convert("RGB") clips
        # (40000 -> white, 200 -> ~black). 32-bit "I" is scaled the same way when it exceeds 8 bit.
        if img.mode != "I" or img.getextrema()[1] > 255:
            img = img.point(lambda v: v * (1 / 256), "L")
        return img.convert("RGB")
    if img.mode in ("RGBA", "LA", "PA", "RGBa", "La") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        bg = Image.new("RGB", rgba.size, "white")
        bg.paste(rgba, mask=rgba.getchannel("A"))
        return bg
    return img.convert("RGB")


def standard_image(path: str) -> ConvertedPDF:
    img = _open_rgb(path)
    buffer = io.BytesIO()
    img.save(buffer, format="PDF")
    buffer.seek(0)
    return ConvertedPDF(name=os.path.basename(path) + ".pdf", data=buffer)


def modern_image(path: str) -> ConvertedPDF:
    register_heif_opener()
    img = _open_rgb(path)
    buffer = io.BytesIO()
    img.save(buffer, format="PDF")
    buffer.seek(0)
    return ConvertedPDF(name=os.path.basename(path) + ".pdf", data=buffer)


def _decode_text(b: bytes) -> str:
    """BOM (UTF-8/UTF-16) -> that; else strict UTF-8; else cp1252 (typical German
    Windows .txt). Cyrillic/CJK stay unsupported (Helvetica/WinAnsi only)."""
    if b.startswith(codecs.BOM_UTF8):
        return b[3:].decode("utf-8", "replace")
    if b.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return b.decode("utf-16", "replace")
    try:
        return b.decode("utf-8")
    except UnicodeDecodeError:
        return b.decode("cp1252", "replace")


_META_CHARSET = re.compile(rb"<meta[^>]+charset\s*=\s*[\"']?\s*([\w.:-]+)", re.I)


def _decode_html(b: bytes) -> str:
    if not b.startswith((codecs.BOM_UTF8, codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        m = _META_CHARSET.search(b[:4096])
        if m:
            try:
                return b.decode(m.group(1).decode("ascii"))
            except (LookupError, UnicodeDecodeError):
                pass
    return _decode_text(b)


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


def txt_to_pdf(text: Union[str, bytes], name: str = "text.pdf") -> ConvertedPDF:
    # Cap before decode/render: an oversized text file would otherwise pin the
    # worker (the wrap + per-page canvas work is linear but unbounded). Mirrors
    # the archive/email bomb cap so a single huge .txt can't DoS the import.
    if _exceeds_byte_cap(text):
        raise ValueError("Textdatei zu groß")
    if isinstance(text, bytes):
        text = _decode_text(text)
    text = text.expandtabs(4)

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
        out, cur, cur_w = [], "", 0.0
        for ch in line:
            ch_w = c.stringWidth(ch, font_name, font_size)
            if cur and cur_w + ch_w > max_width:
                out.append(cur)
                cur, cur_w = "", 0.0
            cur += ch
            cur_w += ch_w
        out.append(cur)
        return out

    for line in text.splitlines():
        for chunk in _wrap(line):
            c.drawString(margin, y, chunk)
            y -= 14
            if y < margin:
                pages += 1
                if pages > MAX_TEXT_PAGES:
                    raise ValueError("Textdatei zu groß")
                c.showPage()
                c.setFont(font_name, font_size)  # font resets on a new page
                y = height - margin

    c.save()
    buffer.seek(0)
    return ConvertedPDF(name=name, data=buffer)


# Harmloser Ersatz für jede blockierte Ressource: ein 1×1-transparentes PNG als data:-URI.
# WICHTIG: ``None`` zurückzugeben blockiert in xhtml2pdf NICHTS — ``pisaFileObject`` fällt bei
# falsy Callback-Ergebnis auf die ORIGINAL-URI zurück (Sicherheitsreview 2026-11-25, H-1:
# Remote-Abruf + Einbetten lokaler Dateien trotz „Blockade"). Darum liefern wir einen
# self-contained Platzhalter, der nie ein Netzwerk-/Dateisystemziel hat.
_BLOCKED_PLACEHOLDER = (
    "data:image/png;base64,"
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4z8DwHwAFAAH/iZk9HQAAAABJRU5ErkJggg=="
)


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
                if im.size[0] * im.size[1] > MAX_IMAGE_PIXELS_IMPORT:
                    return _BLOCKED_PLACEHOLDER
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


def html_to_pdf(html: Union[str, bytes], name: str = "html.pdf") -> ConvertedPDF:
    if _exceeds_byte_cap(html):  # bound the parse/render like txt_to_pdf (byte-accurate)
        raise ValueError("HTML-Datei zu groß")
    if isinstance(html, bytes):
        html = _decode_html(html)

    buffer = io.BytesIO()
    pisa_status = pisa.CreatePDF(src=html, dest=buffer, link_callback=block_remote_link)

    if pisa_status.err:
        # Fallback als leeres Dummy-PDF mit Hinweis
        fallback = io.BytesIO()
        c = canvas.Canvas(fallback, pagesize=A4)
        c.drawString(50, A4[1] - 100, "HTML konnte nicht konvertiert werden.")
        c.drawString(50, A4[1] - 120, f"Dateiname: {name}")
        c.save()
        fallback.seek(0)
        return ConvertedPDF(name=f"{name} – nicht konvertierbar", data=fallback)

    buffer.seek(0)
    raw = buffer.read()
    try:
        with pikepdf.open(io.BytesIO(raw)) as pdf:
            if len(pdf.pages) > MAX_TEXT_PAGES:  # page cap for HTML too (NF-03)
                raise _TooManyPages()
            normalized = io.BytesIO()
            pdf.save(normalized, compress_streams=True)
        normalized.seek(0)
        return ConvertedPDF(name=name, data=normalized)
    except _TooManyPages:
        raise ValueError("HTML-Datei zu groß")
    except Exception:
        return ConvertedPDF(name=name, data=io.BytesIO(raw))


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
_RELS_MAX_BYTES = 4 * 1024 * 1024  # ein .rels ist winzig; Cap gegen Zip-Bomben
_RELS_MAX_ENTRIES = 10_000  # ein .docx hat Dutzende Einträge; Cap gegen Entry-Bomben

# Sentinel: die Datei IST ein ZIP, aber der Scan konnte sie nicht prüfen → der
# Aufrufer muss ABLEHNEN (fail closed). Words toleranter OPC-Parser könnte ein
# externes Ziel auflösen, das unser zipfile nicht lesen konnte (Bypass).
SCAN_UNREADABLE = "<.rels nicht prüfbar>"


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
                    if target.lower().startswith(_RELS_EXTERNAL_PREFIXES):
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


def _run_office(ext: str, path: str, out_path: str) -> None:
    """Die eigentliche COM-Konvertierung. Eigene Funktion + Locals in ``finally`` auf
    None, damit keine COM-Proxys (auch nicht über Traceback-Frames) bis nach
    ``CoUninitialize`` leben (W1). Ungetestet unter echtem Windows/Office."""
    if ext in [".doc", ".docx", ".odt"]:
        word = doc = None
        try:
            word = win32com.client.DispatchEx("Word.Application")
            # Makros/DDE-Ausführung deaktivieren (msoAutomationSecurityForceDisable = 3)
            word.AutomationSecurity = 3
            # W3: keine (unsichtbaren) Dialoge, die den Thread blockieren (wdAlertsNone = 0)
            _best_effort(lambda: setattr(word, "DisplayAlerts", 0), "DisplayAlerts")
            # Externe Verknüpfungen beim Öffnen NICHT automatisch aktualisieren
            try:
                word.Options.UpdateLinksAtOpen = False
            except Exception:
                pass
            # Schreibgeschützt öffnen, nicht in „zuletzt verwendet" aufnehmen
            doc = word.Documents.Open(path, ReadOnly=True, AddToRecentFiles=False)
            doc.SaveAs(out_path, FileFormat=17)  # 17 = PDF
        finally:
            try:
                if doc is not None:
                    doc.Close(SaveChanges=0)  # wdDoNotSaveChanges
            finally:
                try:
                    if word is not None:
                        word.Quit(SaveChanges=0)  # immer — sonst leakt WINWORD
                finally:
                    doc = word = None

    elif ext in [".xls", ".xlsx", ".ods"]:
        excel = wb = None
        try:
            excel = win32com.client.DispatchEx("Excel.Application")
            excel.AutomationSecurity = 3
            _best_effort(lambda: setattr(excel, "DisplayAlerts", False), "DisplayAlerts")
            try:
                excel.AskToUpdateLinks = False
            except Exception:
                pass
            # UpdateLinks=0 → externe Verknüpfungen nicht aktualisieren; schreibgeschützt
            wb = excel.Workbooks.Open(path, UpdateLinks=0, ReadOnly=True)
            wb.ExportAsFixedFormat(0, out_path)  # 0 = PDF
        finally:
            try:
                if wb is not None:
                    wb.Close(False)
            finally:
                try:
                    if excel is not None:
                        excel.Quit()
                finally:
                    wb = excel = None

    else:  # .ppt/.pptx/.odp
        powerpoint = ppt = None
        try:
            powerpoint = win32com.client.DispatchEx("PowerPoint.Application")
            powerpoint.AutomationSecurity = 3
            # PowerPoint kennt kein UpdateLinks-Argument beim Open; verknüpfte
            # Inhalte deckt der .rels-Pre-Scan oben ab (Restrisiko: Legacy .ppt).
            ppt = powerpoint.Presentations.Open(path, ReadOnly=True, WithWindow=False)
            ppt.SaveAs(out_path, 32)  # 32 = PDF
        finally:
            try:
                if ppt is not None:
                    _best_effort(lambda: setattr(ppt, "Saved", True), "Saved")
                    ppt.Close()
            finally:
                try:
                    if powerpoint is not None:
                        powerpoint.Quit()
                finally:
                    ppt = powerpoint = None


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

    # COM nur pro Thread (STA) initialisieren — das genügt. Im headless Core /
    # pywebview läuft die Konvertierung auf einem Worker-Thread (die js_api-Aufrufe
    # sind nicht im Hauptthread); mit CoInitialize ist das zulässig, daher keine
    # harte Hauptthread-Beschränkung mehr.
    # W2 (r9): CoUninitialize nur, wenn CoInitialize auch gelungen ist (Balance).
    inited = False
    try:
        pythoncom.CoInitialize()
        inited = True
    except pythoncom.com_error:
        pass  # COM war bereits initialisiert – kein Problem

    # Sicheres temporäres Verzeichnis mit garantiertem Cleanup verwenden,
    # statt eines vorhersagbaren Pfads in %TEMP%.
    tmp_dir = tempfile.mkdtemp(prefix="belegtool_office_")
    # W17 (r9): fester kurzer Name — Office-COM scheitert bei ~259 Zeichen; der
    # Dokumentname steht separat in ConvertedPDF.name.
    out_path = os.path.join(tmp_dir, "out.pdf")

    try:
        _run_office(ext, path, out_path)

        with open(out_path, "rb") as f:
            buffer = io.BytesIO(f.read())

    finally:
        # Temp-Datei und Verzeichnis immer bereinigen
        try:
            if os.path.exists(out_path):
                os.remove(out_path)
            os.rmdir(tmp_dir)
        except Exception as cleanup_err:
            logger.warning("Office-Temp-Datei konnte nicht gelöscht werden: %s", cleanup_err)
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

    if not buffer.getvalue().startswith(b"%PDF"):
        raise ValueError(f"Konvertiertes Dokument scheint kein gültiges PDF zu sein: {path}")

    return ConvertedPDF(name=base_name + ".pdf", data=buffer)
