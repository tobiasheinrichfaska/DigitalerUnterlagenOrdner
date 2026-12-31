# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Structural commands + a pure reducer over the immutable Document.

Commands are **plain data** (frozen dataclasses) so they can be logged, replayed
and serialised. The reducer ``apply(doc, cmd) -> doc`` is a pure function with no
side effects — it only rearranges structure / metadata. Operations that need the
PDF engine (split/merge/compress/…) live in a separate layer (D3) so this one
stays engine-free and exhaustively unit-testable.

Invalid targets raise ``CommandError`` (uniform, catchable) rather than leaking
KeyError/ValueError from the low-level transforms.
"""

from __future__ import annotations

import dataclasses
import hashlib
from dataclasses import dataclass
from typing import Optional, Tuple, Union

from core import model
from core.model import Document, Node, STATUSES, STATUS_NONE, normalize_tag
from core.redaction import RedactionError, normalize_regions
from infra.log_config import logger

# Fixed core defaults (the model/logic layer owns these — not the UI).
DEFAULT_COMPRESSION_DPI = 150


class CommandError(Exception):
    """A command could not be applied (bad target, invalid value, …)."""


# --------------------------------------------------------------------------- #
# Command value objects (pure data)
# --------------------------------------------------------------------------- #

@dataclass(frozen=True)
class AddFolder:
    parent_id: str
    name: str = "Neuer Ordner"
    index: Optional[int] = None
    new_id: Optional[str] = None  # set for deterministic ids (tests / replay)


@dataclass(frozen=True)
class Rename:
    node_id: str
    name: str


@dataclass(frozen=True)
class SetStatus:
    node_id: str
    status: str


@dataclass(frozen=True)
class SetStatusMany:
    node_ids: Tuple[str, ...]  # set status on several at once (one undo step)
    status: str

    def __post_init__(self):
        if not isinstance(self.node_ids, tuple):
            object.__setattr__(self, "node_ids", tuple(self.node_ids))


@dataclass(frozen=True)
class SetCollapsed:
    node_id: str
    collapsed: bool


@dataclass(frozen=True)
class SetAllCollapsed:
    collapsed: bool


@dataclass(frozen=True)
class SetPeriod:
    node_id: str
    vz_start: Optional[int]
    vz_end: Optional[int]


@dataclass(frozen=True)
class SetTags:
    node_id: str
    tags: Tuple[str, ...]  # replaces the node's whole tag set (free-form labels)


@dataclass(frozen=True)
class TagMany:
    """Add or remove ONE tag across several nodes at once (one undo step), keeping
    each node's other tags. Powers multi-select tagging — SetTags replaces a whole
    set and only ever targeted a single node."""
    node_ids: Tuple[str, ...]
    tag: str
    add: bool  # True = add the tag to each node, False = remove it from each

    def __post_init__(self):
        if not isinstance(self.node_ids, tuple):
            object.__setattr__(self, "node_ids", tuple(self.node_ids))


@dataclass(frozen=True)
class SetNoGain:
    """Mark leaves as 'evaluated, nothing smaller found' (compression_no_gain=True).
    This is a DERIVED verdict, not a human edit: the API dispatches it SILENTLY (no
    undo, no dirty — see DocumentSession.apply_silent) once a compression evaluation
    yields no smaller variant, so the red 'undecided' dot stays resolved across moves
    and reopen instead of relying on the engine's bounded variant cache."""
    node_ids: Tuple[str, ...]

    def __post_init__(self):
        if not isinstance(self.node_ids, tuple):
            object.__setattr__(self, "node_ids", tuple(self.node_ids))


@dataclass(frozen=True)
class SetDatev:
    """Set (or clear) the DATEV provenance on the document ROOT — DATEV mode only.
    ``provenance`` is a dict ({doc_guid, file_id, structure_item_id, …}) or None to
    disconnect (Save As breaks the link). Set in-process by CoreApi (open from a
    checkout path / file-to-DATEV / Save As), never from the JS wire command set, so
    it is excluded from ``_COMMAND_TYPES``. Applied SILENTLY (no undo/dirty) — it is
    origin metadata, not a user edit — but it DOES change the document so a later save
    persists it (round-trips in .belegtool via the root's ``datev`` field)."""
    provenance: Optional[dict]


@dataclass(frozen=True)
class Delete:
    node_id: str


@dataclass(frozen=True)
class DeleteMany:
    node_ids: Tuple[str, ...]  # delete several at once (one undo step)

    def __post_init__(self):
        if not isinstance(self.node_ids, tuple):
            object.__setattr__(self, "node_ids", tuple(self.node_ids))


@dataclass(frozen=True)
class Move:
    node_id: str
    new_parent_id: str
    index: Optional[int] = None


@dataclass(frozen=True)
class MoveMany:
    """Move several nodes (any depth) under one folder, preserving their order.
    Nested members are de-duplicated (a node already moving inside a selected
    ancestor is skipped)."""
    node_ids: Tuple[str, ...]
    new_parent_id: str
    index: Optional[int] = None

    def __post_init__(self):
        if not isinstance(self.node_ids, tuple):
            object.__setattr__(self, "node_ids", tuple(self.node_ids))


@dataclass(frozen=True)
class InsertNodes:
    """Insert already-built nodes (e.g. freshly imported files) under a folder.
    Carries Node objects (with bytes), so it is created in-process by the import
    API and dispatched directly — it is not part of the wire/JSON command set."""
    parent_id: str
    nodes: Tuple[Node, ...]
    index: Optional[int] = None

    def __post_init__(self):
        if not isinstance(self.nodes, tuple):
            object.__setattr__(self, "nodes", tuple(self.nodes))


