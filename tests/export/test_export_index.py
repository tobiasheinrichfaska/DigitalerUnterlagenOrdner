# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Tag index in the PDF export + the export-options toggles (TOC / index / bookmarks)."""

import io
import unicodedata
import fitz
import pikepdf

from formats.pdf_node import PDFNode
from formats.toc_export import _build_index_items, _build_toc_items, empty_leaf_names, export_pdf
from core.api import CoreApi
from core.model import Document, Node
from tests.doc_support import api_with_doc, api_with_named_entry, api_with_sheets
from formats import toc_export, toc_export as T
from tests.helpers import create_valid_pdf, pdfium_page_texts
from tests.pdf_support import counted_leaf, dark_pages, layered_pdf, node_folder, saved_bytes, words_of
from pypdf import PdfReader
from reportlab.pdfgen import canvas


def _pdf(n=1):
    d = fitz.open()
    for i in range(n):
        d.new_page(width=300, height=300).insert_text((40, 60), f"p{i}")
    b = d.tobytes()
    d.close()
    return b


def _leaf(name, tags=(), pages=1):
    n = PDFNode(name=name, pdf_data=_pdf(pages))
    n.tags = list(tags)
    n.pdf_length = pages
    return n


def _folder(name, children, tags=()):
    f = PDFNode(name=name, is_folder=True)
    f.tags = list(tags)
    for c in children:
        f.add_child(c)
    return f


def _index_map(items):
    """Flat index entries → {tag: [(name, page), …]} in order."""
    m, cur = {}, None
    for it in items:
        if it.is_header:
            cur = it.text
            m[cur] = []
        else:
            m[cur].append((it.text, it.page))
    return m


# --- index builder ----------------------------------------------------------

def test_index_groups_documents_by_tag_with_pages():
    a = _leaf("A", ["Steuer"], 2)          # pages 1-2
    b = _leaf("B", ["Steuer", "2024"], 1)  # page 3
    c = _leaf("C", [], 1)                   # page 4, no tags → not indexed
    m = _index_map(_build_index_items([a, b, c]))
    assert m == {"2024": [("B", 3)], "Steuer": [("A", 1), ("B", 3)]}  # tags alpha, entries in page order


def test_index_inherits_folder_tags():
    leaf = _leaf("Doc", [], 1)
    folder = _folder("Ordner", [leaf], tags=["Projekt"])
    assert _index_map(_build_index_items([folder])) == {"Projekt": [("Doc", 1)]}


def test_index_of_a_part_keeps_the_tags_of_the_folders_above(tmp_path):  # audit round 73
    def node(name, *children, tags=(), **data):
        return Node(id=name, name=name, tags=tuple(tags), children=children, is_folder=bool(children), **data)
    leaves = [node(name, original_data=_pdf(), pdf_length=1, tags=["Eigen"] if name == "A" else []) for name in "AB"]
    api, sid = api_with_doc(Document(node("r", node("Bank", node("2025", *leaves, tags=["Jahr"]), tags=["Steuer"]))))
    path = str(tmp_path / "a.pdf")
    assert api.export(sid, path, ["A"], {"toc": False, "index": True})["ok"]
    with open(path, "rb") as file:
        shown = pdfium_page_texts(file.read())[0]
    assert all(word in shown for word in ("Eigen", "Jahr", "Steuer")) and "B" not in shown.replace("Bank", "")


def test_index_empty_without_tags():
    assert _build_index_items([_leaf("A", [], 1), _leaf("B", [], 1)]) == []


# --- export-options toggles -------------------------------------------------

def _pages(path):
    with pikepdf.open(path) as p:
        return len(p.pages)


def test_export_front_matter_toggles(tmp_path):
    nodes = [_leaf("A", ["Steuer"], 1), _leaf("B", [], 1)]  # 2 content pages, has a tag
    content_only = str(tmp_path / "none.pdf")
    toc_only = str(tmp_path / "toc.pdf")
    full = str(tmp_path / "full.pdf")
    export_pdf(nodes, content_only, {"toc": False, "index": False, "bookmarks": False})
    export_pdf(nodes, toc_only, {"toc": True, "index": False})
    export_pdf(nodes, full)  # toc + index + bookmarks
    assert _pages(content_only) == 2          # just the content
    assert _pages(toc_only) > _pages(content_only)   # TOC adds front matter
    assert _pages(full) > _pages(toc_only)           # index adds more


