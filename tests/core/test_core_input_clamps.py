# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""SEC-4: untrusted numeric bridge inputs are clamped at the CoreApi boundary."""

import json
from core.api import CoreApi
from core.commands import InsertNodes
from core.model import Document, Node
from helpers import create_valid_pdf
from core.bridge import save_belegtool
from doc_support import api_with_children, leaf_with_id
import pikepdf
import pytest


def _api(pages=1):
    api = CoreApi()
    sid = api.hello()["session"]
    with api._lock:
        s = api._sessions[sid]
        leaf = Node(name="d", pdf_length=pages, original_data=create_valid_pdf(pages=pages))
        s.dispatch(InsertNodes(parent_id=s.document.root.id, nodes=(leaf,), index=None))
    return api, sid, leaf.id


def test_render_window_count_is_clamped():
    api, sid, nid = _api()
    r = api.render_window(sid, nid, 0, 10**6, 50)
    assert r["ok"] and len(r["pages"]) <= 64


def test_render_window_bad_values_do_not_explode():
    api, sid, nid = _api()
    assert len(api.render_window(sid, nid, 0, -5, 50)["pages"]) == 0
    assert api.render_window(sid, nid, "x", "y", "z")["ok"] in (True, False)
    r = api.render_window(sid, nid, -5, 3, 50)
    assert all(p is None for p in r["pages"][:5]) or r["first"] == 0


def test_dpi_is_clamped_in_render_and_options():
    api, sid, nid = _api()
    seen = []
    orig = api._renderer().render_window
    api._renderer().render_window = lambda *a: (seen.append(a[-1]), orig(*a))[1]
    api.render_window(sid, nid, 0, 1, 10**9)
    api.render_window(sid, nid, 0, 1, 0)
    assert seen == [600, 30]
    r = api.compress_options(sid, nid, 10**9)
    assert r["dpi"] == 600
    assert api.compress_options(sid, nid, "x")["dpi"] == 150


def test_compress_command_dpi_is_clamped():
    api, sid, nid = _api()
    got = []
    orig = api._engine.compress
    api._engine.compress = lambda d, dpi, *a, **k: (got.append(dpi), orig(d, dpi, *a, **k))[1]
    api.dispatch(sid, {"type": "Compress", "node_id": nid, "dpi": 10**9, "method": "jpg"})
    assert got and max(got) <= 600


def test_render_budget_is_clamped():
    api, sid, nid = _api()
    assert api.set_render_budget(10**9)["cache_budget"] <= 4096 * 1024 * 1024
    assert api.set_render_budget(-3)["cache_budget"] >= 16 * 1024 * 1024
    assert api.set_render_budget("x")["ok"] is False


# --- audit R1
def test_r106_render_window_is_clamped():
    api, sid = api_with_children([leaf_with_id("a", 3)])
    calls = []
    svc = api._renderer()
    orig = svc.render_window
    svc.render_window = lambda nid, ver, data, first, count, dpi: (
        calls.append((first, count)) or orig(nid, ver, data, first, count, dpi))
    r = api.render_window(sid, "a", first=0, count=10 ** 6, dpi=72)
    assert r["ok"] and len(r["pages"]) == 3 and calls == [(0, 3)]
    r = api.render_window(sid, "a", first=50, count=10 ** 6, dpi=72)
    assert r["ok"] and r["pages"] == []


def test_r106_window_cap_and_compressed_window_clamp():
    import fitz
    d = fitz.open()
    for _ in range(100):
        d.new_page(width=50, height=50)
    big = Node(name="a", id="a", pdf_length=100, original_data=d.tobytes())
    api, sid = api_with_children([big])
    calls = []
    svc = api._renderer()
    svc.render_window = lambda nid, ver, data, first, count, dpi: calls.append((first, count)) or []
    api.render_window(sid, "a", first=0, count=10 ** 9, dpi=72)
    assert calls == [(0, 32)]  # 32-page cap, not 100
    calls.clear()
    api.render_compressed_window(sid, "a", method=None, first=90, count=10 ** 9)
    assert calls == [(90, 10)]  # clamped to the page count
    calls.clear()
    api.render_compressed_window(sid, "a", method=None, first=0, count=10 ** 9)
    assert calls == [(0, 32)]


# --- mutation audit x3
# MU-12  core/api.py:98,105  _clamp_int / set_render_budget bounds (untrusted bridge numbers)
def test_clamp_int_rejects_bool_nan_inf_and_clamps():
    from core.api import _clamp_int
    assert _clamp_int(True, 0, 10, 5) == 5 and _clamp_int(False, 0, 10, 5) == 5
    assert _clamp_int(float("nan"), 0, 10, 5) == 5 and _clamp_int(float("inf"), 0, 10, 5) == 5
    assert _clamp_int(None, 0, 10, 5) == 5 and _clamp_int("x", 0, 10, 5) == 5
    assert _clamp_int("7", 0, 10, 5) == 7 and _clamp_int(7.9, 0, 10, 5) == 7
    assert _clamp_int(99, 0, 10, 5) == 10 and _clamp_int(-3, 0, 10, 5) == 0
    assert _clamp_int(10, 0, 10, 5) == 10 and _clamp_int(0, 0, 10, 5) == 0


