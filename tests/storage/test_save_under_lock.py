# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Saving, "Speichern unter" and reopening while the single-writer lock is on (no real lock needed): the same file in another
spelling, leftovers of an interrupted save, taking and releasing locks."""
import os

import pytest
import types

from core.api import CoreApi
from core.bridge import load_belegtool, save_belegtool
from core.model import Document, Node
from infra import file_lock


# --- API audit v2 (A-2 ... A-9)
# --- A-6 -------------------------------------------------------------------
def test_a6_save_with_equivalent_path_spelling_goes_through_the_lock(tmp_path):
    api = CoreApi()
    sid = api.open()["session"]
    p = str(tmp_path / "a.belegtool")
    api._paths[sid] = p
    api._locks[sid] = types.SimpleNamespace(path=p, release=lambda: None)
    calls = []
    api._save_through_lock = lambda lock, path, doc, alt: calls.append(path)
    variant = str(tmp_path / "sub" / ".." / "a.belegtool")
    assert api.save(sid, variant)["ok"]
    assert calls, "in-place save under lock must use the locked write path"


def test_a6_degraded_session_save_as_onto_locked_original_goes_through_lock(tmp_path):
    api = CoreApi()
    sid = api.open()["session"]
    p = str(tmp_path / "a.belegtool")
    api._paths[sid] = None  # degraded: unbound
    api._locks[sid] = types.SimpleNamespace(path=p, release=lambda: None)
    calls = []
    api._save_through_lock = lambda lock, path, doc, alt: calls.append(path)
    assert api.save(sid, p)["ok"]
    assert calls


# --- audit R6
def _blank_pdf():
    from pypdf import PdfWriter
    import io
    w = PdfWriter(); w.add_blank_page(72, 72); b = io.BytesIO(); w.write(b)
    return b.getvalue()


def _doc(name="a"):
    return Document(Node(name="root", id="r", is_folder=True, children=(
        Node(name=name, id="a", pdf_length=1, original_data=_blank_pdf()),)))


def _names(doc):
    return [c.name for c in doc.root.children]


# ---- I-2
@pytest.mark.parametrize("locking", [True, False])
@pytest.mark.parametrize("bak, wip", [(".lock.bak", ".lock.wip"), (".bak", ".wip"), (".bak", None)])
def test_save_as_over_stale_bak_wip_keeps_the_new_content(tmp_path, bak, wip, locking):
    target = str(tmp_path / "t.belegtool")
    save_belegtool(_doc("OLD"), target)
    stale = open(target, "rb").read()
    open(target + bak, "wb").write(stale)
    if wip:
        open(target + wip, "wb").write(b"wip")
    api = CoreApi()
    api._file_lock_enabled = locking
    sid = api.open()["session"]
    from core.session import DocumentSession  # replace the doc with a NEW one
    api._sessions[sid] = DocumentSession(_doc("NEW"))
    assert api.save(sid, target)["ok"]
    assert _names(load_belegtool(target)) == ["NEW"]
    assert not os.path.exists(target + (wip or ".lock.wip"))
    assert os.path.exists(target + bak) is (wip is None)  # without the marker it is the user's own (audit round 76)


# --- audit R7
# ---- R6N-1: a failed .bak restore (OSError from acquire_lock) must refuse the open
def test_open_returns_error_and_does_not_load_when_lock_restore_fails(monkeypatch, tmp_path):
    from infra import file_lock
    import core.api as api_mod
    p = tmp_path / "t.belegtool"
    p.write_bytes(b"truncated")

    def boom(path):
        raise OSError("restore failed")

    loaded = []
    monkeypatch.setattr(file_lock, "acquire_lock", boom)
    monkeypatch.setattr(api_mod, "load_belegtool", lambda *a, **k: loaded.append(a) or None)
    api = CoreApi()
    api._file_lock_enabled = True
    r = api.open(path=str(p))
    assert r["ok"] is False and "restore failed" in r["error"]
    assert loaded == []  # the truncated file is never parsed


# ---- R6N-2: save-as relock only locks (FileLock.acquire), never restores from a stale .bak
def test_relock_after_save_as_uses_plain_acquire_not_acquire_lock(monkeypatch, tmp_path):
    from infra import file_lock
    calls = []

    class FakeLock:
        def __init__(self, path):
            calls.append(("init", path))

        def acquire(self):
            calls.append(("acquire",))
            return self

        def release(self):
            pass

    def forbidden(path):
        raise AssertionError("acquire_lock (restore path) must not be used after save-as")

    monkeypatch.setattr(file_lock, "FileLock", FakeLock)
    monkeypatch.setattr(file_lock, "acquire_lock", forbidden)
    api = CoreApi()
    api._file_lock_enabled = True
    new = str(tmp_path / "new.belegtool")
    api._relock_after_save_as("s1", new)
    assert ("acquire",) in calls
    assert api._locks.get("s1") is not None


# --- mutation audit x3
# MU-11  core/api.py:979-980  Save-As must NOT touch the file lock while the lock feature is off
def _lock_api(tmp_path, enabled):
    from core.api import CoreApi
    from core.model import Document, Node
    from core.session import DocumentSession
    api = CoreApi()
    api._file_lock_enabled = enabled
    sid = api.open()["session"]
    leaf = Node(name="n", id="L", pdf_length=0, original_data=b"x")
    api._sessions[sid] = DocumentSession(
        Document(Node(name="root", id="r", is_folder=True, children=(leaf,))), engine=api._engine)
    return api, sid


def test_save_as_does_not_lock_the_new_file_when_locking_is_off(tmp_path, monkeypatch):
    from infra import file_lock
    calls = []
    monkeypatch.setattr(file_lock, "acquire_lock", lambda p: calls.append(p))
    api, sid = _lock_api(tmp_path, enabled=False)
    api._relock_after_save_as(sid, str(tmp_path / "new.belegtool"))
    assert calls == [] and sid not in api._locks


def test_save_as_relocks_the_new_file_and_releases_the_old_lock_when_on(tmp_path, monkeypatch):
    from infra import file_lock

    class _Held:
        def __init__(self, path):
            self.path, self.released = path, False

        def release(self):
            self.released = True

    acquired = []

    def fake_acquire(p):
        h = _Held(p)
        acquired.append(h)
        return h

    monkeypatch.setattr(file_lock, "acquire_lock", fake_acquire)

    class _FakeFileLock:  # R6-I-2: save-as re-locks via FileLock(...).acquire() (lock only, no restore)
        def __init__(self, p):
            self.p = p

        def acquire(self):
            return fake_acquire(self.p)
    monkeypatch.setattr(file_lock, "FileLock", _FakeFileLock)
    api, sid = _lock_api(tmp_path, enabled=True)
    old = _Held("old")
    api._locks[sid] = old
    api._paths[sid] = "old"
    new_path = str(tmp_path / "new.belegtool")
    api._relock_after_save_as(sid, new_path)
    assert old.released and api._locks[sid] is acquired[0] and acquired[0].path == new_path
    # same path as the bound file -> nothing to do (no release, no second acquire)
    api._paths[sid] = new_path
    api._relock_after_save_as(sid, new_path)
    assert len(acquired) == 1 and not acquired[0].released and api._locks[sid] is acquired[0]


# MU-14  core/api.py:506  _same_path: empty/None never equals anything, spellings do
def test_same_path_semantics(tmp_path):
    from core.api import CoreApi
    same = CoreApi._same_path
    p = tmp_path / "a.belegtool"
    p.write_bytes(b"x")
    q = tmp_path / "b.belegtool"
    q.write_bytes(b"y")
    assert same(None, None) is False and same(None, str(p)) is False and same(str(p), None) is False
    assert same("", "") is False and same("", str(p)) is False
    assert same(str(p), str(p)) is True
    assert same(str(p), str(tmp_path / "sub" / ".." / "a.belegtool")) is True
    assert same(str(p), str(q)) is False
    assert same(str(p), str(tmp_path / "missing.belegtool")) is False
    link = tmp_path / "link.belegtool"
    try:
        os.link(str(p), str(link))
    except OSError:
        return                                   # no hard links on this filesystem
    assert same(str(p), str(link)) is True       # samefile(): a different spelling of the same file


# --- audit s3 (SV)
def test_sv5_failed_restore_keeps_bak_and_wip(tmp_path, monkeypatch):
    import shutil
    target = tmp_path / "a.belegtool"
    target.write_bytes(b"half")
    (tmp_path / "a.belegtool.lock.bak").write_bytes(b"%PDF good %%EOF")
    (tmp_path / "a.belegtool.lock.wip").write_bytes(b"")

    def boom(*a, **k):
        raise PermissionError("held")
    monkeypatch.setattr(shutil, "copyfile", boom)
    try:
        file_lock.restore_from_bak(str(target))
    except Exception:
        pass
    assert (tmp_path / "a.belegtool.lock.bak").exists()
    assert (tmp_path / "a.belegtool.lock.wip").exists()


# --- audit round 79
class _HeldLock:
    """Stands for the Windows handle: whoever does not write through it is refused."""
    def __init__(self, path):
        self.path, self.writes = path, 0

    def read_all(self):
        with open(self.path, "rb") as f:
            return f.read()

    def overwrite(self, data):
        self.writes += 1
        with open(self.path, "wb") as f:
            f.write(data)

    def release(self):
        pass


@pytest.mark.parametrize("way", ["save", "save as", "datev"])
def test_the_pdf_tool_saves_its_locked_file_through_the_lock(tmp_path, monkeypatch, way):
    """Every save of a plain PDF failed with „in einem anderen Programm geöffnet“: by our own lock."""
    import base64
    import formats.pdf_storage as storage
    path, new = str(tmp_path / "Brief.pdf"), _blank_pdf() + b"\n% new\n"
    with open(path, "wb") as f:
        f.write(_blank_pdf())
    api = CoreApi()
    sid = api.open(None, path)["session"]
    lock = api._locks[sid] = _HeldLock(path)
    monkeypatch.setattr(storage, "write_file_atomic",
                        lambda *_a: (_ for _ in ()).throw(PermissionError(13, "locked")))
    assert api.confirm_overwrite(sid, path)
    b64 = base64.b64encode(new).decode()
    if way == "save":
        res = api.save_pdf_bytes(sid, b64)
    elif way == "save as":
        res = api.save_pdf_as(sid, b64, f"{tmp_path}/./Brief.pdf")
    else:
        res = api._datev_local_persist(sid, new)
    assert res["local_error"] is None and res["local_saved"], res
    with open(path, "rb") as f:
        assert f.read() == new
    assert lock.writes == 1 and api._locks[sid] is lock
    assert sorted(f.name for f in tmp_path.iterdir()) == ["Brief.pdf", "Brief.pdf.original.bak"]


def test_a_pdf_saved_under_a_new_name_is_locked_instead_of_the_old_one(tmp_path, monkeypatch):
    import base64
    taken, released = [], []
    monkeypatch.setattr(file_lock.FileLock, "acquire", lambda self: taken.append(self.path) or self)
    monkeypatch.setattr(file_lock.FileLock, "release", lambda self: released.append(self.path))
    old, new = str(tmp_path / "alt.pdf"), str(tmp_path / "neu.pdf")
    with open(old, "wb") as f:
        f.write(_blank_pdf())
    api = CoreApi()
    api._file_lock_enabled = True
    sid = api.open(None, old)["session"]
    assert api.save_pdf_as(sid, base64.b64encode(_blank_pdf()).decode(), new)["ok"]
    assert taken == [old, new] and released == [old]


def test_a_pdf_saved_without_the_lock_is_not_replaced_by_a_leftover(tmp_path):
    import base64
    path, new = str(tmp_path / "Brief.pdf"), _blank_pdf() + b"\n% new\n"
    for name in (path, path + ".lock.bak", path + ".lock.wip"):
        with open(name, "wb") as f:
            f.write(_blank_pdf())
    api = CoreApi()
    sid = api.open(None, path)["session"]
    assert api.confirm_overwrite(sid, path)
    assert api.save_pdf_bytes(sid, base64.b64encode(new).decode())["local_saved"]
    file_lock.restore_from_bak(path)
    with open(path, "rb") as f:
        assert f.read() == new


def test_opening_another_file_moves_the_lock_to_it(tmp_path, monkeypatch):
    """No test noticed when the window kept the lock of the file it showed before."""
    held = set()

    def acquire(self):
        if self.path in held:
            raise file_lock.FileInUseError(self.path)
        held.add(self.path)
        return self
    monkeypatch.setattr(file_lock.FileLock, "acquire", acquire)
    monkeypatch.setattr(file_lock.FileLock, "release", lambda self: held.discard(self.path))
    first, second = str(tmp_path / "a.belegtool"), str(tmp_path / "b.belegtool")
    save_belegtool(_doc(), first)
    save_belegtool(_doc(), second)
    api = CoreApi()
    api._file_lock_enabled = True
    sid = api.open(None, first)["session"]
    assert api.open(sid, second)["ok"]
    assert held == {second}
    assert api.open(None, second)["code"] == "in_use"