def test_export_index_skipped_when_no_tags(tmp_path):
    nodes = [_leaf("A", [], 1)]  # no tags → index auto-skipped even if requested
    with_idx = str(tmp_path / "a.pdf")
    no_idx = str(tmp_path / "b.pdf")
    export_pdf(nodes, with_idx, {"toc": True, "index": True})
    export_pdf(nodes, no_idx, {"toc": True, "index": False})
    assert _pages(with_idx) == _pages(no_idx)  # nothing to index → identical front matter


def test_export_bookmarks_toggle(tmp_path):
    nodes = [_leaf("A", [], 1)]
    bm = str(tmp_path / "bm.pdf")
    nobm = str(tmp_path / "nobm.pdf")
    export_pdf(nodes, bm, {"toc": True, "bookmarks": True})
    export_pdf(nodes, nobm, {"toc": True, "bookmarks": False})
    with pikepdf.open(bm) as p:
        assert len(list(p.open_outline().root)) > 0
    with pikepdf.open(nobm) as p:
        assert len(list(p.open_outline().root)) == 0


def test_r7_d4_bookmarks_without_any_page_do_not_crash(tmp_path):
    # Folder-only / empty-leaf documents with the TOC switched off have 0 pages: the
    # bookmark pass used min(dest, -1) -> IndexError.
    from formats.pdf_node import PDFNode
    from formats.toc_export import export_pdf
    f = PDFNode(name="A", is_folder=True)
    export_pdf([f], str(tmp_path / "o.pdf"), {"toc": False, "index": False, "bookmarks": True})


# R9-T1: the tag index order is locale-independent and shared with the UI (webui/src/lib/tags.js)
def test_r9_t1_index_order_is_fold_then_codepoint_and_matches_shared_fixture():
    import json
    import pathlib
    cases = json.loads((pathlib.Path(__file__).parents[1] / "tag_sort_cases.json").read_text("utf-8"))
    for c in cases:
        n = _leaf("D", tags=c["input"])
        got = [it.text for it in _build_index_items([n]) if it.is_header]
        assert got == c["expected"], c


def test_r9_t1_umlaut_sorts_with_its_base_letter():
    n = _leaf("D", tags=["Zoll", "Ärzte", "Österreich", "Apfel", "Aerzte"])
    got = [it.text for it in _build_index_items([n]) if it.is_header]
    assert got == ["Aerzte", "Apfel", "Ärzte", "Österreich", "Zoll"]
# --- audit regressions (EX-1, EX-3) -------------------------------------------

def test_export_only_empty_folder_no_toc_with_bookmarks_does_not_crash(tmp_path):
    """EX-1: zero content pages + toc off + bookmarks on used to raise
    'Accessing nonexistent PDF page number' (dest clamped to -1)."""
    out = tmp_path / "e.pdf"
    export_pdf([_folder("F001", [])], str(out), {"toc": False})
    with pikepdf.open(str(out)) as pdf:
        assert len(pdf.pages) == 0


def test_export_folder_with_only_zero_page_leaf_no_toc(tmp_path):
    out = tmp_path / "e.pdf"
    empty = PDFNode(name="L", pdf_data=b"")
    empty.pdf_length = 0
    export_pdf([_folder("F", [empty])], str(out),
               {"toc": False, "bookmarks": True})
    with pikepdf.open(str(out)) as pdf:
        assert len(pdf.pages) == 0


def test_index_tag_order_is_deterministic_for_case_variants():
    """EX-3: tags differing only by case must sort by (casefold, original)."""
    a = _build_index_items([_leaf("D", tags=["alpha", "Alpha", "ALPHA"])])
    b = _build_index_items([_leaf("D", tags=["ALPHA", "Alpha", "alpha"])])
    heads = lambda items: [i.text for i in items if i.is_header]
    assert heads(a) == heads(b) == ["ALPHA", "Alpha", "alpha"]