@dataclass(frozen=True)
class SetNodeBytes:
    """Replace a leaf's content with new PDF bytes — the PDF-Tool save-back (form-fill /
    OCR / page edit done on the bound bytes). Carries bytes, so (like InsertNodes) it is
    created in-process and never part of the wire/JSON command set. The new bytes become
    the node's *source* and the compression state is reset (mirrors Rotate)."""
    node_id: str
    data: bytes


@dataclass(frozen=True)
class GroupIntoFolder:
    """Create a new folder under ``parent_id`` and move every selected node into
    it (preserving order). The other half of "merge": keeps the nodes as separate
    documents inside a folder instead of concatenating them into one PDF."""
    node_ids: Tuple[str, ...]
    parent_id: str
    name: str = "Neue Gruppe"
    new_id: Optional[str] = None
    index: Optional[int] = None

    def __post_init__(self):
        if not isinstance(self.node_ids, tuple):
            object.__setattr__(self, "node_ids", tuple(self.node_ids))


# --- engine-backed commands (single-node; D3a) -----------------------------

@dataclass(frozen=True)
class Compress:
    node_id: str
    dpi: int = DEFAULT_COMPRESSION_DPI
    method: Optional[str] = None  # jpg/png/pikepdf; None = best


@dataclass(frozen=True)
class Commit:
    node_id: str


@dataclass(frozen=True)
class Reset:
    node_id: str


@dataclass(frozen=True)
class Rotate:
    node_id: str
    direction: str = "right"  # "right" | "left" | "180"


@dataclass(frozen=True)
class Redact:
    """Burn black boxes into a leaf (redaction). ``regions`` = ``(page, x0, y0, x1, y1)`` in
    fractions of the visible page (see core.redaction); ``markers`` = strings that must NOT
    survive anywhere in the result (engine self-check). ``in_place=False`` inserts the redacted
    version next to the original (undoable); ``in_place=True`` replaces the bytes and may only be
    applied through ``DocumentSession.apply_irreversible`` (undo history would keep the secret)."""
    node_id: str
    regions: Tuple = ()
    rasterize_all: bool = False
    markers: Tuple[str, ...] = ()
    in_place: bool = False

    def __post_init__(self):
        if isinstance(self.regions, (list, tuple)):
            object.__setattr__(self, "regions", tuple(
                tuple(r) if isinstance(r, (list, tuple)) else r for r in self.regions))
        ms = self.markers if isinstance(self.markers, (list, tuple)) else ()
        object.__setattr__(self, "markers", tuple(m for m in ms if isinstance(m, str) and m))
        object.__setattr__(self, "rasterize_all", bool(self.rasterize_all))
        object.__setattr__(self, "in_place", bool(self.in_place))


# --- engine-backed multi-node commands (D3b) -------------------------------

@dataclass(frozen=True)
class Split:
    node_id: str  # a leaf -> one page-leaf per page


@dataclass(frozen=True)
class SplitInto:
    """Split a leaf into chunks of ``size`` pages (size=1 -> per page). When
    ``into_folder`` is set, the parts go into a NEW folder named after the node;
    otherwise they replace the node in place."""
    node_id: str
    size: int = 1
    into_folder: bool = False


@dataclass(frozen=True)
class Merge:
    node_ids: Tuple[str, ...]  # >= 2 sibling leaves -> one leaf

    def __post_init__(self):
        if not isinstance(self.node_ids, tuple):
            object.__setattr__(self, "node_ids", tuple(self.node_ids))


Command = Union[AddFolder, Rename, SetStatus, SetStatusMany, SetCollapsed, SetAllCollapsed, SetPeriod, SetTags,
                TagMany, SetNoGain, SetDatev, Delete, DeleteMany, Move, MoveMany, GroupIntoFolder, InsertNodes,
                SetNodeBytes, Compress, Commit, Reset, Rotate, Redact, Split, SplitInto, Merge]

# Wire/JSON-serialisable commands (command_from_dict). InsertNodes is deliberately
# excluded — it carries Node objects with bytes and is only dispatched in-process.
_COMMAND_TYPES = {c.__name__: c for c in (
    AddFolder, Rename, SetStatus, SetStatusMany, SetCollapsed, SetAllCollapsed, SetPeriod, SetTags, TagMany, SetNoGain,
    Delete, DeleteMany, Move, MoveMany, GroupIntoFolder, Compress, Commit, Reset, Rotate, Redact, Split, SplitInto, Merge,
)}

# Commands that may add entries.
_GROWING = (AddFolder, GroupIntoFolder, InsertNodes, Redact, Split, SplitInto)

_ROTATE_ANGLES = {"right": 90, "left": -90, "180": 180}


# --------------------------------------------------------------------------- #
# Reducer
# --------------------------------------------------------------------------- #

_HANDLERS = {}


def _handler(cmd_type):
    def deco(fn):
        _HANDLERS[cmd_type] = fn
        return fn
    return deco


def apply(doc: Document, cmd: Command, engine=None) -> Document:
    """Apply a command, returning a new Document. Pure given the engine.

    Structural commands ignore ``engine``; engine-backed commands
    (Compress/Rotate/…) require it and raise CommandError if it is missing.
    """
    handler = _HANDLERS.get(type(cmd))
    if handler is None:
        raise CommandError(f"unknown command: {type(cmd).__name__}")
    new = handler(doc, cmd, engine)
    if isinstance(cmd, _GROWING) and sum(1 for _ in new.root.iter()) - 1 > model.MAX_NODES:
        raise CommandError(f"Zu viele Einträge im Dokument (höchstens {model.MAX_NODES}) – "
                           "bitte auf mehrere Dokumente verteilen")
    return new


