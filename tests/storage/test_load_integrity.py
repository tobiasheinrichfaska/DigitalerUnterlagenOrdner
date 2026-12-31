# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Load integrity of corrupt .belegtool files (QS-Gegenprüfung 2026-11-04: H-1, M-3, N-4).

A damaged file must open with VISIBLE warnings (``PDFStorage.load_warnings`` →
``CoreApi.open``'s ``warning`` field), never silently empty or flat, and a degraded
open must NOT bind the on-disk path — otherwise a plain Ctrl+S overwrites the
still-rescuable original with the degraded tree (the H-1 data-loss chain).
"""

import os
import io
import json
import re
from pathlib import Path

import fitz
import pytest
from pypdf import PdfReader, PdfWriter

import formats.pdf_storage as ps
from core.api import CoreApi
from core.bridge import load_belegtool, save_belegtool
from core.commands import CommandError, GroupIntoFolder, InsertNodes, Redact, Split, SplitInto
from core.engine import RealEngine
from core.model import Document, Node
from core.redaction import Region
from core.session import DocumentSession
from formats.pdf_storage import PDFStorage
from doc_support import file_with_structure
import pikepdf


def _pdf(n=1, tag="P"):
    d = fitz.open()
    for i in range(n):
        d.new_page(width=200, height=200).insert_text((50, 80), f"{tag}{i}")
    b = d.tobytes()
    d.close()
    return b


def _page_texts(data: bytes):
    d = fitz.open(stream=data, filetype="pdf")
    try:
        return [p.get_text().strip() for p in d]
    finally:
        d.close()


def _save(tmp_path, children, name="doc"):
    doc = Document(Node(name="root", is_folder=True, children=tuple(children)))
    path = str(tmp_path / f"{name}.belegtool")
    save_belegtool(doc, path)
    return path


def _crafted(tmp_path, json_str, n_pages=2, name="crafted"):
    """A .belegtool whose /JSONStructure is exactly ``json_str`` (crafted corruption)."""
    writer = PdfWriter()
    if n_pages:
        reader = PdfReader(io.BytesIO(_pdf(n_pages)))
        for page in reader.pages:
            writer.add_page(page)
    writer.add_metadata({"/JSONStructure": json_str})
    path = str(tmp_path / f"{name}.belegtool")
    with open(path, "wb") as f:
        writer.write(f)
    return path


def _flaky_reader(monkeypatch, fail_calls):
    """Make the Nth..Mth PdfReader construction in pdf_storage raise (the page-tree
    parse is call 2; the sanitize-retry is call 3)."""
    real = ps.PdfReader
    calls = {"n": 0}

    def make(*a, **k):
        calls["n"] += 1
        if calls["n"] in fail_calls:
            raise Exception("synthetischer Seitenbaum-Defekt")
        return real(*a, **k)

    monkeypatch.setattr(ps, "PdfReader", make)
    return calls


# --- H-1: unreadable page tree ------------------------------------------------

def test_unreadable_page_tree_warns_instead_of_silent_empty(tmp_path, monkeypatch):
    path = _save(tmp_path, [Node(name="leaf", original_data=_pdf(2), pdf_length=2)])
    _flaky_reader(monkeypatch, fail_calls={2, 3})  # page tree broken, repair fails too
    storage = PDFStorage(path)
    warnings = list(getattr(storage, "load_warnings", []))
    assert any("Seitenbaum" in w for w in warnings), warnings
    assert storage.root.children == []  # nothing rescuable — but LOUDLY so


def test_unreadable_page_tree_rescued_by_repair(tmp_path, monkeypatch):
    """The repair retry (a full pikepdf rewrite) recovers the content, but the repaired
    bytes are NOT the on-disk file — the load must stay degraded (warning → Save-As)."""
    path = _save(tmp_path, [Node(name="leaf", original_data=_pdf(2), pdf_length=2)])
    _flaky_reader(monkeypatch, fail_calls={2})  # repair retry (call 3) succeeds
    storage = PDFStorage(path)
    assert [c.name for c in storage.root.children] == ["leaf"]
    warnings = list(getattr(storage, "load_warnings", []))
    assert any("repariert" in w for w in warnings), warnings


def test_real_broken_count_is_repaired_with_warning(tmp_path):
    """A REAL page-tree defect (non-numeric /Count): pikepdf regenerates the tree, the
    structure loads fully, and the load reports the repair (never silently empty)."""
    structure = {"children": [{"name": "A", "pdf_length": 2}]}
    path = _crafted(tmp_path, json.dumps(structure), n_pages=2, name="broken_count")
    raw = Path(path).read_bytes()
    assert raw.count(b"/Count 2") >= 1  # precondition: the raw tree is visible
    Path(path).write_bytes(raw.replace(b"/Count 2", b"/Count x", 1))
    storage = PDFStorage(path)
    warnings = list(getattr(storage, "load_warnings", []))
    assert [c.name for c in storage.root.children] == ["A"], warnings
    assert storage.root.children[0].pdf_length == 2
    assert any("repariert" in w or "Seitenbaum" in w for w in warnings), warnings


def test_open_degraded_does_not_bind_path(tmp_path, monkeypatch):
    """CoreApi.open on a degraded file: ok with warning, but Ctrl+S must become
    Save-As (document_path None) so the original is never overwritten."""
    path = _save(tmp_path, [Node(name="leaf", original_data=_pdf(2), pdf_length=2)])
    _flaky_reader(monkeypatch, fail_calls={2, 3})
    core = CoreApi()
    resp = core.open(None, path)
    assert resp["ok"] is True
    assert "Seitenbaum" in resp.get("warning", ""), resp
    assert core.document_path(resp["session"]) is None


def test_open_intact_file_binds_path_and_has_no_warning(tmp_path):
    path = _save(tmp_path, [Node(name="leaf", original_data=_pdf(2), pdf_length=2)])
    core = CoreApi()
    resp = core.open(None, path)
    assert resp["ok"] is True and "warning" not in resp
    assert core.document_path(resp["session"]) == path


# --- M-3b: structure JSON unparseable → one-node fallback must warn -------------

def test_invalid_structure_json_falls_back_with_warning(tmp_path):
    path = _crafted(tmp_path, "{dies ist kein json", n_pages=2)
    storage = PDFStorage(path)
    warnings = list(getattr(storage, "load_warnings", []))
    assert any("Dokumentstruktur" in w for w in warnings), warnings
    assert len(storage.root.children) == 1  # fallback single-node import still works
    assert not storage.root.children[0].is_folder


# --- M-3a: nodes past the page end --------------------------------------------

def test_truncated_and_skipped_nodes_warn(tmp_path):
    structure = {"children": [
        {"name": "A", "pdf_length": 5},
        {"name": "B", "pdf_length": 1},
    ]}
    path = _crafted(tmp_path, json.dumps(structure), n_pages=3)
    storage = PDFStorage(path)
    warnings = list(getattr(storage, "load_warnings", []))
    assert any("A" in w and "gekürzt" in w for w in warnings), warnings
    assert any("B" in w and "übersprungen" in w for w in warnings), warnings
    kids = storage.root.children
    assert [c.name for c in kids] == ["A"] and kids[0].pdf_length == 3


# --- N-4: hostile pdf_length values --------------------------------------------

def test_negative_pdf_length_does_not_rewind_page_counter(tmp_path):
    structure = {"children": [
        {"name": "A", "pdf_length": 2},
        {"name": "NEG", "pdf_length": -1},
        {"name": "B", "pdf_length": 1},
    ]}
    path = _crafted(tmp_path, json.dumps(structure), n_pages=4)
    storage = PDFStorage(path)
    by_name = {c.name: c for c in storage.root.children}
    assert by_name["NEG"].pdf_length == 0
    # B must get page P2 — NOT a duplicate of A's P1 (the rewind bug)
    assert _page_texts(by_name["B"].original_pdf_data) == ["P2"]
    warnings = list(getattr(storage, "load_warnings", []))
    assert any("NEG" in w and "Seitenanzahl" in w for w in warnings), warnings


def test_non_int_pdf_length_degrades_that_node_only(tmp_path):
    structure = {"children": [
        {"name": "A", "pdf_length": "2"},
        {"name": "B", "pdf_length": 2},
    ]}
    path = _crafted(tmp_path, json.dumps(structure), n_pages=2)
    storage = PDFStorage(path)
    by_name = {c.name: c for c in storage.root.children}
    assert by_name["A"].pdf_length == 0  # corrupt value → empty leaf, not a crash
    assert by_name["B"].pdf_length == 2  # the honest sibling keeps its pages
    warnings = list(getattr(storage, "load_warnings", []))
    assert any("A" in w and "Seitenanzahl" in w for w in warnings), warnings


def test_zero_pdf_length_stays_legitimate(tmp_path):
    """0-page leaves exist legitimately (Known Limitations) — no warning for them."""
    structure = {"children": [
        {"name": "EMPTY", "pdf_length": 0},
        {"name": "B", "pdf_length": 2},
    ]}
    path = _crafted(tmp_path, json.dumps(structure), n_pages=2)
    storage = PDFStorage(path)
    assert not getattr(storage, "load_warnings", [])
    by_name = {c.name: c for c in storage.root.children}
    assert by_name["EMPTY"].pdf_length == 0 and by_name["B"].pdf_length == 2


# --- H-1b/H-1c (QS-Bewertung 2026-11-04): rewritten/externally edited files ------

def test_structure_in_object_stream_still_loads(tmp_path):
    """A .belegtool rewritten by another tool (qpdf/Acrobat 'optimize') can move the
    Info dict into a compressed object stream — the raw-bytes marker check misses it,
    and the file used to load silently FLAT (Ctrl+S then destroyed the structure)."""
    import pikepdf
    path = _save(tmp_path, [
        Node(name="F", is_folder=True,
             children=(Node(name="leaf", original_data=_pdf(2), pdf_length=2),)),
    ], name="objstm")
    rewritten = str(tmp_path / "rewritten.belegtool")
    with pikepdf.open(path) as pdf:
        pdf.save(rewritten, object_stream_mode=pikepdf.ObjectStreamMode.generate,
                 compress_streams=True)
    raw = Path(rewritten).read_bytes()
    assert b"/JSONStructure" not in raw, "pikepdf hat den Marker roh gelassen: H-1b-Vektor nicht mehr reproduzierbar, Testvektor neu bauen"
    storage = PDFStorage(rewritten)
    names = [c.name for c in storage.root.children]
    assert names == ["F"], (names, storage.load_warnings)  # structure survived
    assert storage.root.children[0].is_folder


def test_belegtool_without_structure_warns_and_unbinds(tmp_path):
    """A .belegtool whose structure is gone entirely (stripped metadata) must degrade
    LOUDLY — it always carries one when our writer produced it."""
    writer = PdfWriter()
    for page in PdfReader(io.BytesIO(_pdf(2))).pages:
        writer.add_page(page)
    path = str(tmp_path / "stripped.belegtool")
    with open(path, "wb") as f:
        writer.write(f)
    storage = PDFStorage(path)
    warnings = list(getattr(storage, "load_warnings", []))
    assert any("Dokumentstruktur fehlt" in w for w in warnings), warnings
    core = CoreApi()
    resp = core.open(None, path)
    assert resp["ok"] and "Dokumentstruktur fehlt" in resp.get("warning", "")
    assert core.document_path(resp["session"]) is None


def test_plain_pdf_without_marker_keeps_the_fast_path(tmp_path):
    """A plain .pdf import has no structure by nature — no warning, no full-parse
    requirement, same behaviour as before."""
    p = tmp_path / "plain.pdf"
    p.write_bytes(_pdf(2))
    storage = PDFStorage(str(p))
    assert not getattr(storage, "load_warnings", [])
    assert len(storage.root.children) == 1


def test_extra_pages_beyond_structure_warn(tmp_path):
    """Pages appended by an external editor used to be dropped SILENTLY on the next
    save — the structure consumes fewer pages than the file holds."""
    structure = {"children": [{"name": "A", "pdf_length": 2}]}
    path = _crafted(tmp_path, json.dumps(structure), n_pages=5)
    storage = PDFStorage(path)
    warnings = list(getattr(storage, "load_warnings", []))
    assert any("mehr als die Struktur beschreibt" in w for w in warnings), warnings
    core = CoreApi()
    resp = core.open(None, path)
    assert "mehr als die Struktur beschreibt" in resp.get("warning", "")
    assert core.document_path(resp["session"]) is None


def test_exact_page_consumption_stays_warning_free(tmp_path):
    structure = {"children": [{"name": "A", "pdf_length": 2}, {"name": "B", "pdf_length": 1}]}
    path = _crafted(tmp_path, json.dumps(structure), n_pages=3)
    storage = PDFStorage(path)
    assert not getattr(storage, "load_warnings", [])


def test_vz_values_are_coerced_to_int_or_none(tmp_path):
    """Hand-edited/foreign vz values must never crash a later Merge (min/max over
    mixed types): non-int coerces or drops on load."""
    structure = {"children": [
        {"name": "A", "pdf_length": 1, "vz_start": "2024", "vz_end": 2024},
        {"name": "B", "pdf_length": 1, "vz_start": {"bogus": 1}, "vz_end": None},
    ]}
    path = _crafted(tmp_path, json.dumps(structure), n_pages=2)
    by_name = {c.name: c for c in PDFStorage(path).root.children}
    assert by_name["A"].vz_start == 2024 and by_name["A"].vz_end == 2024
    assert by_name["B"].vz_start is None and by_name["B"].vz_end is None


def test_vz_floats_coerce_consistently(tmp_path):
    """B-1 (QS-Delta-Review 2026-11-04): a float 2024.0 is an exact year → 2024, but
    2024.5 must DROP like the string "2024.5" does — never silently truncate."""
    structure = {"children": [
        {"name": "A", "pdf_length": 1, "vz_start": 2024.0, "vz_end": 2024.5},
        {"name": "B", "pdf_length": 1, "vz_start": "2024.5", "vz_end": None},
    ]}
    path = _crafted(tmp_path, json.dumps(structure), n_pages=2)
    by_name = {c.name: c for c in PDFStorage(path).root.children}
    assert by_name["A"].vz_start == 2024
    assert by_name["A"].vz_end is None   # NOT 2024 (the old truncation)
    assert by_name["B"].vz_start is None


def test_folder_only_file_with_broken_wrapper_warns(tmp_path, monkeypatch):
    """B-4 (QS-Delta-Review 2026-11-04): folder-only structure + unreadable PDF wrapper,
    repair yields 0 pages — used to open with NO warning and a BOUND path (the repair-
    failed branch only warned via leaves, which don't exist here)."""
    structure = {"children": [{"name": "F", "is_folder": True, "children": []}]}
    path = _crafted(tmp_path, json.dumps(structure), n_pages=0, name="folders")
    _flaky_reader(monkeypatch, fail_calls={2})  # original page tree read fails
    storage = PDFStorage(path)
    warnings = list(getattr(storage, "load_warnings", []))
    assert any("Seitenbaum" in w for w in warnings), warnings


def test_folder_only_healthy_file_stays_warning_free(tmp_path):
    structure = {"children": [{"name": "F", "is_folder": True, "children": []}]}
    path = _crafted(tmp_path, json.dumps(structure), n_pages=0, name="folders_ok")
    assert not PDFStorage(path).load_warnings


# --- degraded sessions suggest a rescue name for Save-As -------------------------

def test_session_degraded_flag_set_and_cleared_by_save(tmp_path, monkeypatch):
    path = _save(tmp_path, [Node(name="leaf", original_data=_pdf(2), pdf_length=2)])
    _flaky_reader(monkeypatch, fail_calls={2, 3, 4})
    core = CoreApi()
    sid = core.open(None, path)["session"]
    assert core.session_degraded(sid) is True
    monkeypatch.undo()
    out = str(tmp_path / "rescued.belegtool")
    assert core.save(sid, out)["ok"] is True
    assert core.session_degraded(sid) is False  # the rescue is saved → normal session


def test_session_degraded_false_for_healthy_open(tmp_path):
    path = _save(tmp_path, [Node(name="leaf", original_data=_pdf(2), pdf_length=2)])
    core = CoreApi()
    sid = core.open(None, path)["session"]
    assert core.session_degraded(sid) is False


# --- import of a corrupt .belegtool must be refused with a visible reason -------

def test_import_corrupt_belegtool_is_refused_with_reason(tmp_path, monkeypatch):
    good = _save(tmp_path, [Node(name="ok", original_data=_pdf(1), pdf_length=1)], name="good")
    bad = _save(tmp_path, [Node(name="leaf", original_data=_pdf(2), pdf_length=2)], name="bad")
    core = CoreApi()
    sid = core.open(None, good)["session"]
    _flaky_reader(monkeypatch, fail_calls={2, 3})
    resp = core.import_paths(sid, [bad])
    assert resp["ok"] is False
    assert "beschädigt" in resp.get("error", ""), resp


# --- security audit R20
def _shared_image_belegtool(tmp_path, n, img_bytes=20000, leaves=None):
    p = pikepdf.new()
    img = p.make_stream(os.urandom(img_bytes))
    img.Type = pikepdf.Name.XObject
    img.Subtype = pikepdf.Name.Image
    img.Width, img.Height = 100, img_bytes // 300
    img.ColorSpace = pikepdf.Name.DeviceRGB
    img.BitsPerComponent = 8
    for _ in range(n):
        pg = pikepdf.Dictionary(
            Type=pikepdf.Name.Page, MediaBox=[0, 0, 100, 100],
            Resources=pikepdf.Dictionary(XObject=pikepdf.Dictionary(Im=img)),
            Contents=p.make_stream(b"q 100 0 0 100 0 0 cm /Im Do Q"))
        p.pages.append(pikepdf.Page(pg))
    kids = [{"name": f"n{i}", "is_folder": False, "pdf_length": 1} for i in range(leaves or n)]
    p.docinfo["/JSONStructure"] = pikepdf.String(json.dumps(
        {"name": "root", "is_folder": True, "children": kids}))
    f = tmp_path / "x.belegtool"
    p.save(str(f))
    return str(f)


# S-1 ------------------------------------------------------------------------
def test_s1_slice_multiplication_is_capped(tmp_path, monkeypatch):
    f = _shared_image_belegtool(tmp_path, 40)
    monkeypatch.setattr(ps, "_SLICE_BYTES_FLOOR", 100_000)
    monkeypatch.setattr(ps, "_SLICE_BYTES_RATIO", 1)
    st = ps.PDFStorage(f)
    assert any("Speicherlimit" in w for w in st.load_warnings)
    assert len(st.root.children) < 40


def test_s1_legit_file_unaffected(tmp_path):
    f = _shared_image_belegtool(tmp_path, 5)
    st = ps.PDFStorage(f)
    assert st.load_warnings == []
    assert len(st.root.children) == 5


# S-4 ------------------------------------------------------------------------
def test_s4_node_count_capped(tmp_path, monkeypatch):
    f = _shared_image_belegtool(tmp_path, 30)
    monkeypatch.setattr(ps, "_MAX_NODES", 10)
    st = ps.PDFStorage(f)
    assert any("Zu viele Einträge" in w for w in st.load_warnings)
    assert len(st.root.children) == 10


# --- audit R6
def _blank_pdf():
    from pypdf import PdfWriter
    import io
    w = PdfWriter(); w.add_blank_page(72, 72); b = io.BytesIO(); w.write(b)
    return b.getvalue()


# ---- I-3
def test_root_status_tags_period_roundtrip(tmp_path):
    root = Node(name="root", id="r", is_folder=True, status="erfasst", tags=("x", "y"),
                vz_start=2023, vz_end=2024,
                children=(Node(name="a", id="a", pdf_length=1, original_data=_blank_pdf()),))
    p = str(tmp_path / "d.belegtool")
    save_belegtool(Document(root), p)
    r = load_belegtool(p).root
    assert (r.status, tuple(r.tags), r.vz_start, r.vz_end) == ("erfasst", ("x", "y"), 2023, 2024)


# --- audit R5
def test_open_too_deep_returns_error_not_raise(tmp_path):
    deep = ('{"name":"root","is_folder":true,"children":['
            + '{"name":"d","is_folder":true,"children":[' * 250 + ']}' * 250 + ']}')
    out = file_with_structure(tmp_path, lambda s: deep)
    r = CoreApi().open(path=str(out))
    assert r["ok"] is False and "Baumtiefe" in r["error"]


def test_open_garbage_returns_error_not_raise(tmp_path):
    p = tmp_path / "junk.belegtool"
    p.write_bytes(b"not a pdf at all")
    r = CoreApi().open(path=str(p))
    assert r["ok"] is False and r["error"]


# --- audit 69: one damaged page costs neither the tree nor the other documents
_SIX = [("Mietvertrag", 1), ("Kontoauszug", 2), ("Strom", 1), ("Gas", 1), ("Lohnsteuer", 1), ("Spende", 1)]


def _six(tmp_path, damage):
    """Six documents on seven pages, the page "Kontoauszug0" damaged by ``damage(bytes, page id, content id)``."""
    path = _save(tmp_path, [Node(name=n, original_data=_pdf(k, n), pdf_length=k) for n, k in _SIX])
    with pikepdf.open(path) as pdf:
        page = pdf.pages[1].obj
        content = page.Contents[0] if isinstance(page.Contents, pikepdf.Array) else page.Contents
        ids = page.objgen[0], content.objgen[0]
    data = bytearray(Path(path).read_bytes())
    damage(data, *ids)
    Path(path).write_bytes(bytes(data))
    return path


def _blank(data, mark, start):
    at = data.index(mark, start)
    data[at:at + len(mark)] = b"\0" * len(mark)


def _object_at(data, number):
    return re.search(rb"(?<!\d)%d 0 obj" % number, bytes(data)).start()


def _contents(root):
    return {c.name: _page_texts(c.current_pdf_data) for c in root.children}


_INTACT = {n: [f"{n}{i}" for i in range(k)] for n, k in _SIX}


_GONE = "Kontoauszug: beschädigte Seiten fehlen (Anzahl: 1)"
_REPAIRED = "Seitenbaum repariert – bitte als neue Datei speichern"


def _wipe(data, page):
    """Leave an empty dictionary of the page object."""
    start = data.index(b"<<", _object_at(data, page)) + 2
    end = data.index(b">>\nendobj", start)
    data[start:end] = b" " * (end - start)


@pytest.mark.parametrize("damage, warnings", [
    (lambda data, page, _: _blank(data, b"%d 0 obj" % page, _object_at(data, page)), [_GONE]),
    (lambda data, page, _: _wipe(data, page), [_GONE]),
    (lambda data, page, _: _blank(data, b"<", _object_at(data, page)), [_REPAIRED, _GONE]),  # pypdf gives up
], ids=["object gone", "object empty", "one byte"])
def test_a_lost_page_does_not_move_the_pages_of_the_documents_behind_it(tmp_path, damage, warnings):
    storage = PDFStorage(_six(tmp_path, damage))
    assert _contents(storage.root) == {**_INTACT, "Kontoauszug": ["Kontoauszug1"]}
    assert storage.load_warnings == warnings
    assert storage.root.children[1].pdf_length == 1


def _nested(tmp_path, damaged):
    """:func:`_six` with a page list written as a tree of two branches, as other programs do; the objects
    ``damaged`` names (by the branches) are overwritten."""
    path = _six(tmp_path, lambda *_: None)
    out = io.BytesIO()
    with pikepdf.open(path) as pdf:
        kids, branches = list(pdf.Root.Pages.Kids), []
        for part in (kids[:3], kids[3:]):
            branch = pdf.make_indirect(pikepdf.Dictionary(
                Type=pikepdf.Name.Pages, Parent=pdf.Root.Pages, Count=len(part), Kids=pikepdf.Array(part)))
            for kid in part:
                kid.Parent = branch
            branches.append(branch)
        pdf.Root.Pages.Kids = pikepdf.Array(branches)
        pdf.save(out, object_stream_mode=pikepdf.ObjectStreamMode.disable)
    with pikepdf.open(out) as pdf:
        lost = [obj.objgen[0] for obj in damaged(list(pdf.Root.Pages.Kids))]
    data = bytearray(out.getvalue())
    for number in lost:
        _blank(data, b"%d 0 obj" % number, _object_at(data, number))
    Path(path).write_bytes(bytes(data))
    return PDFStorage(path)


def test_damage_in_a_nested_page_tree_keeps_the_places(tmp_path):
    storage = _nested(tmp_path, lambda branches: [branches[0].Kids[1]])
    assert _contents(storage.root) == {**_INTACT, "Kontoauszug": ["Kontoauszug1"]}
    # a whole branch: the first two documents
    storage = _nested(tmp_path, lambda branches: branches[:1])
    assert _contents(storage.root) == {k: v for k, v in _INTACT.items() if k not in ("Mietvertrag", "Kontoauszug")}
    assert storage.load_warnings == [f"{n}: alle Seiten beschädigt – übersprungen" for n in ("Mietvertrag", "Kontoauszug")]


def test_a_page_tree_that_leads_back_to_itself_ends():
    from infra.pdf_pages import page_slots
    writer = PdfWriter()
    writer.add_blank_page(72, 72)
    buf = io.BytesIO()
    writer.write(buf)
    reader = PdfReader(io.BytesIO(buf.getvalue()))
    assert page_slots(reader, 1) == [0]
    pages = reader.root_object["/Pages"]
    pages["/Kids"].append(reader.root_object.raw_get("/Pages"))
    assert page_slots(reader, 2) is None
    del pages["/Kids"][0]  # nothing but itself: no count ever grows
    assert page_slots(reader, 1) is None


def test_a_page_that_is_empty_after_the_repair_is_named(tmp_path):
    def damage(data, _, content):
        at = data.index(b"endstream", _object_at(data, content))
        data[at + 8:at + 16] = bytes(8)
    storage = PDFStorage(_six(tmp_path, damage))
    assert _contents(storage.root) == {**_INTACT, "Kontoauszug": ["", "Kontoauszug1"]}
    assert storage.load_warnings == [
        _REPAIRED, "Kontoauszug: beschädigte Seiten sind leer (Anzahl: 1) – Originaldatei aufbewahren"]


def test_a_file_whose_pages_and_entries_are_both_gone_never_opens_as_an_empty_document(tmp_path):
    # nothing names a lost entry then: bound and without a word, the next save would replace the file
    path = _six(tmp_path, lambda *_: None)
    data = Path(path).read_bytes().replace(b'"children"', b'"chXldren"', 1).replace(b"/Kids", b"/Kxds")
    Path(path).write_bytes(data)
    api = CoreApi()
    r = api.open(path=path)
    assert not r["ok"] or (r["warning"] and api.document_path(r["session"]) is None)


def test_the_file_is_written_anew_only_once(tmp_path, monkeypatch):
    path = _six(tmp_path, lambda *_: None)
    opened, real_copy, real_open = [], ps.copy_pages, ps.open_reader

    def copy(writer, reader, indices):
        if not opened or reader is not opened[-1]:
            raise ValueError("synthetischer Schaden")
        real_copy(writer, reader, indices)
    monkeypatch.setattr(ps, "copy_pages", copy)
    monkeypatch.setattr(ps, "open_reader", lambda *a, **k: opened.append(real_open(*a, **k)) or opened[-1])
    assert _contents(PDFStorage(path).root) == _INTACT
    assert len(opened) == 1


def test_a_document_without_any_page_left_is_named(tmp_path):
    path = _save(tmp_path, [Node(name=n, original_data=_pdf(1, n), pdf_length=1) for n in "ABC"])
    with pikepdf.open(path) as pdf:
        page = pdf.pages[1].obj.objgen[0]
    data = bytearray(Path(path).read_bytes())
    _blank(data, b"%d 0 obj" % page, _object_at(data, page))
    Path(path).write_bytes(bytes(data))
    storage = PDFStorage(path)
    assert _contents(storage.root) == {"A": ["A0"], "C": ["C0"]}
    assert storage.load_warnings == ["B: alle Seiten beschädigt – übersprungen"]


@pytest.mark.parametrize("damage", [
    lambda data, page, _: _blank(data, b"/Type /Page", _object_at(data, page)),
    lambda data, _, content: _blank(data, b"endstream", _object_at(data, content)),
], ids=["page type", "endstream"])
def test_damage_that_can_be_repaired_keeps_the_tree(tmp_path, damage):
    storage = PDFStorage(_six(tmp_path, damage))
    assert _contents(storage.root) == _INTACT
    assert storage.load_warnings == ["Seitenbaum repariert – bitte als neue Datei speichern"]


def test_a_page_that_cannot_be_copied_at_all_costs_only_itself(tmp_path, monkeypatch):
    path = _six(tmp_path, lambda *_: None)
    real = ps.copy_pages

    def copy(writer, reader, indices):
        if 1 in indices:
            raise ValueError("synthetischer Schaden")
        real(writer, reader, indices)
    monkeypatch.setattr(ps, "copy_pages", copy)
    storage = PDFStorage(path)
    assert _contents(storage.root) == {**_INTACT, "Kontoauszug": ["Kontoauszug1"]}
    assert "Kontoauszug: beschädigte Seiten fehlen (Anzahl: 1)" in storage.load_warnings


def test_when_no_page_can_be_copied_the_file_opens_as_one_entry(tmp_path, monkeypatch):
    path = _six(tmp_path, lambda *_: None)

    def copy(*_):
        raise ValueError("synthetischer Schaden")
    monkeypatch.setattr(ps, "copy_pages", copy)
    storage = PDFStorage(path)
    assert [c.pdf_length for c in storage.root.children] == [7]
    assert any("Dokumentstruktur nicht lesbar" in w for w in storage.load_warnings)


def test_missing_pages_whose_place_is_unknown_are_announced(tmp_path):
    path = _crafted(tmp_path, json.dumps({"children": [{"name": n, "pdf_length": 1} for n in "ABC"]}), n_pages=2)
    assert any("Zuordnung ist unsicher" in w for w in PDFStorage(path).load_warnings)


def test_no_command_builds_a_document_too_big_to_be_opened(monkeypatch):
    monkeypatch.setattr("core.model.MAX_NODES", 3)
    api = CoreApi()
    sid = api.open()["session"]
    root = api._sessions[sid].document.root.id

    def add():
        return api.dispatch(sid, {"type": "AddFolder", "parent_id": root, "name": "x"})
    assert [add()["ok"] for _ in range(3)] == [True] * 3
    assert add() == {"ok": False, "error": "Zu viele Einträge im Dokument (höchstens 3) – "
                                           "bitte auf mehrere Dokumente verteilen"}
    sheets = Node(name="s", original_data=_pdf(4), pdf_length=4)
    for command in (InsertNodes(root, (Node(name="n", original_data=b"x", pdf_length=1),)),
                    GroupIntoFolder(tuple(n.id for n in api._sessions[sid].document.root.children[:2]), root)):
        with pytest.raises(CommandError, match="Zu viele Einträge"):
            api._sessions[sid].dispatch(command)
    small = DocumentSession(Document(Node(name="root", is_folder=True, children=(sheets,))), RealEngine())
    region = Region(0, 0.1, 0.1, 0.2, 0.2)
    for command in (Split(sheets.id), SplitInto(sheets.id, 1)):
        with pytest.raises(CommandError, match="Zu viele Einträge"):
            small.dispatch(command)
    monkeypatch.setattr("core.model.MAX_NODES", 1)
    with pytest.raises(CommandError, match="Zu viele Einträge"):
        small.dispatch(Redact(sheets.id, (region,), in_place=False))
    assert ps._MAX_NODES == 50_000
