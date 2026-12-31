# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Confirmation of an irreversible redaction: a server-issued, single-use token bound to exactly this operation and the
entry's content version; the answer already carries the warnings, so the dialog shows them BEFORE the user agrees."""
import pikepdf
import pytest

from core.api import CoreApi
from core.redaction import MAX_REGIONS
from redact_api_support import blank_square, blank_tall, one_page_pdf, open_path, REGIONS
BOX = [[0, 0.05, 0.05, 0.95, 0.2]]


def _open(tmp_path):
    path = tmp_path / "doc.pdf"
    pdf = pikepdf.Pdf.new()
    pdf.add_blank_page(page_size=(612, 792))
    pdf.save(str(path))
    api = CoreApi()
    r = api.open(path=str(path))
    tree = r["tree"]
    return api, r["session"], tree["children"][0]["id"] if tree.get("children") else tree["id"]


def test_needs_confirmation_carries_the_warnings_before_anything_is_changed(tmp_path):
    api, sid, nid = _open(tmp_path)
    first = api.redact(sid, nid, BOX, mode="replace")
    assert first["code"] == "needs_confirmation" and first["confirmation"]
    codes = {w["code"] for w in first["warnings"]}
    assert {"name_tags", "saved_file"} <= codes  # a file on disk still holds the old version
    for w in first["warnings"]:
        assert set(w) == {"code", "text", "details"}


def test_preview_warnings_match_the_final_answer(tmp_path):
    api, sid, nid = _open(tmp_path)
    first = api.redact(sid, nid, BOX, mode="replace")
    final = api.redact(sid, nid, BOX, mode="replace", confirmation=first["confirmation"])
    assert final["ok"] is True
    assert {w["code"] for w in first["warnings"]} <= {w["code"] for w in final["warnings"]}


def test_preview_warnings_never_raise_for_a_vanished_entry(tmp_path):
    api, sid, _nid = _open(tmp_path)
    assert api._preview_redaction_warnings(sid, "nope") == []
    assert api._preview_redaction_warnings("no-such-session", "nope") == []


def test_unknown_facts_never_become_a_consent_prompt(tmp_path, monkeypatch):
    # regression: an exception while collecting the notes used to be swallowed into [] and the
    # dialog then asked for consent without a single warning
    api, sid, nid = _open(tmp_path)

    def boom(*_a, **_k):
        raise RuntimeError("facts unavailable")

    monkeypatch.setattr(api, "_redaction_facts", boom)
    assert api._preview_redaction_warnings(sid, nid) is None
    first = api.redact(sid, nid, BOX, mode="replace")
    assert first["ok"] is False and first["code"] == "warnings_unavailable"
    assert not first.get("confirmation")
    assert not api._redact_tokens  # no token was issued


# --- audit round 2
def test_confirmation_token_is_bound_to_the_exact_operation_and_single_use(tmp_path):
    path = tmp_path / "doc.pdf"
    one_page_pdf(path)
    api, sid, nid = open_path(path)
    before = api._sessions[sid].document.find(nid).original_data
    first = api.redact(sid, nid, REGIONS, mode="replace")
    tok = first["confirmation"]
    other = [[0, 0.3, 0.3, 0.9, 0.9]]
    for bad in (None, "", "nope", 1, True, ["x"], tok + "x"):
        r = api.redact(sid, nid, REGIONS, mode="replace", confirmation=bad)
        assert r["ok"] is False and r["code"] == "needs_confirmation"
    r = api.redact(sid, nid, other, mode="replace", confirmation=tok)  # other regions
    assert r["ok"] is False and r["code"] == "needs_confirmation"
    assert api._sessions[sid].document.find(nid).original_data is before
    tok = api.redact(sid, nid, REGIONS, mode="replace")["confirmation"]
    assert api.redact(sid, nid, REGIONS, mode="replace", confirmation=tok)["ok"]
    again = api.redact(sid, nid, REGIONS, mode="replace", confirmation=tok)  # replay
    assert again["ok"] is False and again["code"] == "needs_confirmation"


# --- audit round 12
# --- F3 -----------------------------------------------------------------------------------------
@pytest.fixture
def api_node(tmp_path):
    p = tmp_path / "a.pdf"
    p.write_bytes(blank_square(2))
    api = CoreApi()
    sid = api.open()["session"]
    nid = api.import_paths(sid, [str(p)])["tree"]["children"][0]["id"]
    return api, sid, nid


def test_token_not_issued_for_invalid_regions(api_node):
    api, sid, nid = api_node
    too_many = [[0, 0, 0, 0.1, 0.1]] * (MAX_REGIONS + 1)
    for bad in (too_many, "x", [], [[0, "a", 0, 1, 1]], 5):
        r = api.redact(sid, nid, bad)
        assert r["ok"] is False and not r.get("confirmation"), bad
    assert not api._redact_tokens


def test_token_key_is_a_digest_not_the_region_list(api_node):
    api, sid, nid = api_node
    regs = [[0, i / 2000, 0, i / 2000 + 0.0003, 0.5] for i in range(1500)]
    assert api.redact(sid, nid, regs)["code"] == "needs_confirmation"
    (key, _exp), = api._redact_tokens.values()
    assert len(repr(key)) < 300


def test_open_tokens_per_session_are_capped_and_oldest_dropped(api_node):
    api, sid, nid = api_node
    first = api.redact(sid, nid, [[0, 0, 0, 0.5, 0.01]])["confirmation"]
    for i in range(1, 12):
        api.redact(sid, nid, [[0, 0, 0, 0.5, 0.01 + i / 1000]])
    assert sum(1 for k, _e in api._redact_tokens.values() if k[0] == sid) <= 8
    assert first not in api._redact_tokens


def test_expired_tokens_are_swept_on_every_call(api_node):
    api, sid, nid = api_node
    api.redact(sid, nid, [[0, 0, 0, 0.5, 0.01]])
    for t, (k, _e) in list(api._redact_tokens.items()):
        api._redact_tokens[t] = (k, 0.0)
    api.redact(sid, nid, [[0, 0, 0, 0.5, 0.02]])
    assert len(api._redact_tokens) == 1


# --- audit 2026-12-21, host side of the UI findings
@pytest.fixture
def api_tall_node(tmp_path):
    p = tmp_path / "a.pdf"
    p.write_bytes(blank_tall(2))
    api = CoreApi()
    sid = api.open()["session"]
    nid = api.import_paths(sid, [str(p)])["tree"]["children"][0]["id"]
    return api, sid, nid


def _bytes(api, sid, nid):
    _n, data, _e = api._leaf_data(sid, nid)
    return data


REG = [[0, 0.1, 0.1, 0.5, 0.2]]


def test_token_is_void_once_the_entry_content_changed(api_tall_node):
    api, sid, nid = api_tall_node
    token = api.redact(sid, nid, REG)["confirmation"]
    assert api.dispatch(sid, {"type": "Rotate", "node_id": nid, "direction": "right"})["ok"]
    changed = _bytes(api, sid, nid)
    r = api.redact(sid, nid, REG, "replace", False, token)
    assert r["ok"] is False and r["code"] == "content_changed"  # its own reason, not "expired"
    assert "geändert" in r["error"]
    assert _bytes(api, sid, nid) is changed  # nothing was burned


def test_content_change_between_token_check_and_session_lock_burns_nothing(api_tall_node, monkeypatch):
    api, sid, nid = api_tall_node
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


def test_token_still_works_for_unchanged_content(api_tall_node):
    api, sid, nid = api_tall_node
    token = api.redact(sid, nid, REG)["confirmation"]
    assert api.redact(sid, nid, REG, "replace", False, token)["ok"] is True
