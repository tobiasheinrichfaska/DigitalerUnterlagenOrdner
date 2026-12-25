# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit round 2 (2026-12-18), API side: F3 leftovers of an in-place redaction of a plain PDF
(the backup the next save creates), F4 the epoch is taken before the work starts, F5 the bridge
surface (no `markers`, a server-issued confirmation token instead of a caller-supplied bool)."""

import hashlib
import inspect
import io
import os
import threading

import pikepdf
import pytest
from pikepdf import Dictionary, Name

from core.api import CoreApi

SECRET = "TOPSECRET-XYZ-991"
BOX = [[0, 0.05, 0.05, 0.95, 0.2]]


def _one_page_pdf(path, extra=b""):
    pdf = pikepdf.Pdf.new()
    pdf.add_blank_page(page_size=(612, 792))
    pg = pdf.pages[0]
    font = pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))
    pg.obj.Resources = Dictionary(Font=Dictionary(F1=font))
    pg.obj.Contents = pdf.make_stream(f"BT /F1 24 Tf 72 700 Td ({SECRET}) Tj ET".encode() + extra)
    pdf.save(str(path))


def _open(path):
    api = CoreApi()
    r = api.open(path=str(path))
    tree = r["tree"]
    nid = tree["children"][0]["id"] if tree.get("children") else tree["id"]
    return api, r["session"], nid


def _redact(api, sid, nid, regions=BOX, **kw):
    first = api.redact(sid, nid, regions, mode="replace", **kw)
    assert first["ok"] is False and first["code"] == "needs_confirmation" and first["confirmation"]
    return api.redact(sid, nid, regions, mode="replace", confirmation=first["confirmation"], **kw)


def _leftovers(folder):
    out = []
    for f in sorted(os.listdir(folder)):
        if SECRET.encode() in open(os.path.join(folder, f), "rb").read():
            out.append(f)
            continue
        try:
            with pikepdf.open(os.path.join(folder, f)) as p:
                if any(isinstance(o, pikepdf.Stream) and SECRET.encode() in o.read_bytes() for o in p.objects):
                    out.append(f)
        except Exception:
            pass
    return out


# --- F3 -------------------------------------------------------------------------------------

def test_redact_result_announces_the_backup_the_next_save_will_create(tmp_path):
    path = tmp_path / "doc.pdf"
    _one_page_pdf(path)
    api, sid, nid = _open(path)
    r = _redact(api, sid, nid)
    assert r["ok"], r
    w = {x["code"]: x for x in r["warnings"]}
    assert "backup_on_save" in w, [x["code"] for x in r["warnings"]]
    assert w["backup_on_save"]["details"] == ["doc.pdf.original.bak"]
    assert "ungeschwärzt" in w["backup_on_save"]["text"]


def test_default_save_after_redaction_leaves_the_unredacted_backup_as_announced(tmp_path):
    path = tmp_path / "doc.pdf"
    _one_page_pdf(path)
    api, sid, nid = _open(path)
    assert _redact(api, sid, nid)["ok"]
    assert api.confirm_overwrite(sid, str(path))
    assert api.save(sid, str(path))["ok"]
    assert _leftovers(tmp_path) == ["doc.pdf.original.bak"]  # exactly what the warning said


def test_forgoing_the_backup_after_confirmation_leaves_no_unredacted_copy(tmp_path):
    path = tmp_path / "doc.pdf"
    _one_page_pdf(path)
    api, sid, nid = _open(path)
    assert _redact(api, sid, nid)["ok"]
    assert api.forgo_original_backup(sid)["ok"] is False  # needs explicit confirmation
    r = api.forgo_original_backup(sid, confirmed=True)
    assert r["ok"] is True
    ask = api.save(sid, str(path))
    assert ask["code"] == "confirm_overwrite" and ask["backup"] is None  # audit 22: promised a backup nobody makes
    assert api.confirm_overwrite(sid, str(path))
    assert api.save(sid, str(path))["ok"]
    assert _leftovers(tmp_path) == []
    assert not any(n.endswith(".bak") for n in os.listdir(tmp_path))


def test_forgoing_the_backup_is_refused_without_a_redaction_in_this_session(tmp_path):
    path = tmp_path / "doc.pdf"
    _one_page_pdf(path)
    api, sid, nid = _open(path)
    assert api.forgo_original_backup(sid, confirmed=True)["ok"] is False
    assert api.confirm_overwrite(sid, str(path))
    assert api.save(sid, str(path))["ok"]
    assert os.path.exists(str(path) + ".original.bak")  # the normal rule is untouched


def test_forgo_does_not_bleed_into_another_session(tmp_path):
    path = tmp_path / "doc.pdf"
    _one_page_pdf(path)
    api, sid, nid = _open(path)
    assert _redact(api, sid, nid)["ok"]
    assert api.forgo_original_backup(sid, confirmed=True)["ok"]
    sid2 = api.open(path=str(path))["session"]  # reopened: consent + decision are forgotten
    assert api.confirm_overwrite(sid2, str(path))
    assert api.save(sid2, str(path))["ok"]
    assert os.path.exists(str(path) + ".original.bak")


# --- F4 -------------------------------------------------------------------------------------

def test_epoch_is_taken_before_the_work_starts_not_after(tmp_path):
    path = tmp_path / "doc.pdf"
    _one_page_pdf(path, b" 0 0 m 600 700 l S" * 50)
    api, sid, nid = _open(path)
    node = api._sessions[sid].document.find(nid)
    old = node.original_data
    gate, entered = threading.Event(), threading.Event()
    orig = api._cancel_token

    def slow_token(n):
        entered.set()
        gate.wait(20)
        return orig(n)

    api._cancel_token = slow_token
    t = threading.Thread(target=lambda: api.compress_options(sid, nid, 150))
    t.start()
    assert entered.wait(15)
    assert _redact(api, sid, nid)["ok"]
    api._cancel_token = orig
    gate.set()
    t.join(60)
    dg = hashlib.sha1(old).digest()
    e = api._engine
    assert not any(k[0] == dg for k in list(e._mcache) + list(e._persisted)), "old source memoised after the purge"


# --- F5 -------------------------------------------------------------------------------------

def test_bridge_surface_has_no_markers_and_no_caller_supplied_consent_bool():
    for name, m in inspect.getmembers(CoreApi, inspect.isfunction):
        if name.startswith("_"):
            continue
        params = inspect.signature(m).parameters
        assert "markers" not in params, f"{name} exposes markers on the bridge"
    params = inspect.signature(CoreApi.redact).parameters
    assert "confirmed" not in params and "confirmation" in params


def test_confirmation_token_is_bound_to_the_exact_operation_and_single_use(tmp_path):
    path = tmp_path / "doc.pdf"
    _one_page_pdf(path)
    api, sid, nid = _open(path)
    before = api._sessions[sid].document.find(nid).original_data
    first = api.redact(sid, nid, BOX, mode="replace")
    tok = first["confirmation"]
    other = [[0, 0.3, 0.3, 0.9, 0.9]]
    for bad in (None, "", "nope", 1, True, ["x"], tok + "x"):
        r = api.redact(sid, nid, BOX, mode="replace", confirmation=bad)
        assert r["ok"] is False and r["code"] == "needs_confirmation"
    r = api.redact(sid, nid, other, mode="replace", confirmation=tok)  # other regions
    assert r["ok"] is False and r["code"] == "needs_confirmation"
    assert api._sessions[sid].document.find(nid).original_data is before
    tok = api.redact(sid, nid, BOX, mode="replace")["confirmation"]
    assert api.redact(sid, nid, BOX, mode="replace", confirmation=tok)["ok"]
    again = api.redact(sid, nid, BOX, mode="replace", confirmation=tok)  # replay
    assert again["ok"] is False and again["code"] == "needs_confirmation"


def test_copy_mode_needs_no_token(tmp_path):
    path = tmp_path / "doc.pdf"
    _one_page_pdf(path)
    api, sid, nid = _open(path)
    r = api.redact(sid, nid, BOX, mode="copy")
    assert r["ok"] is True and r["mode"] == "copy"
