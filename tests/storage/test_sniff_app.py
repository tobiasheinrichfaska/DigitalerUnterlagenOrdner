# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""The content sniff wired into import, open, repair and the command line."""
import base64
import io
import os
import zipfile
from pathlib import Path

import pikepdf
import pytest

import host
from core.api import CoreApi
from helpers import create_valid_pdf

INPUT = Path(__file__).resolve().parents[1] / "data" / "input"


def _put(tmp_path, name, data):
    path = tmp_path / name
    path.write_bytes(data)
    return str(path)


def _zip():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("beleg.pdf", create_valid_pdf())
    return buf.getvalue()


def _import(tmp_path, name, data):
    api = CoreApi()
    session = api.open()["session"]
    return api, session, api.import_paths(session, [_put(tmp_path, name, data)])


DAMAGED = {
    "polyglot": create_valid_pdf() + _zip(),
    "lead": b"<html>proxy</html>\n" + create_valid_pdf(),
    "cut": create_valid_pdf(pages=2)[:-30],
}


@pytest.mark.parametrize("name", ["x.pdf", "x.belegtool"])
@pytest.mark.parametrize("data", [b"", b"MZ\x90\x00 no pdf", b"just text"], ids=["empty", "exe", "text"])
def test_import_refuses_unusable_files_without_a_repair_offer(tmp_path, name, data):
    _api, _sid, resp = _import(tmp_path, name, data)
    assert resp["ok"] is False and name in resp["error"] and "repair" not in resp


@pytest.mark.parametrize("case", DAMAGED)
def test_import_refuses_damaged_pdfs_and_offers_a_repair(tmp_path, case):
    api, sid, resp = _import(tmp_path, "x.pdf", DAMAGED[case])
    assert resp["ok"] is False and resp["error"]
    assert [r["name"] for r in resp["repair"]] == ["x.pdf"] and resp["repair"][0]["token"]
    both = api.import_paths(sid, [_put(tmp_path, "leer.pdf", b""), str(tmp_path / "x.pdf")])
    assert both["error"].split("; ")[1:] == [both["repair"][0]["reason"]] == [resp["error"]]  # its own sentence only


@pytest.mark.parametrize("case", DAMAGED)
def test_open_refuses_damaged_pdfs_and_offers_a_repair(tmp_path, case):
    api = CoreApi()
    resp = api.open(None, _put(tmp_path, "x.pdf", DAMAGED[case]))
    assert resp["ok"] is False and resp["repair"][0]["name"] == "x.pdf"


@pytest.mark.parametrize("case", DAMAGED)
def test_repair_yields_an_unsaved_copy_and_never_touches_the_original(tmp_path, case):
    api = CoreApi()
    original = _put(tmp_path, "x.pdf", DAMAGED[case])
    token = api.open(None, original)["repair"][0]["token"]
    fixed = api.repair(token)
    assert fixed["ok"], fixed
    resp = api.open(None, fixed["path"])
    assert resp["ok"] and resp["dirty"] is True
    assert resp["warning" if case == "cut" else "notice"]  # a cut-off file may have lost pages
    assert api.document_path(resp["session"]) is None
    assert resp["tree"]["name"] == "x (repariert)" and resp["tree"]["children"]
    refused = api.save(resp["session"], original)
    assert refused["ok"] is False
    assert Path(original).read_bytes() == DAMAGED[case]
    assert api.save(resp["session"], str(tmp_path / "neu.belegtool"))["ok"]


def test_polyglot_repair_drops_the_appended_archive(tmp_path):
    api = CoreApi()
    token = api.open(None, _put(tmp_path, "x.pdf", DAMAGED["polyglot"]))["repair"][0]["token"]
    fixed = Path(api.repair(token)["path"]).read_bytes()
    assert b"PK\x05\x06" not in fixed


def test_failed_repair_is_reported_with_a_reason(tmp_path):
    api = CoreApi()
    token = api.open(None, _put(tmp_path, "x.pdf", b"%PDF-1.7\nnothing here"))["repair"][0]["token"]
    resp = api.repair(token)
    assert resp["ok"] is False and resp["error"].startswith("x.pdf: Reparatur fehlgeschlagen (")
    assert api.repair(token)["ok"] is False  # one-shot


def test_dropped_damaged_file_can_be_repaired_after_the_temp_copy_is_gone(tmp_path):
    api = CoreApi()
    session = api.open()["session"]
    resp = api.import_bytes(session, "x.pdf", base64.b64encode(DAMAGED["lead"]).decode())
    assert api.repair(resp["repair"][0]["token"])["ok"]


