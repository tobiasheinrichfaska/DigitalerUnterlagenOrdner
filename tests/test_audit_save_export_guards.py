# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit 2026-12-13: guards around saving, exporting and importing that had gaps."""
import base64
import email.message
import io
import os
import tarfile
import zipfile

import pikepdf
import pytest

from core import save_policy, sniff
from core.api import CoreApi
from core.commands import Rename, SetDatev
from core.model import Document
from core.session import DocumentSession

CONFIRM = "confirm_overwrite"
PROV = {"doc_guid": "g", "file_id": 1}


def _pdf(pages=1, width=200, **save):
    pdf = pikepdf.new()
    for _ in range(pages):
        pdf.add_blank_page(page_size=(width, 200))
    out = io.BytesIO()
    pdf.save(out, **save)
    return out.getvalue()


def _write(path, data):
    with open(path, "wb") as f:
        f.write(data)
    return str(path)


def _read(path):
    with open(path, "rb") as f:
        return f.read()


def _b64(data):
    return base64.b64encode(data).decode("ascii")


def _open(tmp_path, name="scan.pdf", data=None):
    original = data or _pdf()
    path = _write(tmp_path / name, original)
    api = CoreApi()
    res = api.open(None, path)
    assert res["ok"], res
    return api, res["session"], path, original


def _repaired(tmp_path, name="dmg.pdf"):
    """A repaired copy of a damaged file: ``(api, session, damaged path, damaged bytes)``."""
    damaged = b"junk-lead\n" + _pdf()
    path = _write(tmp_path / name, damaged)
    api = CoreApi()
    refused = api.open(None, path)
    copy = api.repair(refused["repair"][0]["token"])["path"]
    return api, api.open(None, copy)["session"], path, damaged


def _linked_belegtool(tmp_path, api, sid):
    path = str(tmp_path / "rettung.belegtool")
    assert api.save(sid, path)["ok"]
    api._datev_set_provenance(sid, dict(PROV))
    return path


# --- 1: silent facts on a repaired copy (no saved snapshot yet) ----------------

@pytest.mark.parametrize("command", ["datev", "rename"])
def test_silent_command_works_while_nothing_was_saved_yet(command):
    session = DocumentSession(Document.empty("Dokument 1"))
    session.mark_unsaved()
    cmd = SetDatev(dict(PROV)) if command == "datev" else Rename(session.document.root.id, "Neu")
    session.apply_silent(cmd)
    assert session.dirty


def test_provenance_can_be_set_on_a_repaired_copy(tmp_path):
    api, sid, _path, _ = _repaired(tmp_path)
    api._datev_set_provenance(sid, dict(PROV))
    assert api._datev_provenance(sid) == PROV


def test_saving_a_repaired_datev_linked_copy(tmp_path):
    api, sid, _path, _ = _repaired(tmp_path)
    api._datev_set_provenance(sid, dict(PROV))
    res = api.save(sid, str(tmp_path / "rettung.belegtool"))
    assert res["ok"] is True


# --- 2: export targets follow the same overwrite rules --------------------------

def test_export_onto_the_opened_original_asks_and_writes_nothing(tmp_path):
    api, sid, path, original = _open(tmp_path)
    res = api.export(sid, path)
    assert res["ok"] is False and res["code"] == CONFIRM and res["path"] == path
    assert _read(path) == original


def test_confirmed_export_onto_the_original_takes_the_backup_first(tmp_path):
    api, sid, path, original = _open(tmp_path)
    api.confirm_overwrite(sid, path)
    assert api.export(sid, path)["ok"] is True
    assert _read(path + ".original.bak") == original


def test_export_writes_nothing_when_the_backup_fails(tmp_path, monkeypatch):
    api, sid, path, original = _open(tmp_path)
    api.confirm_overwrite(sid, path)

    def boom(_path):
        raise OSError("Zugriff verweigert")

    monkeypatch.setattr(save_policy, "create_backup", boom)
    res = api.export(sid, path)
    assert res["ok"] is False and "Sicherungskopie" in res["error"]
    assert _read(path) == original


