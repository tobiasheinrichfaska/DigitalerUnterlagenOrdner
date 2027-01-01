# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
import errno
import io
import uuid
import re
import json
import shutil
import stat
import datetime
from typing import Optional, List, Union
from pypdf import PdfReader, PdfWriter
from formats.own_resources import without_foreign_resources
from formats.pdf_forms import any_form, concat_pages, default_look, font_needed, layer_state
from formats.pdf_node import PDFNode
from core.model import MAX_NODES, STATUSES
import os
# NOTE: universal_importer is imported lazily inside the archive/e-mail branches
# below — it pulls in win32com/COM, pi-heif, the .msg reader (~2.6 s) which a plain
# .belegtool/PDF load does not need. Keeping it out of module import makes loading
# (and the headless core's startup) fast.
from pikepdf import open as pike_open
import pikepdf
from core.sniff import has_structure
from infra.tools import attachments_text, cut_pages, lost_pages_text, prepare_import
from infra.log_config import logger
from infra.pdf_pages import append_document, copy_pages, open_reader, page_slots, repaired_slots
from core.model import normalize_tag

# Reject pathologically deep .belegtool trees at parse time: to_dict/export/prune
# re-walk the tree recursively outside the load guard, so a hostile file could blow
# Python's recursion limit downstream. A real tree is a handful of levels deep.
_MAX_TREE_DEPTH = 200


# S-4 (r20): a structure with 100k leaves took 17 s to open and produced a 43 MiB UI response.
_MAX_NODES = MAX_NODES
# S-1 (r20): every leaf gets its OWN page slice with every shared resource copied in, so N
# leaves over one 2 MB image multiply to N x 2 MB. Cap the SUM of slice bytes: a generous
# multiple of the file size, never below the floor, never above the ceiling - but always enough
# for a large file's own pages: what a save wrote must open again (audit round 67).
_SLICE_BYTES_FLOOR = 128 * 1024 * 1024
_SLICE_BYTES_CEILING = 1024 * 1024 * 1024
_SLICE_BYTES_RATIO = 4


class StructureTooDeep(ValueError):
    """The serialized .belegtool tree nests deeper than _MAX_TREE_DEPTH."""

def create_wrapper_node(storage: 'PDFStorage', filename: str) -> PDFNode:
    """
    Erzeugt bei Bedarf einen Wrapper-Ordner für die übergebenen root.children,
    z. B. beim Import einer Einzeldatei oder wenn keine passende Ordnerstruktur vorhanden ist.
    """
    children = storage.root.children

    # A single document (e.g. a plain PDF) is imported as exactly that one node —
    # no superfluous folder wrapper around it.
    if len(children) == 1 and not children[0].is_folder:
        return children[0]

    # An archive/e-mail whose single top folder already matches the file name:
    # don't double-wrap it.
    if (
        len(children) == 1 and
        children[0].is_folder and
        children[0].name.lower() in os.path.basename(filename).lower()
    ):
        return children[0]

    # Otherwise group the imported structure under a folder named after the file.
    wrapper = PDFNode(name=os.path.splitext(os.path.basename(filename))[0], is_folder=True)
    wrapper.children = children
    for child in wrapper.children:
        child.parent = wrapper
    return wrapper

def _subtree(node: PDFNode):
    stack = [node]
    while stack:
        n = stack.pop()
        yield n
        stack.extend(n.children)


def _folder_levels(node: PDFNode) -> int:
    if not node.is_folder:
        return 0
    return 1 + max((_folder_levels(c) for c in node.children), default=0)


def _leaf_bytes(node: PDFNode) -> int:
    return sum(len(n.original_pdf_data or n.current_pdf_data or b"")
               for n in _subtree(node) if not n.is_folder)


def _expand_belegtool_members(container: PDFNode, warnings: list) -> None:
    """A .belegtool inside an archive/e-mail arrives as ONE leaf: rebuild its tree, as a
    direct import does. The container's limits apply to the whole import (entries, bytes,
    folder depth); what does not fit or is damaged stays that one leaf, with a warning."""
    from belegtool_archives import archives as limits  # constants are read at call time

    entries = sum(1 for _ in _subtree(container)) - 1
    used = _leaf_bytes(container)
    stack = [(container, 0)]
    while stack:
        folder, depth = stack.pop()
        for index, child in enumerate(folder.children):
            if child.is_folder:
                stack.append((child, depth + 1))
                continue
            data = child.original_pdf_data
            if not data or not child.name.lower().endswith(".belegtool"):
                continue
            reason = None
            if entries >= limits._ARCHIVE_MAX_MEMBERS or used >= limits._ARCHIVE_MAX_UNCOMPRESSED_BYTES:
                reason = "Limit überschritten"
            else:
                try:
                    storage = PDFStorage(data)
                    if not storage.has_structure or storage.load_warnings:
                        reason = "Datei beschädigt"
                except Exception as e:
                    logger.warning(".belegtool im Container nicht lesbar: %s", type(e).__name__)
                    reason = "Datei beschädigt"
            if reason is None:
                replacement = create_wrapper_node(storage, child.name)
                added = sum(1 for _ in _subtree(replacement))
                size = _leaf_bytes(replacement)
                if (entries - 1 + added > limits._ARCHIVE_MAX_MEMBERS
                        or used + size > limits._ARCHIVE_MAX_UNCOMPRESSED_BYTES
                        or depth + _folder_levels(replacement) > limits._MAX_TOTAL_FOLDER_DEPTH):
                    reason = "Limit überschritten"
            if reason is not None:
                warnings.append(f"{child.name}: Struktur nicht übernommen ({reason}) – als einzelner Beleg importiert")
                continue
            entries += added - 1
            used += size
            replacement.parent = folder
            folder.children[index] = replacement
    _fresh_duplicate_uids(container)  # two versions of one document share their ids: nothing is damaged


def _fresh_duplicate_uids(root: PDFNode) -> int:
    """Give every repeated uid (pre-order) a fresh one; returns how many there were."""
    seen = set()
    fixed = 0
    stack = [root]
    while stack:
        n = stack.pop()
        if n.uid in seen:
            n.uid = str(uuid.uuid4())
            fixed += 1
        seen.add(n.uid)
        stack.extend(reversed(n.children))
    return fixed


def _outline_title(node) -> str:
    return re.sub("[\ud800-\udfff]", "\ufffd", node.name)  # R6-I-4: outline strings must encode


def _carry_layers(writer: PdfWriter, sources) -> None:
    """The state (on/off) of the layers the copied pages use; see formats.pdf_forms."""
    from pypdf.generic import ArrayObject, DictionaryObject, NameObject
    every, off, rules = ArrayObject(), ArrayObject(), ArrayObject()
    for reader in sources:
        try:
            properties = reader.trailer["/Root"].get("/OCProperties")
            if properties is None:
                continue
            layers, hidden, automatic = layer_state(properties.get_object())
            used = {k[0] for k in writer._id_translated.get(id(reader), {}) if isinstance(k, tuple)}

            def copied(refs):  # only layers that came with the pages
                return ArrayObject(r.clone(writer) for r in refs if getattr(r, "idnum", None) in used)

            every += copied(layers)
            off += copied(hidden)
            rules += [DictionaryObject({NameObject("/Event"): event, NameObject("/Category"): category.clone(writer),
                                        NameObject("/OCGs"): copied(own)})
                      for event, category, own in automatic if event is not None and category is not None]
        except Exception as e:  # never lose the pages over it
            logger.warning("Ebenen nicht übernommen: %s", type(e).__name__)
    if every:
        state = DictionaryObject({NameObject("/OFF"): off, NameObject("/Order"): ArrayObject(every)})
        if rules:
            state[NameObject("/AS")] = rules
        writer._root_object[NameObject("/OCProperties")] = writer._add_object(DictionaryObject(
            {NameObject("/OCGs"): every, NameObject("/D"): state}))