def apply_all(doc: Document, cmds, engine=None) -> Document:
    """Fold a sequence of commands over a document."""
    for cmd in cmds:
        doc = apply(doc, cmd, engine)
    return doc


def _merge_compression_state(nodes):
    """Hypothetical compression outcome of merging ``nodes``:
    ``(preserves, dpi_current, no_compression)``. Same DPI on all-compressed leaves
    keeps the merged compression; otherwise it is dropped and no_compression set."""
    dpi_set = {n.dpi_current for n in nodes if n.is_compressed and n.dpi_current is not None}
    all_compressed = all(n.is_compressed for n in nodes)
    no_compression = any(n.no_compression for n in nodes) or len(dpi_set) > 1
    preserves = (not no_compression) and all_compressed and len(dpi_set) == 1
    return preserves, (next(iter(dpi_set)) if preserves else None), no_compression


# --- validation helpers ----------------------------------------------------

def _require(doc: Document, node_id: str) -> Node:
    node = doc.find(node_id)
    if node is None:
        raise CommandError(f"node not found: {node_id}")
    return node


def _require_folder(doc: Document, node_id: str) -> Node:
    node = _require(doc, node_id)
    if not node.is_folder:
        raise CommandError(f"not a folder: {node_id}")
    return node


def _reject_root(doc: Document, node_id: str, what: str) -> None:
    if node_id == doc.root.id:
        raise CommandError(f"cannot {what} the root node")


def _require_leaf(doc: Document, node_id: str) -> Node:
    node = _require(doc, node_id)
    if node.is_folder:
        raise CommandError(f"not a leaf document: {node_id}")
    return node


def _require_engine(engine):
    if engine is None:
        raise CommandError("this command requires a PDF engine")
    return engine


def _require_free_id(doc: Document, new_id) -> None:
    """R5-F2: a caller-supplied node id must not collide (ids key engine/render/variants)."""
    if new_id and doc.find(new_id) is not None:
        raise CommandError("Knoten-ID bereits vergeben.")


# --- handlers --------------------------------------------------------------

MAX_NAME_LEN = 1000  # S-3 (r20): bound a hostile/pasted name (UI names are far shorter)


def _check_name(name) -> None:
    """S-3 (r20): wire commands are untyped JSON — a non-str name used to be accepted and
    made save()/export() fail later ("can only concatenate str")."""
    if not isinstance(name, str):
        raise CommandError("name must be a string")
    if len(name) > MAX_NAME_LEN:
        raise CommandError("Der Name ist zu lang.")


def _check_new_id(doc: Document, new_id) -> None:
    """S-3 (r20): a caller-supplied folder id must be a fresh str — an existing/root id
    would put duplicate ids into the live tree."""
    if new_id is None or new_id == "":
        return
    if not isinstance(new_id, str):
        raise CommandError("new_id must be a string")
    if len(new_id) > 200 or any(n.id == new_id for n in doc.root.iter()):
        raise CommandError("new_id already exists or is invalid")

@_handler(AddFolder)
def _add_folder(doc: Document, cmd: AddFolder, engine=None) -> Document:
    _require_folder(doc, cmd.parent_id)
    _check_name(cmd.name)
    _require_free_id(doc, cmd.new_id)
    _check_new_id(doc, cmd.new_id)
    if not (cmd.name or "").strip():  # AC-1: same rule as Rename (UI pre-fills "Neuer Ordner")
        raise CommandError("Der Name darf nicht leer sein.")
    folder = Node(name=cmd.name, is_folder=True,
                  **({"id": cmd.new_id} if cmd.new_id else {}))
    return doc.insert_child(cmd.parent_id, folder, cmd.index)


@_handler(Rename)
def _rename(doc: Document, cmd: Rename, engine=None) -> Document:
    _require(doc, cmd.node_id)
    _check_name(cmd.name)
    name = cmd.name.strip()  # R7-L5: whitespace-only is empty
    if not name:
        raise CommandError("Der Name darf nicht leer sein.")
    return doc.update_node(cmd.node_id, name=name)


def _apply_status(doc: Document, node_id: str, status: str) -> Document:
    """Set status on one node. A folder CASCADES to every descendant document
    (children, grandchildren, …); folders carry no own status dot.

    The cascade rebuilds the tree ONCE: one update_node per descendant leaf was
    O(leaves·tree) on big folders (audit 2026-11-03, L8)."""
    node = _require(doc, node_id)
    if not node.is_folder:
        return doc.update_node(node_id, status=status)
    targets = {n.id for n in node.iter() if not n.is_folder and n.status != status}
    if not targets:
        return doc

    def rec(n: Node) -> Node:
        kids = tuple(rec(c) for c in n.children)
        same_kids = all(nc is oc for nc, oc in zip(kids, n.children))
        if n.id in targets:
            return dataclasses.replace(n, status=status, children=kids)
        if same_kids:
            return n
        return dataclasses.replace(n, children=kids)

    return Document(rec(doc.root))


@_handler(SetStatus)
def _set_status(doc: Document, cmd: SetStatus, engine=None) -> Document:
    if cmd.status not in STATUSES:
        raise CommandError(f"invalid status: {cmd.status!r}")
    return _apply_status(doc, cmd.node_id, cmd.status)


@_handler(SetStatusMany)
def _set_status_many(doc: Document, cmd: SetStatusMany, engine=None) -> Document:
    if cmd.status not in STATUSES:
        raise CommandError(f"invalid status: {cmd.status!r}")
    # de-dupe; skip ids already gone (e.g. stale selection). One undoable step; a folder
    # in the selection cascades to its contents.
    # PF-3: ONE tree pass (was one full rebuild per id). Sequential semantics are
    # preserved: a folder cascades to its descendant leaves, a leaf id sets itself.
    index = _node_index(doc)
    targets: dict = {}
    for nid in dict.fromkeys(cmd.node_ids):
        node = index.get(nid)
        if node is None:
            continue
        if node.is_folder:
            for d in node.iter():
                if not d.is_folder and d.status != cmd.status:
                    targets[d.id] = {"status": cmd.status}
        else:
            targets[nid] = {"status": cmd.status}
    return doc.update_nodes(targets) if targets else doc