def test_set_render_budget_is_clamped_to_16_mb_and_4_gb():
    from core.api import CoreApi
    api = CoreApi()
    got = []
    r = api._renderer()
    r.set_budget = lambda b: got.append(b)
    api._last_seed = None
    api.set_render_budget(1)
    api.set_render_budget(16)
    api.set_render_budget(10**9)
    api.set_render_budget(4096)
    assert got == [16 * 2**20, 16 * 2**20, 4096 * 2**20, 4096 * 2**20]
    got.clear()
    for bad in ("x", None, True):
        assert api.set_render_budget(bad) == {"ok": False, "error": "ungültiger Wert"}
    assert got == []


# --- audit R9
_KEY = "/JSONStructure"


def _prepared_file(tmp_path, field, value):
    pdf_path = tmp_path / "a.pdf"
    pdf_path.write_bytes(create_valid_pdf(1))
    c = CoreApi()
    s = c.open(None, None)["session"]
    assert c.import_paths(s, [str(pdf_path)])["ok"]
    good = str(tmp_path / "good.belegtool")
    assert c.save(s, good)["ok"]
    pdf = pikepdf.open(good)
    data = json.loads(str(pdf.docinfo[_KEY]))

    def walk(n):
        n[field] = value
        for ch in n.get("children", []) or []:
            walk(ch)
    walk(data)
    pdf.docinfo[_KEY] = json.dumps(data)
    bad = str(tmp_path / "bad.belegtool")
    pdf.save(bad)
    pdf.close()
    return bad


@pytest.mark.parametrize("field", ["dpi_current", "dpi_original"])
@pytest.mark.parametrize("value", [float("nan"), float("inf"), {"a": 1}, "x", True, -5])
def test_e1_dpi_garbage_is_coerced(tmp_path, field, value):
    r = CoreApi().open(None, _prepared_file(tmp_path, field, value))
    assert r["ok"]
    json.dumps(r, allow_nan=False)  # must not raise
    def walk(n):
        assert n.get("dpi_current") is None and n.get("dpi_original") is None
        for ch in n.get("children") or []:
            walk(ch)
    walk(r["tree"])


@pytest.mark.parametrize("field,value", [("no_compression", "yes"), ("no_compression", {"a": 1}),
                                         ("compression_method", {"a": 1}), ("compression_method", float("nan"))])
def test_e1_other_fields_are_coerced(tmp_path, field, value):
    r = CoreApi().open(None, _prepared_file(tmp_path, field, value))
    assert r["ok"]
    json.dumps(r, allow_nan=False)


# --- audit R5
# --- R5-F1 -------------------------------------------------------------------
@pytest.mark.parametrize("cmd", [
    {"type": "Reset", "node_id": ["x"]},
    {"type": "Delete", "node_id": {"a": 1}},
    {"type": "DeleteMany", "node_ids": [["a"]]},
])
def test_r5f1_dispatch_unhashable_ids_are_error_response(cmd):
    api = CoreApi()
    sid = api.open()["session"]
    r = api.dispatch(sid, cmd)
    assert r["ok"] is False and r["error"]


def test_r5f1_dispatch_unhashable_session_is_error_response():
    api = CoreApi()
    r = api.dispatch(["s"], {"type": "Reset", "node_id": "x"})
    assert r["ok"] is False


# --- audit R15/R16
def _api_with_doc(n=(3, 5)):
    import base64
    import io
    api = CoreApi()
    r = api.open(None, None)
    sid, rid = r["session"], r["tree"]["id"]
    for k in n:
        b = io.BytesIO()
        pdf = pikepdf.new()
        for _ in range(k):
            pdf.add_blank_page()
        pdf.save(b)
        api.import_bytes(sid, f"a{k}.pdf", base64.b64encode(b.getvalue()).decode(), rid, None)
    return api, sid


def test_r16_export_malformed_options_returns_error(tmp_path):
    api, sid = _api_with_doc()
    for bad in ("str", [1], {"split_pages": "x"}, {"split_level": "zzz", "split_pages": 2}):
        r = api.export(sid, str(tmp_path / "o.pdf"), None, bad)
        assert r["ok"] is False and r.get("error"), bad


# --- mutation audit R20
def test_a13_boolean_split_pages_is_not_a_threshold(tmp_path):
    """JSON true must not become 'split every 1 page' (bool is an int subclass)."""
    src = Document(Node(name="root", is_folder=True, children=tuple(
        Node(name=f"N{i}", pdf_length=1, original_data=create_valid_pdf(1)) for i in range(4))))
    p = tmp_path / "s.belegtool"
    save_belegtool(src, p)
    api = CoreApi()
    sid = api.open(path=str(p))["session"]
    out = tmp_path / "E.pdf"
    r = api.export(sid, str(out), options={"split_pages": True, "split_level": "top"})
    assert r["ok"] is True and r["paths"] == [str(out)]
