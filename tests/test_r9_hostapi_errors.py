# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""R9 E1-E3, W7-W9: non-finite JSON values, filename caps, dialog wording, evaluate_js hang."""
import base64
import json
import os
import threading
import time

import pikepdf
import pytest

import host
from core.api import CoreApi
from helpers import create_valid_pdf
from infra.window_geometry import geometry_visible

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


def test_e2_safe_filename_caps_and_strips():
    n = CoreApi._safe_filename("a" * 300, "d")
    assert len(n) <= 120
    assert "\x00" not in CoreApi._safe_filename("x\x00y\x01z", "d")
    long_ext = CoreApi._safe_filename("a" * 300 + ".pdf", "d")
    assert long_ext.endswith(".pdf") and len(long_ext) <= 125


def test_e2_import_bytes_long_name_never_raises():
    c = CoreApi()
    s = c.open(None, None)["session"]
    b64 = base64.b64encode(create_valid_pdf(1)).decode()
    r = c.import_bytes(s, "a" * 300 + ".pdf", b64)
    assert isinstance(r, dict)
    r = c.import_bytes(s, "x\x00y.pdf", b64)
    assert isinstance(r, dict)


class _ConfirmWin:
    def __init__(self):
        self.uid = "w1"
        self.msg = None

    def create_confirmation_dialog(self, title, message):
        self.msg = message
        return False


def test_w7_dialog_text_matches_ok_cancel(monkeypatch):
    core = type("Core", (), {"session_token": lambda self, session: None})()
    api = host.HostApi(core, uid="w1")
    win = _ConfirmWin()
    monkeypatch.setattr(host.webview, "windows", [win])
    api.save_to_datev("s")
    assert "Ja:" not in win.msg and "Nein:" not in win.msg
    assert "OK" in win.msg and "Abbrechen" in win.msg


def test_w8_notify_owner_refresh_does_not_block(monkeypatch):
    release = threading.Event()

    class W:
        def evaluate_js(self, js):
            release.wait(5)

    class A:
        _session = "S"

        def _win(self):
            return W()

    a = A()
    monkeypatch.setattr(host, "_HOST_APIS", [a])
    t0 = time.time()
    host._notify_owner_refresh("S")
    assert time.time() - t0 < 1
    release.set()


def test_w9_geometry_visible_scale():
    vs = (0, 0, 1920, 1080)
    g = {"x": 1000, "y": 100, "width": 1280, "height": 820}  # logical at scale 1.5 -> 1500 physical
    assert geometry_visible(g, vs, scale=1.0)
    # at 1.5 scale the window starts at x=1500 physical with width 1920: still visible
    assert geometry_visible(g, vs, scale=1.5)
    far = {**g, "x": 1400}  # 2100 physical > 1920-120 -> off-screen
    assert geometry_visible(far, vs, scale=1.0)
    assert not geometry_visible(far, vs, scale=1.5)
