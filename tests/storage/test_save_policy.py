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
from helpers import create_valid_pdf
from pdf_support import blank_pages, repaired_copy, write_file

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


@pytest.mark.parametrize("link", [os.link, os.symlink], ids=["hard link", "symlink"])
def test_the_original_under_another_name_still_asks(tmp_path, link):
    api, sid, path, original = _open(tmp_path)
    other = str(tmp_path / "anderer name.pdf")
    try:
        link(path, other)
    except OSError:
        pytest.skip("this account may not create such a link")
    assert api.save(sid, other)["code"] == CONFIRM
    assert _read(path) == original


def test_nothing_unconfirmed_gets_past_the_last_check(tmp_path):
    path = _write(tmp_path / "scan.pdf", _pdf())
    guard = save_policy.OverwriteGuard()
    guard.register("s", path)
    with pytest.raises(PermissionError):
        guard.secure("s", path)
    assert _backups(tmp_path) == []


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


# --- audit 2026-12-13
def _open_original(tmp_path, name="scan.pdf", data=None):
    original = data or blank_pages()
    path = write_file(tmp_path / name, original)
    api = CoreApi()
    res = api.open(None, path)
    assert res["ok"], res
    return api, res["session"], path, original


# --- 2: export targets follow the same overwrite rules --------------------------
def test_export_onto_the_opened_original_asks_and_writes_nothing(tmp_path):
    api, sid, path, original = _open_original(tmp_path)
    res = api.export(sid, path)
    assert res["ok"] is False and res["code"] == CONFIRM and res["path"] == path
    assert _read(path) == original


def test_confirmed_export_onto_the_original_takes_the_backup_first(tmp_path):
    api, sid, path, original = _open_original(tmp_path)
    api.confirm_overwrite(sid, path)
    assert api.export(sid, path)["ok"] is True
    assert _read(path + ".original.bak") == original


def test_export_writes_nothing_when_the_backup_fails(tmp_path, monkeypatch):
    api, sid, path, original = _open_original(tmp_path)
    api.confirm_overwrite(sid, path)

    def boom(_path):
        raise OSError("Zugriff verweigert")

    monkeypatch.setattr(save_policy, "create_backup", boom)
    res = api.export(sid, path)
    assert res["ok"] is False and "Sicherungskopie" in res["error"]
    assert _read(path) == original


def test_split_part_onto_an_opened_original_asks_too(tmp_path):
    original = blank_pages(3)
    api, sid, path, _ = _open_original(tmp_path, "scan_Teil_2.pdf", original)
    options = {"split_pages": 1, "split_level": "page", "overwrite": True}
    res = api.export(sid, str(tmp_path / "scan.pdf"), None, options)
    assert res["ok"] is False and res["code"] == CONFIRM and res["path"] == path
    assert _read(path) == original and not (tmp_path / "scan_Teil_1.pdf").exists()


def test_export_never_overwrites_the_damaged_original(tmp_path):
    api, sid, path, damaged = repaired_copy(tmp_path)
    res = api.export(sid, path)
    assert res["ok"] is False and "beschädigte Originaldatei" in res["error"]
    assert _read(path) == damaged


def test_export_to_another_name_needs_no_question(tmp_path):
    api, sid, _path, _ = _open_original(tmp_path)
    assert api.export(sid, str(tmp_path / "export.pdf"))["ok"] is True


class _Window:
    def __init__(self, path, answer):
        self.path, self.answer, self.asked = path, answer, []

    def create_file_dialog(self, *_a, **_k):
        return (self.path,)

    def create_confirmation_dialog(self, title, message):
        self.asked.append((title, message))
        return self.answer


@pytest.mark.parametrize("answer", [True, False])
def test_export_dialog_asks_before_replacing_the_original(tmp_path, monkeypatch, answer):
    import host
    api, sid, path, original = _open_original(tmp_path)
    window = _Window(path, answer)
    h = host.HostApi(api)
    monkeypatch.setattr(h, "_win", lambda: window)
    res = h.export_dialog(sid)
    assert len(window.asked) == 1 and "scan.pdf.original.bak" in window.asked[0][1]
    if answer:
        assert res["ok"] and _read(path + ".original.bak") == original
    else:
        assert res == {"ok": False, "error": "cancelled"} and _read(path) == original


