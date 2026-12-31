# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""SEC-1/SEC-2: nothing reachable from the pywebview bridge may expose CoreApi or
dunder/private attributes; only the public HostApi methods resolve."""
import logging
import time
import inspect
import re
import threading

import pytest

import host
from core.api import CoreApi
from webview.util import js_bridge_call
import webview.util as wutil


class _Win:
    """Minimal stand-in for webview.Window as used by js_bridge_call / expose."""
    uid = "w1"

    def __init__(self, js_api=None):
        self._js_api = js_api
        self._functions = {}
        self.out = []
        self.ev = threading.Event()

    def expose(self, *fns):
        for f in fns:
            self._functions[f.__name__] = f

    def evaluate_js(self, code):
        self.out.append(code)
        self.ev.set()


def _exposed(core=None):
    api = host.HostApi(core or CoreApi(), uid="w1")
    win = _Win(host._NO_JS_API)
    host._expose_api(win, api)
    return win, api


def _call(win, name, params=()):
    win.out.clear()
    win.ev.clear()
    js_bridge_call(win, name, list(params), "7")
    win.ev.wait(1.5)
    return win.out[-1] if win.out else None


def test_open_window_passes_no_js_api(monkeypatch):
    seen = {}

    class W:
        uid = "u"
        events = type("E", (), {"closing": type("C", (), {"__iadd__": lambda s, f: s})(),
                                "loaded": type("C", (), {"__iadd__": lambda s, f: s})()})()

        def expose(self, *f):
            seen["exposed"] = [x.__name__ for x in f]

    def fake_create(title, url, **kw):
        seen["js_api"] = kw.get("js_api", "MISSING")
        return W()

    monkeypatch.setattr(host.webview, "create_window", fake_create)
    host._open_window(CoreApi())
    assert seen["js_api"] is host._NO_JS_API
    assert "open" in seen["exposed"] and "export_dialog" in seen["exposed"]


@pytest.mark.parametrize("name", [
    "_core.open", "_core.export", "_core.save", "_core.import_paths",
    "__class__", "__init__.__globals__", "_dirty", "_win", "_core",
    "open.__globals__", "open.__self__", "open.__closure__",
])
def test_private_and_core_names_do_not_resolve(name):
    win, _ = _exposed()
    out = _call(win, name, ["s", "x"])
    assert out is None  # dispatcher logged "does not exist" and never evaluated JS


def test_public_names_still_resolve():
    win, _ = _exposed()
    out = _call(win, "set_dirty", [True])
    assert out is not None and '"ok": true' in out


def test_every_core_js_method_resolves():
    src = open("webui/src/lib/core.js", encoding="utf-8").read()
    names = set(re.findall(r"call\('([a-z_]+)'", src))
    assert len(names) > 20
    win, _ = _exposed()
    missing = sorted(n for n in names if n not in win._functions)
    assert not missing, missing


def test_exposed_signatures_match_hostapi():
    win, _ = _exposed()
    for name, fn in win._functions.items():
        want = list(inspect.getfullargspec(getattr(host.HostApi, name)).args)[1:]
        assert list(inspect.getfullargspec(fn).args) == want, name


def test_export_dialog_strips_page_supplied_overwrite(monkeypatch):
    calls = []

    class Core:
        def document_name(self, s):
            return "doc"

        def session_token(self, s):
            return None

        def export(self, session, path, node_ids, options, expect=None):
            calls.append(dict(options or {}))
            if not (options or {}).get("overwrite"):
                return {"ok": False, "code": "exists", "existing": [path]}
            return {"ok": True}

    class W:
        uid = "w1"
        asked = 0

        def create_file_dialog(self, *a, **k):
            return "/tmp/Report.pdf"

        def create_confirmation_dialog(self, *a):
            W.asked += 1
            return True

    monkeypatch.setattr(host.webview, "windows", [W()])
    api = host.HostApi(Core(), uid="w1")
    api.export_dialog("s", None, {"overwrite": True, "split_pages": 1})
    assert calls[0].get("overwrite") is not True
    assert W.asked == 1  # the native confirm is now unavoidable
    assert calls[1]["overwrite"] is True


# --- audit R4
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


def _call_waiting(win, name, params):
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
        out = _call_waiting(win, name, [None, str(target)])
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
    out = _call_waiting(win, "set_dirty", [True])
    assert out, "set_dirty must still run through the bridge"


def test_h3_guard_still_holds_for_public_open(tmp_path):
    api, win = _bound_window()
    p = tmp_path / "x.pdf"
    p.write_bytes(b"%PDF-1.4 fake")
    out = _call_waiting(win, "open", [None, str(p)])
    assert out and "darf nicht direkt" in out[0]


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


# --- audit R9
class _ExposeWin:
    def __init__(self):
        self.fns = {}

    def expose(self, *fns):
        for f in fns:
            self.fns[f.__name__] = f


class _NaNApi:
    def good(self):
        return {"ok": True, "x": 1}

    def bad(self):
        return {"ok": True, "x": float("nan")}


def test_e1_expose_wrapper_rejects_nan():
    w = _ExposeWin()
    host._expose_api(w, _NaNApi())
    assert w.fns["good"]() == {"ok": True, "x": 1}
    r = w.fns["bad"]()
    assert r["ok"] is False and r["error"]
