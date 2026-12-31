# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit 2026-12-21 #15: the bridge of a window took ANY session id from its page, so script in one
window could read, change, save or replace the document of another window. ``_expose_api`` now refuses
a session id that is not the window's own (its document session or its bound PDF-Tool session)."""

import inspect

import pytest

import host
from core.api import CoreApi
from helpers import create_valid_pdf


class _Win:
    def __init__(self):
        self.fns = {}

    def expose(self, *fns):
        self.fns.update({f.__name__: f for f in fns})


def _window(core, uid):
    api = host.HostApi(core, uid=uid)
    win = _Win()
    host._expose_api(win, api)
    return api, win.fns


def _with_leaf(core, sid, tmp_path):
    p = tmp_path / "a.pdf"
    p.write_bytes(create_valid_pdf(2))
    return core.import_paths(sid, [str(p)])["tree"]["children"][0]["id"]


def test_a_window_cannot_use_the_session_of_another_window(tmp_path):
    core = CoreApi()
    _a, mine = _window(core, "wa")
    _b, theirs = _window(core, "wb")
    sid_a = mine["open"]()["session"]
    sid_b = theirs["open"]()["session"]
    assert sid_a and sid_b and sid_a != sid_b
    nid = _with_leaf(core, sid_a, tmp_path)
    before = core.get_state(sid_a)["tree"]

    attempts = [
        ("dispatch", (sid_a, {"type": "Rename", "node_id": nid, "name": "fremd"})),
        ("get_state", (sid_a,)),
        ("doc_state", (sid_a,)),
        ("undo", (sid_a,)),
        ("save_info", (sid_a,)),
        ("page_count", (sid_a, nid)),
        ("render_window", (sid_a, nid, 0, 1, 50)),
        ("redact", (sid_a, nid, [[0, 0.1, 0.1, 0.5, 0.2]], "copy")),
        ("open", (sid_a, None)),           # would have replaced the other window's document
        ("get_pdf_bytes", (sid_a,)),
    ]
    for name, args in attempts:
        r = theirs[name](*args)
        assert r["ok"] is False and r["code"] == "foreign_session", (name, r)
    r = theirs["dispatch"](session=sid_a, command={"type": "Rename", "node_id": nid, "name": "fremd"})
    assert r["code"] == "foreign_session"                       # keyword arguments too
    assert theirs["get_state"]([sid_a])["code"] == "foreign_session"  # unhashable junk

    assert core.get_state(sid_a)["tree"] == before              # nothing reached window A's document
    r = mine["dispatch"](sid_a, {"type": "Rename", "node_id": nid, "name": "eigen"})
    assert r["ok"], r                                           # the owner still works
    assert theirs["get_state"](sid_b)["ok"]
    assert theirs["get_state"](None)["ok"] is False and "code" not in theirs["get_state"](None)


def test_a_node_bound_pdftool_window_owns_its_bound_session_only(tmp_path):
    core = CoreApi()
    _org, org = _window(core, "w1")
    sid = org["open"]()["session"]
    nid = _with_leaf(core, sid, tmp_path)
    bound = core.open_node_in_pdftool(sid, nid)
    assert bound["ok"]
    tool_api, tool = _window(core, "w2")
    tool_api._startup_kind = "node"
    tool_api._startup_session = tool_api._pdftool_session = bound["session"]

    assert tool["get_pdf_bytes"](bound["session"])["ok"]
    assert tool["get_pdf_bytes"](sid)["code"] == "foreign_session"
    assert org["get_pdf_bytes"](bound["session"])["code"] == "foreign_session"
    core.close_pdftool(bound["session"])


class _NoCore:
    """A refused call must not reach the core at all."""

    def __getattr__(self, name):
        raise AssertionError(f"core.{name} was called")


def test_every_session_taking_bridge_method_refuses_a_foreign_session():
    api = host.HostApi(_NoCore(), uid="w")
    api._session = "mine"
    win = _Win()
    host._expose_api(win, api)
    checked = []
    for name, method in inspect.getmembers(api, inspect.ismethod):
        if name.startswith("_"):
            continue
        params = inspect.signature(method).parameters
        slots = [p for p in params if p in host._SESSION_PARAMS]
        if not slots:
            continue
        args = {p: None for p, spec in params.items() if spec.default is inspect.Parameter.empty}
        args[slots[0]] = "foreign"
        r = win.fns[name](**args)
        assert r == {**host._FOREIGN_SESSION}, (name, r)
        checked.append(name)
    assert {"dispatch", "save_file", "save_node_back", "datev_file", "open", "export_dialog"} <= set(checked)


def test_no_bridge_method_names_a_session_parameter_the_guard_does_not_know():
    """A new method with e.g. ``sid`` or ``owner_session`` would slip past the guard."""
    api = host.HostApi(CoreApi(), uid="w")
    for name, method in inspect.getmembers(api, inspect.ismethod):
        if name.startswith("_"):
            continue
        for p in inspect.signature(method).parameters:
            if "session" in p.lower() or p.lower() in ("sid", "sess"):
                assert p in host._SESSION_PARAMS, (name, p)


@pytest.mark.parametrize("name", ["open", "open_file", "repair_file"])
def test_none_session_stays_allowed_for_opening(name):
    """The page opens its first document with ``session=None``; that must keep working."""
    api = host.HostApi(_NoCore(), uid="w")
    assert host._foreign_session(api, host._session_args(getattr(api, name)), (None, None), {}) is False
