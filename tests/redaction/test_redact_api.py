# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""CoreApi.redact: irreversible apply, copy mode, purge of every cache, warnings, locks, .belegtool round trip incl.
persisted variant attachments."""
import hashlib
import inspect
import io
import zipfile

import pikepdf
import pytest

from core.api import CoreApi
from redact_api_support import blank_tall, node_of, one_page_pdf, open_path, REGIONS
from redact_support import ALL_MARKERS, KEEP_TEXT, leaks, M, make_marker_pdf, pdfium_text, rd, TEXT_BOX
BOX = [0, *TEXT_BOX]


@pytest.fixture
def setup(tmp_path):
    src = make_marker_pdf()
    p = tmp_path / "marker.pdf"
    p.write_bytes(src)
    api = CoreApi()
    sid = api.open()["session"]
    r = api.import_paths(sid, [str(p)])
    nid = r["tree"]["children"][0]["id"]
    return api, sid, nid, src, tmp_path


def _all_bytes_reachable(api, sid):
    """Every bytes object held by the session, the engine caches and the render cache."""
    out = []
    s = api._sessions[sid]
    for d in {id(x): x for x in (s.document, s.initial, s._saved_doc) if x is not None}.values():
        for n in d.root.iter():
            out += [n.original_data, n.current_data]
    for prev, _ in s._undo + s._redo:
        for n in prev.root.iter():
            out += [n.original_data, n.current_data]
    for old, new in s._silent_next.values():
        for d in (old, new):
            out += [n.original_data for n in d.root.iter()]
    e = api._engine
    for v in e._mcache.values():
        out += [b for per in v.values() for b in (per.values() if isinstance(per, dict) else [per])]
    out += [b for v in e._persisted.values() for b in (v.values() if isinstance(v, dict) else [v])]
    out += [ent[0] for ent in e._dcache.values()] + [ent[0] for ent in e._dlive.values()]
    out += [ent[0] for ent in api._vcache.values()]
    out += list(api._renderer().cache._store.values())
    return [b for b in out if isinstance(b, (bytes, bytearray))]


def test_irreversible_apply_burns_and_purges_everything(setup):
    api, sid, nid, src, _ = setup
    old = node_of(api, sid, nid).original_data
    api.render_window(sid, nid, 0, 3, 100)                  # fills the render cache
    assert api.compress_options(sid, nid, 100)["ok"]        # fills the engine variant memo
    api.dispatch(sid, {"type": "Rename", "node_id": nid, "name": "umbenannt"})  # history holds OLD
    r = rd(api, sid, nid, [BOX], mode="replace", markers=list(ALL_MARKERS), confirmed=True)
    assert r["ok"], r
    new = node_of(api, sid, nid)
    assert leaks(new.original_data) == {}
    assert new.original_data != old and new.pdf_length == 3
    assert r["can_undo"] is False and r["can_redo"] is False and r["dirty"] is True
    assert api.undo(sid)["tree"]["children"][0]["id"] == nid and leaks(node_of(api, sid, nid).original_data) == {}
    # nothing reachable from session / engine / render cache is the old source or its pages
    old_sha = hashlib.sha1(old).digest()
    for b in _all_bytes_reachable(api, sid):
        assert b is not old and hashlib.sha1(b).digest() != old_sha
        if b[:5] == b"%PDF-":
            assert leaks(b, [M["text"], M["form"]]) == {}, "an old PDF version is still held in memory"
        elif b[:4] == b"\x89PNG":
            pass  # a stale render of the old page would show the secret; checked below by key
    assert not any(k[0] == nid and k[1] == api._version_of(old) for k in api._renderer().cache._store)
    for key in list(api._engine._mcache) + list(api._engine._persisted):
        assert key[0] != api._engine._digest(old)


def test_requires_confirmation_for_irreversible(setup):
    api, sid, nid, src, _ = setup
    r = rd(api, sid, nid, [BOX], mode="replace")
    assert not r["ok"] and r["code"] == "needs_confirmation"
    assert node_of(api, sid, nid).original_data == src
    assert leaks(node_of(api, sid, nid).original_data, [M["text"]]) != {}


def test_copy_mode_is_undoable_and_leaves_original(setup):
    api, sid, nid, src, _ = setup
    r = rd(api, sid, nid, [BOX], mode="copy", markers=list(ALL_MARKERS))
    assert r["ok"] and r["mode"] == "copy" and r["node_id"] != nid
    kids = r["tree"]["children"]
    assert [k["id"] for k in kids][0] == nid and len(kids) == 2 and "geschwärzt" in kids[1]["name"]
    assert leaks(node_of(api, sid, r["node_id"]).original_data) == {}
    assert M["text"] in pdfium_text(node_of(api, sid, nid).original_data)
    assert r["can_undo"] is True
    assert len(api.undo(sid)["tree"]["children"]) == 1


@pytest.mark.parametrize("regions", [[], [[0, .1, .1, .1, .5]], [[9, 0, 0, 1, 1]], "x", None])
def test_bad_regions_refused_nothing_changes(setup, regions):
    api, sid, nid, src, _ = setup
    before = node_of(api, sid, nid).original_data
    r = rd(api, sid, nid, regions, mode="replace", confirmed=True)
    assert r["ok"] is False and r["error"]
    assert node_of(api, sid, nid).original_data is before


def test_regions_clamped_by_the_api(setup):
    api, sid, nid, src, _ = setup
    r = rd(api, sid, nid, [[0, -2, -2, 3, 0.05]], mode="copy")
    assert r["ok"], r
    from redact_support import render
    img = render(node_of(api, sid, r["node_id"]).original_data, 0, 100)
    w, h = img.size
    assert max(img.getpixel((w // 2, int(0.02 * h)))) <= 12
    assert max(img.getpixel((w // 2, int(0.5 * h)))) > 200


def test_unknown_session_node_folder_and_bad_mode(setup):
    api, sid, nid, *_ = setup
    assert not rd(api, "nope", nid, [BOX], confirmed=True)["ok"]
    assert not rd(api, sid, "nope", [BOX], confirmed=True)["ok"]
    assert not rd(api, sid, "root", [BOX], confirmed=True)["ok"]
    assert not rd(api, sid, nid, [BOX], mode="shred", confirmed=True)["ok"]


def test_refused_while_node_locked_by_pdftool(setup):
    api, sid, nid, *_ = setup
    assert api.open_node_in_pdftool(sid, nid)["ok"]
    r = rd(api, sid, nid, [BOX], mode="replace", confirmed=True)
    assert r["ok"] is False and r["code"] == "node_locked"
    r = rd(api, sid, nid, [BOX], mode="copy")
    assert r["ok"] is False and r["code"] == "node_locked"


def test_wire_dispatch_refuses_in_place_redact(setup):
    api, sid, nid, *_ = setup
    r = api.dispatch(sid, {"type": "Redact", "node_id": nid, "regions": [BOX], "in_place": True})
    assert r["ok"] is False


def test_wire_dispatch_refuses_copy_redact_too(setup, monkeypatch):
    """Audit 2026-12-21 #14: a wire ``Redact`` in copy mode ran ``session.dispatch`` directly — without the
    session lock, without cancelling in-flight work and with caller-made ``markers``. Only ``redact`` may."""
    api, sid, nid, *_ = setup
    before = api.get_state(sid)["tree"]
    worked = []
    real = api._engine.redact
    monkeypatch.setattr(api._engine, "redact", lambda *a, **k: worked.append(1) or real(*a, **k))
    for wire in ({"type": "Redact", "node_id": nid, "regions": [[0, -1, -1, 2, 0.3]], "in_place": False},
                 {"type": "Redact", "node_id": nid, "regions": [BOX], "markers": ["x"]}):
        r = api.dispatch(sid, wire)
        assert r["ok"] is False and "Schwärzen-Aufruf" in r["error"], r
    assert worked == []                                          # no redaction work started at all
    assert api.get_state(sid)["tree"] == before
    r = rd(api, sid, nid, [BOX], mode="copy")                    # the real entry point still works
    assert r["ok"] and len(r["tree"]["children"]) == 2 and worked


def test_warnings_list_is_visible(setup):
    api, sid, nid, src, tmp = setup
    path = str(tmp / "doc.belegtool")
    assert api.save(sid, path)["ok"]
    (tmp / "doc.belegtool.original.bak").write_bytes(b"x")
    sid2 = api.open(path=path)["session"]                       # same source in another window
    from core.commands import SetDatev
    api._sessions[sid].apply_silent(SetDatev({"doc_guid": "g", "file_id": "1"}))
    r = rd(api, sid, nid, [BOX], mode="replace", confirmed=True)
    codes = {w["code"] for w in r["warnings"]}
    assert {"original_backup", "other_window", "datev", "name_tags", "saved_file"} <= codes, codes
    assert all(w["text"] for w in r["warnings"])
    api.close_session(sid2)


def test_belegtool_roundtrip_has_no_marker_and_no_variant_leak(setup):
    api, sid, nid, src, tmp = setup
    assert api.compress_options(sid, nid, 100)["ok"]            # variants of the OLD source exist
    r = rd(api, sid, nid, [BOX], mode="replace", markers=list(ALL_MARKERS), confirmed=True)
    assert r["ok"]
    path = str(tmp / "out.belegtool")
    assert api.save(sid, path, store_alternatives=True)["ok"]
    data = open(path, "rb").read()
    assert leaks(data, [M["text"], M["form"], M["annot"], M["image"]]).get("decompressed") is None
    with pikepdf.open(io.BytesIO(data)) as pdf:
        for name, spec in pdf.attachments.items():
            blob = spec.get_file().read_bytes()
            assert M["text"].encode() not in blob
            if zipfile.is_zipfile(io.BytesIO(blob)):
                with zipfile.ZipFile(io.BytesIO(blob)) as z:
                    for member in z.namelist():
                        assert leaks(z.read(member), [M["text"], M["form"]]) == {}, f"{name}/{member}"
    api2 = CoreApi()
    sid2 = api2.open(path=path)["session"]
    n = api2._sessions[sid2].document.root.children[0]
    assert n.pdf_length == 3 and KEEP_TEXT in pdfium_text(n.current_data or n.original_data)
    assert leaks(n.current_data or n.original_data) == {}


def test_caches_of_a_forgotten_source_are_dropped_by_engine_forget(setup):
    api, sid, nid, src, _ = setup
    old = node_of(api, sid, nid).original_data
    api.compress_options(sid, nid, 100)
    e = api._engine
    assert any(k[0] == e._digest(old) for k in e._mcache)
    e.forget(old)
    assert not any(k[0] == e._digest(old) for k in list(e._mcache) + list(e._persisted))
    assert not any(ent[0] is old for ent in list(e._dcache.values()) + list(e._dlive.values()))


# --- audit round 2
# --- F5 -------------------------------------------------------------------------------------
def test_bridge_surface_has_no_markers_and_no_caller_supplied_consent_bool():
    for name, m in inspect.getmembers(CoreApi, inspect.isfunction):
        if name.startswith("_"):
            continue
        params = inspect.signature(m).parameters
        assert "markers" not in params, f"{name} exposes markers on the bridge"
    params = inspect.signature(CoreApi.redact).parameters
    assert "confirmed" not in params and "confirmation" in params


def test_copy_mode_needs_no_token(tmp_path):
    path = tmp_path / "doc.pdf"
    one_page_pdf(path)
    api, sid, nid = open_path(path)
    r = api.redact(sid, nid, REGIONS, mode="copy")
    assert r["ok"] is True and r["mode"] == "copy"


# --- audit 2026-12-21, host side of the UI findings
class _FakeLock:
    def __init__(self, path):
        self.path = path
        self.released = 0

    def release(self):
        self.released += 1


def test_memory_error_in_the_open_content_check_releases_the_lock(tmp_path, monkeypatch):
    p = tmp_path / "a.pdf"
    p.write_bytes(blank_tall(1))
    api = CoreApi()
    taken = []

    def acquire(path):
        taken.append(_FakeLock(path))
        return taken[-1]

    from infra import file_lock
    monkeypatch.setattr(file_lock, "acquire_lock", acquire)
    monkeypatch.setattr(api, "_should_lock", lambda path: bool(path))

    def boom(path):
        raise MemoryError()

    monkeypatch.setattr(api, "_refuse_open", boom)
    try:
        r = api.open(path=str(p))
    except MemoryError:
        r = None
    assert len(taken) == 1 and taken[0].released == 1
    if r is not None:
        assert r["ok"] is False
