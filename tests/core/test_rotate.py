# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Rotating pages of real PDFs: damaged page trees, form fields, document-level scripts."""
import io
import threading
from pathlib import Path

import pikepdf
import pytest

from core.engine import RealEngine
from infra.tools import sanitize_pdf
from pdf_support import numbered_pdf


# --- core audit 2026-11
def test_rotate_keeps_acroform():
    import pikepdf
    from core.engine import RealEngine
    src = Path(__file__).resolve().parents[2] / "webui" / "public" / "spike-form.pdf"
    data = src.read_bytes()
    out = RealEngine().rotate(data, 90)
    with pikepdf.open(io.BytesIO(data)) as a, pikepdf.open(io.BytesIO(out)) as b:
        assert "/AcroForm" in a.Root
        assert "/AcroForm" in b.Root
        assert len(b.Root.AcroForm.Fields) == len(a.Root.AcroForm.Fields)


# --- audit R3/R4 (engine)
def test_rotate_drops_document_level_javascript():
    p = pikepdf.new()
    p.add_blank_page()
    js = pikepdf.Dictionary(S=pikepdf.Name.JavaScript, JS=pikepdf.String("app.alert(1)"))
    p.Root.OpenAction = js
    p.Root.AA = pikepdf.Dictionary(WC=js)
    p.Root.Names = pikepdf.Dictionary(JavaScript=pikepdf.Dictionary(Names=pikepdf.Array()))
    b = io.BytesIO()
    p.save(b)
    out = pikepdf.open(io.BytesIO(RealEngine().rotate(b.getvalue(), 90)))
    assert "/OpenAction" not in out.Root
    assert "/AA" not in out.Root
    assert "/Names" not in out.Root or "/JavaScript" not in out.Root.Names
    assert int(out.pages[0].Rotate) == 90


# --- corpus findings CP-1 ... CP-3
def test_cp1_rotate_on_repaired_truncated_pdf():
    repaired = sanitize_pdf(numbered_pdf()[:-600])
    out = RealEngine().rotate(repaired, 90)
    with pikepdf.open(io.BytesIO(out)) as p:
        assert len(p.pages) == 5
        assert all(int(pg.obj.get("/Rotate", 0)) % 360 == 90 for pg in p.pages)


# --- audit R13
def _run_bounded(fn, secs=10):
    out = {}

    def w():
        try:
            out["r"] = fn()
        except BaseException as e:  # noqa: BLE001
            out["e"] = e
    t = threading.Thread(target=w, daemon=True)
    t.start()
    t.join(secs)
    assert not t.is_alive(), "call hung (cycle not guarded)"
    return out


def _cyc(kind):
    p = pikepdf.new()
    p.add_blank_page(page_size=(200, 300))
    if kind == "root":
        p.Root.Pages.Parent = p.Root.Pages
    else:  # intermediate node pointing at itself
        mid = p.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Pages, Kids=p.Root.Pages.Kids,
                                                 Count=1, Parent=p.Root.Pages))
        mid.Parent = mid
        p.Root.Pages.Kids = pikepdf.Array([mid])
        p.pages[0].obj.Parent = mid
    b = io.BytesIO()
    p.save(b)
    return b.getvalue()


@pytest.mark.parametrize("kind", ["root", "mid"])
def test_r13_1_rotate_survives_parent_cycle(kind):
    data = _cyc(kind)
    out = _run_bounded(lambda: RealEngine().rotate(data, 90))
    assert "e" not in out, out.get("e")
    with pikepdf.open(io.BytesIO(out["r"])) as q:
        assert int(q.pages[0].obj["/Rotate"]) == 90


def test_r13_1_rotate_inherited_rotate_unchanged():
    p = pikepdf.new()
    p.add_blank_page(page_size=(200, 300))
    p.Root.Pages["/Rotate"] = 90
    b = io.BytesIO()
    p.save(b)
    out = RealEngine().rotate(b.getvalue(), 90)
    with pikepdf.open(io.BytesIO(out)) as q:
        assert int(q.pages[0].obj["/Rotate"]) == 180


def test_rotate_leaves_names_without_javascript_alone():
    """Audit round 80."""
    p = pikepdf.new()
    p.add_blank_page()
    p.Root.Names = pikepdf.Dictionary(Dests=pikepdf.Dictionary(Names=pikepdf.Array()))
    b = io.BytesIO()
    p.save(b)
    out = pikepdf.open(io.BytesIO(RealEngine().rotate(b.getvalue(), 90)))
    assert "/Dests" in out.Root.Names and int(out.pages[0].Rotate) == 90
