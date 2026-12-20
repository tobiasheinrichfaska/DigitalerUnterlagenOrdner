# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""The confirmation answer of an irreversible redaction already carries the warnings (copies the
redaction cannot reach), so the UI can show them in the dialog BEFORE the user agrees."""

import pikepdf

from core.api import CoreApi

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