@_handler(SetCollapsed)
def _set_collapsed(doc: Document, cmd: SetCollapsed, engine=None) -> Document:
    node = _require(doc, cmd.node_id)
    if not node.is_folder:
        raise CommandError("only folders can be collapsed")
    return doc.update_node(cmd.node_id, collapsed=bool(cmd.collapsed))


@_handler(SetAllCollapsed)
def _set_all_collapsed(doc: Document, cmd: SetAllCollapsed, engine=None) -> Document:
    """Collapse/expand every folder at once (one undo step)."""
    value = bool(cmd.collapsed)

    def walk(n: Node, is_root: bool) -> Node:
        kids = tuple(walk(c, False) for c in n.children)
        if n.is_folder and not is_root:
            return dataclasses.replace(n, collapsed=value, children=kids)
        return dataclasses.replace(n, children=kids)

    return Document(walk(doc.root, True))


@_handler(SetPeriod)
def _set_period(doc: Document, cmd: SetPeriod, engine=None) -> Document:
    _require(doc, cmd.node_id)
    return doc.update_node(cmd.node_id, vz_start=cmd.vz_start, vz_end=cmd.vz_end)


@_handler(SetTags)
def _set_tags(doc: Document, cmd: SetTags, engine=None) -> Document:
    """Replace a node's tag set. Tags are normalised: trimmed, empties dropped,
    deduplicated preserving first-seen order. Works on folders and leaves alike."""
    _require(doc, cmd.node_id)
    clean = tuple(dict.fromkeys(
        n for n in (normalize_tag(t) for t in cmd.tags) if n))
    return doc.update_node(cmd.node_id, tags=clean)


@_handler(TagMany)
def _tag_many(doc: Document, cmd: TagMany, engine=None) -> Document:
    """Add or remove ONE tag across several nodes (one undo step), keeping each
    node's other tags. Ids are de-duped; ids already gone (stale selection) are
    skipped; an empty/whitespace tag is a no-op. Adding an already-present tag (or
    removing an absent one) leaves that node unchanged — no duplicates, no churn."""
    tag = normalize_tag(cmd.tag)
    if not tag:
        return doc
    index = _node_index(doc)  # PF-3: one tree pass for all ids
    targets: dict = {}
    for nid in dict.fromkeys(cmd.node_ids):
        node = index.get(nid)
        if node is None:
            continue
        cur = tuple(node.tags or ())
        if cmd.add:
            if tag not in cur:
                targets[nid] = {"tags": cur + (tag,)}
        elif tag in cur:
            targets[nid] = {"tags": tuple(t for t in cur if t != tag)}
    return doc.update_nodes(targets) if targets else doc


@_handler(SetNodeBytes)
def _set_node_bytes(doc: Document, cmd: SetNodeBytes, engine=None) -> Document:
    """PDF-Tool save-back: the edited bytes become the leaf's new source; compression
    state is reset (the bytes changed, so any variant/no-gain verdict is stale).

    I-3 (QS 2026-11-04): ``pdf_length`` is recomputed from the NEW bytes. Today's
    PDF-Tool edits keep the page count, but a stale count silently corrupts the
    .belegtool on reload (the loader slices pages by it — the next leaf would start
    inside this one) once page operations exist. No engine / unreadable bytes →
    keep the old count rather than guess."""
    node = _require_leaf(doc, cmd.node_id)
    if not cmd.data:
        raise CommandError("Keine Daten zum Speichern.")
    pdf_length = node.pdf_length
    if engine is not None:
        try:
            pdf_length = engine.page_count(cmd.data)
        except Exception:
            logger.warning("SetNodeBytes: Seitenzahl der neuen Bytes nicht lesbar – behalte %s",
                           pdf_length)
    return doc.update_node(cmd.node_id, original_data=cmd.data, current_data=None,
                           pdf_length=pdf_length,
                           is_compressed=False, dpi_current=None,
                           compression_method=None, compression_no_gain=False)


@_handler(SetNoGain)
def _set_no_gain(doc: Document, cmd: SetNoGain, engine=None) -> Document:
    """Flag each existing LEAF as compression_no_gain=True (folders / missing ids are
    skipped, not errors — the verdict is applied opportunistically from background
    evaluation against a possibly-stale id set). Idempotent."""
    index = _node_index(doc)  # PF-3: one tree pass
    targets = {}
    for nid in dict.fromkeys(cmd.node_ids):
        node = index.get(nid)
        if node is not None and not node.is_folder and not node.compression_no_gain:
            targets[nid] = {"compression_no_gain": True}
    return doc.update_nodes(targets) if targets else doc


@_handler(SetDatev)
def _set_datev(doc: Document, cmd: SetDatev, engine=None) -> Document:
    """Set/clear the DATEV provenance on the ROOT node (idempotent)."""
    return doc.update_node(doc.root.id, datev=cmd.provenance)


@_handler(Delete)
def _delete(doc: Document, cmd: Delete, engine=None) -> Document:
    _require(doc, cmd.node_id)
    _reject_root(doc, cmd.node_id, "delete")
    return doc.remove_node(cmd.node_id)