def test_split_part_onto_an_opened_original_asks_too(tmp_path):
    original = _pdf(3)
    api, sid, path, _ = _open(tmp_path, "scan_Teil_2.pdf", original)
    options = {"split_pages": 1, "split_level": "page", "overwrite": True}
    res = api.export(sid, str(tmp_path / "scan.pdf"), None, options)
    assert res["ok"] is False and res["code"] == CONFIRM and res["path"] == path
    assert _read(path) == original and not (tmp_path / "scan_Teil_1.pdf").exists()


def test_export_never_overwrites_the_damaged_original(tmp_path):
    api, sid, path, damaged = _repaired(tmp_path)
    res = api.export(sid, path)
    assert res["ok"] is False and "beschädigte Originaldatei" in res["error"]
    assert _read(path) == damaged


def test_export_to_another_name_needs_no_question(tmp_path):
    api, sid, _path, _ = _open(tmp_path)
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
    api, sid, path, original = _open(tmp_path)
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
    api, sid, path, _original = _open(tmp_path)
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
    api, sid, path, original = _open(tmp_path)
    api.confirm_overwrite(sid, path)
    assert api.save(sid, path)["ok"]
    new_scan = _pdf(2)
    _write(path, new_scan)
    api.open(sid, path)
    assert api.save(sid, path)["code"] == CONFIRM
    api.confirm_overwrite(sid, path)
    assert api.save(sid, path)["ok"]
    assert _read(path + ".original.bak") == original
    assert _read(path + ".original-2.bak") == new_scan


def test_opening_another_file_drops_the_old_consent(tmp_path):
    api, sid, path, _ = _open(tmp_path)
    api.confirm_overwrite(sid, path)
    api.open(sid, _write(tmp_path / "zwei.pdf", _pdf()))
    assert api.confirm_overwrite(sid, path) is False


def test_failed_open_keeps_the_protection_of_the_current_file(tmp_path, monkeypatch):
    api, sid, path, _ = _open(tmp_path)
    other = _write(tmp_path / "zwei.pdf", _pdf())

    def boom(_sid):
        raise RuntimeError("boom")

    monkeypatch.setattr(api, "_doc_response_locked", boom)
    assert api.open(sid, other)["ok"] is False
    monkeypatch.undo()
    assert api.save(sid, path)["code"] == CONFIRM


# --- 4: a backup that was not made does not count --------------------------------

def test_file_missing_for_a_moment_is_still_backed_up_later(tmp_path):
    path = _write(tmp_path / "net.pdf", b"original")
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
    path = _write(folder / "net.pdf", b"original")
    guard = save_policy.OverwriteGuard()
    guard.register("s", path)
    guard.confirm("s", path)
    os.rename(folder, tmp_path / "offline")
    with pytest.raises(OSError, match="nicht erreichbar"):
        guard.secure("s", path)


def test_file_that_is_listed_but_reported_missing_blocks_the_write(tmp_path, monkeypatch):
    path = _write(tmp_path / "net.pdf", b"original")
    guard = save_policy.OverwriteGuard()
    guard.register("s", path)
    guard.confirm("s", path)
    monkeypatch.setattr(save_policy, "create_backup", lambda _p: None)
    with pytest.raises(OSError, match="nicht erreichbar"):
        guard.secure("s", path)


# --- 5: PDFs inside containers go through the content check ----------------------

def _zip_of(name, data):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(name, data)
    return "c.zip", out.getvalue()


def _tar_of(name, data):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as t:
        info = tarfile.TarInfo(name)
        info.size = len(data)
        t.addfile(info, io.BytesIO(data))
    return "c.tar", out.getvalue()


def _eml_of(name, data):
    mail = email.message.EmailMessage()
    mail["From"] = "a@example.org"
    mail["Subject"] = "Beleg"
    mail.set_content("siehe Anhang")
    mail.add_attachment(data, maintype="application", subtype="pdf", filename=name)
    return "c.eml", bytes(mail)