def _own_fonts(resources, defaults):
    """The ``/DR`` of a form without the fonts only other entries use."""
    from pypdf.generic import DictionaryObject, NameObject
    fonts = resources.get("/Font")
    fonts = fonts.get_object() if fonts is not None else None
    if not isinstance(fonts, DictionaryObject):
        return resources
    return DictionaryObject({**resources, NameObject("/Font"): DictionaryObject(
        {name: font for name, font in fonts.items() if font_needed(name, font.get_object(), defaults)})})


def _carry_acroform(writer: PdfWriter, sources) -> None:
    """Y-6: pypdf copies pages (widgets survive) but never the catalog /AcroForm.
    Rebuild it from the widgets on the writer's pages; /DR /DA /NeedAppearances come
    from the first source form. ``sources`` = readers whose /AcroForm may be carried."""
    try:
        from pypdf.generic import (ArrayObject, BooleanObject, DictionaryObject,
                                   NameObject, TextStringObject)
        base = None
        for r in sources:
            af = r.trailer["/Root"].get("/AcroForm")
            if af is not None:
                base = af.get_object()
                break
        if base is None:
            return
        fields, seen, defaults = [], set(), {default_look(base["/DA"])} if "/DA" in base else set()
        claimed, own, cur = set(), set(), None  # names of earlier nodes / of the current node
        # page -> source node (readers are appended in page order; fallback: all one node)
        bounds, acc = [], 0
        for r in sources:
            acc += len(r.pages)
            bounds.append(acc)
        if acc != len(writer.pages):
            bounds = [len(writer.pages)]
        for pi, page in enumerate(writer.pages):
            node_idx = next((i for i, b in enumerate(bounds) if pi < b), 0)
            if node_idx != cur:
                claimed |= own
                own, cur = set(), node_idx
            for a in page.get("/Annots") or []:
                w = a.get_object()
                if w.get("/Subtype") != "/Widget":
                    continue
                top = a
                for _hop in range(64):  # R13-1: bounded against a cyclic /Parent chain
                    if "/DA" in top.get_object():
                        defaults.add(default_look(top.get_object()["/DA"]))
                    if "/Parent" not in top.get_object():
                        break
                    top = top.get_object()["/Parent"]
                key = top.idnum if hasattr(top, "idnum") and top.idnum else id(top)
                if key not in seen:
                    seen.add(key)
                    fields.append(top)
                    # Z-1: fully-qualified names must be unique across nodes, else
                    # viewers treat colliding top-level fields as ONE field.
                    tobj = top.get_object()
                    if "/T" in tobj:
                        t = str(tobj["/T"])
                        if t in claimed:
                            n = 2
                            while f"{t}_{n}" in claimed or f"{t}_{n}" in own:
                                n += 1
                            t = f"{t}_{n}"
                            tobj[NameObject("/T")] = TextStringObject(t)
                        own.add(t)
        if not fields:
            return
        form = DictionaryObject()
        form[NameObject("/Fields")] = ArrayObject(fields)
        for k in ("/DR", "/DA", "/Q", "/NeedAppearances"):
            if k in base:
                v = base[k]
                if k == "/DR":
                    v = _own_fonts(v, defaults)
                form[NameObject(k)] = v.clone(writer) if hasattr(v, "clone") and not isinstance(v, BooleanObject) else v
        writer._root_object[NameObject("/AcroForm")] = writer._add_object(form)
    except Exception as e:  # never fail a save over form metadata
        logger.warning("[save] AcroForm konnte nicht übernommen werden: %s", e)




_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_O_BINARY = getattr(os, "O_BINARY", 0)
_HEX32 = frozenset("0123456789abcdef")


def _is_uuid_hex(s: str) -> bool:
    return len(s) == 32 and set(s) <= _HEX32


def _excl_opener(path, flags):
    return os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _O_NOFOLLOW | _O_BINARY, 0o600)


def _excl_create(path: str, data: bytes = b"") -> None:
    """Create ``path`` NEW (O_EXCL, never through a symlink), mode 0600, write ``data``,
    fsync (bb3 SE-1/SE-3/SE-5)."""
    with open(path, "wb", opener=_excl_opener) as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def _regular_opener(path, flags):
    fd = os.open(path, os.O_RDONLY | _O_NOFOLLOW | _O_BINARY | getattr(os, "O_NONBLOCK", 0))
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError(errno.EINVAL, "not a regular file", path)
    except BaseException:
        os.close(fd)
        raise
    return fd


def _read_regular(path: str) -> bytes:
    """Read ``path`` only if it is a REGULAR file reached without following a symlink
    (a FIFO/device/symlink raises instead of blocking or leaking)."""
    with open(path, "rb", opener=_regular_opener) as f:
        return f.read()


def _read_marker(path: str) -> bytes:
    """Same guarantees as :func:`_read_regular`, at os level (small marker files)."""
    fd = _regular_opener(path, 0)
    with os.fdopen(fd, "rb") as f:
        return f.read(65536)


def make_private_tmp(target: str, kind: str = "tmp") -> str:
    """A NEW, unpredictable (uuid4), 0600 file next to ``target`` created O_EXCL|O_NOFOLLOW
    — never follows a pre-planted link (bb3 SE-1). Raises like open() when the directory
    takes no new files."""
    import uuid
    target, unique = os.path.abspath(target), uuid.uuid4().hex
    p = f"{target}.{kind}-{unique}"
    if len(p) > 250:  # Windows ends a path at 260 characters: a target that fits must be writable
        p = os.path.join(os.path.dirname(target), f"~{unique[:8]}.{kind}")
    with open(p, "wb", opener=_excl_opener):
        pass
    return p


def apply_original_attrs(tmp: str, target: str) -> None:
    """Right before ``tmp`` replaces ``target``: carry over the original's permission bits
    (a NEW target gets the normal umask-based mode instead of mkstemp's 0600) and, best
    effort (root/owner), uid/gid — bb3 SE-2. Windows: ``shutil.copymode`` only (the DACL /
    owner / ADS of the original are NOT carried over: out of scope, see CLAUDE.md)."""
    try:
        st = os.stat(target)
    except OSError:
        if os.name != "nt":
            um = os.umask(0)
            os.umask(um)
            try:
                os.chmod(tmp, 0o666 & ~um)
            except OSError:
                pass
        return
    try:
        shutil.copymode(target, tmp)
    except OSError:
        pass
    if hasattr(os, "chown"):
        try:
            os.chown(tmp, st.st_uid, st.st_gid)
        except (OSError, AttributeError):
            pass


def _sha256(data: bytes) -> str:
    import hashlib
    return hashlib.sha256(data).hexdigest()


def _guard_dirs(target: str):
    """Locations a guard pair may live in: next to the target, else the private per-user
    guard directory (never a shared temp dir, bb3 SE-3)."""
    yield os.path.dirname(os.path.abspath(target))
    try:
        from infra import settings
        yield settings.guard_dir()
    except Exception:  # noqa: BLE001 - no private dir available: sibling only
        return


