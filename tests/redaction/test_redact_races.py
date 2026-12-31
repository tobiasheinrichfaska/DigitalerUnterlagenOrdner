# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Redaction vs. concurrent work: the PDF tool must not open old bytes while a redaction runs, in-flight compression or
rendering of the old bytes must not re-fill the caches after the purge."""
import hashlib
import threading

import pytest

from core.api import CoreApi
from core.engine import RealEngine
from redact_api_support import node_of, one_page_pdf, open_path, redact_confirmed
from redact_support import leaks, M, make_marker_pdf, rd, TEXT_BOX
BOX = [0, *TEXT_BOX]


@pytest.fixture
def setup(tmp_path):
    p = tmp_path / "marker.pdf"
    p.write_bytes(make_marker_pdf())
    api = CoreApi()
    sid = api.open()["session"]
    nid = api.import_paths(sid, [str(p)])["tree"]["children"][0]["id"]
    return api, sid, nid


def test_pdftool_open_waits_for_a_running_redaction(setup, monkeypatch):
    api, sid, nid = setup
    real = RealEngine.redact
    inside, go = threading.Event(), threading.Event()

    def slow(self, *a, **k):
        out = real(self, *a, **k)
        inside.set()
        go.wait(30)
        return out

    monkeypatch.setattr(RealEngine, "redact", slow)
    res, opened = {}, {}
    t = threading.Thread(target=lambda: res.update(rd(api, sid, nid, [BOX], mode="replace", confirmed=True)))
    t.start()
    assert inside.wait(60)
    t2 = threading.Thread(target=lambda: opened.update(api.open_node_in_pdftool(sid, nid)))
    t2.start()
    t2.join(1.5)
    still_waiting = t2.is_alive()
    go.set()
    t.join(60)
    t2.join(60)
    assert still_waiting, "the PDF tool opened the old bytes while the redaction was running"
    assert res["ok"], res
    if opened.get("ok"):
        leaf = next(n for n in api._sessions[opened["session"]].document.root.iter() if not n.is_folder)
        assert leaks(leaf.current_data or leaf.original_data, [M["text"], M["form"]]) == {}
    else:
        assert opened.get("code") == "node_locked"


def test_redact_refuses_a_node_the_pdftool_already_holds(setup):
    api, sid, nid = setup
    assert api.open_node_in_pdftool(sid, nid)["ok"]
    r = rd(api, sid, nid, [BOX], mode="replace", confirmed=True)
    assert r["ok"] is False and r["code"] == "node_locked"


def test_inflight_compression_does_not_refill_the_memo_after_the_purge(setup, monkeypatch):
    import formats.compress_pdf_bytes as cpb
    api, sid, nid = setup
    old = node_of(api, sid, nid).original_data
    digest = hashlib.sha1(old).digest()
    real = cpb.compress_all_methods
    done, go = threading.Event(), threading.Event()

    def slow(*a, **k):
        out = real(*a, **k)
        done.set()
        go.wait(30)
        return out

    monkeypatch.setattr(cpb, "compress_all_methods", slow)
    t = threading.Thread(target=lambda: api.compress_options(sid, nid, 100))
    t.start()
    assert done.wait(60)
    assert rd(api, sid, nid, [BOX], mode="replace", confirmed=True)["ok"]
    go.set()
    t.join(60)
    e = api._engine
    assert [k for k in e._mcache if k[0] == digest] == []
    assert [k for k in e._persisted if k[0] == digest] == []


def test_inflight_render_does_not_refill_the_caches_nor_answer_with_old_pixels(setup):
    import zlib
    api, sid, nid = setup
    old = node_of(api, sid, nid).original_data
    old_version = zlib.crc32(old)
    rs = api._renderer()
    real = rs._render_page
    inside, go = threading.Event(), threading.Event()
    state = {"first": True}

    def slow(data, page, dpi):
        out = real(data, page, dpi)
        # only the window's own foreground render is held: a background prefetch thread that happened
        # to render first let the window finish with the old page before the redaction (CI flake)
        if state["first"] and threading.current_thread().name == "fg-render":
            state["first"] = False
            inside.set()
            go.wait(30)
        return out

    rs._render_page = slow
    rs.invalidate(nid)  # a page the prefetch already cached would never reach the held render
    got = {}
    t = threading.Thread(target=lambda: got.update(api.render_window(sid, nid, 0, 1, 100)), name="fg-render")
    t.start()
    assert inside.wait(60)
    assert rd(api, sid, nid, [BOX], mode="replace", confirmed=True)["ok"]
    go.set()
    t.join(60)
    rs._render_page = real
    assert not any(k[0] == nid and k[1] == old_version for k in rs.cache._store), "old render cached after purge"
    assert not any(b is old for b, _v in api._vcache.values()), "old bytes pinned by the version memo"
    assert got["pages"] == api.render_window(sid, nid, 0, 1, 100)["pages"], "the window got the old, unredacted page"


@pytest.mark.parametrize("confirmed", [False, None, 0, 1, "true", "false", "yes", [1], {"a": 1}])
def test_confirmed_must_be_strictly_true(setup, confirmed):
    api, sid, nid = setup
    before = node_of(api, sid, nid).original_data
    r = rd(api, sid, nid, [BOX], mode="replace", confirmed=confirmed)
    assert r["ok"] is False and r["code"] == "needs_confirmation"
    assert node_of(api, sid, nid).original_data is before


# --- audit round 2
# --- F4 -------------------------------------------------------------------------------------
def test_epoch_is_taken_before_the_work_starts_not_after(tmp_path):
    path = tmp_path / "doc.pdf"
    one_page_pdf(path, b" 0 0 m 600 700 l S" * 50)
    api, sid, nid = open_path(path)
    node = api._sessions[sid].document.find(nid)
    old = node.original_data
    gate, entered = threading.Event(), threading.Event()
    orig = api._cancel_token

    def slow_token(n):
        entered.set()
        gate.wait(20)
        return orig(n)

    api._cancel_token = slow_token
    t = threading.Thread(target=lambda: api.compress_options(sid, nid, 150))
    t.start()
    assert entered.wait(15)
    assert redact_confirmed(api, sid, nid)["ok"]
    api._cancel_token = orig
    gate.set()
    t.join(60)
    dg = hashlib.sha1(old).digest()
    e = api._engine
    assert not any(k[0] == dg for k in list(e._mcache) + list(e._persisted)), "old source memoised after the purge"
