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


def test_the_pdf_tool_learns_the_name_of_the_entry():
    api, session, leaf = _api()
    tool = api.open_node_in_pdftool(session, leaf.id)["session"]
    assert api.get_pdf_bytes(tool)["name"] == "Rechnung 7"
