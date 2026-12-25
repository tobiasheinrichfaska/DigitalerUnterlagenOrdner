# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit round 38: what the core tells the UI about an export and about an entry in the PDF tool."""

from core.api import CoreApi
from core.model import Document, Node
from formats import toc_export
from tests.helpers import create_valid_pdf


def _api():
    api = CoreApi()
    leaf = Node(name="Rechnung 7", original_data=create_valid_pdf(), pdf_length=1)
    empty = Node(name="Leer; B", pdf_length=0)
    return api, api._new_locked(Document(Node(name="Mappe", is_folder=True, children=(leaf, empty)))), leaf


def test_the_list_of_skipped_entries_comes_last(tmp_path, monkeypatch):
    # its names may hold "; ", so nothing after it could be told apart
    api, session, _leaf = _api()
    monkeypatch.setattr(toc_export, "export_pdf", lambda nodes, path, options, problems: problems.append("X: fehlt"))
    warning = api.export(session, str(tmp_path / "a.pdf"))["warning"]
    assert warning == "X: fehlt; Ohne Seiten übersprungen: Leer; B"


def _filed(api, session, tmp_path):
    api._datev_set_provenance(session, {"doc_guid": "g", "file_id": 1})
    api._datev_created_unlinked[session] = 1
    assert api.save(session, str(tmp_path / "neu.belegtool"))["ok"]
    return api._datev_provenance(session), session in api._datev_created_unlinked


def test_the_first_save_keeps_the_datev_link(tmp_path):
    # filed before it was ever saved: this save writes the filed document, it is no copy
    api, session, _leaf = _api()
    link, blocked = _filed(api, session, tmp_path)
    assert link["doc_guid"] == "g" and blocked
    reopened = CoreApi()
    assert reopened._datev_provenance(reopened.open(None, str(tmp_path / "neu.belegtool"))["session"])


def test_saving_a_view_or_a_rescued_file_still_drops_the_link(tmp_path):
    for mark in (lambda a, s: a._view_dirs.update({s: str(tmp_path)}), lambda a, s: a._degraded.add(s)):
        api, session, _leaf = _api()
        mark(api, session)
        assert _filed(api, session, tmp_path) == (None, False)


def test_the_pdf_tool_learns_the_name_of_the_entry():
    api, session, leaf = _api()
    tool = api.open_node_in_pdftool(session, leaf.id)["session"]
    assert api.get_pdf_bytes(tool)["name"] == "Rechnung 7"
