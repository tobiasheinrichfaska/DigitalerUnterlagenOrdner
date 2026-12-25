# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit round 43: an empty folder in an export."""
import pikepdf

from core.api import CoreApi
from formats.toc_export import _pack_units
from tests.helpers import create_valid_pdf


def _document(tmp_path, pages):
    """Sheets with the given page counts, then an empty folder."""
    api = CoreApi()
    sid = api.open()["session"]
    paths = []
    for i, n in enumerate(pages):
        path = tmp_path / f"beleg{i}.pdf"
        path.write_bytes(create_valid_pdf(pages=n))
        paths.append(str(path))
    tree = api.import_paths(sid, paths)["tree"]
    assert api.dispatch(sid, {"type": "AddFolder", "parent_id": tree["id"], "name": "Leer"})["ok"]
    return api, sid


def test_an_empty_folder_after_an_oversized_sheet_gets_no_file_of_its_own(tmp_path):
    api, sid = _document(tmp_path, [1, 5])
    resp = api.export(sid, str(tmp_path / "E.pdf"), options={"split_pages": 2, "split_level": "top"})
    assert resp["ok"] and len(resp["paths"]) == 2
    assert _pack_units([("a", 6), ("leer", 0)], 5) == [["a", "leer"]]


def test_the_bookmark_of_an_empty_folder_leads_nowhere(tmp_path):
    api, sid = _document(tmp_path, [1, 1])
    out = str(tmp_path / "E.pdf")
    assert api.export(sid, out)["ok"]
    with pikepdf.open(out) as pdf, pdf.open_outline() as outline:
        marks = {item.title: item.destination for item in outline.root}
    assert len(marks) == 3
    assert marks["Leer"] is None
    assert all(target is not None for title, target in marks.items() if title != "Leer")
