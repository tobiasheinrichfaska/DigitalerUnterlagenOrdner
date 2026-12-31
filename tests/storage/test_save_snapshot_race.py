# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""ST-1/ST-2 (bb2): save marks the SNAPSHOT it wrote as saved (not the current doc), and a
session replaced by open() during a save is not re-bound to the old file."""
import random
import threading

import core.bridge as bridge
from core.api import CoreApi
from core.bridge import load_belegtool, save_belegtool
from core.model import Document, Node
from helpers import create_valid_pdf


def _doc(n=1):
    kids = tuple(Node(name=f"d{i}", id=f"L{i}", pdf_length=1, original_data=create_valid_pdf(1))
                 for i in range(n))
    return Document(Node(name="root", id="R", is_folder=True, children=kids))


class _Stall:
    """Patch bridge.save_belegtool: after the bytes are written, block until released."""
    def __init__(self, monkeypatch):
        self.orig = bridge.save_belegtool
        self.entered, self.gate = threading.Event(), threading.Event()

        def slow(doc, path):
            self.orig(doc, path)
            self.entered.set()
            self.gate.wait(10)
        monkeypatch.setattr(bridge, "save_belegtool", slow)


def _name(core, sid):
    return core.get_state(sid)["tree"]["children"][0]["name"]


def test_edit_during_save_stays_dirty(tmp_path, monkeypatch):
    core = CoreApi()
    p = str(tmp_path / "a.belegtool")
    save_belegtool(_doc(), p)
    sid = core.open(path=p)["session"]
    core.dispatch(sid, {"type": "Rename", "node_id": "L0", "name": "v1"})
    st = _Stall(monkeypatch)
    t = threading.Thread(target=lambda: core.save(sid, p))
    t.start()
    assert st.entered.wait(10)
    core.dispatch(sid, {"type": "Rename", "node_id": "L0", "name": "v2"})
    st.gate.set()
    t.join(10)
    assert core.get_state(sid)["dirty"] is True
    assert load_belegtool(p).root.children[0].name == "v1"
    core.undo(sid)  # back to the saved snapshot -> clean again (I-6 still works)
    assert core.get_state(sid)["dirty"] is False
    core.redo(sid)
    assert core.get_state(sid)["dirty"] is True


def test_save_racing_open_does_not_rebind_old_file(tmp_path, monkeypatch):
    core = CoreApi()
    p1, p2 = str(tmp_path / "p1.belegtool"), str(tmp_path / "p2.belegtool")
    save_belegtool(_doc(1), p1)
    save_belegtool(_doc(3), p2)
    sid = core.open(path=p1)["session"]
    core.dispatch(sid, {"type": "Rename", "node_id": "L0", "name": "edited"})
    st = _Stall(monkeypatch)
    res = {}
    t = threading.Thread(target=lambda: res.update(core.save(sid, p1)))
    t.start()
    assert st.entered.wait(10)
    assert core.open(session=sid, path=p2)["ok"]
    st.gate.set()
    t.join(10)
    assert res.get("ok") is True
    assert core._paths[sid] == p2
    assert core.get_state(sid)["dirty"] is False
    assert len(load_belegtool(p1).root.children) == 1  # P1 keeps what was saved to it


def test_quiescent_dirty_matches_file_fuzz(tmp_path, monkeypatch):
    orig = bridge.save_belegtool

    def slow(doc, path):
        orig(doc, path)
        threading.Event().wait(random.random() * 0.003)
    monkeypatch.setattr(bridge, "save_belegtool", slow)
    for seed in range(30):
        core = CoreApi()
        p = str(tmp_path / f"f{seed}.belegtool")
        save_belegtool(_doc(2), p)
        sid = core.open(path=p)["session"]
        rng = random.Random(seed)

        def editor():
            for i in range(15):
                op = rng.choice(["r", "r", "u", "d"])
                if op == "r":
                    core.dispatch(sid, {"type": "Rename", "node_id": f"L{rng.randint(0, 1)}",
                                        "name": f"n{rng.randint(0, 99)}"})
                elif op == "u":
                    core.undo(sid)
                else:
                    core.redo(sid)

        def saver():
            for _ in range(8):
                core.save(sid, p)
        ts = [threading.Thread(target=editor), threading.Thread(target=saver)]
        [x.start() for x in ts]
        [x.join(30) for x in ts]
        s = core._sessions[sid]
        names = [c.name for c in load_belegtool(p).root.children]
        cur = [c.name for c in s.document.root.children]
        if not core.get_state(sid)["dirty"]:
            assert names == cur, (seed, names, cur)