def _guard_names(target: str, d: str, u: str):
    """(bak, marker) paths of guard ``u`` inside directory ``d``."""
    if d == os.path.dirname(os.path.abspath(target)):
        base = os.path.join(d, f"{os.path.basename(target)}.{u}")
    else:
        base = os.path.join(d, u)
    return base + ".bak", base + ".swapwip"


def _find_guards(target: str):
    """Yield (bak, wip, info) for every marker file that LOOKS like one of ours for
    ``target``; ``info`` is the parsed marker dict, or None when unreadable/bogus."""
    base = os.path.basename(target)
    for d in _guard_dirs(target):
        try:
            names = os.listdir(d)
        except OSError:
            continue
        for n in names:
            if not n.endswith(".swapwip"):
                continue
            stem = n[:-len(".swapwip")]
            if d == os.path.dirname(os.path.abspath(target)):
                if not stem.startswith(base + "."):
                    continue
                u = stem[len(base) + 1:]
            else:
                u = stem
            if not _is_uuid_hex(u):
                continue
            bak, wip = _guard_names(target, d, u)
            info = None
            try:
                m = json.loads(_read_marker(wip).decode("utf-8"))
                if (isinstance(m, dict) and m.get("uuid") == u
                        and m.get("target") == target and isinstance(m.get("sha256"), str)):
                    info = m
            except Exception:  # noqa: BLE001
                info = None
            yield bak, wip, info


def _verified_bak(bak: str, info) -> Optional[bytes]:
    """The .bak's bytes iff it is a regular file whose sha256 matches the marker."""
    if not info:
        return None
    try:
        data = _read_regular(bak)
    except OSError:
        return None
    return data if _sha256(data) == info["sha256"] else None


def _is_denied(e: BaseException) -> bool:
    import errno
    return isinstance(e, PermissionError) or (
        isinstance(e, OSError) and e.errno in (errno.EACCES, errno.EPERM, errno.EROFS))


def _overwrite_in_place(path: str, data: bytes) -> None:
    with open(path, "r+b") as f:
        f.write(data)
        f.truncate()
        f.flush()
        os.fsync(f.fileno())


def _recover_interrupted(target: str) -> None:
    """R12-3: a marker left by an in-place write that failed means the target may be a
    hybrid. Restore the (good) ``.bak`` BEFORE anything may refresh it from the target;
    when that is impossible refuse, leaving the ``.bak`` untouched.
    bb3 SE-3: only a guard pair that is provably OURS is acted on — the marker must parse
    and name this target + the uuid in its file name, and the ``.bak`` must be a regular
    file whose sha256 matches the marker; anything else is ignored (foreign files are
    never written into the user's document)."""
    for bak, wip, info in list(_find_guards(target)):
        old = _verified_bak(bak, info)
        if old is None:
            if info is None:
                logger.warning("[save] ignoring unverifiable guard marker %s", wip)
            else:  # ours by name/uuid but the bak is gone/foreign: nothing to protect
                _quiet_remove(wip)
            continue
        # A marker means an in-place write never finished cleanly; whether the target
        # still happens to parse is no proof (a hybrid can), so the .bak always wins.
        try:
            _overwrite_in_place(target, old)
        except Exception as e:
            raise OSError(getattr(e, "errno", None),
                          f"{e} (vorherige Fassung: {bak})") from e
        _quiet_remove(wip)
        _quiet_remove(bak)


def _clear_stale_guard(target: str) -> None:
    """R13-3: the target was just replaced completely, so a marker (+ its ``.bak``) left by
    an earlier failed in-place write is obsolete and must never be restored over this
    newer state. bb3 SE-4: only pairs whose marker identifies them as OURS (uuid + target
    + sha256 of the ``.bak``) are removed — an unrelated ``<target>.bak`` never is."""
    for bak, wip, info in list(_find_guards(target)):
        if info is None:
            continue
        if _verified_bak(bak, info) is not None:
            _quiet_remove(bak)
        _quiet_remove(wip)


def _make_guard(target: str):
    """Create the backup copy + in-flight marker: next to the target, else (directory takes
    no new files) in the private per-user guard dir. Names carry a per-save uuid, files are
    created O_EXCL|O_NOFOLLOW with mode 0600, and the marker is JSON {uuid, sha256 of the
    bak, target}. Returns (bak, wip); leaves nothing behind on failure."""
    import uuid
    data = _read_regular(target)
    digest = _sha256(data)
    last = None
    for d in _guard_dirs(target):
        u = uuid.uuid4().hex
        bak, wip = _guard_names(target, d, u)
        try:
            _excl_create(bak, data)
            _excl_create(wip, json.dumps({"uuid": u, "sha256": digest, "target": target}).encode("utf-8"))
            return bak, wip
        except BaseException as e:
            _quiet_remove(bak)
            _quiet_remove(wip)
            too_long = isinstance(e, OSError) and len(wip) > 250  # the names in the guard dir are short
            if not _is_denied(e) and not too_long:
                raise  # e.g. ENOSPC: a full disk is no reason to switch location
            last = last or e
    raise last


def swap_file_in(tmp: str, target: str) -> None:
    """Make the finished, verified ``tmp`` become ``target`` WITHOUT ever leaving the
    previous ``target`` truncated (audit y4 IO-1/2/5). ``os.replace`` first; when that is
    refused (target held open elsewhere / read-only directory) fall back to an in-place
    write that is guarded by a ``.bak`` of the previous bytes plus an in-flight marker:
    on ANY failure (BaseException included) the original is restored and the error
    re-raised. A symlink target is resolved first. ``tmp`` is removed on success and after
    a clean restore; only if even the restore fails are ``tmp`` AND ``.bak`` kept (both
    hold a complete copy) and the raised error names the ``.bak``. A retry never refreshes
    the ``.bak`` from a possibly damaged target (marker, R12-3)."""
    target = os.path.realpath(target)
    try:
        apply_original_attrs(tmp, target)  # SE-2: mode (+uid/gid) of the original survive
        os.replace(tmp, target)  # atomic on the same NTFS volume
        _clear_stale_guard(target)  # R13-3
        return
    except (KeyboardInterrupt, SystemExit, GeneratorExit):
        _quiet_remove(tmp)
        raise
    except OSError:
        logger.warning("[save] atomic replace refused for %s – guarded in-place fallback", target)
    try:
        _recover_interrupted(target)
        with open(tmp, "rb") as f:
            data = f.read()
        had_original = os.path.exists(target)
        bak = wip = None
        if had_original:
            bak, wip = _make_guard(target)
        try:
            f = open(target, "r+b" if had_original else "wb")
        except BaseException:
            # nothing was touched: the original is intact
            if had_original:
                _quiet_remove(bak)
                _quiet_remove(wip)
            raise
    except BaseException:
        _quiet_remove(tmp)
        raise
    try:
        with f:
            f.write(data)
            f.truncate()
            f.flush()
            os.fsync(f.fileno())
    except BaseException as e:
        restored = not had_original
        if had_original:
            try:
                with open(bak, "rb") as src:
                    old = src.read()
                _overwrite_in_place(target, old)
                restored = True
            except BaseException:
                logger.error("[save] restore failed; previous version kept in %s, new in %s", bak, tmp)
        if restored:
            _quiet_remove(bak) if bak else None
            _quiet_remove(wip) if wip else None
            _quiet_remove(tmp)
            if not had_original:
                _quiet_remove(target)
        elif isinstance(e, Exception):
            raise OSError(getattr(e, "errno", None),
                          f"{e} (vorherige Fassung: {bak})") from e
        raise
    if bak:
        _quiet_remove(bak)
        _quiet_remove(wip)
    _quiet_remove(tmp)