def test_export_dialog_promises_no_backup_after_it_was_skipped(tmp_path, monkeypatch):
    """Audit round 22: after a redaction the user may skip the backup; the question must say so."""
    import host
    api, sid, path, _original = _open_original(tmp_path)
    api._overwrite.mark_redacted(sid)
    assert api.forgo_original_backup(sid, True)["ok"]
    window = _Window(path, True)
    h = host.HostApi(api)
    monkeypatch.setattr(h, "_win", lambda: window)
    assert h.export_dialog(sid)["ok"]
    assert "Es wird keine Sicherungskopie angelegt." in window.asked[0][1]
    assert not os.path.exists(path + ".original.bak")


# --- 3: reopening forgets consent and backup ------------------------------------
def test_reopening_a_file_asks_again_and_backs_up_again(tmp_path):
    api, sid, path, original = _open_original(tmp_path)
    api.confirm_overwrite(sid, path)
    assert api.save(sid, path)["ok"]
    new_scan = blank_pages(2)
    write_file(path, new_scan)
    api.open(sid, path)
    assert api.save(sid, path)["code"] == CONFIRM
    api.confirm_overwrite(sid, path)
    assert api.save(sid, path)["ok"]
    assert _read(path + ".original.bak") == original
    assert _read(path + ".original-2.bak") == new_scan


def test_opening_another_file_drops_the_old_consent(tmp_path):
    api, sid, path, _ = _open_original(tmp_path)
    api.confirm_overwrite(sid, path)
    api.open(sid, write_file(tmp_path / "zwei.pdf", blank_pages()))
    assert api.confirm_overwrite(sid, path) is False


def test_failed_open_keeps_the_protection_of_the_current_file(tmp_path, monkeypatch):
    api, sid, path, _ = _open_original(tmp_path)
    other = write_file(tmp_path / "zwei.pdf", blank_pages())

    def boom(_sid):
        raise RuntimeError("boom")

    monkeypatch.setattr(api, "_doc_response_locked", boom)
    assert api.open(sid, other)["ok"] is False
    monkeypatch.undo()
    assert api.save(sid, path)["code"] == CONFIRM


# --- 4: a backup that was not made does not count --------------------------------
def test_file_missing_for_a_moment_is_still_backed_up_later(tmp_path):
    path = write_file(tmp_path / "net.pdf", b"original")
    guard = save_policy.OverwriteGuard()
    guard.register("s", path)
    guard.confirm("s", path)
    os.rename(path, path + ".away")
    guard.secure("s", path)  # provably not there: writing loses nothing
    os.rename(path + ".away", path)
    guard.secure("s", path)
    assert _read(path + ".original.bak") == b"original"


def test_unreachable_folder_blocks_the_write(tmp_path):
    folder = tmp_path / "share"
    folder.mkdir()
    path = write_file(folder / "net.pdf", b"original")
    guard = save_policy.OverwriteGuard()
    guard.register("s", path)
    guard.confirm("s", path)
    os.rename(folder, tmp_path / "offline")
    with pytest.raises(OSError, match="nicht erreichbar"):
        guard.secure("s", path)


def test_file_that_is_listed_but_reported_missing_blocks_the_write(tmp_path, monkeypatch):
    path = write_file(tmp_path / "net.pdf", b"original")
    guard = save_policy.OverwriteGuard()
    guard.register("s", path)
    guard.confirm("s", path)
    monkeypatch.setattr(save_policy, "create_backup", lambda _p: None)
    with pytest.raises(OSError, match="nicht erreichbar"):
        guard.secure("s", path)


# --- 7: PDF-Tool "Speichern unter" -----------------------------------------------
def test_pdftool_save_as_never_overwrites_the_damaged_original(tmp_path):
    api, sid, path, damaged = repaired_copy(tmp_path)
    res = api.save_pdf_as(sid, _b64(blank_pages()), path)
    assert res["ok"] is False and "beschädigte Originaldatei" in res["error"]
    assert _read(path) == damaged


# --- audit round 42
def _sample_file(path):
    path.write_bytes(create_valid_pdf())
    return str(path)


def _document(tmp_path, name="Mappe.belegtool"):
    """A saved document: folder "Bank" with one sheet, one sheet beside it."""
    api = CoreApi()
    sid = api.open()["session"]
    tree = api.import_paths(sid, [_sample_file(tmp_path / "eins.pdf"), _sample_file(tmp_path / "zwei.pdf")])["tree"]
    api.dispatch(sid, {"type": "GroupIntoFolder", "node_ids": [tree["children"][0]["id"]],
                       "parent_id": tree["id"], "name": "Bank"})
    path = str(tmp_path / name)
    assert api.save(sid, path)["ok"]
    return api, sid, path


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
