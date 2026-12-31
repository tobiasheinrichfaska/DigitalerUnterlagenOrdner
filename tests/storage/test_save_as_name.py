# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
""""Speichern unter" names an untitled document after its file, and only then."""
import base64

from core.api import CoreApi
from pdf_support import pages_pdf


# --- backend round 2026-11-28
# --- AC-3 -------------------------------------------------------------------
def test_save_as_names_untitled_document_after_the_file(tmp_path):
    api = CoreApi()
    sid = api.open()["session"]
    assert api.document_name(sid).startswith("Dokument")
    r = api.save(sid, str(tmp_path / "Steuer 2024.belegtool"))
    assert r["ok"] and r["name"] == "Steuer 2024" and r["tree"]["name"] == "Steuer 2024"
    assert api.document_name(sid) == "Steuer 2024"
    assert r["dirty"] is False  # the derived rename is not an edit
    # a second (in-place) save leaves the name alone
    r2 = api.save(sid, str(tmp_path / "Steuer 2024.belegtool"))
    assert r2["ok"] and "name" not in r2


def test_save_as_of_bound_document_keeps_its_name(tmp_path):
    api = CoreApi()
    sid = api.open()["session"]
    api.save(sid, str(tmp_path / "a.belegtool"))
    api.save(sid, str(tmp_path / "b.belegtool"))
    assert api.document_name(sid) == "a"


# --- audit R15/R16
def test_ac3_rename_survives_undo_redo(tmp_path):
    api = CoreApi()
    o = api.open()
    sid, root = o["session"], o["tree"]["id"]
    api.dispatch(sid, {"type": "AddFolder", "parent_id": root, "name": "X"})
    api.save(sid, str(tmp_path / "Steuer.belegtool"))
    r = api.undo(sid)
    assert r["tree"]["name"] == "Steuer"
    r = api.redo(sid)
    assert r["tree"]["name"] == "Steuer" and not r.get("dirty")
    r = api.undo(sid)
    assert r["tree"]["name"] == "Steuer"


# --- mutation audit R20
def test_a01_degraded_session_save_does_not_adopt_the_file_name(tmp_path):
    api = CoreApi()
    sid = api.open()["session"]
    before = api.document_name(sid)
    api._degraded.add(sid)                             # as after a degraded (corrupt) open
    r = api.save(sid, str(tmp_path / "Wiederhergestellt.belegtool"))
    assert r["ok"] and "name" not in r
    assert api.document_name(sid) == before


def test_a02_untitled_save_to_same_stem_reports_no_rename(tmp_path):
    api = CoreApi()
    sid = api.open()["session"]
    name = api.document_name(sid)
    r = api.save(sid, str(tmp_path / f"{name}.belegtool"))
    assert r["ok"] and "name" not in r


def test_the_name_survives_a_slow_action_that_was_running(tmp_path):
    """Audit round 71: the merge wrote back the tree it had started with, old name included."""
    import threading
    from core.engine import RealEngine
    at_work, go_on = threading.Event(), threading.Event()

    class Slow(RealEngine):
        def merge(self, *args, **kwargs):
            at_work.set()
            go_on.wait(10)
            return super().merge(*args, **kwargs)

    api = CoreApi(engine=Slow())
    sid = api.open()["session"]
    root = api.get_state(sid)["tree"]["id"]
    for name in "ab":
        tree = api.import_bytes(sid, f"{name}.pdf", base64.b64encode(pages_pdf(1)).decode(), root)["tree"]
    ids = [c["id"] for c in tree["children"]]
    merge = threading.Thread(target=api.dispatch, args=(sid, {"type": "Merge", "node_ids": ids}))
    merge.start()
    assert at_work.wait(10)
    save = threading.Thread(target=api.save, args=(sid, str(tmp_path / "Mandant Meier.belegtool")))
    save.start()
    save.join(1)  # it may wait for the merge
    go_on.set()
    merge.join(10)
    save.join(10)
    assert not merge.is_alive() and not save.is_alive()
    assert api.document_name(sid) == "Mandant Meier"
    assert api.get_state(sid)["dirty"] is True  # the file holds the state before the merge
