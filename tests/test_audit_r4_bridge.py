# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit R4 BI-1..BI-4: bridge surface hardening.

BI-1: the window must NOT get ``js_api=api`` (pywebview then walks arbitrary dotted
attribute chains: ``_core.open``, ``open.__self__._core.open`` ... bypass the H-3 guard
in ``HostApi.open``). Instead only the public HostApi methods are ``expose()``d, which
pywebview looks up by EXACT name.  Verified against pywebview 6.2.1 (util.js_bridge_call:
``window._functions.get(name) or get_nested_attribute(window._js_api, name)``)."""
import base64
import inspect
import logging
import os
import time

import pytest

pytest.importorskip("webview", reason="host.py needs pywebview")
import webview.util as wutil  # noqa: E402

import host  # noqa: E402
from core.api import CoreApi  # noqa: E402
from helpers import create_valid_pdf  # noqa: E402


class _Hook:
    def __iadd__(self, fn):
        return self


class _FakeWindow:
    """Mimics the parts of pywebview's Window that js_bridge_call / expose touch."""
    def __init__(self, js_api=None):
        self.uid = "w1"
        self._js_api = js_api
        self._functions = {}
        self.out = []
        self.events = type("E", (), {"closing": _Hook(), "loaded": _Hook()})()

    def expose(self, *fns):
        for f in fns:
            self._functions[f.__name__] = f

    def evaluate_js(self, js):
        self.out.append(js)


def _call(win, name, params):
    n = len(win.out)
    wutil.js_bridge_call(win, name, params, "1")
    deadline = time.time() + 2
    while len(win.out) == n and time.time() < deadline:
        time.sleep(0.02)
    return win.out[n:]


def _bound_window():
    api = host.HostApi(CoreApi())
    win = _FakeWindow()
    host._expose_api(win, api)
    return api, win


def test_open_window_does_not_pass_js_api(monkeypatch):
    seen = {}
    win = _FakeWindow()

    def fake_create(*a, **k):
        seen.update(k)
        return win
    monkeypatch.setattr(host.webview, "create_window", fake_create)
    host._open_window(CoreApi())
    # never the HostApi itself: either nothing/None or the attribute-less stand-in (SEC-1)
    assert "js_api" not in seen or seen["js_api"] is None or seen["js_api"] is host._NO_JS_API
    assert win._js_api is None
    assert "open" in win._functions and "set_dirty" in win._functions


@pytest.mark.parametrize("name", [
    "_core.open", "open.__self__._core.open", "__init__.__globals__.get", "_startup_path",
    "_core.session_degraded"])
def test_private_chains_are_unreachable(name, caplog, tmp_path):
    api, win = _bound_window()
    target = tmp_path / "x.pdf"
    target.write_bytes(b"%PDF-1.4 fake")
    with caplog.at_level(logging.ERROR):
        out = _call(win, name, [None, str(target)])
    assert out == []  # nothing evaluated => nothing executed
    assert "does not exist" in caplog.text


def test_exposed_names_are_exactly_the_public_hostapi_methods():
    api, win = _bound_window()
    expected = {n for n, m in inspect.getmembers(api, inspect.ismethod) if not n.startswith("_")}
    assert set(win._functions) == expected
    assert all(not n.startswith("_") for n in win._functions)
    assert {"open", "set_dirty", "config", "save_pdf_bytes"} <= expected


def test_public_methods_still_work_over_the_bridge():
    api, win = _bound_window()
    out = _call(win, "set_dirty", [True])
    assert out, "set_dirty must still run through the bridge"


def test_h3_guard_still_holds_for_public_open(tmp_path):
    api, win = _bound_window()
    p = tmp_path / "x.pdf"
    p.write_bytes(b"%PDF-1.4 fake")
    out = _call(win, "open", [None, str(p)])
    assert out and "darf nicht direkt" in out[0]


# --- BI-2 -------------------------------------------------------------------
def test_import_bytes_sanitises_the_name(monkeypatch):
    api = CoreApi()
    sid = api.open()["session"]
    seen = []
    monkeypatch.setattr(api, "import_paths",
                        lambda s, paths, *a, **k: seen.extend(paths) or {"ok": True})
    b64 = base64.b64encode(create_valid_pdf(pages=1)).decode()
    api.import_bytes(sid, "NUL.pdf", b64)
    api.import_bytes(sid, "a:b*c?.pdf", b64)
    api.import_bytes(sid, "dir\\sub/ok.pdf", b64)
    names = [os.path.basename(p) for p in seen]
    assert names[0] == "import.bin"                 # reserved device name
    assert names[1] == "a_b_c_.pdf"                 # illegal chars (ADS ':' etc.)
    assert names[2] == "ok.pdf"                     # directories stripped


# --- BI-3 -------------------------------------------------------------------
def test_export_dialog_ignores_js_supplied_overwrite(tmp_path):
    seen = []

    class _Core:
        def document_name(self, s):
            return "d"

        def session_token(self, s):
            return None

        def export(self, session, path, node_ids, options, expect=None):
            seen.append(dict(options or {}))
            return {"ok": True}

    api = host.HostApi(_Core())

    class _W:
        uid = "w"

        def create_file_dialog(self, *a, **k):
            return str(tmp_path / "o.pdf")
    host.webview.windows.append(_W())
    api._uid = "w"
    try:
        api.export_dialog("s", None, {"overwrite": True, "split_pages": 5})
    finally:
        host.webview.windows.remove(host.webview.windows[-1])
    assert seen and "overwrite" not in seen[0] and seen[0]["split_pages"] == 5


# --- BI-4 -------------------------------------------------------------------
def test_set_render_budget_is_capped():
    api = CoreApi()
    r = api.set_render_budget(10 ** 9)
    assert r["ok"] is True
    assert api._renderer().cache.budget <= CoreApi.MAX_RENDER_BUDGET_MB * 1024 * 1024
    assert api.set_render_budget(-5)["ok"] is True
    assert api._renderer().cache.budget == 16 * 1024 * 1024  # merge: SEC-4 lower bound 16 MB
