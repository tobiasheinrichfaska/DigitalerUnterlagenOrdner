# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""
PDF-Export mit gedrucktem Inhaltsverzeichnis und optionaler Aufteilung.
- Gedruckter TOC als erste Seite(n) mit Seitenangaben
- Anklickbare Einträge im TOC (Link-Annotierungen)
- PDF-Lesezeichen (Sidebar-Navigation) im exportierten Dokument
- Aufteilung ab konfigurierbarer Seitenzahl mit gegenseitigen Querverweisen
"""
import io
import os
import unicodedata
import shutil
from infra.log_config import logger
from infra.pdf_pages import append_document, copy_pages, open_reader
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

import pikepdf
from pypdf import PdfWriter, PdfReader
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.lib.units import cm

from formats.own_resources import without_foreign_resources
from formats.pdf_forms import Splitter, any_form, concat_pages, has_form
from formats.pdf_node import PDFNode
from formats.pdf_storage import PDFStorage
from infra.latin_text import to_cp1252

def _pdf_safe(text: str) -> str:
    """Y-4: the base-14 fonts only cover cp1252; anything else (and tabs/newlines)
    rendered as black boxes. Expand tabs, fold accents where possible, else '?'."""
    return to_cp1252(str(text).replace("\t", "    ").replace("\r", " ").replace("\n", " "))[0]


# Seitenabmessungen A4 in Punkten
_A4_W, _A4_H = A4
_ML = 2.2 * cm
_MR = 2.2 * cm
_MT = 2.8 * cm
_MB = 2.2 * cm
_ROW = 14.0  # Zeilenhöhe in Punkten
_INDENT = 10.0  # Einrückung pro Tiefenstufe


@dataclass
class _TocItem:
    depth: int
    name: str
    page_start: int      # 1-basiert im Inhalt (ohne TOC-Seiten)
    page_end: int
    is_folder: bool
    other_file: str = None  # gesetzt wenn in anderer Split-Datei


@dataclass
class _LinkRecord:
    toc_page_idx: int    # 0-basiert in der TOC-PDF
    y_baseline: float    # y-Koordinate des Textes (PDF-Einheiten, von unten)
    content_page_0: int  # 0-basierter Index im Inhalts-PDF (vor Merge)


# ─────────────────────────────────────────────────────────────────────────────
# Interne Hilfsfunktionen
# ─────────────────────────────────────────────────────────────────────────────

def count_node_pages(node: PDFNode) -> int:
    if node.is_folder:
        return sum(count_node_pages(c) for c in node.children)
    return node.pdf_length or 0


def count_total_pages(nodes: List[PDFNode]) -> int:
    return sum(count_node_pages(n) for n in nodes)


def empty_leaf_names(nodes: List[PDFNode]) -> List[str]:
    """Names of leaf nodes with no pages — these are silently dropped from the
    export/TOC, so callers can warn the user about what was left out."""
    names: List[str] = []

    def _walk(node: PDFNode) -> None:
        if node.is_folder:
            for child in node.children:
                _walk(child)
        elif count_node_pages(node) == 0:
            names.append(node.name)

    for n in nodes:
        _walk(n)
    return names


def _build_toc_items(nodes: List[PDFNode], depth: int = 0,
                     counter: Optional[List[int]] = None) -> List[_TocItem]:
    if counter is None:
        counter = [1]
    items: List[_TocItem] = []
    for node in nodes:
        if node.is_folder:
            items.append(_TocItem(depth, node.name, counter[0], counter[0], True))
            items.extend(_build_toc_items(node.children, depth + 1, counter))
        else:
            n = count_node_pages(node)
            if n == 0:
                continue
            items.append(_TocItem(depth, node.name, counter[0], counter[0] + n - 1, False))
            counter[0] += n
    return items


def _get_pdf_page_count(data: bytes) -> int:
    try:
        return len(PdfReader(io.BytesIO(data)).pages)
    except Exception:
        return 1


def _pages_missing(name) -> str:
    return f"{name}: Seiten fehlen im Export (Quelldaten beschädigt oder Seitenzahl falsch)"


def _export_nodes_to_bytes(nodes: List[PDFNode], problems: list = None) -> bytes:
    """Rendert alle Knoten als flaches PDF ohne Metadaten.

    Limitation (audit finding 7): a page copy drops named destinations and outlines; links
    to a page of the same document keep working (:func:`infra.pdf_pages.copy_pages`). Form
    fields are kept: with a form among the leaves the pages are copied by
    :func:`formats.pdf_forms.concat_pages`. ``problems`` collects documents whose pages could
    not be copied, for the caller's warning.
    """
    leaves: list = []  # (name, bytes)

    def _collect(node: PDFNode):
        if node.is_folder:
            for child in node.children:
                _collect(child)
        else:
            data = node.current_pdf_data
            if data:
                leaves.append((node.name, data))

    for n in nodes:
        _collect(n)

    def _failed(i, e):
        logger.warning("Export: Seiten von '%s' konnten nicht angehängt werden: %s", leaves[i][0], e)
        if problems is not None:
            problems.append(_pages_missing(leaves[i][0]))

    if any_form(data for _, data in leaves):
        content = concat_pages([(data, None) for _, data in leaves], on_error=_failed)
        if content:
            return content

    writer = PdfWriter()
    for i, (_, data) in enumerate(leaves):
        try:
            append_document(writer, data)
        except Exception as e:
            _failed(i, e)

    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


# ─────────────────────────────────────────────────────────────────────────────
# TOC-Seiten rendern (mit Positions-Tracking für Links)
# ─────────────────────────────────────────────────────────────────────────────

def _fit(c, text: str, font: str, size: float, width: float, keep_end: bool = False) -> str:
    """``text`` made printable and cut with an ellipsis to at most ``width`` points."""
    text = _pdf_safe(text)
    if c.stringWidth(text, font, size) <= width:
        return text
    lo, hi = 0, min(len(text), 400)  # number of characters that stay; far more never fit a line
    while lo < hi:
        mid = (lo + hi + 1) // 2
        cut = "…" + text[-mid:] if keep_end else text[:mid] + "…"
        if c.stringWidth(cut, font, size) <= width:
            lo = mid
        else:
            hi = mid - 1
    return "…" + text[len(text) - lo:] if keep_end else text[:lo].rstrip() + "…"


def _render_toc_pdf(items: List[_TocItem],
                    toc_offset: int = 0,
                    title: str = "Inhaltsverzeichnis",
                    subtitle: str = "",
                    other_offsets: dict = None) -> Tuple[bytes, List[_LinkRecord]]:
    """
    Erzeugt die TOC-Seiten.
    Gibt (PDF-Bytes, Liste von LinkRecords) zurück.
    toc_offset: Anzahl der TOC-Seiten selbst (wird zu Seitennummern addiert).
    other_offsets: Dateiname → TOC-Seitenzahl des ZIELTEILS für Querverweise (N-1,
    QS 2026-11-04 — die Teile haben NICHT alle gleich viele TOC-Seiten, der Verweis
    muss mit dem Offset der Zieldatei rechnen, nicht mit dem eigenen).
    """
    buf = io.BytesIO()
    c = rl_canvas.Canvas(buf, pagesize=A4)
    link_records: List[_LinkRecord] = []
    current_toc_page = 0

    y = _A4_H - _MT

    # ── Titel ────────────────────────────────────────────────────────────────
    c.setFont("Helvetica-Bold", 15)
    c.drawString(_ML, y, _pdf_safe(title))
    y -= 22
    if subtitle:
        c.setFont("Helvetica", 9)
        c.setFillColorRGB(0.4, 0.4, 0.4)
        c.drawString(_ML, y, _pdf_safe(subtitle))
        c.setFillColorRGB(0, 0, 0)
        y -= 14
    c.setLineWidth(0.6)
    c.line(_ML, y, _A4_W - _MR, y)
    y -= 14

    # Section headers: a row belongs either to THIS file or to a cross-reference block.
    # N-1 (QS 2026-11-04): the old `in_other_shown and in_this_shown` condition left the
    # LEADING cross-refs of part ≥ 2 without any header. Track the current section and
    # print its header on every transition instead.
    section = None  # None | 'this' | 'other'

    def _section_header(text):
        nonlocal y
        y -= 4
        c.setFont("Helvetica-BoldOblique", 8)
        c.setFillColorRGB(0.45, 0.45, 0.45)
        c.drawString(_ML, y, text)
        c.setFillColorRGB(0, 0, 0)
        y -= _ROW

    for item in items:
        if y < _MB + 15:
            c.showPage()
            current_toc_page += 1
            y = _A4_H - _MT

        right = _A4_W - _MR
        # a very deep entry is indented by at most a third of the line, so its name stays readable
        x = _ML + min(item.depth * _INDENT, (right - _ML) / 3)

        if item.other_file:
            # ── Querverweis auf andere Datei ─────────────────────────────────
            if section != 'other':
                _section_header("In anderen Dateien:")
                section = 'other'
            c.setFont("Helvetica-Oblique", 9)
            c.setFillColorRGB(0.55, 0.55, 0.55)
            # the entry's printed page lives in the OTHER file → add THAT part's
            # TOC offset (parts do not share one TOC page count)
            off = (other_offsets or {}).get(item.other_file, toc_offset)
            ref = item.other_file if item.is_folder else f"{item.other_file}, S. {item.page_start + off}"
            # the reference keeps its end (part number, page) and leaves the name half of the line
            font = "Helvetica-Oblique"
            arrow = "→ "
            name = _fit(c, item.name, font, 9, right - x)
            free = max(right - x - c.stringWidth(name, font, 9), (right - x) / 2)
            ref = arrow + _fit(c, ref, font, 9, free - c.stringWidth(arrow, font, 9) - 10, keep_end=True)
            c.drawString(x, y, _fit(c, name, font, 9, right - x - c.stringWidth(ref, font, 9) - 8))
            c.drawRightString(right, y, ref)

        elif item.is_folder:
            # ── Ordner-Überschrift ────────────────────────────────────────────
            if section != 'this' and subtitle:
                _section_header("In dieser Datei:")
                section = 'this'
            c.setFont("Helvetica-Bold", 10)
            c.setFillColorRGB(0, 0, 0)
            c.drawString(x, y, _fit(c, item.name, "Helvetica-Bold", 10, right - x))

        else:
            # ── Dokumenteintrag mit Seitennummer und Link ─────────────────────
            if section != 'this' and subtitle:
                _section_header("In dieser Datei:")
                section = 'this'
            c.setFont("Helvetica", 10)
            c.setFillColorRGB(0, 0, 0)
            page_text = f"S. {item.page_start + toc_offset}"
            pw = c.stringWidth(page_text, "Helvetica", 10)
            name = _fit(c, item.name, "Helvetica", 10, right - x - pw - 8)
            nw = c.stringWidth(name, "Helvetica", 10)

            c.drawString(x, y, name)

            # Punktlinie
            dx1 = x + nw + 5
            dx2 = right - pw - 6
            if dx2 > dx1 + 8:
                c.setDash([1, 3], 0)
                c.setLineWidth(0.4)
                c.setStrokeColorRGB(0.65, 0.65, 0.65)
                c.line(dx1, y + 2.5, dx2, y + 2.5)
                c.setDash([], 0)
                c.setStrokeColorRGB(0, 0, 0)

            c.drawRightString(right, y, page_text)

            # Link-Daten für spätere Annotierung (0-basiert im Inhaltsteil)
            link_records.append(_LinkRecord(
                toc_page_idx=current_toc_page,
                y_baseline=y,
                content_page_0=item.page_start - 1,
            ))

        c.setFillColorRGB(0, 0, 0)
        y -= _ROW

    c.save()
    return buf.getvalue(), link_records


# ─────────────────────────────────────────────────────────────────────────────
# Stichwortverzeichnis (Tag-Index) — Tags → Dokumente mit Seitenangabe
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class _IndexEntry:
    is_header: bool      # True = Tag-Überschrift; False = Dokumenteintrag
    text: str            # Tag-Name (Header) oder Dokumentname (Eintrag)
    page: int = 0        # 1-basierte Inhaltsseite (nur Einträge)


def _index_leaves(nodes: List[PDFNode]):
    """Leaves in Inhaltsreihenfolge als (name, page_start, effective_tags), wobei die
    effektiven Tags = eigene ∪ alle Tags der Eltern-/Vorfahren-Ordner sind (wie die
    Tag-Ansicht). Leere Blätter werden übersprungen (wie im TOC)."""
    counter = [1]
    out = []

    def walk(node: PDFNode, inherited: set):
        eff = inherited | set(getattr(node, "tags", None) or [])
        if node.is_folder:
            for c in node.children:
                walk(c, eff)
        else:
            n = count_node_pages(node)
            if n == 0:
                return
            out.append((node.name, counter[0], eff))
            counter[0] += n

    for n in nodes:
        walk(n, set())
    return out


def _tag_sort_key(s: str):
    """Locale-independent Sortierschluessel (R9-T1): NFKD(casefold) ohne Kombinationszeichen, dann das
    Original (Codepoint) als Tiebreak. Dieselbe Regel steht in webui/src/lib/tags.js (`tagSortCompare`);
    gemeinsame Fixture tests/tag_sort_cases.json. Kein CLDR: Ä sortiert wie A (nicht Ae), ß=ss, ø/æ/ł falten nicht."""
    fold = unicodedata.normalize("NFKD", s.casefold())
    return ("".join(c for c in fold if not unicodedata.combining(c)), s)


def _build_index_items(nodes: List[PDFNode]) -> List[_IndexEntry]:
    """Flache Liste für das Stichwortverzeichnis: pro Tag eine Überschrift, darunter die
    zugehörigen Dokumente (in Inhaltsreihenfolge). Tags alphabetisch (Faltung siehe _tag_sort_key).
    Leer, wenn keine Tags vergeben sind."""
    tag_map: dict = {}
    for name, page, tags in _index_leaves(nodes):
        for tag in tags:
            tag_map.setdefault(tag, []).append((name, page))
    items: List[_IndexEntry] = []
    for tag in sorted(tag_map, key=_tag_sort_key):
        items.append(_IndexEntry(True, tag))
        for name, page in tag_map[tag]:
            items.append(_IndexEntry(False, name, page))
    return items


def _render_index_pdf(items: List[_IndexEntry], toc_offset: int,
                      title: str = "Stichwortverzeichnis") -> Tuple[bytes, List[_LinkRecord]]:
    """Rendert die Index-Seiten (Tags fett, Dokumente mit Seitenzahl + Punktlinie).
    Gibt (PDF-Bytes, LinkRecords relativ zum Index-Abschnitt) zurück."""
    buf = io.BytesIO()
    c = rl_canvas.Canvas(buf, pagesize=A4)
    link_records: List[_LinkRecord] = []
    current_page = 0
    y = _A4_H - _MT

    c.setFont("Helvetica-Bold", 15)
    c.drawString(_ML, y, _pdf_safe(title))
    y -= 22
    c.setLineWidth(0.6)
    c.line(_ML, y, _A4_W - _MR, y)
    y -= 14

    for item in items:
        if y < _MB + 15:
            c.showPage()
            current_page += 1
            y = _A4_H - _MT

        if item.is_header:
            y -= 4
            c.setFont("Helvetica-Bold", 11)
            c.setFillColorRGB(0, 0, 0)
            c.drawString(_ML, y, _fit(c, item.text, "Helvetica-Bold", 11, _A4_W - _MR - _ML))
            y -= _ROW
            continue

        c.setFont("Helvetica", 10)
        page_text = f"S. {item.page + toc_offset}"
        pw = c.stringWidth(page_text, "Helvetica", 10)
        x = _ML + _INDENT
        name = _fit(c, item.text, "Helvetica", 10, _A4_W - _MR - x - pw - 8)
        nw = c.stringWidth(name, "Helvetica", 10)
        c.drawString(x, y, name)
        dx1 = x + nw + 5
        dx2 = _A4_W - _MR - pw - 6
        if dx2 > dx1 + 8:
            c.setDash([1, 3], 0)
            c.setLineWidth(0.4)
            c.setStrokeColorRGB(0.65, 0.65, 0.65)
            c.line(dx1, y + 2.5, dx2, y + 2.5)
            c.setDash([], 0)
            c.setStrokeColorRGB(0, 0, 0)
        c.drawRightString(_A4_W - _MR, y, page_text)
        link_records.append(_LinkRecord(
            toc_page_idx=current_page, y_baseline=y, content_page_0=item.page - 1))
        y -= _ROW

    c.save()
    return buf.getvalue(), link_records


# ─────────────────────────────────────────────────────────────────────────────
# PDF-Assembly: Merge + Annotierungen + Lesezeichen
# ─────────────────────────────────────────────────────────────────────────────

def _assemble_pdf(toc_bytes: bytes, content_bytes: bytes,
                  link_records: List[_LinkRecord],
                  toc_items: List[_TocItem],
                  toc_page_count: int) -> bytes:
    """Back-compat single-TOC assembly (used by the split path)."""
    return _assemble([toc_bytes], content_bytes, link_records, toc_items,
                     toc_page_count, with_bookmarks=True)


def _assemble(prepend_pdfs: List[bytes], content_bytes: bytes,
              link_records: List[_LinkRecord],
              toc_items: List[_TocItem],
              prepend_count: int, with_bookmarks: bool = True) -> bytes:
    """
    Merged Vorspann-Seiten (TOC und/oder Index) + Inhalt, fügt Link-Annotierungen
    (für alle ``link_records``, deren ``toc_page_idx`` absolut im Vorspann ist) und
    optional Sidebar-Lesezeichen ein. ``prepend_count`` = Gesamtzahl der Vorspann-Seiten.
    """
    # 1. Merge
    with pikepdf.Pdf.new() as pdf:
        for b in prepend_pdfs:
            with pikepdf.open(io.BytesIO(b)) as p:
                pdf.pages.extend(p.pages)
        with pikepdf.open(io.BytesIO(content_bytes)) as content_pdf:
            pdf.pages.extend(content_pdf.pages)
            form = content_pdf.Root.get("/AcroForm")
            if form is not None:  # same object map as the pages: fields stay tied to widgets
                if not form.is_indirect:
                    form = content_pdf.make_indirect(form)
                pdf.Root.AcroForm = pdf.copy_foreign(form)
            layers = content_pdf.Root.get("/OCProperties")
            if layers is not None:  # which layers are switched off
                pdf.Root.OCProperties = pdf.copy_foreign(
                    layers if layers.is_indirect else content_pdf.make_indirect(layers))

        # PF-4: pikepdf's pdf.pages len()/index are O(pages) once the tree was mutated;
        # snapshot the pages once so every lookup below is O(1).
        pages = list(pdf.pages)
        n_pages = len(pages)

        # 2. Link-Annotierungen auf Vorspann-Seiten (TOC + Index)
        for rec in link_records:
            if rec.toc_page_idx >= n_pages:
                continue
            dest_page_abs = prepend_count + rec.content_page_0
            if dest_page_abs >= n_pages:
                continue

            toc_page = pages[rec.toc_page_idx]
            dest_page_obj = pages[dest_page_abs].obj

            # pikepdf >= 8 dropped pikepdf.Real — plain Python floats are coerced.
            rect = pikepdf.Array([
                float(_ML - 2),
                float(rec.y_baseline - 3),
                float(_A4_W - _MR + 2),
                float(rec.y_baseline + 11),
            ])

            annot = pdf.make_indirect(pikepdf.Dictionary(
                Type=pikepdf.Name("/Annot"),
                Subtype=pikepdf.Name("/Link"),
                Rect=rect,
                Border=pikepdf.Array([0, 0, 0]),
                Dest=pikepdf.Array([dest_page_obj, pikepdf.Name("/Fit")]),
            ))

            if "/Annots" in toc_page:
                toc_page["/Annots"].append(annot)
            else:
                toc_page["/Annots"] = pikepdf.Array([annot])

        # 3. Sidebar-Lesezeichen (Outline) — optional
        def _first_leaf_page(start_idx: int, folder_depth: int):
            for it in toc_items[start_idx:]:
                if it.depth <= folder_depth:
                    break
                if not it.is_folder and not it.other_file:
                    return prepend_count + it.page_start - 1
            return None  # nothing of this folder is in this file: a heading without a target

        def _fit(i: int):
            # same destination an int would resolve to ([page /Fit]) without the
            # per-item O(pages) page lookup inside pikepdf.
            return pikepdf.Array([pages[i].obj, pikepdf.Name.Fit])

        if with_bookmarks and toc_items and n_pages > 0:
            with pdf.open_outline(max_depth=200) as outline:  # as deep as a document can be
                outline.root.clear()
                depth_parents: dict = {-1: outline.root}

                for idx, item in enumerate(toc_items):
                    if item.other_file:
                        continue
                    parent = depth_parents.get(item.depth - 1, outline.root)

                    if item.is_folder:
                        dest = _first_leaf_page(idx + 1, item.depth)
                        oi = pikepdf.OutlineItem(item.name, None if dest is None else _fit(min(dest, n_pages - 1)))
                        parent.append(oi)
                        depth_parents[item.depth] = oi.children
                    else:
                        dest = prepend_count + item.page_start - 1
                        if 0 <= dest < n_pages:
                            oi = pikepdf.OutlineItem(item.name, _fit(dest))
                            parent.append(oi)

        out = io.BytesIO()
        pdf.save(out)
        return out.getvalue()


# ─────────────────────────────────────────────────────────────────────────────
# Öffentliche Export-Funktionen
# ─────────────────────────────────────────────────────────────────────────────

DEFAULT_EXPORT_OPTIONS = {
    "toc": True,          # printed table of contents
    "toc_links": True,    # clickable TOC entries
    "index": True,        # printed tag index (only if tags exist)
    "index_links": True,  # clickable index entries
    "bookmarks": True,    # PDF sidebar bookmarks (outline)
}


def _stage_tmp(path: str, data: bytes) -> str:
    """Write ``data`` to a sibling temp file (same dir), fsync; return the temp path.
    Cleans the temp on any failure; the OSError names the target file (IO-3). When the
    directory takes no new files but ``path`` is an existing file, the temp goes to the
    temp dir instead and :func:`_commit_files` writes in place (R12-1)."""
    import tempfile
    from formats.pdf_storage import _is_denied, make_private_tmp
    path = os.path.realpath(path)
    tmp = None  # SE-1: mkstemp = unpredictable name + O_EXCL, 0600 (never follows a planted link)
    try:
        try:
            tmp = make_private_tmp(path, "tmp")
        except OSError as e:
            if not (_is_denied(e) and os.path.isfile(path)):
                raise
            fd, tmp = tempfile.mkstemp(prefix="belegtool-stage-")
            os.close(fd)
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
    except BaseException as e:
        if tmp:
            try:
                os.remove(tmp)
            except OSError:
                pass
        if isinstance(e, OSError):
            raise OSError(e.errno, f"{e.strerror or e}: {path}", path) from e
        raise
    return tmp


def _rm(path) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def _make_backup(target: str) -> str:
    """Copy ``target`` to a NEW private ``<target>.bak-<random>`` (mkstemp: unpredictable,
    O_EXCL, 0600 while written; the original's mode is applied afterwards so a restore
    keeps it). Temp dir when the directory is read-only; a failed/partial copy is removed
    (R12-4)."""
    import tempfile
    from formats.pdf_storage import _is_denied, make_private_tmp
    try:
        backup = make_private_tmp(target, "bak")
    except OSError as e:
        if not _is_denied(e):
            raise
        fd, backup = tempfile.mkstemp(prefix="belegtool-bak-")
        os.close(fd)
    try:
        shutil.copyfile(target, backup)
        shutil.copymode(target, backup)
        return backup
    except BaseException:
        _rm(backup)
        raise


def _restore_backup(backup: str, target: str) -> None:
    try:
        from formats.pdf_storage import apply_original_attrs
        apply_original_attrs(backup, target)
        os.replace(backup, target)
    except OSError:
        with open(backup, "rb") as src:
            old = src.read()
        with open(target, "r+b") as f:
            f.write(old)
            f.truncate()
            f.flush()
            os.fsync(f.fileno())
        _rm(backup)


def _commit_files(staged: list) -> None:
    """Atomically replace each ``(tmp, target)``; on a failure roll back every target
    already replaced in THIS run (restore the previous version or remove a new file) and
    drop the remaining temps, so the user never sees a mixed set (IO-3). A target in a
    read-only directory (staged in the temp dir) is written in place (guarded, R12-1)."""
    from formats.pdf_storage import swap_file_in
    done = []  # (target, backup or None)
    try:
        for tmp, target in staged:
            target = os.path.realpath(target)
            backup = _make_backup(target) if os.path.exists(target) else None
            try:
                if os.path.dirname(os.path.abspath(tmp)) == os.path.dirname(target):
                    from formats.pdf_storage import apply_original_attrs
                    apply_original_attrs(tmp, target)  # SE-2
                    os.replace(tmp, target)
                else:  # staged in the temp dir: read-only directory -> guarded in place
                    swap_file_in(tmp, target)
            except BaseException as e:
                if backup:
                    _rm(backup)
                if isinstance(e, OSError):
                    raise OSError(e.errno, f"{e.strerror or e}: {target}", target) from e
                raise
            done.append((target, backup))
    except BaseException:
        for target, backup in reversed(done):
            try:
                if backup:
                    _restore_backup(backup, target)
                else:
                    os.remove(target)
            except OSError:
                pass
        raise
    finally:
        for tmp, _ in staged:
            _rm(tmp)
    for _, backup in done:
        if backup:
            _rm(backup)


def _write_atomic(path: str, data: bytes) -> None:
    _commit_files([(_stage_tmp(path, data), path)])


def export_pdf(nodes: List[PDFNode], path: str, options: Optional[dict] = None,
               problems: list = None) -> None:
    """Single-file export. ``options`` (see DEFAULT_EXPORT_OPTIONS) toggles the printed
    TOC (+links), the tag index (+links, only when tags exist) and the PDF bookmarks.
    Front matter is [TOC][index] before the content; page numbers and links account for it."""
    opts = {**DEFAULT_EXPORT_OPTIONS, **(options or {})}
    top = PDFStorage.filter_keep_ancestors(nodes)
    toc_items = _build_toc_items(top)
    index_items = _build_index_items(top) if opts["index"] else []
    want_toc = bool(opts["toc"])
    want_index = bool(index_items)  # only if tags actually produced entries

    # Pass 1: count front-matter pages (render drafts at offset 0).
    prepend_count = 0
    if want_toc:
        prepend_count += _get_pdf_page_count(_render_toc_pdf(toc_items, toc_offset=0)[0])
    if want_index:
        prepend_count += _get_pdf_page_count(_render_index_pdf(index_items, toc_offset=0)[0])

    # Pass 2: render final front matter with correct page numbers; collect link records
    # with absolute page indices within the front matter.
    prepend_pdfs: List[bytes] = []
    link_records: List[_LinkRecord] = []
    page_cursor = 0
    if want_toc:
        toc_bytes, recs = _render_toc_pdf(toc_items, toc_offset=prepend_count)
        prepend_pdfs.append(toc_bytes)
        if opts["toc_links"]:
            for r in recs:
                r.toc_page_idx += page_cursor
                link_records.append(r)
        page_cursor += _get_pdf_page_count(toc_bytes)
    if want_index:
        idx_bytes, recs = _render_index_pdf(index_items, toc_offset=prepend_count)
        prepend_pdfs.append(idx_bytes)
        if opts["index_links"]:
            for r in recs:
                r.toc_page_idx += page_cursor
                link_records.append(r)
        page_cursor += _get_pdf_page_count(idx_bytes)

    content = _export_nodes_to_bytes(top, problems)
    result = _assemble(prepend_pdfs, content, link_records, toc_items,
                       prepend_count, with_bookmarks=bool(opts["bookmarks"]))
    _write_atomic(path, result)


def export_pdf_with_toc(nodes: List[PDFNode], path: str) -> None:
    """Back-compat: full export (TOC + index + links + bookmarks)."""
    export_pdf(nodes, path)


def _split_at_boundaries(nodes: List[PDFNode], max_pages: int) -> List[List[PDFNode]]:
    """
    Teilt auf Knotengrenzen auf — nie mitten in einem Knoten oder Ordner.
    Ein Knoten, der allein > max_pages ist, bekommt eine eigene Datei.
    """
    groups: List[List[PDFNode]] = []
    current: List[PDFNode] = []
    current_count = 0

    for node in nodes:
        n = count_node_pages(node)
        if n and current_count and current_count + n > max_pages:  # never a part of empty folders only
            groups.append(current)
            current = []
            current_count = 0
        current.append(node)
        current_count += n

    if current:
        groups.append(current)
    return groups


def _pack_units(units, max_pages):
    """Greedy: pack ``(ref, pages)`` units into ordered groups whose page sums stay
    ``<= max_pages``; a single oversized unit gets its own group. Returns the refs
    grouped: ``List[List[ref]]``. Shared by every break level (#13)."""
    groups, cur, cur_n = [], [], 0
    for ref, n in units:
        if n and cur_n and cur_n + n > max_pages:  # never a part of empty folders only
            groups.append(cur)
            cur, cur_n = [], 0
        cur.append(ref)
        cur_n += n
    if cur:
        groups.append(cur)
    return groups


def _leaves_with_path(nodes, _path=()):
    """All non-empty leaves in document order, each paired with its folder-name path
    (so a split part can be rebuilt with the document's folder structure). The path holds
    the folder NODES (identity, not names — R2-02: same-named siblings must stay apart)."""
    out = []
    for node in nodes:
        if node.is_folder:
            out.extend(_leaves_with_path(node.children, _path + (node,)))
        elif count_node_pages(node) > 0:
            out.append((node, _path))
    return out


def _subtree_from_leaves(items):
    """Rebuild a pruned forest of folders holding the given ``(leaf, folder_path)``
    items — preserving order and merging shared folders — so a split part keeps the
    document's structure. Folder nodes are fresh; leaf nodes are reused as-is."""
    roots = []
    index = {}  # tuple of source-folder ids -> folder PDFNode (R2-02: id path, not names)

    def ensure(path):
        if not path:
            return None
        key = tuple(id(f) for f in path)
        if key in index:
            return index[key]
        parent = ensure(path[:-1])
        folder = PDFNode(name=path[-1].name, is_folder=True)
        index[key] = folder
        if parent is None:
            roots.append(folder)
        else:
            parent.add_child(folder)
        return folder

    for leaf, path in items:
        parent = ensure(path)
        if parent is None:
            roots.append(leaf)
        else:
            parent.add_child(leaf)
    return roots


def _drop_dead_links(data: bytes) -> bytes:
    """CP-3: after a page-level cut, drop internal link annotations whose destination page is
    not part of this file (pypdf nulls/orphans them); URI links stay."""
    try:
        import pikepdf
        with pikepdf.open(io.BytesIO(data)) as pdf:
            own = {pg.obj.objgen for pg in pdf.pages}
            changed = False

            def alive(d):
                try:
                    return d is not None and len(d) > 0 and d[0] is not None \
                        and d[0].objgen in own
                except Exception:
                    return False

            for pg in pdf.pages:
                annots = pg.obj.get("/Annots")
                if annots is None:
                    continue
                keep = pikepdf.Array()
                for a in annots:
                    dead = False
                    if a.get("/Subtype") == pikepdf.Name.Link:
                        if "/Dest" in a:
                            dead = not alive(a["/Dest"])
                        else:
                            act = a.get("/A")
                            if act is not None and act.get("/S") == pikepdf.Name.GoTo:
                                dead = not alive(act.get("/D"))
                    if dead:
                        changed = True
                    else:
                        keep.append(a)
                if len(keep) != len(annots):
                    pg.obj["/Annots"] = keep
            if not changed:
                return data
            buf = io.BytesIO()
            pdf.save(buf)
            return buf.getvalue()
    except Exception as e:
        logger.warning("Tote Links konnten nicht entfernt werden: %s", e)
        return data


def _page_cutter(data):
    """``indices -> (pdf_bytes, page_count)`` over one parse of ``data``; ``.close()`` frees it."""
    if has_form(data):
        splitter = Splitter(data)

        def cut(indices):
            return splitter.cut(indices), len(indices)

        cut.close = splitter.close
        return cut

    reader = open_reader(without_foreign_resources(data))

    def cut(indices):
        nonlocal reader
        writer = PdfWriter()
        try:
            copy_pages(writer, reader, indices)
        except Exception as e:  # damage only pypdf stumbles over, see append_document
            logger.warning("Seiten nicht kopierbar – Datei neu geschrieben: %s", type(e).__name__)
            reader, writer = open_reader(data, rewrite=True), PdfWriter()
            copy_pages(writer, reader, indices)
        buf = io.BytesIO()
        writer.write(buf)
        return buf.getvalue(), len(writer.pages)

    cut.close = lambda: None
    return cut


def _slice_leaf(leaf, indices, problems=None, cutters=None):
    """A new leaf holding only ``indices`` (0-based) of ``leaf``'s pages — for the
    page-level split, where a document is cut across files. The name carries the
    original page range so each part stays identifiable.

    N-3 (QS 2026-11-04): a failed slice (pdf_length claims more pages than the bytes
    hold, or broken bytes) used to produce an EMPTY part that still claimed
    ``len(indices)`` pages — the TOC entries after it pointed one page off, and the
    only trace was the (default-silent) log. The part now carries its REAL page count
    and the failure is reported upward via ``problems`` (→ export ``warning``).

    ``cutters`` (``id(leaf) -> _page_cutter``) lets all slices of one document share its
    parse; without it every slice reads the whole document again (quadratic)."""
    cache = {} if cutters is None else cutters
    part_bytes = None
    try:
        cut = cache.get(id(leaf))
        if cut is None:
            cut = cache[id(leaf)] = _page_cutter(leaf.current_pdf_data or b"")
        part_bytes, count = cut(indices)
    except Exception as e:  # keep the export going; the missing pages are reported
        logger.warning("Seiten-Split von '%s' fehlgeschlagen: %s", leaf.name, e)
        if problems is not None:
            problems.append(_pages_missing(leaf.name))
    finally:
        if cutters is None:
            for owned in cache.values():
                owned.close()
    if part_bytes is None:  # nothing could be cut: an empty part, reported above
        buf = io.BytesIO()
        PdfWriter().write(buf)
        part_bytes, count = buf.getvalue(), 0
    part = PDFNode(name=f"{leaf.name} (S. {indices[0] + 1}–{indices[-1] + 1})",
                   pdf_data=_drop_dead_links(part_bytes))
    part.pdf_length = count  # the REAL count, never the claim
    part.tags = list(getattr(leaf, "tags", []) or [])
    return part


def _subtree_from_pages(group, problems=None, cutters=None):
    """Rebuild a part's forest from page units, coalescing consecutive same-leaf
    pages into one (possibly partial) leaf and keeping folder paths. A run that
    covers all of a leaf's pages reuses the leaf untouched; a partial run is sliced."""
    runs = []  # [leaf, path, [indices]]
    for leaf, path, pi in group:
        if runs and runs[-1][0] is leaf and runs[-1][2][-1] == pi - 1:
            runs[-1][2].append(pi)
        else:
            runs.append([leaf, path, [pi]])
    items = []
    for leaf, path, indices in runs:
        part = leaf if len(indices) == count_node_pages(leaf) else _slice_leaf(leaf, indices, problems, cutters)
        items.append((part, path))
    return _subtree_from_leaves(items)


def _plan_groups(nodes, max_pages, level, problems=None):
    """Plan the parts WITHOUT leaving the source tree re-parented (F-7): building a
    part's folders reparents the reused leaves, so restore parent/position afterwards."""
    saved = [(leaf, leaf.parent, leaf.position) for leaf, _ in _leaves_with_path(nodes)]
    try:
        return _plan_groups_impl(nodes, max_pages, level, problems)
    finally:
        for leaf, parent, position in saved:
            leaf.parent = parent
            leaf.position = position


def _plan_groups_impl(nodes, max_pages, level, problems=None):
    """Split the export forest into ordered parts of ``<= max_pages`` pages (#13).

    ``level``:
      ``'top'``    — units are the top-level nodes; a top folder is never split.
      ``'folder'`` — units are leaves; a folder may be split across parts at child
                     boundaries, but a leaf is never split.
      ``'page'``   — units are pages; a leaf may be split across parts (mid-document).

    Returns ``List[List[PDFNode]]`` — a pruned forest per part, ready for
    ``_build_toc_items`` / ``_export_nodes_to_bytes``."""
    if level == 'top':
        return _split_at_boundaries(nodes, max_pages)
    if level == 'folder':
        leaves = _leaves_with_path(nodes)
        units = [((leaf, path), count_node_pages(leaf)) for leaf, path in leaves]
        return [_subtree_from_leaves(grp) for grp in _pack_units(units, max_pages)]
    if level == 'page':
        units = []
        for leaf, path in _leaves_with_path(nodes):
            for pi in range(count_node_pages(leaf)):
                units.append(((leaf, path, pi), 1))
        cutters = {}
        try:
            return [_subtree_from_pages(grp, problems, cutters)
                    for grp in _pack_units(units, max_pages)]
        finally:
            for cut in cutters.values():
                cut.close()
    raise ValueError(f"unknown split level: {level!r}")


def _part_paths(base_path, n):
    """Output paths for an ``n``-part split — the base for a single part, else
    ``<base>_Teil_<i>.<ext>``. Single source of truth for the part naming."""
    if n <= 1:
        return [base_path]
    base_name = os.path.splitext(base_path)[0]
    ext = os.path.splitext(base_path)[1] or ".pdf"
    return [f"{base_name}_Teil_{i + 1}{ext}" for i in range(n)]


def plan_split_paths(nodes: List[PDFNode], base_path: str, max_pages: int,
                     level: str = 'top') -> List[str]:
    """The file paths an export split WOULD write — without writing anything. Lets the
    caller check for overwrites and confirm before clobbering existing files (#13)."""
    top = PDFStorage.filter_keep_ancestors(nodes)
    return _part_paths(base_path, len(_plan_groups(top, max_pages, level)))


def export_pdf_split_with_toc(nodes: List[PDFNode], base_path: str,
                               max_pages: int, level: str = 'top',
                               problems: list = None,
                               options: Optional[dict] = None) -> List[str]:
    """
    Aufteilen in mehrere Dateien. Jede Datei hat einen TOC mit Querverweisen
    auf die anderen Dateien. Gibt Liste der erstellten Pfade zurück.
    ``level`` ('top'/'folder'/'page') wählt die Bruchgrenze — siehe ``_plan_groups``.
    ``problems`` (Liste) sammelt Export-Degradationen (z. B. fehlgeschlagene
    Seiten-Slices, N-3) für die Warnanzeige des Aufrufers.
    """
    top = PDFStorage.filter_keep_ancestors(nodes)
    groups = _plan_groups(top, max_pages, level, problems)

    if not groups:
        return []  # nothing to export (empty forest) — write no file, report no paths

    if len(groups) == 1:
        # ONE part only: this is a plain single-file export — honour the user's options
        # (toc/index/bookmarks) instead of the all-on defaults (audit C5).
        export_pdf(top, base_path, options, problems)
        return [base_path]

    paths = _part_paths(base_path, len(groups))
    file_names = [os.path.basename(p) for p in paths]

    group_items = [_build_toc_items(g) for g in groups]

    # Einträge je Datei: eigene + graue Querverweise auf die anderen Teile
    full_lists: List[List[_TocItem]] = []
    for idx in range(len(groups)):
        full_items: List[_TocItem] = []
        for other_idx, (other_items, other_name) in enumerate(zip(group_items, file_names)):
            if other_idx == idx:
                full_items.extend(other_items)
            else:
                for it in other_items:
                    full_items.append(_TocItem(
                        depth=it.depth, name=it.name,
                        page_start=it.page_start, page_end=it.page_end,  # keep the page for the cross-ref
                        is_folder=it.is_folder, other_file=other_name,
                    ))
        full_lists.append(full_items)

    # N-1 (QS 2026-11-04): the parts do NOT all have the same TOC page count (the last
    # part has fewer header rows, row counts differ) — a cross-reference must add the
    # TARGET part's offset. Pass 1 renders a draft per part to get every count (row
    # layout is offset-independent), pass 2 renders final TOCs with the offset map.
    toc_counts = []
    for idx, full_items in enumerate(full_lists):
        draft, _ = _render_toc_pdf(full_items, toc_offset=0,
                                   subtitle=f"Teil {idx + 1} von {len(groups)}")
        toc_counts.append(_get_pdf_page_count(draft))
    offsets = {file_names[i]: toc_counts[i] for i in range(len(groups))}

    staged = []
    try:
        _render_split_parts(groups, full_lists, paths, toc_counts, offsets, staged, problems)
        _commit_files(staged)
    except BaseException:
        for tmp, _ in staged:
            try:
                os.remove(tmp)
            except OSError:
                pass
        raise
    return paths


def _render_split_parts(groups, full_lists, paths, toc_counts, offsets, staged, problems=None):
    for idx, (group, full_items, path) in enumerate(zip(groups, full_lists, paths)):
        subtitle = f"Teil {idx + 1} von {len(groups)}"
        final_toc, link_records = _render_toc_pdf(
            full_items, toc_offset=toc_counts[idx], subtitle=subtitle, other_offsets=offsets)
        content = _export_nodes_to_bytes(group, problems)

        result = _assemble_pdf(final_toc, content, link_records, full_items, toc_counts[idx])
        staged.append((_stage_tmp(path, result), path))
