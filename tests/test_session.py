# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Unit tests for the editing session (core/session.py)."""

import pytest

from core.commands import CommandError
from core.model import Document, Node
from core.commands import (
    AddFolder,
    Compress,
    Move,
    Rename,
    apply_all,
    command_from_dict,
)
from core.session import DocumentSession


def _set_no_gain(*ids):
    return command_from_dict({"type": "SetNoGain", "node_ids": list(ids)})


class _NoGainEngine:
    def compress(self, b, dpi, method=None):
        return None  # never beats the original


def doc() -> Document:
    a = Node(name="a", id="a", original_data=b"DATA-LONG-ENOUGH")
    f = Node(name="f", id="f", is_folder=True)
    return Document(Node(name="root", id="root", is_folder=True, children=(a, f)))


def test_initial_state():
    s = DocumentSession(doc())
    assert s.document is s.initial
    assert not s.can_undo() and not s.can_redo()
    assert s.log == []


def test_dispatch_changes_document_and_records():
    s = DocumentSession(doc())
    s.dispatch(Rename("a", "A!"))
    assert s.document.find("a").name == "A!"
    assert s.can_undo() and not s.can_redo()
    assert s.log == [Rename("a", "A!")]


def test_undo_and_redo():
    s = DocumentSession(doc())
    s.dispatch(Rename("a", "A!"))
    s.undo()
    assert s.document.find("a").name == "a"
    assert not s.can_undo() and s.can_redo()
    s.redo()
    assert s.document.find("a").name == "A!"
    assert s.can_undo() and not s.can_redo()


def test_new_dispatch_clears_redo():
    s = DocumentSession(doc())
    s.dispatch(Rename("a", "A1"))
    s.undo()
    s.dispatch(Rename("a", "A2"))
    assert not s.can_redo()
    assert s.document.find("a").name == "A2"


def test_failed_command_is_not_recorded():
    s = DocumentSession(doc(), engine=_NoGainEngine())
    before = s.document
    with pytest.raises(CommandError):  # R2-C2: engine returns None → error, no change
        s.dispatch(Compress("a"))
    assert s.document is before
    assert not s.can_undo()
    assert s.log == []


def test_undo_redo_when_empty_is_safe():
    s = DocumentSession(doc())
    assert s.undo() is s.document  # nothing to undo
    assert s.redo() is s.document  # nothing to redo


def test_replay_invariant_holds_through_undo_redo():
    s = DocumentSession(doc())
    s.dispatch(AddFolder(parent_id="root", name="G", new_id="g"))
    s.dispatch(Move("a", "g"))
    s.dispatch(Rename("g", "Group"))
    s.undo()                      # drop the rename
    s.dispatch(Rename("a", "AA"))  # diverge
    # the event log replays from the initial document to the current state
    replayed = apply_all(s.initial, s.log)
    assert replayed.to_dict() == s.document.to_dict()
    assert [type(c).__name__ for c in s.log] == ["AddFolder", "Move", "Rename"]


# --- apply_silent: the derived no-gain verdict, applied WITHOUT undo/dirty ---

def test_apply_silent_updates_doc_without_undo_or_dirty():
    s = DocumentSession(doc())
    s.apply_silent(_set_no_gain("a"))
    assert s.document.find("a").compression_no_gain is True
    assert not s.can_undo()          # not a human edit → no undo entry
    assert not s.dirty               # not a human edit → does not dirty the document
    assert s.log == []               # not part of the replayable command log


def test_apply_silent_verdict_survives_a_real_command_and_its_undo():
    s = DocumentSession(doc())
    s.apply_silent(_set_no_gain("a"))         # verdict set before any history exists
    s.dispatch(Rename("a", "A!"))             # a real, undoable edit afterwards
    assert s.document.find("a").compression_no_gain is True
    s.undo()                                  # back to the pre-rename snapshot
    # the undo snapshot was captured AFTER the silent verdict → it is preserved
    assert s.document.find("a").compression_no_gain is True
    assert s.document.find("a").name == "a"