def unique_tmp_name(target: str) -> str:
    """A NEW private temp sibling (mkstemp: unpredictable name, O_EXCL, 0600), unique per
    CALL so concurrent saves of one target can never share or delete each other's temp
    file (audit aa4 HA-1) and a pre-planted symlink is never followed (bb3 SE-1)."""
    return make_private_tmp(target, "tmp")


def write_file_atomic(target: str, data: bytes) -> None:
    """Write ``data`` to ``target`` via a fsync'd sibling temp + :func:`swap_file_in`.
    A symlink is resolved first; when no sibling temp can be created (read-only directory)
    but ``target`` is an existing file, the data is staged in the temp dir and written in
    place under the same guarded protocol (R12-1)."""
    target = os.path.realpath(target)
    try:
        tmp = unique_tmp_name(target)
    except OSError as e:
        if not (_is_denied(e) and os.path.isfile(target)):
            raise
        import tempfile
        fd, tmp = tempfile.mkstemp(prefix="belegtool-stage-")
        os.close(fd)
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
    except BaseException:
        _quiet_remove(tmp)
        raise
    swap_file_in(tmp, target)  # owns tmp from here (kept only if a restore failed)


def _quiet_remove(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


class PDFStorage:
    def __init__(self, source: Optional[Union[str, bytes, io.BytesIO]] = None):
        self.filename: Optional[str] = None
        self.import_time = datetime.datetime.now()
        self.is_dirty: bool = False
        # Degradations while LOADING a .belegtool (corrupt structure, nodes past the
        # page end, hostile pdf_length …). Loading stays tolerant, but these must
        # reach the user (CoreApi.open surfaces them and refuses to bind the path) —
        # a silently degraded open followed by Ctrl+S would destroy the original.
        self.load_warnings: List[str] = []
        # Non-degrading hints (the file loaded fine): shown to the user, never refuse the load.
        self.load_notices: List[str] = []
        # Container import only: a member lost content or structure. Shown as a warning.
        self.content_warnings: List[str] = []
        self.has_structure = False  # the loaded PDF carried /JSONStructure
        self._init_parse_state()
        self.root = PDFNode(name="root", is_folder=True)
        if source:
            self._load_pdf(source)
            self._reid_duplicate_uids()
        ext = os.path.splitext(self.filename)[1].lower() if self.filename else ""
        self.save_path: Optional[str] = self.filename if ext == ".belegtool" else None

    def _reid_duplicate_uids(self):
        """Audit r6 (R5N-1): a crafted/damaged file can persist the same node uid twice.
        Duplicates make parent maps cyclic and Delete/Move ambiguous, so every repeat
        (pre-order) gets a fresh uid; one warning is added."""
        fixed = _fresh_duplicate_uids(self.root)
        if fixed:
            self.load_warnings.append(f"Knoten-ID doppelt – {fixed} neu vergeben")

    def mark_dirty(self):
        self.is_dirty = True

    def clear_dirty(self):
        self.is_dirty = False

    def _load_pdf(self, source: Union[str, bytes, io.BytesIO]):
        if isinstance(source, str):
            self.filename = source
            with open(source, 'rb') as f:
                data = f.read()
        elif isinstance(source, bytes):
            data = source
        elif isinstance(source, io.BytesIO):
            data = source.getvalue()
        else:
            raise TypeError("Unsupported source type")


        # Strukturierter Spezialimport: ZIP oder E-Mail
        filename = self.filename.lower() if isinstance(self.filename, str) else ""

        try:
            if filename.endswith(".zip"):
                from universal_importer import extract_zip_to_structure
                from universal_importer.archives import collect_notices, collect_warnings
                with collect_notices(self.load_notices), collect_warnings(self.content_warnings):
                    struktur = extract_zip_to_structure(data)
                node = PDFNode.from_recursive_array(name=os.path.basename(self.filename), structure=struktur)
                node.konstruktor_ergebnis = "ZIP-Datei erfolgreich geladen"
                _expand_belegtool_members(node, self.content_warnings)
                self.root = PDFNode(name="root", is_folder=True)
                self.root.add_child(node)
                return

            if filename.endswith((".tar", ".tar.gz", ".tgz")):
                from universal_importer import extract_tar_to_structure
                from universal_importer.archives import collect_notices, collect_warnings
                with collect_notices(self.load_notices), collect_warnings(self.content_warnings):
                    struktur = extract_tar_to_structure(data)
                node = PDFNode.from_recursive_array(name=os.path.basename(self.filename), structure=struktur)
                node.konstruktor_ergebnis = "TAR-Archiv erfolgreich geladen"
                _expand_belegtool_members(node, self.content_warnings)
                self.root = PDFNode(name="root", is_folder=True)
                self.root.add_child(node)
                return

            if filename.endswith((".eml", ".msg")):
                from universal_importer import extract_email_to_structure
                from universal_importer.archives import collect_notices, collect_warnings
                with collect_notices(self.load_notices), collect_warnings(self.content_warnings):
                    struktur = extract_email_to_structure(data)
                node = PDFNode.from_recursive_array(name=os.path.basename(self.filename), structure=struktur)
                node.konstruktor_ergebnis = "E-Mail erfolgreich geladen"
                _expand_belegtool_members(node, self.content_warnings)
                self.root = PDFNode(name="root", is_folder=True)
                self.root.add_child(node)
                return
        except Exception as e:
            logger.warning("Strukturierter Import fehlgeschlagen (%s): %s", filename, e)
            # For genuine archive/e-mail files, surface the real cause instead of
            # silently falling through to PDF parsing (which then fails with an
            # opaque "not a PDF"). Other extensions still fall back to PDF import.
            if filename.endswith((".zip", ".tar", ".tgz", ".tar.gz", ".eml", ".msg")):
                raise
            # → Fallback auf regulären PDF-Import




        try:
            # Only the app's own exports carry an embedded /JSONStructure tree. A
            # cheap raw-bytes check avoids a full pypdf parse of every plain PDF on
            # import (that parse, not page-counting, dominated headless load time).
            # pypdf writes the marker uncompressed, so the substring is reliable
            # (asserted by test_pdf_storage_additional) — for OUR writer. H-1b
            # (QS 2026-11-04): a .belegtool rewritten by another tool (qpdf, Acrobat
            # "optimize") can move the Info dict into a compressed object stream, so
            # the raw marker vanishes while the structure is still there — for the
            # app's OWN extension always do the full metadata read (rare + already
            # paying a structure parse); only plain .pdf imports keep the fast path.
            is_belegtool = bool(self.filename and self.filename.lower().endswith(".belegtool"))
            json_str = None
            if is_belegtool or has_structure(data):
                reader = PdfReader(io.BytesIO(data))
                metadata = reader.metadata or {}
                json_data = metadata.get('/JSONStructure')
                if isinstance(json_data, bytes):
                    json_str = json_data.decode("utf-8", errors="replace")
                elif isinstance(json_data, str):
                    json_str = json_data
            if not json_str and is_belegtool:
                # a .belegtool ALWAYS carries a structure when our writer produced it —
                # a missing one means the file was damaged/stripped: degrade LOUDLY
                # (CoreApi.open won't bind the path) instead of silently flattening.
                self.load_warnings.append(
                    "Dokumentstruktur fehlt – Datei als einzelnes Dokument geladen")

            if json_str:
                self.has_structure = True
                try:
                    structure = json.loads(json_str)
                    self._parse_json_structure(structure, data)
                    return  # ✅ Struktur erfolgreich geladen
                except StructureTooDeep:
                    raise  # refuse a bomb cleanly; don't silently degrade to a single node
                except Exception as e:
                    logger.warning("JSON-Struktur ungültig oder nicht lesbar: %s", e)
                    self.load_warnings.append(
                        "Dokumentstruktur nicht lesbar – Datei als einzelnes Dokument geladen")

            # Kein oder ungültiges JSON → einfacher Import als ein Knoten.
            # Bytes only — the headless core renders/compresses on demand, and
            # node_from_pdfnode snapshots only the bytes, so any eager render or
            # compression here would be pure wasted CPU (it dominated import time
            # on large color PDFs).
            #
            # Repair malformed PDFs first (broken xref/object streams): a no-op
            # when the file already reads cleanly, so .belegtool/structured PDFs
            # (handled above) never reach this and valid plain PDFs are untouched.
            # IM-1: it must yield >=1 page that can be copied, else it is refused.
            data, encrypted, lost, attachments = prepare_import(data)
            shown = os.path.basename(self.filename) if self.filename else "PDF"
            if encrypted:
                # opened with the EMPTY user password: derived data (preview,
                # compression, export) is written decrypted, so the owner's
                # restrictions (print/copy) are lost on edit — tell the user.
                self.load_notices.append(
                    f"{shown}: verschlüsseltes PDF – Einschränkungen des Eigentümers "
                    "(Drucken/Kopieren) gehen beim Bearbeiten verloren")
            if attachments:
                self.load_notices.append(f"{shown}: {attachments_text(attachments)}")
            if lost:
                self.content_warnings.append(f"{shown}: {lost_pages_text(lost)}")
            self.root = PDFNode(name="root", is_folder=True)
            name = os.path.splitext(os.path.basename(self.filename))[0] if self.filename else "importiert"
            node = PDFNode(name=name)
            node.set_original_and_current_data(
                original_data=data,
                current_data=None,
                dpi_original=None,
                dpi_current=None,
                no_compression=False,
            )
            self.root.add_child(node)

        except Exception as e:
            if any(t in str(e) for t in ("passwortgeschützt", "keine lesbaren Seiten", "beschädigte oder ungültige")):
                raise ValueError(str(e))
            raise ValueError(f"Fehler beim Laden des PDFs: {e}")






    def _parse_json_structure(self, structure, data):
        self.root = PDFNode(name="root", is_folder=True)
        self._init_parse_state(len(data))
        root_uid = self._uid(structure.get("uid"), "root")  # R5-F3: type-checked like child uids
        if root_uid:
            self.root.uid = root_uid  # restore the root's id too (not just children)
            self._seen_uids.add(root_uid)
        if structure.get("collapsed"):
            self.root.collapsed = self._bool(structure["collapsed"])
        if structure.get("datev"):
            if isinstance(structure["datev"], dict):
                self.root.datev = structure["datev"]  # restore DATEV provenance (root only)
            else:  # u4 BP-7: a non-dict provenance would crash every DATEV consumer
                self.load_warnings.append("Ungültige DATEV-Verknüpfung ignoriert")
        # R6-I-3: the root's own status/tags/period are written by to_dict — read them back
        self.root.status = self._status(structure.get("status", ""), "root")
        self.root.vz_start = self._vz(structure.get("vz_start"))
        self.root.vz_end = self._vz(structure.get("vz_end"))
        self.root.tags = self._tags(structure.get("tags"), "root")
        current_start = [0]  # mutable Seitenzähler

        reader = None
        total_pages = 0
        repair_reason = None
        rewritten = False
        try:
            reader = PdfReader(io.BytesIO(data))
            total_pages = len(reader.pages)
        except Exception as e:
            repair_reason = str(e)
        if repair_reason is None and total_pages == 0 and self._structure_has_leaves(structure):
            # pypdf is TOLERANT of some page-tree damage (broken /Count, dangling Kids):
            # it reports 0 pages without raising — but the structure says there are
            # documents, so the tree is damaged, not empty (QS-Bewertung 2026-11-04).
            repair_reason = "0 lesbare Seiten trotz Dokumentknoten"
        if repair_reason is not None:
            # Broken page tree: try a REAL repair before degrading. sanitize_pdf is the
            # wrong tool here — it returns unchanged bytes whenever PdfReader CONSTRUCTS.
            # A full pikepdf rewrite regenerates the page tree (QS follow-up, H-1a).
            logger.warning("Seitenbaum nicht lesbar – versuche Reparatur: %s", repair_reason)
            orig_reader = reader  # None when the ORIGINAL parse already failed (B-4)
            try:
                with pike_open(io.BytesIO(data)) as pdf:
                    buf = io.BytesIO()
                    pdf.save(buf)
                repaired = buf.getvalue()
                reader = PdfReader(io.BytesIO(repaired))
                total_pages = len(reader.pages)
                if total_pages == 0:
                    raise ValueError("Reparatur ergab 0 Seiten")
            except Exception as e2:
                if orig_reader is None:
                    # H-1 (QS 2026-11-04): this used to be a silent `return` — the file
                    # opened as an EMPTY document (ok:true) and the next save destroyed
                    # the original. Degrade LOUDLY; CoreApi.open won't bind the path.
                    # (Checked against the ORIGINAL reader — B-4: the repair attempt may
                    # have reassigned `reader` before failing, which used to slip a
                    # folder-only file through without any warning.)
                    logger.error("PDF konnte nicht gelesen werden: %s", e2)
                    self.load_warnings.append(
                        "Seitenbaum nicht lesbar – Dokumentinhalt konnte nicht geladen werden")
                    return
                # the original reader works but sees 0 pages and the repair failed →
                # continue on the ORIGINAL reader; the per-node skip warnings below
                # report every loss.
                logger.warning("Reparatur fehlgeschlagen: %s", e2)
                reader = orig_reader
                total_pages = 0
            else:
                # the repaired content (NOT the on-disk file) is what `reader` now
                # serves — treat as degraded (warn, don't bind the path) so the user
                # saves the rescue as a NEW file. All slicing below reads from `reader`.
                self._warn_once("rescue", "Seitenbaum repariert – bitte als neue Datei speichern")
                rewritten = True
                self._cut = cut_pages(data)

        self._data = data
        expected = self._structure_pages(structure)
        if repair_reason is None and total_pages == expected:
            # parts split by an older version still hold the pictures of the other pages
            own = without_foreign_resources(data, least=2)
            if own is not data:
                lean = PdfReader(io.BytesIO(own))
                reader = lean if len(lean.pages) == total_pages else reader
        if total_pages < expected:
            # A page that is no page any more is left out by pypdf: without its place every later
            # document would get the pages of its neighbour (audit round 69).
            self._slots = (repaired_slots(data, total_pages, expected) if rewritten
                           else page_slots(reader, expected))
            if self._slots is not None:
                total_pages = expected
            elif total_pages:
                self.load_warnings.append(
                    "Seiten fehlen, die Zuordnung ist unsicher – bitte jeden Eintrag prüfen")

        # Parse the source PDF ONCE and reuse the reader for every node — slicing
        # used to re-parse the whole file per node (O(nodes) full parses = slow load).
        for child_data in structure.get("children", []):
            node = self._parse_node(child_data, reader, current_start, total_pages, depth=1)
            if node:
                self.root.add_child(node)

        self._data, self._rescue = b"", None
        if not isinstance(structure.get("children"), list) and not total_pages:
            # our writer always lists them, an empty document too: with the list damaged and no page
            # left nothing else would tell that this file held something (audit round 71)
            self.load_warnings.append(
                "Seitenbaum nicht lesbar – Dokumentinhalt konnte nicht geladen werden")
        if self._unreadable and not self._slice_bytes:
            raise ValueError("keine Seite einzeln lesbar")  # one entry with the whole file is better

        # H-1c (QS follow-up 2026-11-04): pages BEYOND what the structure describes used
        # to be dropped silently on the next save (externally appended/edited file).
        if current_start[0] < total_pages:
            extra = total_pages - current_start[0]
            self.load_warnings.append(
                f"{extra} Seiten mehr als die Struktur beschreibt – nicht zugeordnet")
        if self._dup_uids:  # R5N-1: repeats got a fresh uid at parse time
            self.load_warnings.append(f"Knoten-ID doppelt – {self._dup_uids} neu vergeben")
        if self._coerced:  # u4 BP-3: invalid field values were replaced by safe defaults
            self.load_warnings.append("Ungültige Felder in der Dokumentstruktur – korrigiert")

    def _append_pages_with_outline(
        self,
        writer: PdfWriter,
        node: PDFNode,
        page_offset: int = 0,
        parent_outline: Optional[object] = None
    ) -> int:
        """Fügt Seiten und Lesezeichen rekursiv in das PDF ein.

        Args:
            writer: PyPDF2 PdfWriter-Instanz zum Schreiben.
            node: Aktueller PDFNode.
            page_offset: Startseite im Writer.
            parent_outline: Optionaler Elterneintrag für verschachtelte Bookmarks.

        Returns:
            Neue Seitenzahl nach Einfügen der Inhalte.
        """
        current_page_index = page_offset
        title = _outline_title(node)

        if not node.is_folder and node.current_pdf_data:
            try:
                reader = append_document(writer, node.current_pdf_data)
            except Exception as e:  # say WHICH entry keeps the document from being saved
                raise ValueError(f"{node.name}: beschädigte oder ungültige Datei") from e
            num_pages = len(reader.pages)
            if not hasattr(writer, '_beleg_forms'):
                writer._beleg_forms = []
            writer._beleg_forms.append(reader)

            # Lesezeichen für Dokument
            outline_entry = writer.add_outline_item(
                title=title,
                page_number=current_page_index,
                parent=parent_outline
            )
            current_page_index += num_pages

        else:
            # Lesezeichen für Ordner, wenn nicht Root
            outline_entry = writer.add_outline_item(
                title=title,
                page_number=current_page_index,
                parent=parent_outline
            ) if node != self.root else None

        for child in node.children:
            current_page_index = self._append_pages_with_outline(
                writer, child, current_page_index, outline_entry
            )

        return current_page_index


    def _bytes_with_forms(self, structure_json: str) -> Optional[bytes]:
        """With form fields or layers among the leaves: the whole file, its pages and their catalog
        entries from :func:`formats.pdf_forms.concat_pages`, outline and structure added with pikepdf
        (pypdf's ``clone_from`` follows page links recursively and fails on a long linked document).
        None without them, or if that copy fails (then pypdf copies the pages)."""
        leaves = [n.current_pdf_data for n in self.get_all_nodes() if not n.is_folder and n.current_pdf_data]
        if not any_form(leaves):
            return None
        try:
            with pikepdf.open(io.BytesIO(concat_pages([(data, None) for data in leaves]))) as pdf:
                pages = len(pdf.pages)
                with pdf.open_outline(max_depth=_MAX_TREE_DEPTH) as outline:
                    if self._outline_entries(outline.root, self.root, 0, pages) != pages:
                        raise ValueError("Seitenzahl weicht ab")
                pdf.docinfo["/JSONStructure"] = pikepdf.String(structure_json)
                out = io.BytesIO()
                pdf.save(out)
                return out.getvalue()
        except Exception as e:  # never fail a save over form metadata
            logger.warning("[save] Formularfelder: Ersatzweg nach Fehler: %s", e)
            return None

    def _outline_entries(self, siblings: list, node: PDFNode, page: int, pages: int) -> int:
        """The outline of ``node`` appended to ``siblings``; returns the page after it."""
        if node is not self.root or not node.is_folder:
            # an empty folder at the end has no page of its own: it points to the last one
            entry = pikepdf.OutlineItem(_outline_title(node), min(page, pages - 1))
            siblings.append(entry)
            siblings = entry.children
        if not node.is_folder and node.current_pdf_data:  # copied with pikepdf, so counted with it
            with pikepdf.open(io.BytesIO(node.current_pdf_data), suppress_warnings=True) as pdf:
                page += len(pdf.pages)
        for child in node.children:
            page = self._outline_entries(siblings, child, page, pages)
        return page

    def to_bytes(self) -> bytes:
        """Build the .belegtool PDF bytes (pages + /JSONStructure + lossless pikepdf
        recompression) **without writing**. The single source of truth for the file
        content; ``save`` just writes these bytes, and the locked save path writes them
        through the held handle."""
        # 1. Struktur als JSON extrahieren
        structure_json = json.dumps(self.root.to_dict())

        # 2. PDF in den RAM schreiben über PdfWriter (interner Aufbau bleibt)
        raw_pdf = self._bytes_with_forms(structure_json)
        if raw_pdf is None:
            buffer = io.BytesIO()
            writer = PdfWriter()
            self._append_pages_with_outline(writer, self.root)
            sources = getattr(writer, '_beleg_forms', [])
            _carry_acroform(writer, sources)
            _carry_layers(writer, sources)
            writer.add_metadata({"/JSONStructure": structure_json})
            writer.write(buffer)
            raw_pdf = buffer.getvalue()

        # 3. Versuch: verlustfreie Re-Komprimierung via pikepdf
        try:
            with pikepdf.open(io.BytesIO(raw_pdf)) as pdf:
                optimized = io.BytesIO()
                pdf.save(
                    optimized,
                    compress_streams=True,
                    recompress_flate=True,
                    linearize=True
                )
                # always linearized, even if a few bytes larger: the page table stands at the
                # front as well, so a copy that was cut off can still be repaired
                final_pdf = optimized.getvalue()
        except Exception as e:
            logger.warning("[save] pikepdf-Komprimierung fehlgeschlagen: %s", e)
            final_pdf = raw_pdf
        return final_pdf

    def save(self, path: Optional[str] = None):
        """Speichert das PDF als Datei mit eingebetteter JSON-Struktur und vollständigem
        Outline (verlustfreie Re-Komprimierung via pikepdf, wenn sinnvoll).

        M-1 (QS 2026-11-04): the write is ATOMIC — a sibling temp file is written and
        ``os.replace``d over the target, so a crash/full disk mid-write can no longer
        destroy the previous on-disk state. When the replace is impossible (the target
        is held open by another process without FILE_SHARE_DELETE — Acrobat, a scanner)
        it falls back to the legacy in-place write rather than failing the save.
        The locked save path (BELEG_FILE_LOCK=1) is separate and keeps its .bak scheme."""
        final_pdf = self.to_bytes()
        target = path or self.filename
        if not target:
            raise ValueError("No path specified and no original filename stored.")
        write_file_atomic(target, final_pdf)

        self.clear_dirty()
        if path:
            self.save_path = path



    # NOTE: export_selection() was removed (I-2, QS 2026-11-04): the app exports
    # exclusively through formats.toc_export (CoreApi.export); the method was dead
    # code whose PDFNode.copy() silently dropped tags/collapsed/datev.

    def get_all_nodes(self) -> List[PDFNode]:
        def collect_nodes(node: PDFNode) -> List[PDFNode]:
            result = [node]
            for child in node.children:
                result.extend(collect_nodes(child))
            return result
        return collect_nodes(self.root)


    @staticmethod
    def _structure_has_leaves(structure) -> bool:
        """Whether the persisted tree contains at least one DOCUMENT node — a 0-page
        file is only plausible when it doesn't (folder-only .belegtool)."""
        def walk(children):
            for c in children:
                if not isinstance(c, dict):
                    continue
                if c.get("is_folder"):
                    if walk(c.get("children", []) or []):
                        return True
                else:
                    return True
            return False
        return walk(structure.get("children", []) or [])

    @staticmethod
    def _structure_pages(structure) -> int:
        """How many pages the documents of the persisted tree claim."""
        total, todo = 0, [structure]
        while todo:
            for c in todo.pop().get("children") or []:
                if not isinstance(c, dict):
                    continue
                length = c.get("pdf_length", 1)
                if c.get("is_folder"):
                    todo.append(c)
                elif isinstance(length, int) and not isinstance(length, bool) and length > 0:
                    total += length
        return total

    def _bool(self, value):
        """Real bool from persisted JSON; anything else is coerced + flagged (u4 BP-3)."""
        if isinstance(value, bool):
            return value
        self._coerced = True
        return bool(value) if isinstance(value, (int, float)) else False

    def _init_parse_state(self, data_len: int = 0):
        """Per-parse bookkeeping (uid dedupe, node/slice budgets, coercion flag)."""
        self._seen_uids = set()
        self._dup_uids = 0
        self._coerced = False
        self._node_count = 0
        self._slice_bytes = 0
        self._slice_cap = max(2 * data_len, min(_SLICE_BYTES_CEILING,
                                                max(_SLICE_BYTES_FLOOR, _SLICE_BYTES_RATIO * data_len)))
        self._limit_warned = set()
        self._data = b""
        self._slots = None    # page numbers by place in the file, None = damaged (see page_slots)
        self._rescue = None   # reader of the file written anew, once a page could not be copied
        self._cut = set()     # pages the reader of a file written anew holds without their content
        self._rescue_cut = set()
        self._unreadable = False

    def _common_fields(self, node, node_data, name):
        """Validated uid/status/tags shared by folders and leaves. Invalid values are
        replaced by a safe default (warning per field; duplicates counted once)."""
        uid = self._uid(node_data.get("uid"), name)
        if uid:
            if uid in self._seen_uids:  # duplicate -> keep the fresh uuid
                self._dup_uids += 1
            else:
                node.uid = uid  # restore persisted id
        self._seen_uids.add(node.uid)
        node.status = self._status(node_data.get("status", ""), name)  # default: no status
        node.tags = self._tags(node_data.get("tags"), name)

    @staticmethod
    def _vz(value):
        """Veranlagungszeitraum field from persisted JSON: int or None. Hand-edited/
        foreign files may carry other types — a later Merge spans vz via min/max, so
        mixed types would crash it (QS-Bewertung 2026-11-04). Coerce or drop; a
        non-integer number drops like the equivalent string does (B-1: 2024.5 must
        never silently truncate to 2024)."""
        if value is None or isinstance(value, bool):
            return None
        if isinstance(value, float):
            return int(value) if value.is_integer() else None
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _slice_pages(reader: PdfReader, indices, plain: bool = False) -> bytes:
        """Slice pages from an already-parsed reader (no re-parse); ``plain`` = the bare pages."""
        writer = PdfWriter()
        copy_pages(writer, reader, indices)
        if not plain:
            _carry_acroform(writer, [reader])
            _carry_layers(writer, [reader])
        buf = io.BytesIO()
        writer.write(buf)
        return buf.getvalue()

    def _leaf_pages(self, reader: PdfReader, indices: list):
        """(bytes, the pages copied, those of them that are empty now) of one document. Damage pypdf stops at costs neither the tree
        nor the other documents: the file is written anew once, then only the page itself is lost."""
        try:
            return self._slice_pages(reader, indices), indices, self._cut.intersection(indices)
        except Exception as e:
            logger.warning("Seiten nicht kopierbar – Datei neu geschrieben: %s", type(e).__name__)
        if self._rescue is None:
            rescue = open_reader(self._data, rewrite=True)
            self._rescue = rescue if len(rescue.pages) == len(reader.pages) else reader
            self._rescue_cut = cut_pages(self._data)
        self._warn_once("rescue", "Seitenbaum repariert – bitte als neue Datei speichern")
        try:
            return self._slice_pages(self._rescue, indices), indices, self._rescue_cut.intersection(indices)
        except Exception as e:
            logger.warning("Seiten auch danach nicht kopierbar: %s", type(e).__name__)
        self._unreadable = True
        good = []
        for i in indices:
            try:
                self._slice_pages(self._rescue, [i], plain=True)
                good.append(i)
            except Exception as e:
                logger.warning("Seite %d nicht lesbar: %s", i + 1, type(e).__name__)
        data = self._slice_pages(self._rescue, good, plain=True) if good else b""
        return data, good, self._rescue_cut.intersection(good)

    def _dpi(self, raw):
        """R9-E1: a persisted dpi must be a finite positive number → int, else None
        (NaN/Infinity would make the bridge response invalid JSON)."""
        import math
        if raw is None:
            return None
        if (isinstance(raw, bool) or not isinstance(raw, (int, float))
                or (isinstance(raw, float) and not math.isfinite(raw)) or raw <= 0):
            self._coerced = True
            return None
        return int(raw)

    def _tags(self, raw, name):
        """R2-03: tags must be a list of strings; anything else is dropped with a
        warning (a bare string is NOT split into characters)."""
        if not raw:
            return []
        if not isinstance(raw, list):
            self.load_warnings.append(f"{name}: Tags ungültig – verworfen")
            return []
        strs = [t for t in raw if isinstance(t, str)]
        if len(strs) != len(raw):
            self.load_warnings.append(f"{name}: ungültige Tags verworfen")
        # R7-L6: same canonical form as SetTags/TagMany (NFC, trimmed, no empties, no dups)
        return list(dict.fromkeys(n for n in (normalize_tag(t) for t in strs) if n))

    def _uid(self, raw, name):
        """R2N-3: a persisted node id must be a non-empty string (it becomes a dict key /
        variant key later; a list/dict crashed the bridge). Invalid → dropped with a
        warning, the node then simply gets a fresh id."""
        if not raw:
            return None
        if isinstance(raw, str):
            return raw
        self.load_warnings.append(f"{name}: Knoten-ID ungültig – neu vergeben")
        return None

    def _status(self, raw, name):
        if isinstance(raw, str):
            if raw in STATUSES:
                return raw
            self._coerced = True  # unknown status string -> safe default (u4 BP-3)
            return ""
        self.load_warnings.append(f"{name}: Status ungültig – verworfen")
        return ""

    def _warn_once(self, key: str, msg: str) -> None:
        if key not in self._limit_warned:
            self._limit_warned.add(key)
            self.load_warnings.append(msg)

    def _parse_node(self, node_data: dict, reader: PdfReader, current_start: List[int], total_pages: int, depth: int = 0) -> Optional['PDFNode']:
        if depth > _MAX_TREE_DEPTH:
            raise StructureTooDeep(f"Baumtiefe überschreitet das Limit von {_MAX_TREE_DEPTH} Ebenen.")
        self._node_count += 1
        if self._node_count > _MAX_NODES:
            self._warn_once("nodes", "Zu viele Einträge in der Dokumentstruktur – übrige Einträge übersprungen")
            return None
        name = node_data.get("name", "unnamed")
        if not isinstance(name, str):  # R2-03: a non-string name would crash export/TOC
            self.load_warnings.append(f"Knotenname ungültig ({name!r}) – ersetzt durch 'unnamed'")
            name = "unnamed"
        name = re.sub("[\ud800-\udfff]", "�", name)  # R6-I-4: unpaired surrogates -> U+FFFD
        is_folder = self._bool(node_data.get("is_folder", False))

        if is_folder:
            node = PDFNode(name=name, is_folder=True)
            self._common_fields(node, node_data, name)
            node.vz_start = self._vz(node_data.get("vz_start"))
            node.vz_end = self._vz(node_data.get("vz_end"))
            node.collapsed = self._bool(node_data.get("collapsed", False))
            for child_data in node_data.get("children", []):
                child_node = self._parse_node(child_data, reader, current_start, total_pages, depth + 1)
                if child_node:
                    node.add_child(child_node)
            return node

        length = node_data.get("pdf_length", 1)
        # N-4 (QS 2026-11-04): a hostile/corrupt pdf_length must never rewind the page
        # counter (negative → following nodes get DUPLICATE page slices) or crash the
        # parse into the silent one-node fallback (non-int). 0 is a legitimate value
        # (0-page leaves exist, see Known Limitations) and stays warning-free.
        if isinstance(length, bool) or not isinstance(length, int) or length < 0:
            self.load_warnings.append(f"{name}: ungültige Seitenanzahl ({length})")
            length = 0
        start = current_start[0]
        end = start + length - 1

        if length > 0 and start >= total_pages:
            logger.warning("Knoten '%s' beginnt bei Seite %d, PDF hat nur %d Seiten – übersprungen.", name, start, total_pages)
            self.load_warnings.append(f"{name}: beginnt hinter dem Seitenende – übersprungen")
            return None

        if end >= total_pages:
            # M-3a (QS 2026-11-04): this clamp used to be completely silent — the node
            # lost pages and the next save persisted the loss without any hint.
            self.load_warnings.append(f"{name}: ragt über das Seitenende hinaus – gekürzt")
            end = total_pages - 1
            length = end - start + 1

        if self._slice_bytes > self._slice_cap:
            # S-1: the budget is spent — skip (but keep the page counter aligned)
            self._warn_once("slices", "Seitendaten übersteigen das Speicherlimit – übrige Dokumente übersprungen")
            current_start[0] = end + 1
            return None
        current_start[0] = end + 1  # Seitenzähler fortschreiben
        indices = list(range(start, end + 1))
        if self._slots is not None:
            indices = [i for i in self._slots[start:end + 1] if i is not None]
        pages, copied, empty = self._leaf_pages(reader, indices)
        if len(copied) < length:
            if not copied:
                self.load_warnings.append(f"{name}: alle Seiten beschädigt – übersprungen")
                return None
            self.load_warnings.append(f"{name}: beschädigte Seiten fehlen (Anzahl: {length - len(copied)})")
            length = len(copied)
        if empty:
            self.load_warnings.append(
                f"{name}: beschädigte Seiten sind leer (Anzahl: {len(empty)}) – Originaldatei aufbewahren")
        self._slice_bytes += len(pages)

        node = PDFNode(name=name)
        self._common_fields(node, node_data, name)
        node.vz_start = self._vz(node_data.get("vz_start"))  # Veranlagungszeitraum (was dropped on reload)
        node.vz_end = self._vz(node_data.get("vz_end"))
        node.compression_no_gain = self._bool(node_data.get("compression_no_gain", False))
        is_compressed = self._bool(node_data.get("is_compressed", False))
        dpi_o = self._dpi(node_data.get("dpi_original"))
        dpi_c = self._dpi(node_data.get("dpi_current"))

        node.set_original_and_current_data(
            original_data=pages,
            current_data=None,
            dpi_original=dpi_o,
            dpi_current=dpi_c,
            no_compression=self._bool(node_data.get("no_compression", False)),
        )
        # Restore the persisted is_compressed flag instead of unconditionally resetting it.
        # set_original_and_current_data only sets is_compressed=True when current_data is
        # provided; loading from disk always passes current_data=None, so we must read the
        # flag back from the serialised structure explicitly.
        node.is_compressed = is_compressed
        cm = node_data.get("compression_method")
        node.compression_method = cm if isinstance(cm, str) else None   # R9-E1
        node.dpi_current = dpi_c    # was lost when current_data=None
        node.dpi_original = dpi_o

        # Reload coherence: a committed ("Lesbarkeit geprüft") node's persisted
        # pages ARE the chosen compression — its source was dropped on save.
        # Expose them as current_data with NO original, so the model is honest:
        # the Compress handler's `original_data` guard then blocks re-compressing
        # (double compression) and Reset has nothing to revert to.
        if is_compressed:
            node.current_pdf_data = pages
            node.original_pdf_data = None
        node.pdf_length = length
        return node


    # These three resolve parent/child overlaps in a selection. Each walks every
    # selected node's ancestor chain ONCE against an identity (id()) membership set —
    # O(n·depth) — rather than the former O(n²·depth) all-pairs `_is_descendant_of`
    # scan (F-5). Identity matches the parent-pointer `is` comparison _is_descendant_of
    # used, so behaviour is unchanged.
    @staticmethod
    def has_parent_child_conflict(nodes: List[PDFNode]) -> bool:
        """Returns True if any node in the list is an ancestor of another node in the list."""
        selected = {id(n) for n in nodes}
        for node in nodes:
            cur = node.parent
            while cur is not None:
                if id(cur) in selected:  # a selected ancestor of `node` → overlap
                    return True
                cur = cur.parent
        return False

    @staticmethod
    def filter_keep_ancestors(nodes: List[PDFNode]) -> List[PDFNode]:
        """Keep only root-level selections; remove nodes whose ancestor is also selected."""
        selected = {id(n) for n in nodes}

        def has_selected_ancestor(node: PDFNode) -> bool:
            cur = node.parent
            while cur is not None:
                if id(cur) in selected:
                    return True
                cur = cur.parent
            return False

        return [node for node in nodes if not has_selected_ancestor(node)]

    @staticmethod
    def filter_keep_descendants(nodes: List[PDFNode]) -> List[PDFNode]:
        """Keep only leaf-level selections; remove nodes whose descendant is also selected."""
        selected = {id(n) for n in nodes}
        # Mark every selected node that is an ancestor of another selected node — those
        # have a selected descendant and are the ones to drop.
        has_selected_descendant = set()
        for node in nodes:
            cur = node.parent
            while cur is not None:
                if id(cur) in selected:
                    has_selected_descendant.add(id(cur))
                cur = cur.parent
        return [node for node in nodes if id(node) not in has_selected_descendant]