def test_index_tag_order_independent_of_hash_seed():
    import os, subprocess, sys
    code = ("from tests.export.test_export_index import _leaf\n"
            "from formats.toc_export import _build_index_items\n"
            "print([i.text for i in _build_index_items([_leaf('D', tags=['alpha','Alpha','ALPHA','Beta'])]) if i.is_header])")
    outs = set()
    for seed in ("0", "1", "2", "3", "4", "5"):
        env = dict(os.environ, PYTHONHASHSEED=seed)
        r = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True,
                           cwd=os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
        assert r.returncode == 0, r.stderr
        outs.add(r.stdout.strip())
    assert len(outs) == 1


# --- acceptance findings AC-1/2/4/5, IO-6
# --- AC-2 -------------------------------------------------------------------
def test_export_of_only_empty_folders_is_nothing_to_export(tmp_path):
    api = CoreApi()
    sid = api.open()["session"]
    root = api.get_state(sid)["tree"]["id"]
    r = api.dispatch(sid, {"type": "AddFolder", "parent_id": root, "name": "F"})
    fid = r["tree"]["children"][0]["id"]
    out = api.export(sid, str(tmp_path / "e.pdf"), node_ids=[fid])
    assert out == {"ok": False, "error": "nichts zu exportieren"}
    assert not (tmp_path / "e.pdf").exists()


# --- audit round 38
def test_the_list_of_skipped_entries_comes_last(tmp_path, monkeypatch):
    # its names may hold "; ", so nothing after it could be told apart
    api, session, _leaf = api_with_named_entry()
    monkeypatch.setattr(toc_export, "export_pdf", lambda nodes, path, options, problems: problems.append("X: fehlt"))
    warning = api.export(session, str(tmp_path / "a.pdf"))["warning"]
    assert warning == "X: fehlt; Ohne Seiten übersprungen: Leer; B"


# --- audit round 43
def test_the_bookmark_of_an_empty_folder_leads_nowhere(tmp_path):
    api, sid = api_with_sheets(tmp_path, [1, 1])
    out = str(tmp_path / "E.pdf")
    assert api.export(sid, out)["ok"]
    with pikepdf.open(out) as pdf, pdf.open_outline() as outline:
        marks = {item.title: item.destination for item in outline.root}
    assert len(marks) == 3
    assert marks["Leer"] is None
    assert all(target is not None for title, target in marks.items() if title != "Leer")


# --- audit round 49
def test_bookmarks_of_deep_folders_are_written(tmp_path):
    node = counted_leaf("tief", layered_pdf(1))
    for level in range(40, 0, -1):
        node = node_folder(f"o{level}", node)
    data = saved_bytes(tmp_path / "m.belegtool", node)
    assert dark_pages(data) == [False]
    api = CoreApi()
    sid = api.open(None, str(tmp_path / "m.belegtool"))["session"]
    assert api.export(sid, str(tmp_path / "e.pdf"), None, {"toc": False, "bookmarks": True})["ok"]
    for written in (data, (tmp_path / "e.pdf").read_bytes()):
        with pikepdf.open(io.BytesIO(written)) as pdf:
            entry, titles = pdf.Root.Outlines, []
            while "/First" in entry:
                entry = entry.First
                titles.append(str(entry.Title))
        assert len(titles) == 41 and titles[-1] == "tief"


# --- mutation audit x3
def _sheet(name, pages=1):
    n = PDFNode(name=name, pdf_data=_pdf(pages))
    n.pdf_length = pages
    return n


def _empty_leaf(name):
    return PDFNode(name=name)          # no data, no pages


def _plain_folder(name, children=()):
    f = PDFNode(name=name, is_folder=True)
    for c in children:
        f.add_child(c)
    return f


# MU-15  toc_export.py:97/98  empty_leaf_names reports exactly the page-less LEAVES
def test_empty_leaf_names_lists_only_pageless_leaves_recursively():
    forest = [_sheet("A", 2), _empty_leaf("E1"), _plain_folder("F", [_empty_leaf("E2"), _sheet("B", 1)]),
              _plain_folder("EmptyFolder")]
    assert empty_leaf_names(forest) == ["E1", "E2"]       # folders are never "empty leaves"
    assert empty_leaf_names([_sheet("A", 1)]) == []
    assert empty_leaf_names([]) == []


