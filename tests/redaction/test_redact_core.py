# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Redaction core: pure types, command + wire, reducer, session (fake engine)."""
import json
import math

import pytest

from core.commands import apply, command_from_dict, command_to_dict, CommandError, Redact, SetNoGain
from core.model import Document, Node
from core.redaction import affected_pages, MAX_REGIONS, normalize_regions, redaction_warnings, RedactionError, Region
from core.session import DocumentSession
from fake_redact_engine import FakeRedactEngine
OLD = b"OLD-BYTES-WITH-SECRET"


def doc(data=OLD, **kw):
    leaf = Node(name="a", id="a", pdf_length=3, original_data=data, **kw)
    return Document(Node(name="root", id="root", is_folder=True, children=(leaf,)))


# --- normalisation / clamping ------------------------------------------------
def test_regions_are_clamped_and_ordered():
    r = normalize_regions([(0, -0.5, 0.9, 2.0, 0.1)], 3)
    assert r == (Region(0, 0.0, 0.1, 1.0, 0.9),)  # corners swapped, clamped to the page


def test_wire_lists_and_dicts_are_accepted():
    r = normalize_regions([[1, 0.1, 0.1, 0.2, 0.2], {"page": 2, "x0": 0, "y0": 0, "x1": 0.5, "y1": 0.5}], 3)
    assert [x.page for x in r] == [1, 2]


@pytest.mark.parametrize("bad", [
    [], None, [(0, 0.1, 0.1, 0.1, 0.5)],           # zero regions / zero width
    [(0, 0.1, 0.1, 0.5, 0.1)],                    # zero height
    [(0, 1.5, 0.1, 2.0, 0.5)],                    # entirely outside the page -> empty after clamp
    [(3, 0, 0, 1, 1)], [(-1, 0, 0, 1, 1)],        # page out of range
    [(0, math.nan, 0, 1, 1)], [(0, 0, 0, math.inf, 1)],
    [(0, "a", 0, 1, 1)], [(0, 0, 0, 1)], ["x"], [(True, 0, 0, 1, 1)],
])
def test_unusable_regions_are_refused(bad):
    with pytest.raises(RedactionError):
        normalize_regions(bad, 3)


def test_too_many_regions_refused():
    with pytest.raises(RedactionError):
        normalize_regions([(0, 0, 0, 0.1, 0.1)] * (MAX_REGIONS + 1), 3)


def test_degenerate_slivers_dropped_but_valid_kept():
    r = normalize_regions([(0, 0.1, 0.1, 0.1, 0.5), (1, 0.2, 0.2, 0.4, 0.4)], 3)
    assert r == (Region(1, 0.2, 0.2, 0.4, 0.4),)


def test_affected_pages_sorted_unique():
    r = normalize_regions([(2, 0, 0, 1, 1), (0, 0, 0, 1, 1), (2, 0, 0, .5, .5)], 3)
    assert affected_pages(r) == (0, 2)


# --- warnings (data-driven table) ---------------------------------------------
def test_warnings_follow_the_facts():
    codes = lambda **f: {w["code"] for w in redaction_warnings(f)}  # noqa: E731
    assert codes() == {"name_tags"}
    assert "original_backup" in codes(backup_files=["x.original.bak"])
    assert "datev" in codes(datev_linked=True)
    assert "datev_backups" in codes(datev_backups=True)
    assert "other_window" in codes(other_windows=1)
    assert "saved_file" in codes(saved_file_stale=True)
    assert all(w["text"] for w in redaction_warnings({"backup_files": ["b"], "datev_linked": True}))


# --- command + wire -----------------------------------------------------------
def test_redact_wire_roundtrip_regions_tuple_list():
    cmd = Redact("a", regions=[[0, 0.1, 0.1, 0.2, 0.2]], markers=["X"])
    assert cmd.regions == ((0, 0.1, 0.1, 0.2, 0.2),) and cmd.markers == ("X",)
    wire = json.loads(json.dumps(command_to_dict(cmd)))
    assert wire["regions"] == [[0, 0.1, 0.1, 0.2, 0.2]]
    assert command_from_dict(wire) == cmd


def test_reducer_copy_mode_inserts_sibling_and_keeps_original():
    eng = FakeRedactEngine()
    d0 = doc(tags=("Miete",), status="erfasst", vz_start=2024, vz_end=2025)
    d1 = apply(d0, Redact("a", regions=((0, 0.1, 0.1, 0.5, 0.5),)), eng)
    kids = d1.root.children
    assert [k.id for k in kids][0] == "a" and len(kids) == 2
    assert kids[0].original_data == OLD                      # original untouched
    assert kids[1].original_data.startswith(b"REDACTED:") and kids[1].id != "a"
    assert "geschwärzt" in kids[1].name and kids[1].pdf_length == 3
    assert (kids[1].tags, kids[1].status, kids[1].vz_start, kids[1].vz_end) == (("Miete",), "erfasst", 2024, 2025)
    assert eng.calls[0][1] == (Region(0, 0.1, 0.1, 0.5, 0.5),)