@_handler(DeleteMany)
def _delete_many(doc: Document, cmd: DeleteMany, engine=None) -> Document:
    pmap = _parent_id_map(doc.root)  # PF-3: one map instead of find+parent_of per id
    ids = [i for i in dict.fromkeys(cmd.node_ids) if i in pmap]
    # The UI must resolve parent/child overlaps to a clean set first; a "mixed"
    # selection (a folder AND an item inside it) is rejected, never guessed.
    # One parent map instead of pairwise parent_of chains: the old check was
    # O(k²·depth·n) and ran under the CoreApi lock (audit 2026-11-03, L4).
    id_set = set(ids)
    for i in ids:
        for pid in _ancestor_ids(pmap, i):
            if pid in id_set:  # an ancestor of i is selected too
                raise CommandError("Gemischte Auswahl: ein Ordner und ein darin liegender Eintrag sind beide ausgewählt.")
    return doc.remove_nodes(ids) if ids else doc  # one pass (R5-S2), same result as k remove_node calls


@_handler(Move)
def _move(doc: Document, cmd: Move, engine=None) -> Document:
    node = _require(doc, cmd.node_id)
    _require_folder(doc, cmd.new_parent_id)
    _reject_root(doc, cmd.node_id, "move")
    if node.find(cmd.new_parent_id) is not None:
        raise CommandError("Ein Eintrag kann nicht in sich selbst oder seinen eigenen Teilbaum verschoben werden.")
    return doc.move_node(cmd.node_id, cmd.new_parent_id, cmd.index)


def _ancestor_ids(pmap: dict, node_id: str):
    """Yield the ancestor ids of ``node_id`` via ``pmap``. Progress guarantee (audit r6,
    R5N-1): duplicate node ids in a (loaded) tree can turn the map into a cycle; more
    steps than map entries means a cycle → CommandError instead of an endless loop."""
    pid = pmap.get(node_id)
    steps = 0
    while pid is not None:
        steps += 1
        if steps > len(pmap):
            raise CommandError("Ungültige Baumstruktur: doppelte Knoten-IDs.")
        yield pid
        pid = pmap.get(pid)


def _node_index(doc: Document) -> dict:
    """One-pass id → Node map (replaces a ``doc.find`` tree walk per id)."""
    return {n.id: n for n in doc.root.iter()}


def _parent_id_map(root: Node) -> dict:
    """One-pass child-id → parent-id map (avoids repeated O(n) parent_of scans)."""
    out = {}
    stack = [root]
    while stack:
        n = stack.pop()
        for c in n.children:
            out[c.id] = n.id
            stack.append(c)
    return out


def _top_level_ids(doc: Document, ids):
    """Drop ids that already sit inside another selected id (so a folder + one of
    its descendants only moves the folder). O(n) via a single parent map."""
    ids = list(dict.fromkeys(ids))  # duplicate ids would move/insert the same node twice (C7/C-2)
    id_set = set(ids)
    pmap = _parent_id_map(doc.root)
    out = []
    for nid in ids:
        nested = any(pid in id_set for pid in _ancestor_ids(pmap, nid))
        if not nested:
            out.append(nid)
    # document (pre-order) order, not click order: the group keeps the order it has in the
    # tree (R3-UI-4). Ids not in the document are left out of `order` and sort last.
    order = {}
    stack = [doc.root]
    while stack:
        n = stack.pop()
        order[n.id] = len(order)
        stack.extend(reversed(n.children))
    out.sort(key=lambda i: order.get(i, len(order)))
    return out


def _validate_move_targets(doc: Document, ids, parent_id: str):
    nodes = []
    index = _node_index(doc)  # PF-3: one pass instead of a find per id
    for nid in ids:
        node = index.get(nid)
        if node is None:
            raise CommandError(f"node not found: {nid}")
        _reject_root(doc, nid, "move")
        if node.find(parent_id) is not None:
            raise CommandError("Ein Eintrag kann nicht in sich selbst oder seinen eigenen Teilbaum verschoben werden.")
        nodes.append(node)
    return nodes


@_handler(MoveMany)
def _move_many(doc: Document, cmd: MoveMany, engine=None) -> Document:
    _require_folder(doc, cmd.new_parent_id)
    ids = _top_level_ids(doc, list(cmd.node_ids))
    if not ids:
        return doc
    nodes = _validate_move_targets(doc, ids, cmd.new_parent_id)
    # `index` is in the pre-removal frame (the UI's drop position). Discount the
    # moved nodes that sit before it in the target parent, since removing them
    # shifts the slot down — so the group lands exactly where it was dropped.
    parent = doc.find(cmd.new_parent_id)
    raw = len(parent.children) if cmd.index is None else max(0, min(cmd.index, len(parent.children)))
    moved = set(ids)
    before = sum(1 for i, c in enumerate(parent.children) if c.id in moved and i < raw)
    at = raw - before
    return doc.remove_nodes(ids).insert_children(cmd.new_parent_id, nodes, at)


def _reid_colliding(node: Node, taken: set) -> Node:
    """Return ``node`` with every id that is already in ``taken`` replaced by a fresh
    one (recursively); registers all resulting ids in ``taken``. Unchanged subtrees are
    returned as-is."""
    nid = node.id
    if nid in taken:
        # deterministic (replay invariant): derived from the old id + a counter
        n = 0
        while True:
            nid = hashlib.sha1(f"{node.id}:{n}".encode()).hexdigest()[:32]
            if nid not in taken:
                break
            n += 1
    taken.add(nid)
    kids = tuple(_reid_colliding(c, taken) for c in node.children)
    if nid == node.id and all(a is b for a, b in zip(kids, node.children)):
        return node
    return dataclasses.replace(node, id=nid, children=kids)


