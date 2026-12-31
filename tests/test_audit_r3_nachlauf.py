# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit round 2 follow-up (R2N-2/3/4): no-gain verdict cleared by any DPI that finds a
variant, typed uid on load, close guard fail-safe on a broken PDF-Tool question."""
import pytest

from core.api import CoreApi
from core.model import Document, Node
from core.session import DocumentSession
from helpers import create_valid_pdf
from tests.storage.test_load_node_types import _parse


def _api():
    api = CoreApi()
    sid = api.open()["session"]
    leaf = Node(name="L", id="L", pdf_length=1, original_data=create_valid_pdf(pages=1))
    api._sessions[sid] = DocumentSession(
        Document(Node(name="root", id="r", is_folder=True, children=(leaf,))), engine=api._engine)
    return api, sid


def test_r2n_2_any_dpi_finding_a_variant_clears_no_gain(monkeypatch):
    api, sid = _api()
    flag = lambda: api._sessions[sid].document.find("L").compression_no_gain
    sizes = {}
    monkeypatch.setattr(api._engine, "compress_methods", lambda d, dpi, cancel=None: sizes)
    api.compress_options(sid, "L", 150)
    assert flag()  # nothing smaller at the reference DPI
    sizes["jpg"] = 10
    assert api.compress_options(sid, "L", 100)["options"]
    assert not flag()  # a lower DPI finds a variant -> the verdict is withdrawn
    assert not api._sessions[sid].can_undo() and not api._sessions[sid].dirty  # derived, silent
    assert api._compression_undecided(api._sessions[sid].document.find("L"))


def test_r2n_3_non_string_uid_is_dropped_with_warning():
    st, n = _parse({"name": "x", "pdf_length": 1, "uid": ["a"]})
    assert isinstance(n.uid, str) and n.uid and st.load_warnings
    hash(n.uid)
    st, f = _parse({"name": "f", "is_folder": True, "uid": {"a": 1}, "children": []})
    assert isinstance(f.uid, str) and st.load_warnings


def test_r2n_3_valid_uid_kept():
    st, n = _parse({"name": "x", "pdf_length": 1, "uid": "abc123"})
    assert n.uid == "abc123" and not st.load_warnings


def test_r2n_4_close_guard_stays_open_when_pdftool_question_breaks():
    pytest.importorskip("webview")
    import host
    captured = []

    class _Closing:
        def __iadd__(self, fn):
            captured.append(fn)
            return self

    class _W:
        uid = "w"

        def __init__(self):
            self.events = type("E", (), {"closing": _Closing()})()

        def create_confirmation_dialog(self, title, msg):
            raise RuntimeError("dialog broke")

    core = CoreApi()
    api = host.HostApi(core)
    api._session = api.open()["session"]
    core._sessions[api._session] = DocumentSession(
        Document(Node(name="root", id="r", is_folder=True, children=(
            Node(name="L", id="L", pdf_length=1, original_data=create_valid_pdf(pages=1)),))),
        engine=core._engine)
    core.open_node_in_pdftool(api._session, "L")
    host._bind_close(_W(), api)
    assert captured[0]() is False  # fail safe: window stays open, binding intact
    assert api._session in core._sessions and core.has_open_pdftool(api._session)
