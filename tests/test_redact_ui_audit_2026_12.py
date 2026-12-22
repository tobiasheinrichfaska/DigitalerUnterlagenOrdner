# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit 2026-12-21, host side of the redaction UI findings.

Nr 11: the confirmation token is bound to the entry's content version — a token issued for the bytes
       the user saw no longer applies once the entry changed (e.g. a PDF-tool save-back under the dialog),
       also when the change lands between the token check and the session lock; the answer is
       ``content_changed`` (its own reason, not "expired").
Nr 12: the content check before open runs inside the guarded block, so a MemoryError while reading the
       file releases the single-writer lock instead of leaking it."""

import io

import pikepdf
import pytest

from core.api import CoreApi


def _blank(n):
    pdf = pikepdf.Pdf.new()
    for _ in range(n):
        pdf.add_blank_page(page_size=(200, 300))
    b = io.BytesIO()
    pdf.save(b)
    return b.getvalue()


@pytest.fixture
def api_node(tmp_path):
    p = tmp_path / "a.pdf"
    p.write_bytes(_blank(2))
    api = CoreApi()
    sid = api.open()["session"]
    nid = api.import_paths(sid, [str(p)])["tree"]["children"][0]["id"]
    return api, sid, nid


def _bytes(api, sid, nid):
    _n, data, _e = api._leaf_data(sid, nid)
    return data


REG = [[0, 0.1, 0.1, 0.5, 0.2]]


def test_token_is_void_once_the_entry_content_changed(api_node):
    api, sid, nid = api_node
    token = api.redact(sid, nid, REG)["confirmation"]
    assert api.dispatch(sid, {"type": "Rotate", "node_id": nid, "direction": "right"})["ok"]
    changed = _bytes(api, sid, nid)
    r = api.redact(sid, nid, REG, "replace", False, token)
    assert r["ok"] is False and r["code"] == "content_changed"  # its own reason, not "expired"
    assert "geändert" in r["error"]
    assert _bytes(api, sid, nid) is changed  # nothing was burned


def test_content_change_between_token_check_and_session_lock_burns_nothing(api_node, monkeypatch):
    api, sid, nid = api_node
    token = api.redact(sid, nid, REG)["confirmation"]
    real = api._slock
    armed = {"on": True}

    def slock(session):
        if armed["on"]:  # the PDF tool saves the entry back right after the token was accepted
            armed["on"] = False
            assert api.dispatch(sid, {"type": "Rotate", "node_id": nid, "direction": "right"})["ok"]
            armed["after"] = _bytes(api, sid, nid)
        return real(session)

    monkeypatch.setattr(api, "_slock", slock)
    r = api.redact(sid, nid, REG, "replace", False, token)
    monkeypatch.setattr(api, "_slock", real)
    assert not armed["on"]
    assert r["ok"] is False and r["code"] == "content_changed"
    assert _bytes(api, sid, nid) is armed["after"]  # the rotated content, unredacted


def test_token_still_works_for_unchanged_content(api_node):
    api, sid, nid = api_node
    token = api.redact(sid, nid, REG)["confirmation"]
    assert api.redact(sid, nid, REG, "replace", False, token)["ok"] is True


class _FakeLock:
    def __init__(self, path):
        self.path = path
        self.released = 0

    def release(self):
        self.released += 1


def test_memory_error_in_the_open_content_check_releases_the_lock(tmp_path, monkeypatch):
    p = tmp_path / "a.pdf"
    p.write_bytes(_blank(1))
    api = CoreApi()
    taken = []

    def acquire(path):
        taken.append(_FakeLock(path))
        return taken[-1]

    from infra import file_lock
    monkeypatch.setattr(file_lock, "acquire_lock", acquire)
    monkeypatch.setattr(api, "_should_lock", lambda path: bool(path))

    def boom(path):
        raise MemoryError()

    monkeypatch.setattr(api, "_refuse_open", boom)
    try:
        r = api.open(path=str(p))
    except MemoryError:
        r = None
    assert len(taken) == 1 and taken[0].released == 1
    if r is not None:
        assert r["ok"] is False