@_handler(InsertNodes)
def _insert_nodes(doc: Document, cmd: InsertNodes, engine=None) -> Document:
    _require_folder(doc, cmd.parent_id)
    if not cmd.nodes:
        return doc
    # Imported subtrees may carry persisted uids that already exist in the document
    # (re-importing a .belegtool) — ids must stay unique, so colliding nodes get fresh
    # ids (C-1/A-1). Variants seeded under the old id simply recompute.
    taken = {n.id for n in doc.root.iter()}
    nodes = [_reid_colliding(n, taken) for n in cmd.nodes]
    for offset, node in enumerate(nodes):
        at = None if cmd.index is None else cmd.index + offset
        doc = doc.insert_child(cmd.parent_id, node, at)
    return doc


@_handler(GroupIntoFolder)
def _group_into_folder(doc: Document, cmd: GroupIntoFolder, engine=None) -> Document:
    _require_folder(doc, cmd.parent_id)
    if cmd.name is not None:
        _check_name(cmd.name)
    _require_free_id(doc, cmd.new_id)
    _check_new_id(doc, cmd.new_id)
    ids = _top_level_ids(doc, list(cmd.node_ids))
    if not ids:
        raise CommandError("Nichts zu gruppieren.")
    nodes = _validate_move_targets(doc, ids, cmd.parent_id)
    folder = Node(name=(cmd.name or "").strip() or "Neue Gruppe", is_folder=True,
                  **({"id": cmd.new_id} if cmd.new_id else {}))
    fid = folder.id
    doc = doc.insert_child(cmd.parent_id, folder, cmd.index)
    return doc.remove_nodes(ids).insert_children(fid, nodes, None)


# --- engine-backed handlers ------------------------------------------------

@_handler(Compress)
def _compress(doc: Document, cmd: Compress, engine=None) -> Document:
    node = _require_leaf(doc, cmd.node_id)
    _require_engine(engine)
    if node.no_compression:
        raise CommandError("Eintrag ist als nicht komprimierbar markiert.")
    if not node.original_data:
        raise CommandError("Eintrag hat keine Daten zum Komprimieren.")
    result = engine.compress(node.original_data, cmd.dpi, cmd.method)
    if result is None:
        # R2-C2: never a silent no-op (ok:true, no undo step) — tell the user.
        raise CommandError("Diese Methode liefert bei diesem DPI keine kleinere Fassung.")
    # R7-M1: a persisted (pre-3.11.4 / hostile) variant may have lost pages; accepting it
    # would shift every following node's pages on reload.
    if node.pdf_length and engine.page_count(result) != node.pdf_length:
        raise CommandError("Die komprimierte Fassung hat eine andere Seitenzahl und wird verworfen.")
    return doc.update_node(cmd.node_id, current_data=result,
                           is_compressed=True, dpi_current=cmd.dpi,
                           compression_method=cmd.method)


@_handler(Redact)
def _redact(doc: Document, cmd: Redact, engine=None) -> Document:
    node = _require_leaf(doc, cmd.node_id)
    _require_engine(engine)
    data = node.current_data or node.original_data  # what the user sees is what gets redacted
    if not data:
        raise CommandError("Eintrag hat keine Daten zum Schwärzen.")
    try:
        pages = engine.page_count(data)
        regions = normalize_regions(cmd.regions, pages)
        result = engine.redact(data, regions, cmd.rasterize_all, cmd.markers)
    except RedactionError as e:
        raise CommandError(str(e)) from e
    if not result or engine.page_count(result) != pages:
        raise CommandError("Die geschwärzte Fassung hat eine andere Seitenzahl und wird verworfen.")
    if not cmd.in_place:
        parent = doc.parent_of(cmd.node_id)
        copy = Node(name=f"{node.name} (geschwärzt)", status=node.status, tags=node.tags,
                    vz_start=node.vz_start, vz_end=node.vz_end, pdf_length=pages,
                    original_data=result)
        at = [c.id for c in parent.children].index(cmd.node_id) + 1
        return doc.insert_child(parent.id, copy, at)
    if node.original_data is None:  # committed node: no source exists, keep it that way
        return doc.update_node(cmd.node_id, current_data=result, pdf_length=pages)
    return doc.update_node(cmd.node_id, original_data=result, current_data=None, pdf_length=pages,
                           is_compressed=False, dpi_current=None, compression_method=None,
                           compression_no_gain=False)


@_handler(Commit)
def _commit(doc: Document, cmd: Commit, engine=None) -> Document:
    node = _require_leaf(doc, cmd.node_id)
    if node.current_data is None:
        raise CommandError("Nichts zu übernehmen (keine aktuelle/komprimierte Fassung).")
    new_dpi_original = node.dpi_current if node.dpi_current is not None else node.dpi_original
    return doc.update_node(
        cmd.node_id,
        original_data=node.current_data,
        current_data=None,
        dpi_original=new_dpi_original,
        dpi_current=None,
        is_compressed=False,
        compression_method=None,
    )


@_handler(Reset)
def _reset(doc: Document, cmd: Reset, engine=None) -> Document:
    node = _require_leaf(doc, cmd.node_id)  # folders have nothing to reset
    # A committed node reloaded from disk has no source (original dropped on save):
    # there is nothing to reset to, and clearing current_data would blank it.
    if node.original_data is None and node.current_data is not None:
        raise CommandError("Kein Original vorhanden – Zurücksetzen nicht möglich.")
    return doc.update_node(cmd.node_id, current_data=None,
                           is_compressed=False, dpi_current=None,
                           compression_method=None)