def _damaged():
    good = _pdf()
    return {
        "polyglot": (good + _zip_of("a.txt", b"x" * 50)[1], "zugleich PDF und ZIP"),
        "truncated": (good[:good.rfind(b"%%EOF")], "unvollständig"),
        "prefixed": (b"\x1b%-12345X@PJL ENTER LANGUAGE=PDF\r\n" + good, "vor dem PDF-Anfang"),
    }


def _import_names(tmp_path, container, member, data):
    name, blob = container(member, data)
    api = CoreApi()
    sid = api.open(None, None)["session"]
    res = api.import_paths(sid, [_write(tmp_path / name, blob)])
    assert res["ok"], res
    nodes = list(api._sessions[sid].document.root.iter())
    return nodes


@pytest.mark.parametrize("container", [_zip_of, _tar_of, _eml_of])
@pytest.mark.parametrize("case", ["polyglot", "truncated", "prefixed"])
def test_damaged_pdf_in_a_container_is_refused_with_the_reason(tmp_path, container, case):
    data, reason = _damaged()[case]
    nodes = _import_names(tmp_path, container, "beleg.pdf", data)
    assert any("beleg.pdf – nicht importierbar" in n.name and reason in n.name for n in nodes)
    assert not any(not n.is_folder and n.name.startswith("beleg") for n in nodes)


def _common_pdfs():
    base = _pdf()
    attached = pikepdf.open(io.BytesIO(base))
    attached.attachments["daten.zip"] = _zip_of("a.txt", b"y" * 50)[1]
    out = io.BytesIO()
    attached.save(out)
    return {
        "plain": base,
        "linearised": _pdf(linearize=True),
        "object_streams": _pdf(object_stream_mode=pikepdf.ObjectStreamMode.generate),
        "junk_after_eof": base + b"\r\n" + b"\0" * 2000,
        "bom": b"\xef\xbb\xbf\r\n" + base,
        "zip_attachment": out.getvalue(),
    }


@pytest.mark.parametrize("case", sorted(_common_pdfs()))
def test_common_real_pdfs_in_a_container_are_imported(tmp_path, case):
    nodes = _import_names(tmp_path, _zip_of, "beleg.pdf", _common_pdfs()[case])
    assert any(not n.is_folder and n.name.startswith("beleg") for n in nodes), [n.name for n in nodes]


# --- 6: .dbeleg is a PDF and is checked like one --------------------------------

def _import_one(tmp_path, name, data):
    api = CoreApi()
    sid = api.open(None, None)["session"]
    return api.import_paths(sid, [_write(tmp_path / name, data)])


def test_damaged_dbeleg_is_refused_with_a_repair_offer(tmp_path):
    res = _import_one(tmp_path, "a.dbeleg", _damaged()["polyglot"][0])
    assert res["ok"] is False and "zugleich PDF und ZIP" in res["error"] and res["repair"]


def test_healthy_dbeleg_still_imports_without_a_notice(tmp_path):
    res = _import_one(tmp_path, "a.dbeleg", _pdf())
    assert res["ok"] is True and "notice" not in res and "warning" not in res


# --- 7: PDF-Tool "Speichern unter" -----------------------------------------------

def test_pdftool_save_as_never_overwrites_the_damaged_original(tmp_path):
    api, sid, path, damaged = _repaired(tmp_path)
    res = api.save_pdf_as(sid, _b64(_pdf()), path)
    assert res["ok"] is False and "beschädigte Originaldatei" in res["error"]
    assert _read(path) == damaged


# --- 8: HTTP headers in front of a PDF are not a mail ----------------------------

@pytest.mark.parametrize("ext", [".pdf", ""])
def test_pdf_behind_http_headers_is_a_damaged_pdf(ext):
    data = b"Content-Type: application/pdf\r\nDate: Sun, 13 Dec 2026 10:00:00 GMT\r\n\r\n" + _pdf()
    found = sniff.sniff_bytes(data, ext)
    assert found.kind == sniff.PDF and found.defects == (sniff.PREFIX,)


def test_a_real_mail_named_pdf_is_still_a_mail():
    name, blob = _eml_of("beleg.pdf", _pdf())
    assert sniff.sniff_bytes(blob, ".pdf").kind == sniff.MAIL
