# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""A compression that FAILED is not "nothing smaller": not memoised, reported, never baked as no-gain."""
import io

import pytest
from PIL import Image

import belegtool_compress.compress as pkg
from core.api import CoreApi
from core.engine import RealEngine
from core.model import Document, Node
from core.session import DocumentSession


def _scan_pdf() -> bytes:
    b = io.BytesIO()
    Image.effect_noise((400, 500), 60).convert("RGB").save(b, "PDF", resolution=100)
    return b.getvalue()


def _break_rendering(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("renderer broken")
    monkeypatch.setattr(pkg, "_render_pdf_as_images", boom)
    monkeypatch.setattr(pkg, "recompress_with_pikepdf", lambda data: data)  # no structural candidate either


def _session(data):
    api = CoreApi()
    node = Node(name="scan", is_folder=False, original_data=data, pdf_length=1)
    doc = Document(Node(name="root", is_folder=True, children=(node,)))
    api._sessions["s"] = DocumentSession(doc, engine=api._engine)
    return api, node.id


def test_failed_compression_is_not_memoised(monkeypatch):
    engine = RealEngine()
    data = _scan_pdf()
    with monkeypatch.context() as m:
        _break_rendering(m)
        with pytest.raises(pkg.CompressionFailed):
            engine.compress_methods(data, 150)
        assert engine.evaluated(data) is False
        assert engine._inflight == {}
    engine.compress_methods(data, 150)  # the next call really computes again ...
    assert engine.evaluated(data) is True  # ... and only that real verdict is memoised


def test_compress_options_reports_failure_and_keeps_the_leaf_undecided(monkeypatch):
    _break_rendering(monkeypatch)
    api, nid = _session(_scan_pdf())
    r = api.compress_options("s", nid, 150)
    assert r == {"ok": False, "error": "Komprimierung fehlgeschlagen."}
    node = api._sessions["s"].document.find(nid)
    assert node.compression_no_gain is False
    assert api._bake_no_gain(api._sessions["s"].document).find(nid).compression_no_gain is False


def test_compress_command_reports_failure_and_changes_nothing(monkeypatch):
    _break_rendering(monkeypatch)
    api, nid = _session(_scan_pdf())
    r = api.dispatch("s", {"type": "Compress", "node_id": nid, "dpi": 150, "method": "jpg"})
    assert r["ok"] is False and "Komprimierung fehlgeschlagen" in r["error"]
    assert api._sessions["s"].document.find(nid).is_compressed is False


def test_compressed_preview_reports_failure_instead_of_raising(monkeypatch):
    _break_rendering(monkeypatch)
    api, nid = _session(_scan_pdf())
    r = api.render_compressed_window("s", nid, dpi=150, method="jpg", first=0, count=1)
    assert r == {"ok": False, "error": "Komprimierung fehlgeschlagen."}