@_handler(Rotate)
def _rotate(doc: Document, cmd: Rotate, engine=None) -> Document:
    node = _require_leaf(doc, cmd.node_id)
    _require_engine(engine)
    if cmd.direction not in _ROTATE_ANGLES:
        raise CommandError(f"invalid direction: {cmd.direction!r}")
    angle = _ROTATE_ANGLES[cmd.direction]
    if node.original_data:
        rotated = engine.rotate(node.original_data, angle)
        # Rotating changes the source bytes → invalidates any compressed variant AND any
        # earlier "nothing smaller" verdict (must be re-evaluated for the new bytes).
        return doc.update_node(cmd.node_id, original_data=rotated,
                               current_data=None, is_compressed=False, dpi_current=None,
                               compression_method=None, compression_no_gain=False)
    if node.current_data:
        # Committed node (compressed, source dropped on save): rotate the compressed
        # bytes in place and stay committed — there is no source to revert to.
        rotated = engine.rotate(node.current_data, angle)
        return doc.update_node(cmd.node_id, current_data=rotated)
    raise CommandError("Eintrag hat keine Daten zum Drehen.")


def _carries_compression(node) -> bool:
    """Whether to slice the node's already-applied compression into the split parts
    (a verbatim, lossless page-copy → no recompute, same quality). Skipped for
    pikepdf-structural, whose cross-page shared resources would be duplicated per part
    (so those parts recompute from source instead)."""
    return bool(node.is_compressed and node.current_data
                and node.compression_method != "pikepdf")


def _split_meta(node, with_tags=True):
    """Metadata every split part inherits (M-2, QS 2026-11-04 — tags/VZ/dpi used to be
    silently dropped). ``with_tags=False`` for parts inside a new folder: the folder
    carries the tags (tag views inherit them; per-part tags would list every part
    separately in the tag index). Never the id or the compression flags — parts are
    new nodes and tests fix no_compression=False."""
    meta = dict(vz_start=node.vz_start, vz_end=node.vz_end, dpi_original=node.dpi_original)
    if with_tags:
        meta["tags"] = node.tags
    return meta


def _split_part(node, name, pdf_length, src_part, comp_part, with_tags=True):
    """Build one split-part node, inheriting the compressed slice when carried."""
    kw = dict(name=name, pdf_length=pdf_length, original_data=src_part, status=node.status,
              **_split_meta(node, with_tags))
    if comp_part is not None:
        kw.update(current_data=comp_part, is_compressed=True,
                  compression_method=node.compression_method, dpi_current=node.dpi_current)
    return Node(**kw)


def _split_part_committed(node, name, pdf_length, data, with_tags=True):
    """Split-part of a committed node (compressed, source already dropped on save): the
    compressed bytes are the only data, so the part stays committed — current_data set,
    no source — matching the parent's irreversible state."""
    return Node(name=name, pdf_length=pdf_length, original_data=None,
                current_data=data, is_compressed=True,
                compression_method=node.compression_method,
                dpi_current=node.dpi_current, status=node.status,
                **_split_meta(node, with_tags))


@_handler(Split)
def _split(doc: Document, cmd: Split, engine=None) -> Document:
    node = _require_leaf(doc, cmd.node_id)
    _require_engine(engine)
    parent = doc.parent_of(cmd.node_id)
    if parent is None:
        raise CommandError("Der Wurzelknoten kann nicht geteilt werden.")
    # A committed node (compressed, source dropped on save) has no original_data — split
    # its compressed current_data into committed parts. Otherwise split the source.
    committed = node.original_data is None
    source = node.original_data or node.current_data
    if not source:
        raise CommandError("Eintrag hat keine Daten zum Aufteilen.")
    parts = engine.split(source)
    if len(parts) < 2:
        raise CommandError("Das Dokument hat nur eine Seite und kann nicht geteilt werden.")
    if committed:
        new_leaves = [
            _split_part_committed(node, f"{node.name}_{i + 1}", 1, part)
            for i, part in enumerate(parts)
        ]
    else:
        # carry the applied compression (verbatim slice, same page boundaries) so parts
        # arrive pre-compressed AND editable; else parts are plain source pages.
        comp = engine.split(node.current_data) if _carries_compression(node) else None
        new_leaves = [
            _split_part(node, f"{node.name}_{i + 1}", 1, part, comp[i] if comp else None)
            for i, part in enumerate(parts)
        ]
    index = [c.id for c in parent.children].index(cmd.node_id)
    doc = doc.remove_node(cmd.node_id)
    for offset, leaf in enumerate(new_leaves):
        doc = doc.insert_child(parent.id, leaf, index + offset)
    return doc


@_handler(SplitInto)
def _split_into(doc: Document, cmd: SplitInto, engine=None) -> Document:
    node = _require_leaf(doc, cmd.node_id)
    _require_engine(engine)
    parent = doc.parent_of(cmd.node_id)
    if parent is None:
        raise CommandError("Der Wurzelknoten kann nicht geteilt werden.")
    committed = node.original_data is None
    source = node.original_data or node.current_data
    if not source:
        raise CommandError("Eintrag hat keine Daten zum Aufteilen.")
    size = max(1, int(cmd.size))
    chunks = engine.split_chunks(source, size)  # direct range copy (fast)
    if not chunks:
        raise CommandError("Das Dokument hat keine Seiten zum Teilen.")  # R7-L2
    if not cmd.into_folder and len(chunks) < 2:
        if chunks[0][1] > 1:  # R8-H15: more than one page, but part size >= page count
            raise CommandError(
                "Die Teilgröße ist nicht kleiner als die Seitenzahl des Dokuments – "
                "es würde nur ein Teil entstehen.")
        raise CommandError("Das Dokument hat nur eine Seite und kann nicht geteilt werden.")  # R7-L3
    # into_folder: the new folder carries the tags (inherited by tag views), the
    # parts only the per-node metadata — see _split_meta.
    part_tags = not cmd.into_folder
    if committed:
        new_leaves = [
            _split_part_committed(node, f"{node.name}_{i + 1}", cnt, data, with_tags=part_tags)
            for i, (data, cnt) in enumerate(chunks)
        ]
    else:
        comp = engine.split_chunks(node.current_data, size) if _carries_compression(node) else None
        new_leaves = [
            _split_part(node, f"{node.name}_{i + 1}", cnt, data, comp[i][0] if comp else None,
                        with_tags=part_tags)
            for i, (data, cnt) in enumerate(chunks)
        ]
    index = [c.id for c in parent.children].index(cmd.node_id)
    doc = doc.remove_node(cmd.node_id)
    if cmd.into_folder:
        folder = Node(name=node.name, is_folder=True, children=tuple(new_leaves),
                      tags=node.tags, vz_start=node.vz_start, vz_end=node.vz_end)
        return doc.insert_child(parent.id, folder, index)
    for offset, leaf in enumerate(new_leaves):
        doc = doc.insert_child(parent.id, leaf, index + offset)
    return doc