@pytest.mark.parametrize("name, data, word", [
    ("archiv.pdf", _zip(), "ZIP"),
    ("beleg.zip", create_valid_pdf(), "PDF"),
    ("beleg.txt", create_valid_pdf(), "PDF"),
    ("beleg.jpg", create_valid_pdf(), "PDF"),
])
def test_content_wins_over_the_extension_and_says_so(tmp_path, name, data, word):
    _api, _sid, resp = _import(tmp_path, name, data)
    assert resp["ok"] is True, resp
    assert name in resp["notice"] and word in resp["notice"]
    assert resp["tree"]["children"]


def test_open_points_an_archive_to_import(tmp_path):
    resp = CoreApi().open(None, _put(tmp_path, "archiv.pdf", _zip()))
    assert resp["ok"] is False and "Importieren" in resp["error"]


def test_structure_in_an_object_stream_survives_a_pdf_import(tmp_path):
    api = CoreApi()
    session = api.open()["session"]
    api.dispatch(session, {"type": "AddFolder", "parent_id": api.doc_state(session)["tree"]["id"],
                           "name": "Ordner A", "index": None, "new_id": None})
    api.import_paths(session, [_put(tmp_path, "in.pdf", create_valid_pdf())])
    target = str(tmp_path / "doc.belegtool")
    assert api.save(session, target)["ok"]
    with pikepdf.open(target) as pdf:
        buf = io.BytesIO()
        pdf.save(buf, object_stream_mode=pikepdf.ObjectStreamMode.generate, compress_streams=True)
    assert b"/JSONStructure" not in buf.getvalue()
    resp = CoreApi().open(None, _put(tmp_path, "rewritten.pdf", buf.getvalue()))
    assert "Ordner A" in [c["name"] for c in resp["tree"]["children"]]


@pytest.mark.parametrize("fixture", sorted(p.name for p in INPUT.glob("*.pdf")) +
                         sorted(p.name for p in INPUT.glob("*.belegtool")))
def test_every_pdf_fixture_still_opens(fixture):
    resp = CoreApi().open(None, str(INPUT / fixture))
    assert resp["ok"], resp


@pytest.mark.parametrize("name, data", [
    ("x.pdf", b"MZ\x90\x00"), ("x.belegtool", b"#!/bin/sh"), ("x.pdf", b"")])
def test_command_line_refuses_executables_and_empty_files_with_the_reason(tmp_path, name, data):
    path = _put(tmp_path, name, data)
    assert host._startup_target_from_argv(["host.py", path]) is None
    hint = host._startup_argv_hint(["host.py", path])
    assert name in hint and ("abgelehnt" in hint or "leer" in hint)


@pytest.mark.parametrize("case", DAMAGED)
def test_command_line_sends_damaged_files_to_the_organizer_for_the_repair_offer(tmp_path, case):
    path = _put(tmp_path, "x.pdf", DAMAGED[case])
    assert host._startup_target_from_argv(["host.py", path]) == {"path": path, "kind": "belegtool"}


class _Win:
    uid = "w"


def test_host_repair_reuses_a_pristine_window(tmp_path, monkeypatch):
    core = CoreApi()
    api = host.HostApi(core)
    session = core.open()["session"]
    token = core.open(None, _put(tmp_path, "x.pdf", DAMAGED["lead"]))["repair"][0]["token"]
    monkeypatch.setattr(host, "_open_window", lambda *a, **k: pytest.fail("new window"))
    resp = api.repair_file(token, session)
    assert resp["ok"] and resp["session"] == session and resp["dirty"]


def test_host_repair_opens_a_new_window_when_the_document_has_content(tmp_path, monkeypatch):
    core = CoreApi()
    api = host.HostApi(core)
    session = core.open()["session"]
    core.import_paths(session, [_put(tmp_path, "a.pdf", create_valid_pdf())])
    token = core.open(None, _put(tmp_path, "x.pdf", DAMAGED["lead"]))["repair"][0]["token"]
    opened = []
    monkeypatch.setattr(host, "_open_window",
                        lambda c, startup_path=None, **k: opened.append(startup_path) or {"ok": True})
    assert api.repair_file(token, session) == {"ok": True, "new_window": True}
    assert os.path.basename(opened[0]).startswith("x (repariert)")