# MU-16  toc_export.py:117/118  TOC items: empty leaves are skipped, page ranges are exact
def test_build_toc_items_numbers_pages_and_skips_empty_leaves():
    forest = [_sheet("A", 2), _empty_leaf("E"), _plain_folder("F", [_sheet("B", 3), _sheet("C", 1)])]
    items = [(i.depth, i.name, i.page_start, i.page_end, i.is_folder)
             for i in _build_toc_items(forest)]
    assert items == [
        (0, "A", 1, 2, False),
        (0, "F", 3, 3, True),        # a folder points at the first page that follows it
        (1, "B", 3, 5, False),
        (1, "C", 6, 6, False),
    ]


# MU-19  toc_export.py:469  bookmark of a folder without any document has no target (audit 43)
def test_bookmark_for_a_folder_without_documents_has_no_target(tmp_path):
    out = str(tmp_path / "bm.pdf")
    export_pdf([_plain_folder("Leer"), _sheet("A", 2)], out,
               {"toc": True, "bookmarks": True, "index": False})
    with pikepdf.open(out) as pdf:
        with pdf.open_outline() as outline:
            titles = [o.title for o in outline.root]
            assert titles == ["Leer", "A"]
            leer, a = outline.root
            assert leer.destination is None  # it used to open the sheet of another entry
            # 1 TOC page in front: "A" lands on content page 0 (= page index 1)
            assert [p.objgen for p in pdf.pages].index(a.destination[0].objgen) == 1


# MU-20  toc_export.py:244/378/381/385  printed-TOC content stream: black text, dotted grey
#        leader that ends 6 pt before the right-aligned page number
def test_toc_page_uses_black_text_and_a_dotted_leader_before_the_page_number():
    import io
    import re
    from formats.toc_export import _render_toc_pdf
    items = _build_toc_items([_plain_folder("Ordner", [_sheet("Doc", 2)])])
    toc_bytes, _recs = _render_toc_pdf(items, toc_offset=1)
    with pikepdf.open(io.BytesIO(toc_bytes)) as pdf:
        stream = pdf.pages[0].Contents.read_bytes().decode("latin-1")
    assert set(re.findall(r"^(\S+ \S+ \S+) rg$", stream, re.M)) == {"0 0 0"}   # never coloured text
    assert "[1 3] 0 d" in stream and ".4 w" in stream and ".65 .65 .65 RG" in stream
    assert "[] 0 d" in stream and "0 0 0 RG" in stream                          # state is reset after
    leader = re.search(r"n ([\d.]+) ([\d.]+) m ([\d.]+) ([\d.]+) l S\n\[\] 0 d", stream)
    assert leader and leader.group(2) == leader.group(4)                      # horizontal line
    page_x = float(re.search(r"1 0 0 1 ([\d.]+) [\d.]+ Tm \(S\. 2\)", stream).group(1))
    assert abs(float(leader.group(3)) - (page_x - 6)) < 0.01                   # ends 6 pt before "S. 2"
    assert float(leader.group(1)) > 72                                         # starts after the name


# MU-20b  toc_export.py:378/381/385 (_render_index_pdf)  the tag-index page has the same leader contract
def test_tag_index_page_uses_a_dotted_leader_ending_6pt_before_the_page_number():
    import io
    import re
    from formats.toc_export import _build_index_items, _render_index_pdf
    doc = _sheet("Doc", 1)
    doc.tags = ["Steuer"]
    idx_bytes, _recs = _render_index_pdf(_build_index_items([doc]), toc_offset=1)
    with pikepdf.open(io.BytesIO(idx_bytes)) as pdf:
        stream = pdf.pages[0].Contents.read_bytes().decode("latin-1")
    assert set(re.findall(r"^(\S+ \S+ \S+) rg$", stream, re.M)) == {"0 0 0"}
    assert "[1 3] 0 d" in stream and ".4 w" in stream and ".65 .65 .65 RG" in stream
    assert "[] 0 d" in stream and "0 0 0 RG" in stream
    leader = re.search(r"n ([\d.]+) ([\d.]+) m ([\d.]+) ([\d.]+) l S\n\[\] 0 d", stream)
    assert leader and leader.group(2) == leader.group(4)
    page_x = float(re.search(r"1 0 0 1 ([\d.]+) [\d.]+ Tm \(S\. 2\)", stream).group(1))
    assert abs(float(leader.group(3)) - (page_x - 6)) < 0.01
    assert float(leader.group(1)) > 72


