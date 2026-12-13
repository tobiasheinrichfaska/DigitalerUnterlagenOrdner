# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""A directly opened plain PDF with more than one page opens in the organizer as a new,
unsaved document; the original is only replaced through the consent + backup of
core/save_policy. A one-page PDF keeps its routing."""
import io

import pikepdf
import pytest

from core import open_policy
from core.api import CoreApi

CHECKOUT = ("0a0a0a02-1111-2222-3333-444455556666", "9085416")


def _pdf(pages=3, password=None):
    pdf = pikepdf.new()
    for _ in range(pages):
        pdf.add_blank_page(page_size=(200, 200))
    out = io.BytesIO()
    if password is None:
        pdf.save(out)
    else:
        pdf.save(out, encryption=pikepdf.Encryption(owner="o", user=password))
    return out.getvalue()


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return str(path)


def _open(path):
    api = CoreApi()
    res = api.open(None, path)
    assert res["ok"], res
    return api, res["session"], res


def _assert_new_document(api, sid, res):
    assert api.document_path(sid) is None
    assert res["dirty"] is True
    assert open_policy.NEW_DOCUMENT_NOTICE in res["notice"]


def _assert_bound(api, sid, res, path):
    assert api.document_path(sid) == path
    assert res["dirty"] is False
    assert open_policy.NEW_DOCUMENT_NOTICE not in res.get("notice", "")


# --- pure rule ----------------------------------------------------------------

@pytest.mark.parametrize("data,pages", [
    (_pdf(1), 1),
    (_pdf(3), 3),
    (_pdf(3, password=""), 3),        # owner restrictions only: readable
    (_pdf(3, password="geheim"), 0),  # unknown: keep the old routing
    (b"%PDF-1.4\n%%EOF", 0),
    (b"kein pdf", 0),
])
def test_page_count(data, pages):
    assert open_policy.page_count(data) == pages


@pytest.mark.parametrize("name,structured,pages,expected", [
    ("a.pdf", False, 2, True),
    ("A.PDF", False, 2, True),
    ("a.pdf", False, 1, False),
    ("a.pdf", True, 2, False),            # a BelegTool working document saved as .pdf
    ("a.belegtool", False, 2, False),
])
def test_which_files_open_as_a_new_document(tmp_path, name, structured, pages, expected):
    path = str(tmp_path / name)
    assert open_policy.opens_as_new_document(path, _pdf(pages), structured) is expected


def test_datev_checkout_never_opens_as_a_new_document(tmp_path):
    path = str(tmp_path.joinpath(*CHECKOUT, "a.pdf"))
    assert open_policy.opens_as_new_document(path, _pdf(3), False) is False


# --- CoreApi.open --------------------------------------------------------------

def test_multipage_pdf_opens_as_a_new_unsaved_document(tmp_path):
    path = _write(tmp_path / "scan.pdf", _pdf())
    api, sid, res = _open(path)
    _assert_new_document(api, sid, res)
    assert res["tree"]["name"] == "scan"
    assert [c["pdf_length"] for c in res["tree"]["children"]] == [3]
    assert api.is_pristine(sid) is False


def test_single_page_pdf_stays_bound(tmp_path):
    path = _write(tmp_path / "scan.pdf", _pdf(1))
    api, sid, res = _open(path)
    _assert_bound(api, sid, res, path)


def test_structured_pdf_and_belegtool_stay_bound(tmp_path):
    api, sid, _ = _open(_write(tmp_path / "in.pdf", _pdf()))
    for name in ("mappe.belegtool", "gespeichert.pdf"):
        target = str(tmp_path / name)
        assert api.save(sid, target)["ok"]
        other, sid2, res = _open(target)
        _assert_bound(other, sid2, res, target)


def test_datev_checkout_stays_bound(tmp_path):
    path = _write(tmp_path.joinpath(*CHECKOUT, "a.pdf"), _pdf())
    api, sid, res = _open(path)
    _assert_bound(api, sid, res, path)


def test_encrypted_multipage_pdf_keeps_both_notices(tmp_path):
    api, sid, res = _open(_write(tmp_path / "v.pdf", _pdf(password="")))
    _assert_new_document(api, sid, res)
    assert "verschlüsseltes PDF" in res["notice"]


def test_the_original_is_only_replaced_with_consent_and_backup(tmp_path):
    original = _pdf()
    path = _write(tmp_path / "scan.pdf", original)
    api, sid, _ = _open(path)
    refused = api.save(sid, path)
    assert refused["ok"] is False and refused["code"] == "confirm_overwrite"
    assert (tmp_path / "scan.pdf").read_bytes() == original
    assert api.confirm_overwrite(sid, path) is True
    assert api.save(sid, path)["ok"] is True
    assert (tmp_path / "scan.pdf.original.bak").read_bytes() == original


def test_speichern_asks_for_a_name_instead_of_writing_the_original(tmp_path, monkeypatch):
    import host
    original = _pdf()
    path = _write(tmp_path / "scan.pdf", original)
    api, sid, _ = _open(path)
    h = host.HostApi(api)
    asked = []
    monkeypatch.setattr(h, "save_file_as", lambda s, store=True: asked.append(s) or {"ok": False})
    h.save_file(sid)
    assert asked == [sid]
    assert (tmp_path / "scan.pdf").read_bytes() == original


def test_no_file_lock_is_held_on_the_original(tmp_path, monkeypatch):
    monkeypatch.setenv("BELEG_FILE_LOCK", "1")
    api, sid, res = _open(_write(tmp_path / "scan.pdf", _pdf()))
    _assert_new_document(api, sid, res)
    assert sid not in api._locks


def test_reopening_in_the_same_window_drops_the_previous_binding(tmp_path):
    one = _write(tmp_path / "eins.pdf", _pdf(1))
    api, sid, _ = _open(one)
    res = api.open(sid, _write(tmp_path / "viele.pdf", _pdf()))
    _assert_new_document(api, sid, res)


# --- command line (double click / "Open with") ----------------------------------

@pytest.mark.parametrize("data,kind", [
    (_pdf(1), "pdf"),
    (_pdf(3), "belegtool"),
    (_pdf(3, password=""), "belegtool"),
    (_pdf(3, password="geheim"), "pdf"),
])
def test_startup_routing(tmp_path, data, kind):
    import host
    path = _write(tmp_path / "scan.pdf", data)
    assert host._startup_target_from_argv(["host.py", path]) == {"path": path, "kind": kind}


def test_startup_routing_keeps_a_multipage_datev_checkout_in_the_pdf_tool(tmp_path):
    import host
    path = _write(tmp_path.joinpath(*CHECKOUT), _pdf())
    assert host._startup_target_from_argv(["host.py", path]) == {"path": path, "kind": "pdf"}
