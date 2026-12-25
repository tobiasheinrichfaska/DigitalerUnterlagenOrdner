# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit round 42: archives with versions of one document, losses of a repair, export over the
document itself, opening a tar, separators in imported text."""
import io
import tarfile
import zipfile

import pytest

from core.api import CoreApi
from tests.helpers import create_valid_pdf, pdfium_page_texts
from universal_importer import converters as C


def _pdf(path):
    path.write_bytes(create_valid_pdf())
    return str(path)


def _document(tmp_path, name="Mappe.belegtool"):
    """A saved document: folder "Bank" with one sheet, one sheet beside it."""
    api = CoreApi()
    sid = api.open()["session"]
    tree = api.import_paths(sid, [_pdf(tmp_path / "eins.pdf"), _pdf(tmp_path / "zwei.pdf")])["tree"]
    api.dispatch(sid, {"type": "GroupIntoFolder", "node_ids": [tree["children"][0]["id"]],
                       "parent_id": tree["id"], "name": "Bank"})
    path = str(tmp_path / name)
    assert api.save(sid, path)["ok"]
    return api, sid, path


def _names(node):
    return [(c["name"], _names(c)) if c["is_folder"] else c["name"] for c in node["children"]]


def test_two_versions_of_a_document_in_one_archive_are_both_imported(tmp_path):
    _api, _sid, path = _document(tmp_path)
    archive = str(tmp_path / "post.zip")
    with zipfile.ZipFile(archive, "w") as z:
        z.write(path, "Jan.belegtool")
        z.write(path, "Feb.belegtool")
        z.write(str(tmp_path / "eins.pdf"), "Rechnung.pdf")
    api = CoreApi()
    resp = api.import_paths(api.open()["session"], [archive])
    assert resp["ok"], resp
    assert not resp.get("warning")
    members = dict(n for n in _names(resp["tree"]["children"][0]) if isinstance(n, tuple))
    assert len(members) == 2 and all(any(isinstance(c, tuple) and c[0] == "Bank" for c in kids)
                                     for kids in members.values())
    ids = []

    def walk(node):
        ids.append(node["id"])
        for child in node["children"]:
            walk(child)
    walk(resp["tree"])
    assert len(ids) == len(set(ids))


def test_a_repaired_cut_off_pdf_says_that_pages_may_be_missing(tmp_path):
    data = create_valid_pdf()
    cut = tmp_path / "Auszug.pdf"
    cut.write_bytes(data[:data.rindex(b"%%EOF")])
    api = CoreApi()
    repair = api.open(None, str(cut))["repair"][0]
    fixed = api.repair(repair["token"])
    assert fixed["ok"], fixed
    assert "Seiten können fehlen" in api.open(None, fixed["path"])["warning"]


@pytest.mark.parametrize("name", ["Mappe.belegtool", "Mappe.pdf"])
def test_an_export_never_replaces_the_document_itself(tmp_path, name):
    api, sid, path = _document(tmp_path, name)
    before = open(path, "rb").read()
    other = api.open()["session"]  # a second window must not do it either
    api.import_paths(other, [str(tmp_path / "eins.pdf")])
    for session in (sid, other):
        resp = api.export(session, path)
        assert resp["ok"] is False and "anderen Namen" in resp["error"]
    assert open(path, "rb").read() == before
    assert api.export(sid, str(tmp_path / "Ausgabe.pdf"))["ok"]


@pytest.mark.parametrize("name, mode", [("a.tar", "w"), ("a.tgz", "w:gz")])
def test_opening_a_tar_points_to_the_import(tmp_path, name, mode):
    path = tmp_path / name
    data = create_valid_pdf()
    with tarfile.open(path, mode) as t:
        info = tarfile.TarInfo("eins.pdf")
        info.size = len(data)
        t.addfile(info, io.BytesIO(data))
    resp = CoreApi().open(None, str(path))
    assert resp["ok"] is False and "Importieren" in resp["error"]


@pytest.mark.parametrize("separator", ["\x0b", "\x0c", "\x85", "\u2028", "\u2029"])
def test_a_line_or_page_break_character_still_separates(separator):
    for result in (C.txt_to_pdf(f"Seite1{separator}Seite2"), C.html_to_pdf(f"<p>Seite1{separator}Seite2</p>")):
        assert pdfium_page_texts(result.data.getvalue())[0].split() == ["Seite1", "Seite2"]
        assert result.warning is None