@_handler(Merge)
def _merge(doc: Document, cmd: Merge, engine=None) -> Document:
    _require_engine(engine)
    ids = list(dict.fromkeys(cmd.node_ids))  # C7/C-2: (a, a) must not self-merge / double the pages
    if len(ids) < 2:
        raise CommandError("Zum Zusammenführen sind mindestens zwei Einträge nötig.")
    nodes = [_require_leaf(doc, nid) for nid in ids]

    parents = {(doc.parent_of(nid).id if doc.parent_of(nid) else None) for nid in ids}
    if len(parents) != 1 or None in parents:
        raise CommandError("Die zusammenzuführenden Einträge müssen denselben übergeordneten Ordner haben.")
    parent_id = parents.pop()
    parent = doc.find(parent_id)

    # DPI-conflict invariant (see DATA_CONTRACT): differing compressed DPIs ->
    # drop compression and mark no_compression.
    preserves, dpi_current, no_compression = _merge_compression_state(nodes)
    method_set = {n.compression_method for n in nodes if n.is_compressed}
    method = next(iter(method_set)) if len(method_set) == 1 else None

    if all(n.original_data is None for n in nodes):
        # Every input is committed (compressed, source dropped on save). There is no
        # source to merge — keep the result committed: merge the compressed bytes into
        # current_data and leave original_data None. Resurrecting a fake "source" here
        # would wrongly re-enable re-compress/reset on an irreversible node. A DPI
        # mismatch can't matter (nothing to recompress), so no_compression stays False.
        merged_original = None
        current_data = engine.merge([n.current_data for n in nodes])
        is_compressed = True
        no_compression = False
        compression_method = method
        # R7-L1: is_compressed => dpi_current. On a DPI conflict keep the LOWEST (the
        # effective quality of the merged pages).
        if not preserves:
            known = [n.dpi_current for n in nodes if n.dpi_current is not None]
            dpi_current = min(known) if known else None
    else:
        # At least one node still has a source: a committed node falls back to its
        # compressed current_data so its pages aren't lost from the merged original.
        merged_original = engine.merge([n.original_data or n.current_data or b"" for n in nodes])
        if preserves:
            current_data = engine.merge([n.current_data for n in nodes])
            is_compressed = True
            compression_method = method
        else:
            current_data = None
            is_compressed = False
            compression_method = None
        # R7-M2: already-compressed pages inside the "source" must not be compressed twice.
        if any(n.is_compressed and n.original_data is None for n in nodes):
            no_compression = True

    # Status rule: all inputs share one status -> keep it; any difference -> no status.
    status_set = {n.status for n in nodes}
    merged_status = next(iter(status_set)) if len(status_set) == 1 else STATUS_NONE

    # M-2 (QS 2026-11-04): tags/VZ used to be silently dropped on merge. Tags: ordered
    # union (the merged document covers every input's topics). VZ: the spanned period
    # over all inputs that carry one.
    merged_tags = tuple(dict.fromkeys(t for n in nodes for t in n.tags))
    vz_starts = [n.vz_start for n in nodes if n.vz_start is not None]
    vz_ends = [n.vz_end for n in nodes if n.vz_end is not None]

    merged = Node(
        name=nodes[0].name,
        status=merged_status,
        tags=merged_tags,
        vz_start=min(vz_starts) if vz_starts else None,
        vz_end=max(vz_ends) if vz_ends else None,
        pdf_length=sum(n.pdf_length for n in nodes),
        original_data=merged_original,
        current_data=current_data,
        is_compressed=is_compressed,
        dpi_original=max((n.dpi_original for n in nodes if n.dpi_original is not None), default=None),
        dpi_current=dpi_current,
        no_compression=no_compression,
        compression_method=compression_method,
    )

    id_set = set(ids)
    first_pos = [c.id for c in parent.children].index(ids[0])
    insert_at = sum(1 for c in parent.children[:first_pos] if c.id not in id_set)
    for nid in ids:
        doc = doc.remove_node(nid)
    return doc.insert_child(parent_id, merged, insert_at)


# --------------------------------------------------------------------------- #
# Command serialisation (for the event log / replay)
# --------------------------------------------------------------------------- #

def command_to_dict(cmd: Command) -> dict:
    return {"type": type(cmd).__name__, **dataclasses.asdict(cmd)}


def command_from_dict(d: dict) -> Command:
    data = dict(d)
    type_name = data.pop("type")
    cmd_type = _COMMAND_TYPES.get(type_name)
    if cmd_type is None:
        raise CommandError(f"unknown command type: {type_name!r}")
    return cmd_type(**data)
