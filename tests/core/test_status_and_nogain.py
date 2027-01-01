# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Status model (no-status default, merge/split rules, folder cascade) and the
persisted 'no compression gain' decision that drives the red 'undecided' dot."""

import hashlib

import fitz

from core.api import CoreApi
from core.commands import apply, command_from_dict, SetNodeBytes
from core.engine import RealEngine
from core.model import Document, Node, STATUS_NONE, STATUS_DONE, STATUS_TODO, STATUS_PRIOR_YEAR
from core.session import DocumentSession
from doc_support import api_with_children, api_with_data, api_with_doc, leaf_with_id
from helpers import create_valid_pdf
from pdf_support import lines_pdf


def _pdf(n=1, title=""):
    doc = fitz.open()
    doc.set_metadata({"title": title})
    for i in range(n):
        doc.new_page(width=300, height=300).insert_text((40, 60), f"S{i}" * 30)
    data = doc.tobytes()
    doc.close()
    return data


def _updf(tag):
    """A tiny, UNIQUE, incompressible single-page PDF (distinct bytes per tag, so each
    gets its own engine digest — needed to exercise the per-(digest,dpi) cache)."""
    doc = fitz.open()
    doc.new_page(width=300, height=300).insert_text((40, 60), f"uniq-{tag}")
    data = doc.tobytes()
    doc.close()
    return data


def _import_updfs(api, sid, tmp_path, n):
    paths = []
    for i in range(n):
        p = tmp_path / f"u{i}.pdf"
        p.write_bytes(_updf(i))
        paths.append(str(p))
    api.import_paths(sid, paths)
    return [n for n in api._sessions[sid].document.root.iter() if not n.is_folder]


def _do(doc, cmd, engine=None):
    return apply(doc, command_from_dict(cmd), engine=engine)


# --- default + serialization ------------------------------------------------

def test_new_node_has_no_status():
    assert Node(name="x").status == STATUS_NONE == ""


def test_no_status_roundtrips_through_dict():
    n = Node.from_dict(Node(name="x").to_dict())
    assert n.status == STATUS_NONE


# --- merge rule -------------------------------------------------------------

def _two_leaves(s1, s2):
    a = Node(name="a", id="a", pdf_length=1, original_data=_pdf(), status=s1)
    b = Node(name="b", id="b", pdf_length=1, original_data=_pdf(), status=s2)
    return Document(Node(name="root", id="r", is_folder=True, children=(a, b)))


def test_merge_same_status_kept():
    doc = _two_leaves(STATUS_DONE, STATUS_DONE)
    out = _do(doc, {"type": "Merge", "node_ids": ["a", "b"]}, RealEngine())
    merged = out.root.children[0]
    assert merged.status == STATUS_DONE


def test_merge_different_status_becomes_none():
    doc = _two_leaves(STATUS_DONE, STATUS_PRIOR_YEAR)
    out = _do(doc, {"type": "Merge", "node_ids": ["a", "b"]}, RealEngine())
    assert out.root.children[0].status == STATUS_NONE


def test_merge_with_no_status_participant_becomes_none():
    doc = _two_leaves(STATUS_DONE, STATUS_NONE)
    out = _do(doc, {"type": "Merge", "node_ids": ["a", "b"]}, RealEngine())
    assert out.root.children[0].status == STATUS_NONE


# --- split inherits ---------------------------------------------------------

def test_split_parts_inherit_status():
    leaf = Node(name="doc", id="d", pdf_length=2, original_data=_pdf(2), status=STATUS_PRIOR_YEAR)
    doc = Document(Node(name="root", id="r", is_folder=True, children=(leaf,)))
    out = _do(doc, {"type": "Split", "node_id": "d"}, RealEngine())
    parts = out.root.children
    assert len(parts) == 2
    assert all(p.status == STATUS_PRIOR_YEAR for p in parts)


# --- folder cascade ---------------------------------------------------------

def test_setstatus_on_folder_cascades_to_all_descendants():
    leaf1 = Node(name="l1", id="l1", pdf_length=1, original_data=_pdf())
    leaf2 = Node(name="l2", id="l2", pdf_length=1, original_data=_pdf())
    sub = Node(name="sub", id="sub", is_folder=True, children=(leaf2,))
    folder = Node(name="f", id="f", is_folder=True, children=(leaf1, sub))
    doc = Document(Node(name="root", id="r", is_folder=True, children=(folder,)))
    out = _do(doc, {"type": "SetStatus", "node_id": "f", "status": STATUS_DONE})
    assert out.find("l1").status == STATUS_DONE
    assert out.find("l2").status == STATUS_DONE          # grandchild too
    assert out.find("sub").status == STATUS_NONE         # folders keep no own status


def test_setstatus_leaf_sets_only_that_leaf():
    doc = _two_leaves(STATUS_NONE, STATUS_NONE)
    out = _do(doc, {"type": "SetStatus", "node_id": "a", "status": STATUS_TODO})
    assert out.find("a").status == STATUS_TODO and out.find("b").status == STATUS_NONE


def test_setstatus_many_sets_all_selected():
    doc = _two_leaves(STATUS_NONE, STATUS_NONE)
    out = _do(doc, {"type": "SetStatusMany", "node_ids": ["a", "b"], "status": STATUS_DONE})
    assert out.find("a").status == STATUS_DONE and out.find("b").status == STATUS_DONE


def test_setstatus_many_cascades_folders_and_skips_missing():
    leaf1 = Node(name="l1", id="l1", pdf_length=1, original_data=_pdf())
    leaf2 = Node(name="l2", id="l2", pdf_length=1, original_data=_pdf())
    folder = Node(name="f", id="f", is_folder=True, children=(leaf2,))
    doc = Document(Node(name="root", id="r", is_folder=True, children=(leaf1, folder)))
    out = _do(doc, {"type": "SetStatusMany", "node_ids": ["l1", "f", "gone"], "status": STATUS_PRIOR_YEAR})
    assert out.find("l1").status == STATUS_PRIOR_YEAR
    assert out.find("l2").status == STATUS_PRIOR_YEAR   # folder cascaded
    assert out.find("f").status == STATUS_NONE          # folder keeps no own status


# --- compression-undecided overlay (red dot) -------------------------------

def _tree_flat(tree):
    yield tree
    for c in tree.get("children", []):
        yield from _tree_flat(c)


def _flag(api, sid, node_id):
    resp = api._doc_response_locked(sid)
    return next(n["compression_undecided"] for n in _tree_flat(resp["tree"]) if n["id"] == node_id)


def test_undecided_true_when_not_evaluated(tmp_path):
    api = CoreApi()
    sid = api.open()["session"]
    p = str(tmp_path / "undecided.pdf")
    with open(p, "wb") as f:
        f.write(_pdf())
    api.import_paths(sid, [p])
    leaf = next(n for n in api._sessions[sid].document.root.iter() if not n.is_folder)
    assert _flag(api, sid, leaf.id) is True      # never evaluated -> undecided


def test_undecided_false_when_smaller_applied(tmp_path):
    api = CoreApi()
    sid = api.open()["session"]
    p = str(tmp_path / "applied.pdf")
    with open(p, "wb") as f:
        f.write(_pdf(title="larger than its variant"))
    api.import_paths(sid, [p])
    leaf = next(n for n in api._sessions[sid].document.root.iter() if not n.is_folder)
    api._engine.seed_variants(leaf.original_data, {150: {"jpg": _pdf()}})
    assert api.dispatch(sid, {"type": "Compress", "node_id": leaf.id, "dpi": 150, "method": "jpg"})["ok"]
    assert _flag(api, sid, leaf.id) is False     # applied ('Lesbarkeit geprüft') -> decided


def test_undecided_false_when_no_gain_persisted():
    n = Node(name="x", id="x", pdf_length=1, original_data=_pdf(), compression_no_gain=True)
    doc = Document(Node(name="root", is_folder=True, children=(n,)))
    api = CoreApi()
    sid = api.open()["session"]
    api._sessions[sid] = DocumentSession(doc, engine=api._engine)
    assert _flag(api, sid, "x") is False          # auto-confirmed no-gain -> decided


# --- no-gain bake + persistence --------------------------------------------

def test_no_gain_is_baked_on_save_and_persists(tmp_path):
    api = CoreApi()
    sid = api.open()["session"]
    p = str(tmp_path / "src.pdf")
    with open(p, "wb") as f:
        f.write(_pdf())
    api.import_paths(sid, [p])
    leaf = next(n for n in api._sessions[sid].document.root.iter() if not n.is_folder)
    # mark the engine as 'evaluated, nothing smaller' for this source
    api._engine._mcache[(hashlib.sha1(leaf.original_data).digest(), 150)] = {}
    assert _flag(api, sid, leaf.id) is False                  # decided in-session (evaluated, empty)

    bel = str(tmp_path / "out.belegtool")
    assert api.save(sid, bel)["ok"]

    # reopen in a fresh engine (memo empty) -> the persisted flag must keep it decided
    api2 = CoreApi()
    sid2 = api2.open(path=bel)["session"]
    leaf2 = next(n for n in api2._sessions[sid2].document.root.iter() if not n.is_folder)
    assert leaf2.compression_no_gain is True
    assert _flag(api2, sid2, leaf2.id) is False               # not rebuilt, no red dot


# --- no-gain verdict is durable: it must survive cache eviction, moves, reopen ---
# Regression for: red dots reappear on incompressible docs when moving nodes / reopening.
# Root cause was that the verdict lived only in the engine's bounded (16-entry) variant
# cache; once >16 leaves were evaluated the earliest verdicts were evicted.

def test_compress_options_marks_no_gain_in_document_without_dirtying(tmp_path):
    api = CoreApi()
    sid = api.open()["session"]
    (leaf,) = _import_updfs(api, sid, tmp_path, 1)
    api._sessions[sid].mark_saved()                           # as if opened from a saved file
    api.compress_options(sid, leaf.id, 150)                   # nothing smaller -> no-gain
    node = api._sessions[sid].document.find(leaf.id)
    assert node.compression_no_gain is True                   # verdict written into the model
    assert api._sessions[sid].dirty is False                  # derived fact -> did NOT re-dirty
    assert _flag(api, sid, leaf.id) is False                  # no red dot


def test_no_gain_verdict_survives_eviction_and_move(tmp_path):
    # 20 distinct incompressible leaves > the 16-entry engine cache: the FIRST one's
    # verdict gets evicted from the cache, but must stay decided (in the model).
    api = CoreApi()
    sid = api.open()["session"]
    leaves = _import_updfs(api, sid, tmp_path, 20)
    for lf in leaves:
        api.compress_options(sid, lf.id, 150)
    first = leaves[0]
    assert _flag(api, sid, first.id) is False                 # would regress to True (evicted)

    # moving it (what re-rendered the dot in the bug report) keeps it decided
    api.dispatch(sid, {"type": "AddFolder", "parent_id": api._sessions[sid].document.root.id,
                       "name": "F", "new_id": "F"})
    api.dispatch(sid, {"type": "Move", "node_id": first.id, "new_parent_id": "F"})
    assert _flag(api, sid, first.id) is False


def test_all_no_gain_verdicts_persist_on_save_at_scale(tmp_path):
    api = CoreApi()
    sid = api.open()["session"]
    leaves = _import_updfs(api, sid, tmp_path, 20)
    for lf in leaves:
        api.compress_options(sid, lf.id, 150)

    bel = str(tmp_path / "scale.belegtool")
    assert api.save(sid, bel)["ok"]

    api2 = CoreApi()
    sid2 = api2.open(path=bel)["session"]
    reopened = [n for n in api2._sessions[sid2].document.root.iter() if not n.is_folder]
    assert len(reopened) == 20
    assert all(n.compression_no_gain is True for n in reopened)   # not just the last <=16
    assert all(_flag(api2, sid2, n.id) is False for n in reopened)


def test_compressible_leaf_is_not_marked_no_gain(tmp_path):
    # Negative control: a leaf WITH a smaller variant must NOT be flagged no-gain and
    # must keep its red dot (a decision is pending — the smaller version isn't applied).
    api = CoreApi()
    sid = api.open()["session"]
    (leaf,) = _import_updfs(api, sid, tmp_path, 1)
    api._engine.seed_variants(leaf.original_data, {150: {"jpg": b"smaller"}})
    res = api.compress_options(sid, leaf.id, 150)
    assert res["options"]                                      # a smaller method exists
    assert api._sessions[sid].document.find(leaf.id).compression_no_gain is False
    assert _flag(api, sid, leaf.id) is True                    # pending -> red dot stays


def test_rotate_clears_no_gain_and_restores_dot(tmp_path):
    api = CoreApi()
    sid = api.open()["session"]
    (leaf,) = _import_updfs(api, sid, tmp_path, 1)
    api.compress_options(sid, leaf.id, 150)
    assert _flag(api, sid, leaf.id) is False
    api.dispatch(sid, {"type": "Rotate", "node_id": leaf.id, "direction": "right"})
    assert api._sessions[sid].document.find(leaf.id).compression_no_gain is False
    assert _flag(api, sid, leaf.id) is True                    # new bytes, unevaluated -> dot


# --- API audit v2 (A-2 ... A-9)
def _tree():
    leaf = Node(name="scan", id="L", pdf_length=1, original_data=create_valid_pdf(pages=1))
    folder = Node(name="F", id="F", is_folder=True, children=(leaf,))
    return Document(Node(name="root", id="r", is_folder=True, children=(folder,)))


# --- A-3 -------------------------------------------------------------------
def test_a3_stale_no_gain_verdict_is_dropped_when_bytes_changed_mid_evaluation():
    api, sid = api_with_doc(_tree())
    new_bytes = create_valid_pdf(pages=2)

    class Eng:
        def compress_methods(self, data, dpi, cancel=None):
            api._sessions[sid].dispatch(SetNodeBytes("L", new_bytes))  # bytes replaced mid-call
            return {}

        def known_smaller(self, data):
            return False
    api._engine = Eng()
    api.compress_options(sid, "L", 150)
    node = api._sessions[sid].document.find("L")
    assert node.original_data == new_bytes
    assert node.compression_no_gain is False


# --- audit R1
def test_c3_no_gain_verdict_for_replaced_bytes_is_dropped():
    api, sid = api_with_children([leaf_with_id("L")])
    api._mark_no_gain(sid, "L", b"stale bytes")
    assert not api._sessions[sid].document.find("L").compression_no_gain
    api._mark_no_gain(sid, "L", api._sessions[sid].document.find("L").original_data)
    assert api._sessions[sid].document.find("L").compression_no_gain


# --- audit R2
def test_r2_c1_no_gain_only_from_reference_dpi(monkeypatch):
    api, sid = api_with_children([leaf_with_id("L")])
    monkeypatch.setattr(api._engine, "compress_methods", lambda data, dpi, cancel=None: {})
    flag = lambda: api._sessions[sid].document.find("L").compression_no_gain
    assert api.compress_options(sid, "L", 300)["options"] == []
    assert not flag()
    # saving after a 300-only evaluation must not bake the verdict either. R2N-1: the
    # monkeypatch above bypasses the engine memo, so record the 300-only evaluation the
    # way the real engine does — otherwise _bake_no_gain is a no-op for another reason.
    data = api._sessions[sid].document.find("L").original_data
    api._engine._mcache[(api._engine._digest(data), 300)] = {}
    assert api._engine.evaluated(data)
    baked = api._bake_no_gain(api._sessions[sid].document)
    assert not baked.find("L").compression_no_gain
    assert _flag(api, sid, "L") is True  # nor may the red dot go (audit round 82)
    api.compress_options(sid, "L", 150)
    assert flag()


# --- audit R2, follow-up
def _api_with_one_leaf():
    api = CoreApi()
    sid = api.open()["session"]
    leaf = Node(name="L", id="L", pdf_length=1, original_data=create_valid_pdf(pages=1))
    api._sessions[sid] = DocumentSession(
        Document(Node(name="root", id="r", is_folder=True, children=(leaf,))), engine=api._engine)
    return api, sid


def test_r2n_2_any_dpi_finding_a_variant_clears_no_gain(monkeypatch):
    api, sid = _api_with_one_leaf()
    flag = lambda: api._sessions[sid].document.find("L").compression_no_gain
    sizes = {}
    monkeypatch.setattr(api._engine, "compress_methods", lambda d, dpi, cancel=None: sizes)
    api.compress_options(sid, "L", 150)
    assert flag()  # nothing smaller at the reference DPI
    sizes["jpg"] = 10
    assert api.compress_options(sid, "L", 100)["options"]
    assert not flag()  # a lower DPI finds a variant -> the verdict is withdrawn
    assert not api._sessions[sid].can_undo() and not api._sessions[sid].dirty  # derived, silent
    assert api._compression_undecided(api._sessions[sid].document.find("L"))


def test_looking_again_at_the_usual_dpi_keeps_a_smaller_version_found_below(monkeypatch):
    """Audit round 83: selecting the entry again evaluates 150 DPI again, and the red dot was gone."""
    api, sid = _api_with_one_leaf()
    leaf = lambda: api._sessions[sid].document.find("L")
    api._engine._mcache[(api._engine._digest(leaf().original_data), 50)] = {"jpg": b"x"}
    monkeypatch.setattr(api._engine, "compress_methods", lambda data, dpi, cancel=None: {})
    assert api.compress_options(sid, "L", 150)["options"] == []
    assert not leaf().compression_no_gain and _flag(api, sid, "L") is True


def test_a_smaller_version_is_remembered_after_many_other_entries(monkeypatch):
    """Audit round 84: the engine keeps the versions of its last 16 evaluations only."""
    import formats.compress_pdf_bytes as compress
    monkeypatch.setattr(compress, "compress_all_methods", lambda data, dpi, **_kw: {"jpg": b"x"} if dpi == 50 else {})
    api, sid = _api_with_one_leaf()
    leaf = lambda: api._sessions[sid].document.find("L")
    assert api.compress_options(sid, "L", 50)["options"]
    for i in range(20):
        api._engine.compress_methods(b"%PDF other " + bytes([65 + i]), 150)
    assert api._engine.variants_for(leaf().original_data) == {}
    assert api.compress_options(sid, "L", 150)["options"] == []
    assert not leaf().compression_no_gain and _flag(api, sid, "L") is True
    assert not api._bake_no_gain(api._sessions[sid].document).find("L").compression_no_gain
    api._engine.forget(leaf().original_data)
    assert not api._engine.known_smaller(leaf().original_data)


# --- backend round 2026-11-28
def test_compress_failure_does_not_mark_no_gain():
    api, sid, nid = api_with_data(lines_pdf(2))

    def boom(*a, **k):
        raise RuntimeError("kaputt")
    api._engine.compress_methods = boom
    r = api.compress_options(sid, nid, 150)
    assert r["ok"] is False and r["error"] == "Komprimierung fehlgeschlagen."
    assert api._sessions[sid].document.find(nid).compression_no_gain is False


def test_compress_cancelled_does_not_mark_no_gain():
    api, sid, nid = api_with_data(lines_pdf(2))
    api._engine.compress_methods = lambda *a, **k: {}
    api._cancel_token(nid).set()
    api.compress_options(sid, nid, 150)
    assert api._sessions[sid].document.find(nid).compression_no_gain is False
