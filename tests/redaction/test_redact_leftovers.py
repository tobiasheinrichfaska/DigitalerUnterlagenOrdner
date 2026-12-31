# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Unredacted copies outside the document: the backup the next save creates (bound and unbound PDFs) and
``forgo_original_backup``, other windows, temporary view files, the compressed source."""
import os

import pikepdf

from core.api import CoreApi
from core.redaction import redaction_warnings
from redact_api_support import one_page_pdf, open_path, redact_confirmed, SECRET
from redact_support import M, make_marker_pdf, rd, TEXT_BOX


# --- audit round 2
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
    one_page_pdf(path)
    api, sid, nid = open_path(path)
    r = redact_confirmed(api, sid, nid)
    assert r["ok"], r
    w = {x["code"]: x for x in r["warnings"]}
    assert "backup_on_save" in w, [x["code"] for x in r["warnings"]]
    assert w["backup_on_save"]["details"] == ["doc.pdf.original.bak"]
    assert "ungeschwärzt" in w["backup_on_save"]["text"]


def test_default_save_after_redaction_leaves_the_unredacted_backup_as_announced(tmp_path):
    path = tmp_path / "doc.pdf"
    one_page_pdf(path)
    api, sid, nid = open_path(path)
    assert redact_confirmed(api, sid, nid)["ok"]
    assert api.confirm_overwrite(sid, str(path))
    assert api.save(sid, str(path))["ok"]
    assert _leftovers(tmp_path) == ["doc.pdf.original.bak"]  # exactly what the warning said


def test_forgoing_the_backup_after_confirmation_leaves_no_unredacted_copy(tmp_path):
    path = tmp_path / "doc.pdf"
    one_page_pdf(path)
    api, sid, nid = open_path(path)
    assert redact_confirmed(api, sid, nid)["ok"]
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
    one_page_pdf(path)
    api, sid, nid = open_path(path)
    assert api.forgo_original_backup(sid, confirmed=True)["ok"] is False
    assert api.confirm_overwrite(sid, str(path))
    assert api.save(sid, str(path))["ok"]
    assert os.path.exists(str(path) + ".original.bak")  # the normal rule is untouched


def test_forgo_does_not_bleed_into_another_session(tmp_path):
    path = tmp_path / "doc.pdf"
    one_page_pdf(path)
    api, sid, nid = open_path(path)
    assert redact_confirmed(api, sid, nid)["ok"]
    assert api.forgo_original_backup(sid, confirmed=True)["ok"]
    sid2 = api.open(path=str(path))["session"]  # reopened: consent + decision are forgotten
    assert api.confirm_overwrite(sid2, str(path))
    assert api.save(sid2, str(path))["ok"]
    assert os.path.exists(str(path) + ".original.bak")


# --- audit round 4
# --- F4: warning text ------------------------------------------------------------------------------
def test_other_window_warning_mentions_the_temporary_copy_of_partial_views():
    (w,) = [x for x in redaction_warnings({"other_windows": 1}) if x["code"] == "other_window"]
    assert "Teilansichten" in w["text"] and "temporären Ordner" in w["text"]


# --- audit round 6
TEXT_REGIONS = [[0, *TEXT_BOX]]
SECRET_BYTES = M["text"].encode()


def _setup(tmp_path):
    p = tmp_path / "orig.pdf"
    p.write_bytes(make_marker_pdf())
    api = CoreApi()
    sid = api.open(path=str(p))["session"]
    assert api._paths.get(sid) is None  # the premise: a multi-page PDF opens unbound
    nid = [n.id for n in api._sessions[sid].document.root.iter() if not n.is_folder][0]
    return api, sid, nid, p


def _baks(tmp_path):
    return sorted(n for n in os.listdir(tmp_path) if n.endswith(".bak"))


def test_unbound_multipage_pdf_announces_the_backup_with_its_path(tmp_path):
    api, sid, nid, p = _setup(tmp_path)
    r = rd(api, sid, nid, TEXT_REGIONS, confirmed=True)
    assert r["ok"], r
    w = {x["code"]: x for x in r["warnings"]}
    assert "backup_on_save" in w, list(w)
    assert w["backup_on_save"]["details"] == [str(p) + ".original.bak"]
    assert "saved_file" in w  # the opened file on disk still holds the unredacted version


def test_unbound_default_save_over_the_original_keeps_the_backup_as_announced(tmp_path):
    api, sid, nid, p = _setup(tmp_path)
    assert rd(api, sid, nid, TEXT_REGIONS, confirmed=True)["ok"]
    assert api.confirm_overwrite(sid, str(p))
    assert api.save(sid, str(p))["ok"]
    assert _baks(tmp_path) == ["orig.pdf.original.bak"]


def test_unbound_forgo_leaves_no_unredacted_backup(tmp_path):
    api, sid, nid, p = _setup(tmp_path)
    assert api.forgo_original_backup(sid, confirmed=True)["ok"] is False  # nothing redacted yet
    assert rd(api, sid, nid, TEXT_REGIONS, confirmed=True)["ok"]
    assert api.forgo_original_backup(sid)["ok"] is False  # needs the explicit confirmation
    assert api.forgo_original_backup(sid, confirmed=True)["ok"] is True
    assert api.confirm_overwrite(sid, str(p))
    assert api.save(sid, str(p))["ok"]
    assert _baks(tmp_path) == []
    assert SECRET_BYTES not in p.read_bytes()


def test_unbound_forgo_does_not_bleed_into_a_reopened_session(tmp_path):
    api, sid, nid, p = _setup(tmp_path)
    assert rd(api, sid, nid, TEXT_REGIONS, confirmed=True)["ok"]
    assert api.forgo_original_backup(sid, confirmed=True)["ok"]
    sid2 = api.open(path=str(p))["session"]
    assert api.confirm_overwrite(sid2, str(p))
    assert api.save(sid2, str(p))["ok"]
    assert _baks(tmp_path) == ["orig.pdf.original.bak"]


# --- F5 -----------------------------------------------------------------------------------------
def test_same_multipage_file_in_two_windows_is_announced(tmp_path):
    api, sid, nid, p = _setup(tmp_path)
    api.open(path=str(p))  # a second, separate window (new session id, new node ids)
    r = rd(api, sid, nid, TEXT_REGIONS, confirmed=True)
    assert r["ok"], r
    assert "other_window" in {x["code"] for x in r["warnings"]}


# --- F4 -----------------------------------------------------------------------------------------
def _view(api, sid):
    ids = [n.id for n in api._sessions[sid].document.root.iter()]
    return api.materialize_subset(sid, ids, name="Ansicht")


def test_redaction_in_a_view_window_deletes_its_unredacted_temp_file(tmp_path):
    api, sid, nid, p = _setup(tmp_path)
    m = _view(api, sid)
    assert m["ok"] and SECRET_BYTES in _scan(m["path"])
    v = api.open(path=m["path"])["session"]
    vn = [n.id for n in api._sessions[v].document.root.iter() if not n.is_folder][0]
    api.close_session(sid)  # the source window is gone: no other_window warning will tell the user
    assert rd(api, v, vn, TEXT_REGIONS, confirmed=True)["ok"]
    left = [os.path.join(os.path.dirname(m["path"]), f) for f in os.listdir(os.path.dirname(m["path"]))]
    assert all(SECRET_BYTES not in _scan(f) for f in left), left
    api.close_session(v)
    assert not os.path.exists(os.path.dirname(m["path"]))


def test_a_view_that_is_not_open_yet_is_announced_by_the_source_redaction(tmp_path):
    api, sid, nid, p = _setup(tmp_path)
    m = _view(api, sid)
    r = rd(api, sid, nid, TEXT_REGIONS, confirmed=True)
    assert r["ok"]
    assert "other_window" in {x["code"] for x in r["warnings"]}
    api.close_session(sid)


def _scan(path):
    import io
    import pikepdf
    from redact_support import _decompressed_blobs
    data = open(path, "rb").read()
    if data[:4] == b"%PDF":
        return b"\n".join(_decompressed_blobs(data))
    import zipfile
    out = [data]
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for n in z.namelist():
                b = z.read(n)
                out.append(b)
                if b[:4] == b"%PDF":
                    out.extend(_decompressed_blobs(b))
    except zipfile.BadZipFile:
        pass
    return b"\n".join(out)


def test_redacting_a_compressed_version_warns_that_the_uncompressed_quality_is_gone(tmp_path):
    from pathlib import Path
    sample = Path(__file__).resolve().parents[2] / "manual_tests/testpakete/03_preview_and_compression/MT-11_Komprimierung-mit-DPI-Regler-und-Verfahren/Beispieldateien/Farbscan_Rechnung_3_Seiten.pdf"
    if not sample.is_file():
        import pytest
        pytest.skip("sample not available (LFS)")
    api = CoreApi()
    sid = api.open()["session"]
    nid = api.import_paths(sid, [str(sample)])["tree"]["children"][0]["id"]
    plain = rd(api, sid, nid, [[0, .1, .1, .4, .2]], mode="copy")
    assert plain.get("ok"), plain
    assert "compressed_source" not in {w["code"] for w in plain["warnings"]}
    assert api.dispatch(sid, dict(type="Compress", node_id=nid, dpi=150, method="jpg")).get("ok")
    r = rd(api, sid, nid, [[0, .1, .1, .4, .2]], confirmed=True)
    assert r["ok"] and "compressed_source" in {w["code"] for w in r["warnings"]}
    r2 = rd(api, sid, nid, [[0, .5, .5, .6, .6]], confirmed=True)  # F2 through the API: second redaction of the same page
    assert r2["ok"], r2
