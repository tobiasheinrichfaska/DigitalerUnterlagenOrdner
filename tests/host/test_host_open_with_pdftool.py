# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit round 45: opening another file cuts the PDF-Tool windows off the entry they edit, so their
text could never be saved again. The host asks first (as when the window is closed) and closes them."""
import pytest

import host
from core.api import CoreApi
from helpers import create_valid_pdf


class _Win:
    def __init__(self, uid, path="", answer=True):
        self.uid, self.path, self.answer = uid, path, answer
        self.asked, self.destroyed = [], False

    def create_file_dialog(self, *_a, **_k):
        return [self.path] if self.path else None

    def create_confirmation_dialog(self, title, message):
        self.asked.append(message)
        return self.answer

    def destroy(self):
        self.destroyed = True


@pytest.fixture
def windows(tmp_path, monkeypatch):
    core = CoreApi()
    files = []
    for name in ("a.pdf", "b.pdf"):
        (tmp_path / name).write_bytes(create_valid_pdf(1))
        files.append(str(tmp_path / name))
    organizer, tool = host.HostApi(core, uid="w1"), host.HostApi(core, uid="w2")
    sid = organizer.open()["session"]
    node = core.import_paths(sid, [files[0]])["tree"]["children"][0]["id"]
    tool._pdftool_session = core.open_node_in_pdftool(sid, node)["session"]
    main, extra = _Win("w1", files[1]), _Win("w2")
    monkeypatch.setattr(host.webview, "windows", [main, extra])
    monkeypatch.setattr(host, "_WINDOW_APIS", {"w1": organizer, "w2": tool})
    return core, organizer, tool, sid, main, extra


def test_unsaved_tool_edits_are_asked_about_and_kept_on_no(windows):
    core, organizer, tool, sid, main, extra = windows
    tool._dirty, main.answer = True, False
    before = core.get_state(sid)["tree"]
    assert organizer.open_file(sid) == {"ok": False, "error": "cancelled"}
    assert len(main.asked) == 1 and "PDF-Tool" in main.asked[0]
    assert core.get_state(sid)["tree"] == before and not extra.destroyed
    assert core.pdftool_owner(tool._pdftool_session) == sid  # still able to save back


def test_a_yes_opens_the_file_and_closes_the_tool_window(windows):
    core, organizer, tool, sid, main, extra = windows
    tool._dirty = True
    assert organizer.open_file(sid)["ok"]
    assert len(main.asked) == 1 and extra.destroyed and not tool._dirty


def test_a_tool_window_without_edits_closes_without_a_question(windows):
    _core, organizer, _tool, sid, main, extra = windows
    assert organizer.open_file(sid)["ok"]
    assert not main.asked and extra.destroyed


def test_a_refused_file_leaves_the_tool_window_open(windows, tmp_path):
    core, organizer, tool, sid, main, extra = windows
    bad = tmp_path / "leer.pdf"
    bad.write_bytes(b"")
    main.path = str(bad)
    assert not organizer.open_file(sid)["ok"]
    assert not extra.destroyed and core.pdftool_owner(tool._pdftool_session) == sid