def test_reducer_in_place_replaces_bytes_and_resets_compression_state():
    eng = FakeRedactEngine()
    d0 = doc(is_compressed=True, dpi_current=150, compression_method="jpg", current_data=b"COMPRESSED-OLD")
    d1 = apply(d0, Redact("a", regions=((0, 0, 0, 1, 1),), in_place=True), eng)
    a = d1.find("a")
    assert a.original_data.startswith(b"REDACTED:") and a.current_data is None
    assert not a.is_compressed and a.dpi_current is None and a.compression_method is None
    assert len(d1.root.children) == 1
    # the visible (compressed) bytes were what got redacted
    assert eng.calls[0][0] == b"COMPRESSED-OLD"


def test_reducer_committed_node_stays_committed():
    eng = FakeRedactEngine()
    leaf = Node(name="a", id="a", pdf_length=3, original_data=None, current_data=b"C", is_compressed=True)
    d0 = Document(Node(name="r", id="root", is_folder=True, children=(leaf,)))
    a = apply(d0, Redact("a", regions=((0, 0, 0, 1, 1),), in_place=True), eng).find("a")
    assert a.original_data is None and a.current_data.startswith(b"REDACTED:") and a.is_compressed


@pytest.mark.parametrize("cmd, msg", [
    (Redact("nope", regions=((0, 0, 0, 1, 1),)), "nicht gefunden|not found"),
    (Redact("root", regions=((0, 0, 0, 1, 1),)), ""),            # folder
    (Redact("a", regions=()), "Fläche|Schwärz"),
    (Redact("a", regions=((9, 0, 0, 1, 1),)), "Seite"),
])
def test_reducer_refusals_are_command_errors(cmd, msg):
    with pytest.raises(CommandError):
        apply(doc(), cmd, FakeRedactEngine())


def test_reducer_needs_engine_and_data():
    with pytest.raises(CommandError):
        apply(doc(), Redact("a", regions=((0, 0, 0, 1, 1),)), None)
    empty = Document(Node(name="r", id="root", is_folder=True, children=(Node(name="a", id="a"),)))
    with pytest.raises(CommandError):
        apply(empty, Redact("a", regions=((0, 0, 0, 1, 1),)), FakeRedactEngine())


def test_engine_page_count_change_is_refused():
    class Bad(FakeRedactEngine):
        def page_count(self, b):
            return 3 if not b.startswith(b"REDACTED") else 2
    with pytest.raises(CommandError):
        apply(doc(), Redact("a", regions=((0, 0, 0, 1, 1),), in_place=True), Bad())


def test_engine_redaction_error_becomes_command_error():
    class Boom(FakeRedactEngine):
        def redact(self, *a, **k):
            raise RedactionError("Selbstprüfung fehlgeschlagen")
    with pytest.raises(CommandError):
        apply(doc(), Redact("a", regions=((0, 0, 0, 1, 1),)), Boom())


# --- session -------------------------------------------------------------------
def test_session_refuses_undoable_in_place_redaction():
    s = DocumentSession(doc(), engine=FakeRedactEngine())
    with pytest.raises(CommandError):
        s.dispatch(Redact("a", regions=((0, 0, 0, 1, 1),), in_place=True))
    assert s.document.find("a").original_data == OLD


def test_apply_irreversible_leaves_no_old_bytes_reachable():
    eng = FakeRedactEngine()
    s = DocumentSession(doc(), engine=eng)
    s.dispatch(__import__("core.commands", fromlist=["Rename"]).Rename("a", "b"))  # history that holds OLD
    assert s.can_undo()
    s.apply_silent(SetNoGain("a"))  # remembers the document before it as well (audit round 86)
    assert s._silent_next
    s.apply_irreversible(Redact("a", regions=((0, 0, 0, 1, 1),), in_place=True))
    assert not s.can_undo() and not s.can_redo() and s.log == []
    assert s.dirty
    for d in (s.document, s.initial, s._saved_doc):
        if d is not None:
            for n in d.root.iter():
                assert n.original_data != OLD and n.current_data != OLD
    assert not s._undo and not s._redo and not s._silent_next
    assert s.undo() is s.document  # nothing to go back to
    assert s.document.find("a").original_data.startswith(b"REDACTED:")


def test_apply_irreversible_failure_changes_nothing():
    class Boom(FakeRedactEngine):
        def redact(self, *a, **k):
            raise RedactionError("x")
    s = DocumentSession(doc(), engine=Boom())
    before = s.document
    with pytest.raises(CommandError):
        s.apply_irreversible(Redact("a", regions=((0, 0, 0, 1, 1),), in_place=True))
    assert s.document is before


def test_apply_irreversible_only_accepts_in_place_redact():
    s = DocumentSession(doc(), engine=FakeRedactEngine())
    with pytest.raises(CommandError):
        s.apply_irreversible(Redact("a", regions=((0, 0, 0, 1, 1),), in_place=False))


def test_copy_mode_is_undoable_in_session():
    s = DocumentSession(doc(), engine=FakeRedactEngine())
    s.dispatch(Redact("a", regions=((0, 0, 0.5, 0.5, 0.9),)))
    assert len(s.document.root.children) == 2
    s.undo()
    assert len(s.document.root.children) == 1
