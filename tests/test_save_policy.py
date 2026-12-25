# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Overwriting an opened plain PDF (owner decision 2026-12-13): only after a confirmation, and
only after a backup of the original bytes exists. BelegTool files and DATEV checkouts keep
saving as before."""
import base64
import io
import os

import pikepdf
import pytest

from core import save_policy
from core.api import CoreApi

CONFIRM = "confirm_overwrite"


def _pdf(pages=1, width=200):
    pdf = pikepdf.new()
    for _ in range(pages):
        pdf.add_blank_page(page_size=(width, 200))
    out = io.BytesIO()
    pdf.save(out)
    return out.getvalue()


def _write(path, data):
    with open(path, "wb") as f:
        f.write(data)
    return str(path)


def _read(path):
    with open(path, "rb") as f:
        return f.read()


def _open(tmp_path, name="scan.pdf"):
    original = _pdf()
    path = _write(tmp_path / name, original)
    api = CoreApi()
    res = api.open(None, path)
    assert res["ok"], res
    return api, res["session"], path, original


def _backups(tmp_path):
    return sorted(p.name for p in tmp_path.iterdir() if ".original" in p.name)


# --- pure policy --------------------------------------------------------------

@pytest.mark.parametrize("path,structured,plain", [
    (r"C:\a\scan.pdf", False, True),
    (r"C:\a\SCAN.PDF", False, True),
    (r"C:\a\scan.pdf", True, False),            # a BelegTool working document saved as .pdf
    (r"C:\a\mappe.belegtool", False, False),
    (r"C:\a\Mappe.BelegTool", False, False),
    (r"C:\t\0a0a0a02-1111-2222-3333-444455556666\9085416", False, False),        # DATEV checkout
    (r"C:\t\0a0a0a02-1111-2222-3333-444455556666\9085416\a.pdf", False, False),  # DATEV checkout
])
def test_which_opened_files_are_plain_originals(path, structured, plain):
    assert save_policy.is_plain_original(path, structured) is plain


def test_backup_never_overwrites_an_existing_one(tmp_path):
    path = _write(tmp_path / "a.pdf", b"second")
    _write(tmp_path / "a.pdf.original.bak", b"first")
    made = save_policy.create_backup(path)
    assert os.path.basename(made) == "a.pdf.original-2.bak"
    assert _read(made) == b"second"
    assert _read(tmp_path / "a.pdf.original.bak") == b"first"


def test_backup_name_is_not_the_lock_machinery_name(tmp_path):
    # infra/file_lock removes and restores "<file>.bak"; a user backup there would be lost
    path = _write(tmp_path / "a.pdf", b"x")
    assert save_policy.create_backup(path) != path + ".bak"


def test_backup_of_a_vanished_file_is_not_needed(tmp_path):
    assert save_policy.create_backup(str(tmp_path / "gone.pdf")) is None


def test_failed_backup_leaves_no_partial_file(tmp_path, monkeypatch):
    path = _write(tmp_path / "a.pdf", b"data")

    def boom(*_a, **_k):
        raise OSError("disk full")

    monkeypatch.setattr(save_policy.os, "fsync", boom)
    with pytest.raises(OSError):
        save_policy.create_backup(path)
    assert _backups(tmp_path) == []


# --- organizer save (CoreApi.save: 💾 Speichern / Speichern unter) -------------

def test_save_over_a_plain_pdf_asks_first_and_writes_nothing(tmp_path):
    api, sid, path, original = _open(tmp_path)
    res = api.save(sid, path)
    assert res["ok"] is False and res["code"] == CONFIRM
    assert res["path"] == path and res["backup"] == "scan.pdf.original.bak"
    assert _read(path) == original
    assert _backups(tmp_path) == []


def test_confirmed_save_backs_up_once_per_session(tmp_path):
    api, sid, path, original = _open(tmp_path)
    assert api.confirm_overwrite(sid, path) is True
    assert api.save(sid, path)["ok"] is True
    assert _read(path) != original
    assert _read(path + ".original.bak") == original
    assert api.save(sid, path)["ok"] is True          # no second question, no second backup
    assert _backups(tmp_path) == ["scan.pdf.original.bak"]


def test_a_second_session_asks_again_and_keeps_the_first_backup(tmp_path):
    api, sid, path, original = _open(tmp_path)
    api.confirm_overwrite(sid, path)
    api.save(sid, path)
    # make it a plain PDF again, as an external program would
    second = _pdf(2)
    _write(path, second)
    api.close_session(sid)  # while it is open the file is refused as a new target (audit round 60)
    sid2 = api.open(None, path)["session"]
    assert api.save(sid2, path)["code"] == CONFIRM
    api.confirm_overwrite(sid2, path)
    assert api.save(sid2, path)["ok"]
    assert _read(path + ".original.bak") == original
    assert _read(path + ".original-2.bak") == second


def test_backup_failure_blocks_the_save_and_is_reported(tmp_path, monkeypatch):
    api, sid, path, original = _open(tmp_path)
    api.confirm_overwrite(sid, path)

    def boom(_path):
        raise OSError("Zugriff verweigert")

    monkeypatch.setattr(save_policy, "create_backup", boom)
    res = api.save(sid, path)
    assert res["ok"] is False and res.get("code") != CONFIRM
    assert "Sicherungskopie" in res["error"] and "Zugriff verweigert" in res["error"]
    assert _read(path) == original
    monkeypatch.undo()
    assert api.save(sid, path)["ok"] is True          # retry takes the backup then
    assert _read(path + ".original.bak") == original


def test_save_as_to_a_new_file_needs_no_confirmation_and_keeps_the_original(tmp_path):
    api, sid, path, original = _open(tmp_path)
    res = api.save(sid, str(tmp_path / "kopie.belegtool"))
    assert res["ok"] is True
    assert _read(path) == original and _backups(tmp_path) == []


def test_save_as_back_onto_the_original_still_asks(tmp_path):
    api, sid, path, _ = _open(tmp_path)
    assert api.save(sid, str(tmp_path / "kopie.belegtool"))["ok"]
    assert api.save(sid, path)["code"] == CONFIRM


def test_confirmation_only_counts_for_an_opened_original(tmp_path):
    api, sid, _path, _ = _open(tmp_path)
    assert api.confirm_overwrite(sid, str(tmp_path / "other.pdf")) is False


def test_closing_the_session_forgets_the_confirmation(tmp_path):
    api, sid, path, _ = _open(tmp_path)
    api.confirm_overwrite(sid, path)
    api.close_session(sid)
    assert api._overwrite.needs_confirmation(sid, path) is False
    assert api._overwrite.confirm(sid, path) is False


def test_belegtool_and_structured_pdf_save_without_question(tmp_path):
    api = CoreApi()
    plain = _write(tmp_path / "in.pdf", _pdf())
    sid = api.open(None, plain)["session"]
    for name in ("mappe.belegtool", "gespeichert.pdf"):
        assert api.save(sid, str(tmp_path / name))["ok"]
        other = api.open(None, str(tmp_path / name))["session"]
        assert api.save(other, str(tmp_path / name))["ok"] is True
    assert _backups(tmp_path) == []


def test_datev_checkout_saves_without_question(tmp_path):
    folder = tmp_path / "0a0a0a02-1111-2222-3333-444455556666" / "9085416"
    folder.mkdir(parents=True)
    path = _write(folder / "a.pdf", _pdf())
    api = CoreApi()
    sid = api.open(None, path)["session"]
    assert api.save(sid, path)["ok"] is True
    assert not os.path.exists(path + ".original.bak")


# --- PDF-Tool (save_pdf_bytes / save_pdf_as) ----------------------------------

def _b64(data):
    return base64.b64encode(data).decode("ascii")


def test_pdftool_save_asks_first(tmp_path):
    api, sid, path, original = _open(tmp_path)
    res = api.save_pdf_bytes(sid, _b64(_pdf(width=300)))
    assert res["ok"] is False and res["code"] == CONFIRM
    assert _read(path) == original and _backups(tmp_path) == []


def test_pdftool_confirmed_save_backs_up_then_writes(tmp_path):
    api, sid, path, original = _open(tmp_path)
    edited = _pdf(width=300)
    api.confirm_overwrite(sid, path)
    res = api.save_pdf_bytes(sid, _b64(edited))
    assert res["ok"] and res["local_saved"] == path and not res["local_error"]
    assert _read(path) == edited
    assert _read(path + ".original.bak") == original


def test_pdftool_backup_failure_writes_nothing(tmp_path, monkeypatch):
    api, sid, path, original = _open(tmp_path)
    api.confirm_overwrite(sid, path)

    def boom(_path):
        raise PermissionError("gesperrt")

    monkeypatch.setattr(save_policy, "create_backup", boom)
    res = api.save_pdf_bytes(sid, _b64(_pdf(width=300)))
    assert res["local_saved"] is None and "Sicherungskopie" in res["local_error"]
    assert not res.get("local_locked")     # never treated as the harmless DATEV file lock
    assert _read(path) == original


def test_datev_filing_persist_does_not_overwrite_an_unconfirmed_original(tmp_path):
    api, sid, path, original = _open(tmp_path)
    res = api._datev_local_persist(sid, _pdf(width=300))
    assert res["local_saved"] is None and res["local_error"]
    assert _read(path) == original


def test_pdftool_save_as_writes_the_new_file_and_rebinds(tmp_path):
    api, sid, path, original = _open(tmp_path)
    edited = _pdf(width=300)
    target = str(tmp_path / "neu.pdf")
    res = api.save_pdf_as(sid, _b64(edited), target)
    assert res["ok"] and res["local_saved"] == target
    assert _read(target) == edited and _read(path) == original
    assert api.document_path(sid) == target
    assert api.save_pdf_bytes(sid, _b64(edited))["ok"]     # the new file: no question
    assert _backups(tmp_path) == []


def test_pdftool_save_as_onto_the_original_asks(tmp_path):
    api, sid, path, original = _open(tmp_path)
    assert api.save_pdf_as(sid, _b64(_pdf(width=300)), path)["code"] == CONFIRM
    assert _read(path) == original


@pytest.mark.parametrize("name", ["neu.belegtool", "neu", ""])
def test_pdftool_save_as_only_writes_pdf_names(tmp_path, name):
    api, sid, _path, _ = _open(tmp_path)
    res = api.save_pdf_as(sid, _b64(_pdf()), str(tmp_path / name) if name else "")
    assert res["ok"] is False and res["error"]


# --- host bridge ---------------------------------------------------------------

def test_host_overwrite_needs_an_opened_original_then_saves(tmp_path):
    import host
    api, sid, path, original = _open(tmp_path)
    h = host.HostApi(api)
    refused = h.overwrite_original(sid, str(tmp_path / "fremd.pdf"))
    assert refused["ok"] is False and not (tmp_path / "fremd.pdf").exists()
    assert h.save_file(sid)["code"] == CONFIRM
    assert h.overwrite_original(sid, path)["ok"] is True
    assert _read(path + ".original.bak") == original


def test_host_overwrite_original_pdf(tmp_path):
    import host
    api, sid, path, original = _open(tmp_path)
    h = host.HostApi(api)
    edited = _pdf(width=300)
    assert h.save_pdf_bytes(sid, _b64(edited))["code"] == CONFIRM
    res = h.overwrite_original_pdf(sid, path, _b64(edited))
    assert res["ok"] and res["local_saved"] == path
    assert _read(path) == edited and _read(path + ".original.bak") == original


def test_host_datev_checkout_detection_is_the_shared_one():
    import host
    assert host._is_datev_checkout_path is save_policy.is_datev_checkout_path