def test_apply_silent_does_not_break_a_later_real_dispatch():
    s = DocumentSession(doc())
    s.apply_silent(_set_no_gain("a"))
    s.dispatch(Rename("a", "A!"))
    assert s.can_undo() and s.dirty
    assert [type(c).__name__ for c in s.log] == ["Rename"]   # silent op stays out of the log


def test_replay_invariant_relaxed_only_for_no_gain():
    # Replaying the logged commands reproduces the document EXCEPT for the derived
    # compression_no_gain field, which is applied silently (out of the log by design).
    s = DocumentSession(doc())
    s.apply_silent(_set_no_gain("a"))
    s.dispatch(Rename("a", "A!"))

    replayed = apply_all(s.initial, s.log)
    assert replayed.find("a").compression_no_gain is False        # log alone never sets it
    assert replayed.find("a").name == "A!"                        # everything else matches
    # re-applying the silent verdict on top of the replay reproduces the live document
    reconstructed = apply_all(replayed, [_set_no_gain("a")])
    assert reconstructed.to_dict() == s.document.to_dict()


# --- I-6 (QS 2026-11-04): undo back to the saved/opened state clears dirty ----------

def test_undo_back_to_opened_state_is_clean():
    s = DocumentSession(doc())
    s.dispatch(Rename("a", "A!"))
    assert s.dirty
    s.undo()
    assert s.dirty is False  # exactly the opened document again — nothing unsaved


def test_undo_redo_around_a_save_tracks_dirty():
    s = DocumentSession(doc())
    s.dispatch(Rename("a", "A!"))
    s.mark_saved()
    assert s.dirty is False
    s.undo()
    assert s.dirty is True   # older than the saved state → unsaved difference
    s.redo()
    assert s.dirty is False  # forward to the saved state again → clean


def test_silent_verdict_on_clean_doc_keeps_undo_dirty_tracking():
    s = DocumentSession(doc())
    s.dispatch(Rename("a", "A!"))
    s.mark_saved()
    s.apply_silent(_set_no_gain("a"))  # derived fact, stays "clean" by design
    assert s.dirty is False
    s.dispatch(Rename("a", "A!!"))
    s.undo()
    assert s.dirty is False  # back at the (silently annotated) saved state


# ---- R3N-2 (audit r4): the derived no-gain verdict survives undo/redo ---------------
def test_r3n_2_undo_does_not_resurrect_a_withdrawn_no_gain_verdict():
    from core.api import _ClearNoGain
    s = DocumentSession(doc())
    s.apply_silent(_set_no_gain("a"))
    s.dispatch(Rename("a", "b"))
    s.apply_silent(_ClearNoGain(("a",)))  # later evaluation (other DPI) found a variant
    assert not s.document.find("a").compression_no_gain
    s.undo()
    assert s.document.find("a").name == "a"
    assert not s.document.find("a").compression_no_gain  # snapshot said True
    s.redo()
    assert not s.document.find("a").compression_no_gain


def test_r3n_2_undo_keeps_a_new_verdict_and_saved_marker():
    s = DocumentSession(doc())
    s.dispatch(Rename("a", "b"))
    s.mark_saved()
    s.dispatch(Rename("a", "c"))
    s.apply_silent(_set_no_gain("a"))
    s.undo()  # snapshot (saved state) has no verdict; the verdict is a derived fact of the bytes
    assert s.document.find("a").compression_no_gain
    assert not s.dirty  # back at the saved state, verdict is not a user edit


def test_r3n_2_verdict_not_carried_over_when_bytes_differ():
    s = DocumentSession(doc())
    s.apply_silent(_set_no_gain("a"))
    s.dispatch(Rename("a", "b"))
    # simulate bytes change in the snapshot being restored: current node has other bytes
    s._doc = s._doc.update_node("a", original_data=b"OTHER-BYTES-LONGER", compression_no_gain=False)
    s.undo()  # snapshot has the old bytes + verdict True: it describes THOSE bytes
    assert s.document.find("a").compression_no_gain