def test_a_long_tag_index_goes_on_over_pages():
    from formats.toc_export import _build_index_items, _render_index_pdf
    doc = _sheet("Doc", 1)
    doc.tags = [f"Tag{i:03d}" for i in range(90)]
    data, _recs = _render_index_pdf(_build_index_items([doc]), toc_offset=1)
    pages = [page.extract_text() for page in PdfReader(io.BytesIO(data)).pages]
    assert len(pages) > 1
    assert [t for t in doc.tags if not any(t in page for page in pages)] == []


# --- audit m3 (Y-4, Y-6), Z-1, L-1
def _blank_bytes(n=1):
    p = pikepdf.Pdf.new()
    for _ in range(n):
        p.add_blank_page(page_size=(200, 300))
    b = io.BytesIO()
    p.save(b)
    return b.getvalue()


def test_toc_text_has_no_box_glyphs(tmp_path):
    p = str(tmp_path / "a.pdf")
    T.export_pdf([PDFNode(name="Łódź Привет 日本 a\tb", pdf_data=_blank_bytes(1))], p)
    text = PdfReader(p).pages[0].extract_text()
    assert "■" not in text and "■" not in text
    assert "\t" not in text


# --- import audit 2 (2026-12-13)
# --- 4: decomposed umlauts ----------------------------------------------------------
_NFD = unicodedata.normalize("NFD", "Müller Grüße")


def test_toc_and_index_render_nfd_umlauts(tmp_path):
    from formats.pdf_node import PDFNode
    from formats.toc_export import export_pdf
    node = PDFNode(name=_NFD)
    node.set_original_and_current_data(create_valid_pdf(pages=1), None, None, None, False)
    node.tags = [_NFD]
    target = tmp_path / "out.pdf"
    export_pdf([node], str(target), {"toc": True, "tag_index": True})
    front = words_of(target.read_bytes())
    assert "M?" not in front and "u?" not in front
    assert front.count("Müller Grüße") >= 3  # TOC line, index heading, index entry


# --- dependency updates 2026-12
def _text_pdf(*pages: str) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    for text in pages:
        c.drawString(72, 700, text)
        c.showPage()
    c.save()
    return buf.getvalue()


# --- TOC export (reportlab) -------------------------------------------------------------------
def _text_leaf(name, text, tags=()):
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
    folder.add_child(_text_leaf("Beleg Straße 12 €", "INHALT-A", ["Steuer"]))
    out = tmp_path / "toc.pdf"
    export_pdf([folder, _text_leaf("Zweiter", "INHALT-B")], str(out), {"toc": True, "index": True, "bookmarks": True})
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


def test_page_numbers_and_links_after_a_long_toc_and_tag_index(tmp_path):
    """Audit round 86: both lists run over several pages, and everything after them has to count all of these."""
    docs = [_leaf(f"D{i:03d}", tags=[f"T{i:03d}"]) for i in range(60)]
    out = tmp_path / "x.pdf"
    export_pdf(docs, str(out))
    with fitz.open(str(out)) as pdf:
        texts = [page.get_text() for page in pdf]
        front = next(i for i, text in enumerate(texts) if text.startswith("p0"))
        index = next(i for i, text in enumerate(texts) if text.startswith("Stichwortverzeichnis"))
        assert index > 1 and front - index > 1 and len(texts) == front + 60  # precondition: several pages each
        for first, end in ((0, index), (index, front)):
            listed = []
            for page in range(first, end):
                words = pdf[page].get_text("words")
                for link in pdf[page].get_links():
                    x, y = link["from"].x0 + 1, (link["from"].y0 + link["from"].y1) / 2
                    row = [w[4] for w in sorted(words) if w[1] < y < w[3]]
                    listed.append((row[0], int(row[-1]), link["page"]))
            assert listed == [(f"D{i:03d}", front + i + 1, front + i) for i in range(60)]
        assert [mark[2] for mark in pdf.get_toc()] == [front + i + 1 for i in range(60)]
