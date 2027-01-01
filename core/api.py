# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""In-process façade over the data-driven core.

JSON-able request/response, managing one ``DocumentSession`` per open document
(window). Used **directly** by the pywebview host (the single warm process) and,
via a thin transport, by the named-pipe server — so both share one implementation.

Every method returns a dict with ``ok: bool``; success carries ``session``,
``tree`` (Document JSON), ``can_undo``, ``can_redo``; failure carries ``error``.
"""

from __future__ import annotations

import dataclasses
import errno
import functools
import hashlib
import itertools
import os
import re
import shutil
import tempfile
import threading
import time
import uuid
import zlib
from collections import OrderedDict
from contextlib import contextmanager
from dataclasses import dataclass

from core import CORE_VERSION, open_policy, save_policy, sniff
from core.bridge import load_belegtool
from core.commands import _handler as _command_handler  # silent API-internal commands
from core.commands import (
    DEFAULT_COMPRESSION_DPI,
    CommandError,
    Compress,
    Redact,
    command_from_dict,
)
from core.engine import RealEngine
from core.model import Document, STATUSES
from core.redaction import MAX_REGIONS, RedactionError, normalize_regions, redaction_warnings
from core.session import DocumentSession
from infra.log_config import diag, logger
from version_info import APP_NAME


# Temp prefixes we create ourselves (R6-P4): only these are ever swept.
_STALE_TEMP_PREFIXES = ("beleg_view_", "beleg_datev_export_", "beleg_import_",
                        "belegtool_office_", "datevprobe_")


def sweep_stale_view_dirs(root=None, max_age_s=24 * 3600, now=None):
    """Best-effort startup cleanup of leftover temp dirs/files of ours (``beleg_view_*``,
    ``beleg_datev_export_*``, ``beleg_import_*``, ``belegtool_office_*``, ``datevprobe_*``;
    R6-P4). Materialized tag views are deleted when their window closes (close_session),
    the others in a ``finally`` — but a crash can strand them. Only entries older than
    ``max_age_s`` are removed, so a concurrently running instance's live work is never
    touched. Returns the removed paths."""
    import shutil
    import tempfile
    import time
    root = root or tempfile.gettempdir()
    now = now if now is not None else time.time()
    removed = []
    try:  # names only (no glob: a temp root like ``Max[1]`` would be read as a character class)
        with os.scandir(root) as it:
            found = sorted(os.path.join(root, e.name) for e in it
                           if e.name.startswith(_STALE_TEMP_PREFIXES))
    except OSError:
        return removed
    for d in found:
        try:
            if now - os.path.getmtime(d) <= max_age_s:
                continue
            if os.path.isdir(d):
                shutil.rmtree(d, ignore_errors=True)
            else:
                os.remove(d)
            removed.append(d)
        except OSError:
            continue
    return removed


DATEV_BACKUP_MAX_AGE_S = 30 * 24 * 3600


def sweep_old_datev_backups(dirs=None, max_age_s=DATEV_BACKUP_MAX_AGE_S, now=None):
    """Startup cleanup (R6-P3): delete ``datev_backup_*.pdf`` older than 30 days from the
    current backup dir AND the legacy roaming one. Pure filesystem — never imports datev."""
    import glob
    import time
    now = now if now is not None else time.time()
    if dirs is None:
        dirs = [CoreApi._datev_backup_dir(), CoreApi._legacy_datev_backup_dir()]
    removed = []
    for d in dict.fromkeys(dirs):
        for p in glob.glob(os.path.join(glob.escape(d), "datev_backup_*.pdf")):
            try:
                if now - os.path.getmtime(p) > max_age_s:
                    os.remove(p)
                    removed.append(p)
            except OSError:
                continue
    return removed


# NOTE on i18n: the German messages below (and the static error strings in CoreApi)
# are translation KEYS — the React UI localizes them via t()/localizeMessage
# (webui/src/lib/messages.js mirrors the dynamic templates). Changing the wording
# here requires updating en.js + every full-coverage language file.
def _text_leaves(value, depth: int = 0) -> list[str]:
    """Every string inside an exception's args (com_error nests its texts in tuples)."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, (tuple, list)) and depth < 4:
        return [t for v in value for t in _text_leaves(v, depth + 1)]
    return []


def _path_free_text(path: str, exc: Exception) -> str:
    """The exception's text, lower-case, with the file's own path and name cut out.

    Paths are quoted in error texts and their folder/file names must never decide the message ("Passwort-Ordner",
    "Klasse 7a"). Only the WHOLE path (any separator spelling) and the file name are cut, as whole pieces: cutting
    single folder names cut "password" apart (folder "Word", round 6) or swallowed the keyword itself (folder
    "Kennwort", round 7). The text is the exception's own string pieces, not str(exc): str(com_error) is a repr
    (doubled backslashes, "\\r" glued to the path, round 8); str(OSError) adds the file name."""
    name = os.path.basename(path)
    probe = (" ".join(_text_leaves(exc.args)) or str(exc)).lower()
    back = path.replace("/", "\\")
    spellings = {path, back, back.replace("\\", "/")}
    # Pillow (and other %r messages) quote the path as a repr inside the text: doubled backslashes (round 9)
    spellings |= {repr(p)[1:-1] for p in spellings}
    for part in sorted(spellings | {name}, key=len, reverse=True):
        if len(part) >= 4:  # a one-letter name would cut letters out of "encrypted"
            probe = re.sub(r"(?<!\w)" + re.escape(part.lower()) + r"(?!\w)", " ", probe)
    return probe


_KEPT_VERSION = re.compile(r"\(vorherige Fassung: .+\)")  # formats/pdf_storage.swap_file_in


def _write_error(path: str, exc: Exception) -> str:
    """Why writing `path` failed: in German for the usual causes, else the exception's own text."""
    if not isinstance(exc, OSError):
        return str(exc)
    failed = exc.filename if isinstance(exc.filename, str) else ""  # a part of a split export
    if os.path.splitext(failed)[1] == os.path.splitext(path)[1] and os.path.isfile(failed):
        path = failed
    folder = os.path.dirname(os.path.abspath(path))
    denied = "{name}: Im Zielordner darf nicht geschrieben werden – bitte einen anderen Ort wählen"
    if exc.errno == errno.ENOSPC:
        text = "{name}: Auf dem Laufwerk ist kein Platz mehr frei"
    elif exc.errno in (errno.EACCES, errno.EPERM, errno.EROFS, errno.EBUSY):
        text = ("{name}: Datei ist in einem anderen Programm geöffnet oder schreibgeschützt – bitte dort schließen oder einen anderen Namen wählen"
                if os.path.exists(path) else denied)
    elif exc.errno in (errno.ENOENT, errno.ENAMETOOLONG):
        # Windows says "not found" for a path that is too long and for a folder it protects
        if not os.path.isdir(folder):
            text = "{name}: Zielordner nicht gefunden – bitte einen anderen Ort wählen"
        elif exc.errno == errno.ENAMETOOLONG or len(os.path.abspath(path)) > 240:
            text = "{name}: Pfad ist zu lang – bitte einen kürzeren Namen oder anderen Ort wählen"
        else:
            text = denied
    else:
        return str(exc)
    kept = _KEPT_VERSION.search(str(exc))  # the target may be damaged then: say where the good one is
    return text.format(name=os.path.basename(path)) + (f" {kept[0]}" if kept else "")


def _friendly_import_error(path: str, exc: Exception) -> str:
    """Map a raw import exception to a clear, per-file German message."""
    name = os.path.basename(path)
    ext = os.path.splitext(path)[1].lower() or "?"
    msg = str(exc)
    # every keyword below is looked for in the text WITHOUT the path (round 12: "Klasse 7a" read as missing Office)
    low = _path_free_text(path, exc)
    # the converter's own texts (watchdog, PowerPoint, password refusal with its hint) are shown as
    # written; the watchdog ones name a password prompt only as one possible cause
    if "nicht innerhalb von" in low or "powerpnt.exe" in low or "ohne kennwort speichern" in low:
        return f"{name}: {msg}"
    if "beschädigt – nicht importiert" in low:
        # degraded .belegtool/PDF refused by _import_path — keep the detail tail; checked before the password
        # words because the tail names NODES (a node "Kennwort ELSTER", audit round 10)
        tail = msg.split("nicht importiert: ", 1)[-1]
        return f"{name}: Datei beschädigt – nicht importiert: {tail}"
    # before the COM branch: Excel refuses the dummy password with a com_error whose text names the
    # password ("Kennwort"/"password"); that is no missing Office (audit PR #81)
    if "passwort" in low or "password" in low or "encrypted" in low or "kennwort" in low:
        return f"{name}: Datei ist passwortgeschützt"
    if type(exc).__name__ == "com_error" or "dispatch" in low or "klasse" in low or "class not registered" in low:
        return f"{name}: Office-Programm zum Konvertieren nicht verfügbar (Word/Excel/PowerPoint erforderlich)"
    if "nicht unterstützt" in low or "unsupported" in low:
        return f"{name}: Dateityp {ext} wird nicht unterstützt"
    if "externe vorlage/quelle" in low:  # OOXML .rels pre-scan refusal (converters.py)
        return f"{name}: Dokument verweist auf eine externe Vorlage/Quelle und wird aus Sicherheitsgründen nicht importiert"
    if "keine lesbaren seiten" in low:  # IM-1: plain PDF without a readable page
        return f"{name}: Datei enthält keine lesbaren Seiten"
    if name.lower().endswith((".zip", ".tar", ".tgz", ".tar.gz", ".eml", ".msg")):
        return f"{name}: Archiv/E-Mail konnte nicht gelesen werden ({msg[:80]})"
    if "kein gültiges pdf" in low or "not a pdf" in low or "eof marker" in low or "startxref" in low:
        return f"{name}: beschädigte oder ungültige Datei"
    return f"{name}: {msg}"


# Files whose CONTENT is checked before anything is opened ("" = DATEV checkout names).
_SNIFFED_EXTENSIONS = (".pdf", ".belegtool", ".zip", ".eml", ".msg", "")
_TAR_SUFFIXES = (".tar", ".tgz", ".tar.gz")


def _split_name(name: str) -> tuple:
    """``os.path.splitext`` that keeps ``.tar.gz`` together (a name that is shortened must stay importable)."""
    cut = len(name) - 7 if name.lower().endswith(".tar.gz") else 0
    return (name[:cut], name[cut:]) if cut > 0 else os.path.splitext(name)


_MISMATCH_TEXT = {
    sniff.PDF: "Endung passt nicht zum Inhalt – als PDF importiert",
    sniff.ZIP: "Endung passt nicht zum Inhalt – als ZIP-Archiv importiert",
    sniff.MAIL: "Endung passt nicht zum Inhalt – als E-Mail importiert",
}
_REPAIRED_SUFFIX = " (repariert)"
_CUT_OFF_NOTE = "Datei war abgeschnitten – Seiten können fehlen oder leer sein"
_MAX_REPAIR_CANDIDATES = 8
_MAX_REPAIR_BYTES = 600 * 1024 * 1024


class _Refused(Exception):
    """A file the content check will not open; ``data`` set = a repair can be offered."""

    def __init__(self, message: str, data: bytes = None):
        super().__init__(message)
        self.data = data


def _refusal(name: str, ext: str, found, data: bytes):
    """The refusal for a sniffed file that must not be opened as PDF, else None."""
    if found.kind == sniff.EMPTY:
        return _Refused(f"{name}: Datei ist leer")
    if found.kind == sniff.DANGEROUS:
        return _Refused(f"{name}: '{name}' sieht aus wie {found.label}, "
                        f"nicht wie {ext or '.pdf'} – abgelehnt.")
    if found.defects:
        return _Refused(f"{name}: {sniff.DEFECT_TEXT[found.defects[0]]}", data)
    if found.kind == sniff.OTHER and ext in sniff.PDF_EXTENSIONS:
        return _Refused(f"{name}: beschädigte oder ungültige Datei")
    return None


def _write_file_atomic(path: str, data: bytes) -> None:
    """temp sibling + fsync + replace, so a failure mid-write never truncates the original
    (audit r1 C4). Delegates to the shared, hardened writer (IO-5/R12-1/SE-2:
    symlinks, read-only dirs, mode preservation, guarded in-place fallback)."""
    from formats.pdf_storage import write_file_atomic
    write_file_atomic(path, data)


def _reid_conflicts(doc, nodes) -> list:
    """Give every node (recursively) whose id already exists in ``doc`` — or earlier in
    ``nodes`` itself — a fresh id, so an imported ``.belegtool`` (which persists node uids)
    never creates duplicate ids (a Delete/Move on one would hit both)."""
    import dataclasses
    from core.model import new_id
    seen = {n.id for n in doc.root.iter()}

    def fix(n):
        kids = tuple(fix(c) for c in n.children)
        nid = n.id
        if nid in seen:
            nid = new_id()
        seen.add(nid)
        if nid == n.id and all(a is b for a, b in zip(kids, n.children)):
            return n
        return dataclasses.replace(n, id=nid, children=kids)

    # parents first would be needed for id order only; uniqueness is what matters
    return [fix(n) for n in nodes]


@dataclass(frozen=True)
class _ClearNoGain:
    """API-internal, SILENT counterpart of ``SetNoGain`` (R2N-2): withdraw the derived
    'nothing smaller found' verdict when a later evaluation (other DPI) finds a variant.
    Never on the JS wire (not in ``_COMMAND_TYPES``); applied via ``apply_silent``."""
    node_ids: tuple


@_command_handler(_ClearNoGain)
def _clear_no_gain(doc, cmd, engine=None):
    for nid in cmd.node_ids:
        node = doc.find(nid)
        if node is not None and not node.is_folder and node.compression_no_gain:
            doc = doc.update_node(nid, compression_no_gain=False)
    return doc


# SEC-4: bounds for untrusted numeric bridge inputs (UI sends 50-300 DPI, <=~50 pages).
MIN_DPI, MAX_DPI = 30, 600
MAX_WINDOW_COUNT = 64
MIN_BUDGET_MB, MAX_BUDGET_MB = 16, 4096


def _clamp_int(value, lo, hi, default):
    """int(value) clamped to [lo, hi]; non-numeric (or bool/NaN/inf) -> ``default``."""
    try:
        if isinstance(value, bool):
            raise ValueError
        v = int(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return max(lo, min(hi, v))


MAX_EXPORT_PARTS = 500  # sane cap on files produced by one split export


def _epoch_scoped(fn):
    """Capture the engine's forget epoch BEFORE ``fn`` reads any node bytes, so work that started
    before an irreversible redaction can never memoise the old source afterwards (audit 2 F4)."""
    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        scope = getattr(self._engine, "work_epoch", None)
        if scope is None:
            return fn(self, *args, **kwargs)
        with scope():
            return fn(self, *args, **kwargs)
    return wrapper


class CoreApi:
    def __init__(self, engine=None):
        # Lock order (never invert): CoreApi._lock → engine._dcache_lock → engine._mcache_lock.
        self._engine = engine or RealEngine()
        self._sessions = {}
        self._live_sizes = {}  # session -> (root node object, leaf-source bytes); skip re-walk when unchanged
        self._paths = {}  # session -> on-disk path (so Speichern saves in place, not Save-As)
        self._lock = threading.Lock()
        self._revs = itertools.count(1)  # numbers the document states sent to the pages
        # Per-session mutation locks (audit v2 A-4): the slow engine work of a command
        # (split/compress/merge) runs under ITS session's lock only, never under the
        # global self._lock. Lock order: _slock(session) → self._lock (never invert).
        self._slocks = {}
        self._slocks_guard = threading.Lock()
        self._untitled = 0  # counter for "Dokument N" names (process-wide)
        self._render_service = None  # lazy windowed render cache (shared across windows)
        self._pcount = {}  # (node_id, version) -> page count, to avoid re-opening the PDF
        self._degraded = set()  # sids whose open was degraded (corrupt file, path unbound)
        self._repairs = OrderedDict()  # token -> (file name, bytes, original path or None)
        self._repaired = {}  # repaired temp path -> original path, until it is opened
        self._protected = {}  # session -> damaged original a repaired copy must not overwrite
        self._redact_tokens = {}  # confirmation token -> (operation key, expiry) of an irreversible redaction
        self._purge_epoch = 0  # bumped by every irreversible redaction (stale in-flight work is dropped)
        self._vcache = OrderedDict()  # id(bytes) -> (bytes, crc32), memoised versions (LRU)
        self._compress_active = 0  # >0 while a compression runs → background prefetch yields the CPU
        self._last_seed = None  # (session, focus_id, focus_page, dpi) of the last prefetch, to resume
        self._cancel_tokens = {}  # node_id -> threading.Event, to abort an in-flight compression
        # Single-writer file lock (off by default; opt-in via BELEG_FILE_LOCK). When on,
        # opening a .belegtool holds an exclusive handle for the session's lifetime.
        self._file_lock_enabled = os.environ.get("BELEG_FILE_LOCK", "").lower() not in ("", "0", "false", "no")
        self._save_locks = {}  # normalised target path -> [Lock, refcount] (HA-1)
        self._save_locks_guard = threading.Lock()
        self._locks = {}  # session -> FileLock (only while file-lock is enabled)
        self._overwrite = save_policy.OverwriteGuard()  # opened plain PDFs: confirm + backup
        self._view_dirs = {}  # session -> temp beleg_view_* dir of its materialized view (deleted on close)
        self._view_origin = {}  # materialized view dir -> session it was cut from
        self._pending_view_dirs = set()  # materialized view dirs not yet bound to their (new) session
        self._view_touched = {}  # view_dir -> last os.utime, to rate-limit the keep-alive touch
        self._renderer_lock = threading.Lock()  # guards the lazy RenderService build
        # PDF-Tool node binding (docs/pdf-tool.md): a node opened in the PDF-Tool is
        # LOCKED in its organizer session while a pdf-tool session edits its bytes.
        self._node_locks = {}        # (owner_session, node_id) -> pdftool_session
        self._pdftool_bindings = {}  # pdftool_session -> (owner_session, node_id)
        # DATEV mode (off by default → the heavy datev package is never imported on a
        # normal launch). The live service is built lazily on first use; per-session
        # write-back baselines (opened sha256 + change_date_time) live here at runtime.
        from infra.settings import load_settings
        self._datev_mode = bool(load_settings().get("datev_mode"))
        self._datev_service = None    # the live DatevService once the connect finishes
        self._datev_baseline = {}     # session -> {open_change_dt, was_checked_out_at_open, opened_sha256}
        self._datev_busy = set()      # sessions with a running datev_file/datev_export (audit r7 D3)
        # R2-2: sessions whose last filing CREATED a DATEV document that could not be linked
        # (package result created=True, ok=False). A repeat filing/export would silently create
        # a duplicate (DokAb has no rollback) → refused unless the caller passes force_refile.
        self._datev_created_unlinked = {}
        self._datev_connect_error = None  # R2-1: text of the last failed connect (shown by datev_status)
        # The DATEV connect does a curl SSO handshake (Kerberos/NTLM → domain controller),
        # which costs 20-30 s on a domain box. It MUST NOT run on a bridge thread or it
        # freezes the UI (the v3.10.0 "startup takes 20-30 s" bug — datev_status() on mount
        # blocked on it). So the connect runs on a background daemon thread; callers that
        # only need state (datev_status) never block, and the few user-initiated ops that
        # truly need the service (checkout capture / file / write-back) wait on it briefly.
        self._datev_lock = threading.Lock()  # guards the service + connect flags below
        self._datev_connecting = False  # a background connect thread is in flight
        self._datev_attempted = False   # a connect has been started since the last mode-on (test wait signal)
        self._datev_failed = False      # the last connect failed → don't auto-retry (status polls); a
                                        # mode toggle or an explicit op (force) clears it and retries
        self._datev_clients_cache = None  # (service, epoch, monotonic ts, clients) — R12-6
        self._datev_clients_ttl = 60.0
        self._datev_connect_epoch = 0   # bumped on every mode toggle; a connect worker only adopts
                                        # its result if its captured epoch still matches (no stale adopt)
        if self._datev_mode:
            self._datev_start_connect()  # warm the connection so first use is ready

    # ----------------------------------------------------------------------
    # Render cache + windowed-prefetch coordination
    # (the stateful RenderService lives in services/; these wire it to sessions)
    # ----------------------------------------------------------------------
    def _renderer(self):
        if self._render_service is None:
            with self._renderer_lock:  # js threads race here → never build the service twice
                if self._render_service is None:
                    from services.render import render_page
                    from services.render_service import RenderService
                    from services.cpu import default_budget_for_ram, total_physical_ram
                    budget = default_budget_for_ram(total_physical_ram())
                    self._render_service = RenderService(render_page, budget_bytes=budget)
        return self._render_service

    def _count_for(self, node_id, version, data, session=None):
        # _pcount is iterated by close_session under self._lock (js threads), so the
        # read/insert here must hold it too — an unlocked insert mid-iteration raises
        # inside close_session and silently leaks the whole session.
        key = (node_id, version)
        with self._lock:
            c = self._pcount.get(key)
        if c is None:
            from services.render import page_count
            c = page_count(data)
            with self._lock:
                # The background prefetch (_seed_around.build) races close_session:
                # without this guard it re-inserted counts for an already-closed
                # document, leaking them for the process lifetime (found 2026-11-04
                # when the close path got slower). Insert only for live sessions.
                if session is None or session in self._sessions:
                    self._pcount[key] = c
        return c

    def _cancel_token(self, node_id):
        """The cancellation Event for compressions of ``node_id`` (created on demand,
        reused across that node's compress calls). Node ids are unique, so a token set
        when a node is removed never wrongly cancels a different node."""
        with self._lock:
            ev = self._cancel_tokens.get(node_id)
            if ev is None:
                ev = threading.Event()
                self._cancel_tokens[node_id] = ev
            return ev

    def _removed_node_ids(self, session, cmd):
        """All node ids a command removes (incl. descendants of a deleted folder),
        computed against the CURRENT document (before the command is applied)."""
        name = type(cmd).__name__
        if name in ("Split", "SplitInto", "Delete"):
            roots = [cmd.node_id]
        elif name in ("DeleteMany", "Merge"):
            roots = list(cmd.node_ids)
        else:
            return []
        with self._lock:
            s = self._sessions.get(session)
            doc = s.document if s else None
        if doc is None:
            return []
        ids = []
        for rid in roots:
            n = doc.find(rid)
            if n is not None:
                ids.extend(d.id for d in n.iter())  # self + descendants
        return ids

    def _kick_prewarm(self, session):
        """(Re)start the background warming around the last focus (if it still exists)
        else the first leaf — used after any change so the cache keeps filling."""
        seed = self._last_seed
        if seed and seed[0] == session:
            _, fid, fpage, dpi = seed
            with self._lock:
                s = self._sessions.get(session)
                doc = s.document if s else None
            if doc is not None and doc.find(fid) is not None:
                self._seed_around(session, fid, fpage, dpi)
                return
        self._prewarm_cache(session)

    @contextmanager
    def _compressing(self):
        """Mark a compression in progress so the background prefetch pauses and
        leaves the CPU to the (user-visible) compression."""
        with self._lock:
            self._compress_active += 1
        try:
            yield
        finally:
            with self._lock:
                self._compress_active -= 1
                resume = self._last_seed if self._compress_active == 0 else None
            if resume is not None:
                self._seed_around(*resume)  # the prefetch paused for us → resume warming

    def _version_of(self, data):
        """Memoised crc32 of bytes, keyed by object identity (the model is immutable,
        so a given bytes object is stable). The bytes are held in the cache value, so
        its id can't be reused for different bytes while cached. LRU-bounded.

        Called from BOTH the caller thread (``page_count``) and the background prefetch
        worker (``_seed_around.build``), so the ``_vcache`` get→move→set→popitem sequence
        is guarded by ``self._lock`` (the GIL makes each op atomic but not the sequence —
        F-2). The crc32 itself runs OUTSIDE the lock so a worker hashing a large PDF can't
        stall the UI thread."""
        key = id(data)
        with self._lock:
            ent = self._vcache.get(key)
            if ent is not None and ent[0] is data:
                self._vcache.move_to_end(key)
                return ent[1]
        v = zlib.crc32(data)  # outside the lock — can be a few ms on a large doc
        with self._lock:
            # another thread may have inserted the same key while we hashed → same
            # value, so an overwrite is benign; move_to_end keeps it most-recent.
            self._vcache[key] = (data, v)
            self._vcache.move_to_end(key)
            if len(self._vcache) > 64:
                self._vcache.popitem(last=False)
        return v

    def _seed_single(self, node_id, version, data, focus_page, dpi):
        """Warm just this node's window (used for transient compressed variants,
        which have no neighbours to warm)."""
        count = self._count_for(node_id, version, data)
        if count > 0:
            self._renderer().seed([(node_id, version, count)], node_id, focus_page,
                                  lambda _nid: data, dpi)

    def _seed_around(self, session, focus_id, focus_page, dpi):
        """Warm the focus node from the viewport outward, then the nearest
        neighbouring leaves (tree order), filling the cache until it's full. The
        whole enumeration/hashing runs on the background worker (via prefetch)."""
        # unlocked write is deliberate: a single atomic tuple swap, readers only
        # ever see a complete old or new value (audit 2026-06-12: benign)
        self._last_seed = (session, focus_id, focus_page, dpi)  # to resume after a pause

        def build():
            with self._lock:
                s = self._sessions.get(session)
                root = s.document.root if s else None
            if root is None:
                return [], (lambda _i: b""), focus_id, focus_page
            leaves = [n for n in root.iter()
                      if not n.is_folder and (n.current_data or n.original_data)]
            ids = [n.id for n in leaves]
            if focus_id not in ids:
                return [], (lambda _i: b""), focus_id, focus_page
            fi = ids.index(focus_id)
            # ALL leaves, ordered by distance from the focus (closest first) — so the
            # prefetch keeps warming the whole document (the fill stops at cache-full).
            order = sorted(range(len(leaves)), key=lambda j: (abs(j - fi), j))
            specs, data_map = [], {}
            for idx in order:
                n = leaves[idx]
                data = n.current_data or n.original_data
                ver = self._version_of(data)
                cnt = self._count_for(n.id, ver, data, session=session)
                if cnt > 0:
                    specs.append((n.id, ver, cnt))
                    data_map[n.id] = data
            return specs, data_map.get, focus_id, focus_page

        # pause warming while a compression runs, so it gets the CPU
        self._renderer().prefetch(build, dpi, pause_if=lambda: self._compress_active > 0)

    # ----------------------------------------------------------------------
    # Process config / identity / untitled-naming
    # ----------------------------------------------------------------------
    def _next_untitled_name(self) -> str:
        with self._lock:
            self._untitled += 1
            return f"Dokument {self._untitled}"

    # --- ops ---------------------------------------------------------------
    def config(self) -> dict:
        """Fixed core defaults the UI should use instead of hardcoding its own."""
        return {"ok": True, "default_dpi": DEFAULT_COMPRESSION_DPI, "app_name": APP_NAME,
                "statuses": list(STATUSES)}  # status vocabulary lives in the core

    def hello(self) -> dict:
        with self._lock:
            sid = self._new_locked(Document.empty())
        return {"ok": True, "session": sid, "core_version": CORE_VERSION}

    # ----------------------------------------------------------------------
    # Single-writer file lock (the stateless .bak/acquire disk-I/O policy lives
    # in infra.file_lock; here we only track which session holds which lock)
    # ----------------------------------------------------------------------
    def _should_lock(self, path) -> bool:
        return bool(self._file_lock_enabled and path)

    def _release_lock(self, session):
        with self._lock:  # pywebview dispatches JS calls on separate threads
            lock = self._locks.pop(session, None)
        if lock is not None:
            lock.release()

    # ----------------------------------------------------------------------
    # Open / session lifecycle + materialized-view temp-dir housekeeping
    # ----------------------------------------------------------------------
    def open(self, session: str = None, path: str = None) -> dict:
        import dataclasses
        lock = None
        reused_lock = False
        if self._should_lock(path):
            from infra import file_lock
            from infra.file_lock import FileInUseError
            with self._lock:
                cur = self._locks.get(session) if session else None
            if cur is not None and self._same_path(getattr(cur, "path", None), path):
                lock, reused_lock = cur, True  # A-5: reopen of our OWN locked file — our handle would deny us
            else:
                try:
                    lock = file_lock.acquire_lock(path)
                except FileInUseError:
                    return {"ok": False, "code": "in_use",
                            "error": "Diese Datei wird bereits bearbeitet und kann nur von "
                                     "einer Person gleichzeitig geöffnet werden."}
                except OSError as e:  # R6-I-1: the .bak restore failed — never load the truncated file
                    logger.warning("open: lock/restore failed for %r", path, exc_info=True)
                    return {"ok": False, "error": str(e)}
        load_warnings: list = []
        load_notices: list = []
        load_info: dict = {}
        try:
            # inside the try: a MemoryError while reading the file must not leak the held lock
            refused = self._refuse_open(path) if path else None
            if refused is not None:
                if lock is not None and not reused_lock:
                    lock.release()
                return refused
            if path:
                document = load_belegtool(path, collect_warnings=load_warnings,
                                          collect_notices=load_notices, collect_info=load_info)
                name = os.path.splitext(os.path.basename(path))[0] or "Dokument"
                document = Document(dataclasses.replace(document.root, name=name))
                try:  # rehydrate persisted compression variants (instant, no recompute)
                    from services.variant_store import seed_variants_from_file
                    seed_variants_from_file(path, document, self._engine)
                except Exception:
                    logger.warning("[variants] seed on open failed", exc_info=True)
            else:
                document = Document.empty(self._next_untitled_name())  # "Dokument N"
        except BaseException as e:
            if lock is not None and not reused_lock:
                lock.release()  # never leak the handle if the load fails (IO-7: KeyboardInterrupt too)
            if not isinstance(e, Exception):
                raise
            # u4 BP-2: open never raises — the previous session stays untouched
            logger.warning("open failed for %s", path, exc_info=True)
            return {"ok": False, "error": _friendly_import_error(path or "", e)}
        # H-1 (QS 2026-11-04): a DEGRADED load (corrupt structure/pages) must never bind
        # the path — Ctrl+S would overwrite the still-rescuable original with the
        # degraded tree. Unbound, Speichern becomes Speichern-unter (host.save_file).
        with self._lock:
            repaired = self._repaired.get(path) if path else None
        if repaired is not None:
            load_warnings.extend(repaired[1])  # what the repair could not rescue
        degraded = bool(load_warnings)
        as_new = bool(path and repaired is None and not degraded and any(
            open_policy.opens_as_new_document(path, n.original_data, bool(load_info.get("structured")))
            for n in document.root.iter() if not n.is_folder and n.original_data))
        if as_new and lock is not None:  # the original is not this document's file: don't hold it
            if not reused_lock:
                lock.release()
            lock = None
        replaced = None
        released = None
        snap = None
        try:
          with self._lock:
            if session and session in self._sessions:
                sid = session
                replaced = self._sessions[sid]
                # u4 BP-1: snapshot everything the swap touches so a failure while
                # building the response rolls back to the previous session untouched.
                snap = (replaced, self._paths.get(sid), sid in self._degraded,
                        self._locks.get(sid), self._datev_baseline.get(sid),
                        {k: v for k, v in self._node_locks.items() if k[0] == sid},
                        {p: v for p, v in self._pdftool_bindings.items() if v[0] == sid})
                self._sessions[sid] = DocumentSession(document, engine=self._engine)
                # R-2: the old document's PDF-Tool node locks/bindings are meaningless for the
                # new one and would make undo/redo refuse forever.
                for key in [k for k in self._node_locks if k[0] == sid]:
                    self._node_locks.pop(key, None)
                for pt in [p for p, (own, _n) in self._pdftool_bindings.items() if own == sid]:
                    self._pdftool_bindings.pop(pt, None)
            else:
                sid = self._new_locked(document)
            self._sessions[sid].belegtool_file = bool(path) and (
                path.lower().endswith(".belegtool") or bool(load_info.get("structured")))
            prev_lock = self._locks.pop(sid, None)  # reopening in the same session → drop old lock
            self._datev_baseline.pop(sid, None)  # A-5: the old file's write-back baseline must not leak to the new one
            self._datev_created_unlinked.pop(sid, None)  # R2-2: a (re)opened document is a fresh start
            self._paths[sid] = path if (path and not degraded and not as_new) else None  # where it came from
            if path and os.path.dirname(path) in self._pending_view_dirs:
                # R2-01: a materialized tag view is a temp copy — never bind its path,
                # or Ctrl+S saves into the temp dir that close_session then deletes.
                self._paths[sid] = None
            if degraded:
                self._degraded.add(sid)
            else:
                self._degraded.discard(sid)  # reopening a healthy file clears the flag
            if repaired is not None:
                self._repaired.pop(path, None)
                self._sessions[sid].mark_unsaved()
                origin = repaired[0]
                if origin:
                    self._protected[sid] = origin
                load_notices.append("Reparierte Kopie – noch nicht gespeichert. "
                                    "Die Originaldatei wurde nicht verändert.")
            else:
                self._protected.pop(sid, None)
            if as_new:
                self._sessions[sid].mark_unsaved()
                load_notices.append(open_policy.NEW_DOCUMENT_NOTICE)
            if lock is not None:
                self._locks[sid] = lock
            # a materialized tag view opened in its new window → bind the temp dir to
            # this session so close_session can delete it with the window.
            view_dir = os.path.dirname(path) if path else None
            bound_view, old_view = None, self._view_dirs.get(sid)
            if view_dir and view_dir in self._pending_view_dirs:
                self._pending_view_dirs.discard(view_dir)
                self._view_dirs[sid] = view_dir
                bound_view = view_dir
                self._touch_view_dir(view_dir)  # live dir must never look stale to a sweep
            try:
                resp = self._doc_response_locked(sid)
            except Exception:
                if bound_view is not None:  # R9-4: undo the view-dir binding + drop the temp dir
                    if old_view is None:
                        self._view_dirs.pop(sid, None)
                    else:
                        self._view_dirs[sid] = old_view
                    shutil.rmtree(bound_view, ignore_errors=True)
                if snap is not None:
                    (self._sessions[sid], path0, deg0, lock0, base0, nl0, pb0) = snap
                    for k in [k for k in self._node_locks if k[0] == sid]:
                        self._node_locks.pop(k, None)
                    self._node_locks.update(nl0)
                    self._pdftool_bindings.update(pb0)
                    for d, v in ((self._paths, path0), (self._locks, lock0),
                                 (self._datev_baseline, base0)):
                        if v is None:
                            d.pop(sid, None)
                        else:
                            d[sid] = v
                    (self._degraded.add if deg0 else self._degraded.discard)(sid)
                else:
                    self._sessions.pop(sid, None)
                    self._paths.pop(sid, None)
                    self._locks.pop(sid, None)
                    self._degraded.discard(sid)
                raise
            # only now: a failed open above must leave the previous file protected. A degraded
            # plain PDF is registered too (unbound, but "save as" / export could still hit it).
            plain = (path and bound_view is None and repaired is None
                     and save_policy.is_plain_original(path, bool(load_info.get("structured"))))
            self._overwrite.reopen(sid, path if plain else None)
            if replaced is not None:
                # CC-1/3 + R3-C2: the replaced document's ids/state are gone (variants, page
                # counts, tokens, pinned bytes — history-aware, except what other sessions
                # share). R9-4: only AFTER the swap committed — a failed open must not abort
                # the surviving document's tokens.
                released = self._release_documents_locked(self._session_docs(replaced))
        except Exception as e:
            if lock is not None and not reused_lock:
                lock.release()
            logger.warning("open failed for %s", path, exc_info=True)
            return {"ok": False, "error": _friendly_import_error(path or "", e)}
        if prev_lock is not None and prev_lock is not lock:
            prev_lock.release()
        if released is not None:
            if self._render_service is not None:
                self._render_service.prune(self._all_live_node_ids())
            self._release_documents_after(released)
        # uids persist in .belegtool: a node deleted (set token) in another window
        # must be compressible in this fresh session of the same file.
        self._revive_cancel_tokens(sid)
        self._refresh_live_bytes()
        self._prewarm_cache(sid)  # start warming the cache immediately (no click needed)
        if path and self._in_other_window(sid, path):
            load_notices.append(self._ALSO_OPEN_MSG)
        if degraded:
            resp["warning"] = "; ".join(load_warnings)
        elif load_notices:  # a hint only: the path stays bound, the session healthy
            resp["notice"] = "; ".join(load_notices)
        if path and not degraded and (self._datev_mode or save_policy.is_datev_checkout_path(path)):
            # degraded content must never feed a DATEV write-back baseline. A checkout is linked even
            # with the mode off: switched on later, the window would offer to file it a second time.
            resp = self._datev_capture_on_open(sid, path, resp)
        return resp

    def _refuse_open(self, path: str):
        """Content check before a file is opened as a document (None = go on)."""
        name = os.path.basename(path)
        ext = os.path.splitext(path)[1].lower()
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError:
            return None  # the loader reports it
        found = sniff.sniff_bytes(data, ext)
        refused = _refusal(name, ext, found, data)
        tar = (data[257:262] == b"ustar" or path.lower().endswith(_TAR_SUFFIXES)) and not data.startswith(b"%PDF-")
        if tar or refused is None and found.kind in (sniff.ZIP, sniff.MAIL):
            refused = _Refused(f"{name}: Archiv oder E-Mail – bitte über „Importieren“ hinzufügen")
        if refused is None:
            return None
        logger.warning("open refused: %s", refused)
        resp = {"ok": False, "error": str(refused)}
        if refused.data is not None:
            resp["repair"] = [self._offer_repair(name, refused.data, path)]
        return resp

    def _offer_repair(self, name: str, data: bytes, origin: str = None) -> dict:
        """Keep the damaged bytes server-side; the page only ever holds the token."""
        token = uuid.uuid4().hex
        with self._lock:
            self._repairs[token] = (name, data, origin)
            while len(self._repairs) > 1 and (
                    len(self._repairs) > _MAX_REPAIR_CANDIDATES
                    or sum(len(c[1]) for c in self._repairs.values()) > _MAX_REPAIR_BYTES):
                self._repairs.popitem(last=False)
        return {"token": token, "name": name}

    def repair(self, token: str) -> dict:
        """Write a repaired COPY into a private temp folder; ``open`` it like a tag view
        (path never bound). The damaged original is not touched."""
        with self._lock:
            candidate = self._repairs.pop(token, None)
        if candidate is None:
            return {"ok": False, "error": "Die Datei steht nicht mehr zur Reparatur bereit – "
                                          "bitte erneut öffnen oder importieren."}
        name, data, origin = candidate
        view_dir = None
        try:
            view_dir = tempfile.mkdtemp(prefix="beleg_view_")
            stem = self._safe_filename(os.path.splitext(name)[0], "Dokument")[:80]
            path, warnings = self._write_repaired(
                view_dir, stem, os.path.splitext(name)[1].lower(), sniff.strip_for_repair(data))
        except Exception as e:
            logger.warning("repair failed for %s", name, exc_info=True)
            if view_dir:
                shutil.rmtree(view_dir, ignore_errors=True)
            # the file name ("Passwortliste.pdf") is in str(OSError): never let it decide (audit round 12)
            reason = "Datei ist passwortgeschützt" if "passwor" in _path_free_text(name, e) else str(e)[:120]
            return {"ok": False, "error": f"{name}: Reparatur fehlgeschlagen ({reason})"}
        with self._lock:
            self._pending_view_dirs.add(view_dir)
            self._repaired[path] = (origin, warnings)
        return {"ok": True, "path": path}

    def _write_repaired(self, view_dir: str, stem: str, ext: str, data: bytes):
        """``(path, warnings)`` of the repaired copy. A document with a structure goes
        through the tolerant loader, which rescues more than a byte-level rewrite and
        keeps the tree; its losses are returned so the user is told about them."""
        from core.bridge import save_belegtool
        from infra.tools import lost_pages, lost_pages_text, page_count, repair_pdf
        warnings: list = []
        if ext == ".belegtool" or sniff.has_structure(data):
            source = os.path.join(view_dir, stem + ".belegtool")  # names a flat node
            with open(source, "wb") as f:
                f.write(data)
            document = load_belegtool(source, collect_warnings=warnings)
            os.remove(source)
            if not any(n.current_data or n.original_data for n in document.root.iter()
                       if not n.is_folder):
                raise ValueError("keine lesbaren Seiten")
            path = os.path.join(view_dir, stem + _REPAIRED_SUFFIX + ".belegtool")
            save_belegtool(document, path)
        else:
            path = os.path.join(view_dir, stem + _REPAIRED_SUFFIX + ".pdf")
            with open(path, "wb") as f:
                f.write(repaired := repair_pdf(data))
            lost = lost_pages(data, page_count(repaired))
            if lost:
                warnings.append(lost_pages_text(lost))
            if sniff.NO_EOF in sniff.sniff_bytes(data, ext).defects:
                warnings.append(_CUT_OFF_NOTE)
        with open(path, "rb") as f:
            found = sniff.sniff_bytes(f.read(), os.path.splitext(path)[1])
        if found.kind not in (sniff.PDF, sniff.BELEGTOOL) or found.defects:
            raise ValueError("Ergebnis ist weiterhin kein einwandfreies PDF")
        load_belegtool(path)  # fail here, with the reason, not in the new window
        return path, warnings

    def is_pristine(self, session: str) -> bool:
        """A still-empty untitled document — a repaired copy may take its place."""
        with self._lock:
            s = self._sessions.get(session)
            return bool(s is not None and not s.dirty and not s.document.root.children
                        and not self._paths.get(session) and session not in self._degraded
                        and session not in self._view_dirs)

    @staticmethod
    def _same_path(a, b) -> bool:
        """Whether two spellings (case, slashes, '..') name the same file."""
        if not a or not b:
            return False
        if a == b:
            return True
        na, nb = os.path.normcase(os.path.abspath(a)), os.path.normcase(os.path.abspath(b))
        if na == nb:
            return True
        try:
            return os.path.samefile(a, b)
        except OSError:
            return False

    def document_path(self, session: str):
        """The on-disk path this session is bound to (None if never saved/opened)."""
        return self._paths.get(session)

    _SWAPPED_NOT_SENT = "Das Dokument wurde währenddessen gewechselt – nichts nach DATEV übertragen."
    _SWAPPED_NOT_SAVED = "Das Dokument wurde währenddessen gewechselt – lokal nicht gespeichert."

    def session_token(self, session: str):
        """The document a window shows right now (host/Python only). open()/new replaces it
        under the SAME session id, so a slow operation captures this up front."""
        with self._lock:
            return self._sessions.get(session)

    def _replaced(self, session: str, doc_session) -> bool:
        return self.session_token(session) is not doc_session

    def session_degraded(self, session: str) -> bool:
        """Whether this session holds a DEGRADED load (corrupt file opened with
        warnings, path unbound). The host's Save-As then suggests a DIFFERENT file
        name — the default (the document name) is the corrupt original's name, and
        confirming the overwrite prompt would destroy it after all (QS 2026-11-04)."""
        with self._lock:
            return session in self._degraded

    def sweep_stale_view_dirs(self, root=None, max_age_s=24 * 3600, now=None):
        """Instance wrapper: run the on-disk sweep, then drop any ``_pending_view_dirs``
        entry whose dir is gone (a materialized view never opened in a window orphans
        both the dir AND its pending-set entry). Returns the removed paths."""
        removed = sweep_stale_view_dirs(root=root, max_age_s=max_age_s, now=now)
        with self._lock:
            for d in list(self._pending_view_dirs):
                if not os.path.isdir(d):
                    self._pending_view_dirs.discard(d)
        return removed

    @staticmethod
    def _touch_view_dir(view_dir):
        """Refresh a live view dir's mtime so a SECOND running instance's startup
        sweep (sweep_stale_view_dirs, >24 h) never deletes a dir that is still in
        use — its mtime would otherwise stay at creation time for the window's life."""
        try:
            os.utime(view_dir, None)
        except OSError:
            pass

    def _maybe_touch_view_dir(self, view_dir, min_interval_s=3600):
        """Rate-limited keep-alive touch, piggybacked on render traffic — so a view
        window open >24 h WITHOUT ever saving still never looks stale to a sweep."""
        import time
        now = time.time()
        if now - self._view_touched.get(view_dir, 0) >= min_interval_s:
            self._view_touched[view_dir] = now
            self._touch_view_dir(view_dir)

    def _prewarm_cache(self, session):
        """Kick off the background prefetch around the first leaf, so the render cache
        starts warming as soon as a document is open (before any node is selected)."""
        with self._lock:
            s = self._sessions.get(session)
            root = s.document.root if s else None
        if root is None:
            return
        leaf = next((n for n in root.iter()
                     if not n.is_folder and (n.current_data or n.original_data)), None)
        if leaf is not None:
            self._seed_around(session, leaf.id, 0, 100)

    def document_name(self, session: str) -> str:
        with self._lock:
            s = self._sessions.get(session)
            return s.document.root.name if s else None

    # ----------------------------------------------------------------------
    # Mutations: dispatch / undo / redo (+ the shared post-mutate hook)
    # ----------------------------------------------------------------------
    def dispatch(self, session: str, command: dict) -> dict:
        # A malformed wire dict (unknown type / wrong keys / no 'type') must come
        # back as {ok: False}: raised here, it crossed pywebview as a raw rejected
        # promise the UI could not present (audit 2026-11-03, L7).
        try:
            cmd = command_from_dict(command)
        except Exception as e:
            return {"ok": False, "error": f"Ungültiger Befehl: {e}"}
        if isinstance(cmd, Redact):
            # Both modes only through ``redact``: it holds the session lock, cancels in-flight work of the
            # old bytes and takes no caller-made markers (audit 2026-12-21 #14: a wire copy skipped that).
            return {"ok": False, "error": "Schwärzen läuft nur über den eigenen Schwärzen-Aufruf."}
        if isinstance(cmd, Compress):  # SEC-4: untrusted dpi
            try:
                cmd = dataclasses.replace(
                    cmd, dpi=_clamp_int(cmd.dpi, MIN_DPI, MAX_DPI, DEFAULT_COMPRESSION_DPI))
            except TypeError as e:
                return {"ok": False, "error": f"Ungültiger Befehl: {e}"}
        try:  # R5-F1: unhashable ids / session from a hand-built wire dict
            locked = self._locked_conflict(session, cmd)
            removed = self._removed_node_ids(session, cmd) if locked is None else None
        except TypeError as e:
            return {"ok": False, "error": f"Ungültiger Befehl: {e}"}
        if locked is not None:
            return {"ok": False, "code": "node_locked", "node_id": locked,
                    "error": "Dieser Eintrag wird gerade im PDF-Tool bearbeitet und kann "
                             "nicht gleichzeitig geändert werden."}
        if removed:
            with self._lock:
                # node uids persist in .belegtool, so the same file open twice shares
                # ids — only cancel what no OTHER session still uses (same guard as
                # close_session), or deleting in one window kills the other's compression.
                live_elsewhere = set()
                for sid, other in self._sessions.items():
                    if sid != session:
                        live_elsewhere.update(n.id for n in other.document.root.iter())
                for nid in removed:  # abort in-flight compressions of nodes about to vanish
                    ev = self._cancel_tokens.get(nid)
                    if ev is not None and nid not in live_elsewhere:
                        ev.set()
        return self._after_mutate(session, self._mutate(session, lambda s: s.dispatch(cmd)))

    def _after_mutate(self, session, resp) -> dict:
        """Shared post-mutation hygiene for dispatch/undo/redo: revive cancel tokens
        of ids back in the document, drop vanished nodes' renders from the cache,
        and keep the background prefetch warming around the new state. Tokens are
        revived on the FAILURE path too — dispatch sets them before the mutate, so
        a failed command (which removed nothing) must not leave still-present
        nodes' tokens set (their compress_options would return [] until the next
        successful edit)."""
        self._revive_cancel_tokens(session)
        self._refresh_live_bytes()
        with self._lock:
            # CC-1: free _pcount of removed nodes. Cancel tokens stay (a SET token of a just-
            # removed id is part of the open/import revive contract); close/open free them.
            self._prune_dead_ids_locked(tokens=False)
        if resp.get("ok"):
            self._renderer().prune(self._all_live_node_ids())  # free vanished nodes' renders
            self._kick_prewarm(session)  # keep the cache warming around the new state
        return resp

    # ----------------------------------------------------------------------
    # Redaction (Schwärzung)
    # ----------------------------------------------------------------------
    _REDACT_TOKEN_TTL = 300.0
    _REDACT_TOKENS_PER_SESSION = 8
    _NEEDS_CONFIRMATION = "Das Schwärzen im Original ist unwiderruflich und muss bestätigt werden."

    def redact(self, session: str, node_id: str, regions, mode: str = "replace",
               rasterize_all: bool = False, confirmation=None) -> dict:
        """Burn black boxes into a leaf (JS bridge surface: no ``markers``, no caller-made consent).
        ``mode="replace"`` is irreversible: the first call answers ``needs_confirmation`` with a
        single-use ``confirmation`` token bound to exactly this session/entry/regions; the UI shows
        its dialog and calls again with that token. The user's click itself is still UI-only (a
        script on the page could replay the token). ``mode="copy"`` needs none."""
        return self._redact_entry(session, node_id, regions, mode, rasterize_all, (), confirmation)

    _NO_TEXT_WARNING = ("Auf Seiten ohne Textebene (Scan) wurde kein Text gefunden. Es gibt keine Texterkennung "
                        "(OCR): Diese Seiten müssen von Hand geschwärzt werden.")
    _OUTSIDE_VISIBLE_WARNING = ("Mindestens ein Treffer liegt außerhalb der sichtbaren Seitenfläche oder in "
                                "unsichtbarem Text und kann nicht mit einer Fläche abgedeckt werden. Dieser Text "
                                "bleibt in der Datei, solange die Seite nicht in ein Bild umgewandelt wird.")
    _OUTSIDE_TRUNCATED_WARNING = ("Es liegen mehr Treffer außerhalb der sichtbaren Seitenfläche vor, als "
                                  "aufgelistet werden. Aufgelistet sind nur die ersten 200.")
    _IMAGE_WARNING = ("Seiten mit großflächigem Bild (z. B. Scan): Text im Bild wird nicht durchsucht. Bitte diese "
                      "Seiten selbst prüfen.")
    _ANNOTATION_WARNING = ("Mindestens eine Anmerkung oder ein Formularfeld (z. B. Stempel, Unterschrift, "
                           "Zeichnung) kann nicht durchsucht werden. Bitte diese Seiten selbst prüfen.")
    _FIELD_CONTEXT_WARNING = ("Ausgefüllte Formularfelder oder Anmerkungen: Geburtsdatum, BIC und Steuernummer "
                              "werden dort nur mit erkennbarer Beschriftung gefunden. Bitte diese Seiten selbst "
                              "prüfen.")
    _UNMAPPED_WARNING = ("Ein Teil der Schrift lässt sich nicht in Text übersetzen (Schrift ohne "
                         "Zeichenzuordnung). Sichtbarer Text kann dort unbemerkt nicht gefunden werden. Bitte "
                         "diese Seiten selbst prüfen.")
    _PARTIAL_WARNING = ("Mindestens ein Treffer geht möglicherweise in der Zeile davor oder danach weiter. Bitte "
                        "die Stelle prüfen.")

    def redaction_patterns(self) -> dict:
        """The patterns the search offers, from the pattern table: ``{ok, patterns: [{id, label}]}``."""
        from core.redaction_patterns import PatternError, load_patterns
        try:
            labels = load_patterns().labels()
        except (PatternError, OSError, ValueError):
            logger.error("pattern table cannot be loaded", exc_info=True)
            return {"ok": False, "error": "Die Mustersuche ist nicht verfügbar."}
        return {"ok": True, "patterns": [{"id": k, "label": v} for k, v in labels.items()]}

    def find_redaction_matches(self, session: str, node_id: str, pattern_ids=None) -> dict:
        """Pattern search for the redaction: reads the TEXT LAYER of a leaf (form values and annotation texts
        included) and answers every hit as a
        rectangle that ``redact`` accepts. Read-only (changes nothing). ``matches`` entries:
        ``{match, page (0-based), pattern, label, text, confidence, region: {page, x0, y0, x1, y1}}``; a hit
        spanning several lines has several entries with the same ``match``. ``pages_without_text`` lists
        pages with no text layer (scans) - they are NOT searched (no OCR); ``image_pages`` /
        ``unsearched_annotations`` name pages that may hold unsearched content; ``warnings`` says so.
        Failure (unknown pattern, unreadable file, time limit, too many hits) = ``ok: False`` + reason."""
        node, data, err = self._leaf_data(session, node_id)
        if err:
            return err
        if node.is_folder:
            return {"ok": False, "error": "Nur ein Beleg kann durchsucht werden."}
        if not data:
            return {"ok": False, "error": "Eintrag hat keine Daten zum Schwärzen."}
        from formats.redact_find import find_matches
        epoch = self._purge_epoch
        try:
            found = find_matches(data, pattern_ids)
        except RedactionError as e:
            return {"ok": False, "error": str(e)}
        _n, again, _e = self._leaf_data(session, node_id)
        if again is not data or epoch != self._purge_epoch:
            return {"ok": False, "error": "Das Dokument wurde währenddessen geändert."}
        hidden = found["outside_pages"]
        by_code = (
            ("pages_without_text", self._NO_TEXT_WARNING, found["pages_without_text"]),
            ("image_pages", self._IMAGE_WARNING,
             [p for p in found["image_pages"] if p not in found["pages_without_text"]]),
            ("unsearched_annotations", self._ANNOTATION_WARNING, found["unsearched_annotations"]),
            ("unreadable_text", self._UNMAPPED_WARNING, found["unmapped_pages"]),
            ("field_context", self._FIELD_CONTEXT_WARNING, found["context_unsure_pages"]),
            ("outside_visible", self._OUTSIDE_VISIBLE_WARNING, hidden),
            ("outside_visible_truncated", self._OUTSIDE_TRUNCATED_WARNING,
             hidden if found["outside_visible_truncated"] else []),
            ("partial_hits", self._PARTIAL_WARNING, sorted({m["page"] for m in found["matches"] if m["partial"]})),
        )
        warnings = [{"code": code, "text": text, "details": [str(p + 1) for p in pages]}
                    for code, text, pages in by_code if pages]
        return {"ok": True, "session": session, "node": node_id, "warnings": warnings, **found}

    def _redact_key(self, session, node_id, regions, rasterize_all):
        """Operation key; the regions enter as a digest (a huge list is not kept in memory for 300 s).
        The entry's content version is part of it: a token issued for the bytes the user saw is void
        once they change (e.g. the PDF tool saved the entry back while the dialog was open)."""
        digest = hashlib.sha256(repr(regions).encode("utf-8", "replace")).hexdigest()
        _node, data, _err = self._leaf_data(session, node_id)
        version = (len(data), self._version_of(data)) if data else None
        return (session, node_id, digest, bool(rasterize_all), version)

    def _sweep_redact_tokens_locked(self) -> None:
        now = time.monotonic()
        for t in [t for t, (_k, exp) in self._redact_tokens.items() if exp < now]:
            del self._redact_tokens[t]

    _CONTENT_CHANGED = ("Der Eintrag hat sich seit der Rückfrage geändert – es wurde nichts geschwärzt. "
                        "Bitte erneut auf „Auf Original anwenden…“ klicken.")

    def _confirm_token(self, key, confirmation):
        """``"ok"`` (token spent) iff ``confirmation`` is a live token issued for ``key``; ``"changed"`` if it
        was issued for the same operation on OTHER content of the entry (spent too); else ``None``."""
        with self._lock:
            self._sweep_redact_tokens_locked()
            if not isinstance(confirmation, str):
                return None
            ent = self._redact_tokens.pop(confirmation, None)
            if ent is None:
                return None
            if ent[0] == key:
                return "ok"
            return "changed" if ent[0][:4] == key[:4] else None

    def _redact_entry(self, session, node_id, regions, mode="replace", rasterize_all=False, markers=(),
                      confirmation=None) -> dict:
        """``redact`` plus the caller's own ``markers`` (tests, internal) — never reachable from the page.
        The whole operation (node-lock check + apply) holds the session lock, and
        ``open_node_in_pdftool`` takes the same lock, so the PDF tool can never fetch the old bytes
        while a redaction is running (and save them back afterwards)."""
        confirmed = False
        if mode == "replace":
            if not isinstance(regions, (list, tuple)) or len(regions) > MAX_REGIONS:
                return {"ok": False, "error": "Ungültige oder zu viele Schwärzungsflächen."}
            try:
                normalize_regions(regions, 1 << 30)  # shape/number check only; the page range is checked at the work
            except RedactionError as e:
                return {"ok": False, "error": str(e)}
            key = self._redact_key(session, node_id, regions, rasterize_all)
            verdict = self._confirm_token(key, confirmation)
            if verdict == "changed":
                return {"ok": False, "code": "content_changed", "error": self._CONTENT_CHANGED}
            if verdict != "ok":
                warnings = self._preview_redaction_warnings(session, node_id)
                if warnings is None:  # never ask for consent without the notes the user must see
                    return {"ok": False, "code": "warnings_unavailable",
                            "error": "Die Hinweise zu verbleibenden Kopien konnten nicht ermittelt werden – es wurde nichts geschwärzt."}
                token = uuid.uuid4().hex
                with self._lock:
                    self._sweep_redact_tokens_locked()
                    mine = [t for t, (k, _e) in self._redact_tokens.items() if k[0] == session]  # oldest first
                    for t in mine[:max(0, len(mine) - self._REDACT_TOKENS_PER_SESSION + 1)]:
                        del self._redact_tokens[t]
                    self._redact_tokens[token] = (key, time.monotonic() + self._REDACT_TOKEN_TTL)
                return {"ok": False, "code": "needs_confirmation", "confirmation": token,
                        "error": self._NEEDS_CONFIRMATION,
                        "warnings": warnings}
            confirmed = True
        with self._slock(session):
            # the content may have changed between the token check and this lock: check again under it
            if confirmed and self._redact_key(session, node_id, regions, rasterize_all) != key:
                return {"ok": False, "code": "content_changed", "error": self._CONTENT_CHANGED}
            return self._redact_locked(session, node_id, regions, mode, rasterize_all, markers, confirmed)

    def _preview_redaction_warnings(self, session, node_id) -> list:
        """The copies a redaction of ``node_id`` could not reach, as observed now — shown in the
        confirmation dialog BEFORE the user agrees. [] if the entry is gone (the work refuses it anyway),
        ``None`` if the facts could not be determined (the caller must not ask for consent then)."""
        try:
            with self._lock:
                s = self._sessions.get(session)
                node = s.document.find(node_id) if s is not None else None
                if node is None or node.is_folder:
                    return []
                return redaction_warnings(self._redaction_facts(session, s, node))
        except Exception:
            logger.warning("could not preview the redaction warnings", exc_info=True)
            return None

    def forgo_original_backup(self, session: str, confirmed: bool = False) -> dict:
        """After an irreversible redaction of an opened plain PDF: do NOT keep the usual
        ``<file>.original.bak`` at the next overwrite save (it would hold the unredacted version).
        Needs ``confirmed=True`` (UI-only consent: the original file is then unrecoverable) and a
        redaction applied in this session; the decision is forgotten when the file is reopened."""
        if confirmed is not True:
            return {"ok": False, "code": "needs_confirmation",
                    "error": "Ohne Sicherungskopie ist die ungeschwärzte Fassung nach dem Speichern unwiederbringlich verloren – bitte bestätigen."}
        if not self._overwrite.forgo_all(session):
            return {"ok": False, "error": "Die Sicherungskopie kann nur nach einer Schwärzung dieser geöffneten Datei weggelassen werden."}
        return {"ok": True, "session": session}

    def _redact_locked(self, session: str, node_id: str, regions, mode: str = "replace",
                       rasterize_all: bool = False, markers=(), confirmed: bool = False) -> dict:
        """Burn black boxes into a leaf. ``mode="replace"`` applies to the original and is
        IRREVERSIBLE (no undo; every cache that held the old bytes is purged) — the caller must
        pass ``confirmed=True`` after asking the user; ``mode="copy"`` inserts the redacted
        version next to the original (undoable, original stays). ``regions`` are
        ``[page, x0, y0, x1, y1]`` in fractions of the visible page. The answer carries the
        document state plus ``warnings`` (copies of the old content this cannot reach)."""
        if mode not in ("replace", "copy"):
            return {"ok": False, "error": f"Unbekannte Schwärzungsart: {mode!r}"}
        if mode == "replace" and not confirmed:
            return {"ok": False, "code": "needs_confirmation", "error": self._NEEDS_CONFIRMATION}
        try:
            cmd = Redact(node_id, regions=regions, rasterize_all=rasterize_all, markers=markers,
                         in_place=(mode == "replace"))
        except (TypeError, ValueError) as e:
            return {"ok": False, "error": f"Ungültiger Befehl: {e}"}
        with self._lock:
            s = self._sessions.get(session)
            if s is None:
                return {"ok": False, "error": "unknown session"}
            if (session, node_id) in self._node_locks:
                return {"ok": False, "code": "node_locked", "node_id": node_id,
                        "error": "Dieser Eintrag wird gerade im PDF-Tool bearbeitet und kann "
                                 "nicht gleichzeitig geändert werden."}
            node = s.document.find(node_id)
            if node is None or node.is_folder:
                return {"ok": False, "error": "Nur ein Beleg kann geschwärzt werden."}
            old = [b for d in self._session_docs(s) for n in d.root.iter() if n.id == node_id
                   for b in (n.original_data, n.current_data) if b]
            warnings = redaction_warnings(self._redaction_facts(session, s, node))
        ev = self._cancel_tokens.get(node_id)
        if ev is not None:
            ev.set()  # an in-flight compression of the old bytes must not re-memoise them
        if mode == "copy":
            resp = self._mutate(session, lambda sess: sess.dispatch(cmd))
            if resp.get("ok"):
                with self._lock:
                    kids = [c.id for c in s.document.parent_of(node_id).children]
                resp["node_id"] = kids[kids.index(node_id) + 1]
        else:
            resp = self._mutate(session, lambda sess: sess.apply_irreversible(cmd))
            if resp.get("ok"):
                self._purge_after_redaction(node_id, old)
                self._overwrite.mark_redacted(session)
                self._drop_view_files(session)
                resp["node_id"] = node_id
        resp = self._after_mutate(session, resp)
        if resp.get("ok"):
            resp["mode"] = mode
            from formats.redact_pdf import take_notes  # same thread as the engine call above
            reduced = take_notes()["reduced_pages"]
            resp["warnings"] = warnings + [w for w in redaction_warnings({"reduced_pages": reduced})
                                          if w["code"] == "reduced_resolution"]
        return resp

    def _drop_view_files(self, session) -> None:
        """A view / repaired copy was materialized into this window's own ``beleg_view_*`` folder; after an
        irreversible redaction that file still holds the unredacted version, and the window never reads it again
        (path unbound, the data lives in the session). Only files of our own folder are removed."""
        with self._lock:
            view_dir = self._view_dirs.get(session)
        if not view_dir or not os.path.basename(view_dir).startswith("beleg_view_"):
            return
        try:
            for name in os.listdir(view_dir):
                full = os.path.join(view_dir, name)
                if os.path.isfile(full):
                    os.remove(full)
        except OSError:
            logger.warning("could not remove the materialized view file after a redaction", exc_info=True)

    def _purge_after_redaction(self, node_id, old_sources) -> None:
        """Forget every cache that still pins the pre-redaction bytes of ``node_id``."""
        with self._lock:
            self._purge_epoch += 1
            old_ids = {id(b) for b in old_sources}
            for key in [k for k, (b, _v) in self._vcache.items() if id(b) in old_ids]:
                del self._vcache[key]
            for key in [k for k in self._pcount if k[0] == node_id]:
                del self._pcount[key]
            self._last_seed = None
        forget = getattr(self._engine, "forget", None)
        if forget is not None:
            forget(*old_sources)
        from formats import redact_copy
        redact_copy._tokenised_usage.cache_clear()
        if self._render_service is not None:
            self._render_service.invalidate(node_id)

    def _redaction_facts(self, session, s, node) -> dict:
        """What a redaction cannot reach, observed now (caller holds ``self._lock``)."""
        paths = []
        for p in [self._paths.get(session)] + self._overwrite.paths(session):
            if p and not any(self._same_path(p, q) for q in paths):
                paths.append(p)
        backups = []
        for path in paths:
            folder, base = os.path.dirname(path) or ".", os.path.basename(path)
            try:
                backups += sorted(n for n in os.listdir(folder)
                                  if n in (base + ".bak", base + ".lock.bak") or (n.startswith(base + ".original") and n.endswith(".bak")))
            except OSError:
                pass
        own_paths = set(paths)
        others = 0
        for sid, other in self._sessions.items():
            if sid == session:
                continue
            theirs = [self._paths.get(sid)] + self._overwrite.paths(sid)
            if any(a and b and self._same_path(a, b) for a in own_paths for b in theirs) \
                    or other.document.find(node.id) is not None:
                others += 1
        others += sum(1 for d, origin in self._view_origin.items()
                      if origin == session and d in self._pending_view_dirs)  # a view not opened yet
        datev_dirs = (self._datev_backup_dir(), self._legacy_datev_backup_dir())
        has_backups = any(os.path.isdir(d) and any(True for _ in os.scandir(d)) for d in datev_dirs)
        on_disk = [p for p in paths if os.path.isfile(p)]
        will = [save_policy.next_backup_path(p) if p != self._paths.get(session) else os.path.basename(save_policy.next_backup_path(p))
                for p in on_disk if self._overwrite.will_backup(session, p)]
        return {
            "backup_files": backups,
            "datev_linked": bool(s.document.root.datev),
            "datev_backups": bool(s.document.root.datev) and has_backups,
            "other_windows": others,
            "saved_file_stale": bool(on_disk),
            "backup_on_save": will or None,
            "compressed_source": node.current_data is not None and node.current_data is not node.original_data,
            "name_tags": True,
        }

    def _refresh_live_bytes(self):
        """Tell the engine how many leaf-source bytes all open sessions hold (sizes its
        digest memo, PF-1). len() only, no hashing; a session whose root object is
        unchanged is not re-walked. Never raises (a hint)."""
        try:
            set_hint = getattr(self._engine, "set_live_bytes", None)
            if set_hint is None:
                return
            with self._lock:
                total = 0
                for sid in [k for k in self._live_sizes if k not in self._sessions]:
                    del self._live_sizes[sid]
                for sid, s in self._sessions.items():
                    root = s.document.root
                    ent = self._live_sizes.get(sid)
                    if ent is None or ent[0] is not root:
                        n = 0
                        for node in root.iter():
                            a, b = node.original_data, node.current_data
                            if a is not None:
                                n += len(a)
                            if b is not None and b is not a:
                                n += len(b)
                        ent = self._live_sizes[sid] = (root, n)
                    total += ent[1]
            set_hint(total)
        except Exception:
            logger.exception("live-bytes hint failed")

    def _prune_dead_ids_locked(self, tokens=True):
        """Caller holds self._lock. Drop _pcount entries and cancel tokens of node ids
        that are in no open document (pure caches; a set token is already observed by
        any in-flight compression through its own Event reference). Undo that brings an
        id back simply recreates a fresh token on demand."""
        live = set()
        for other in self._sessions.values():
            live.update(n.id for n in other.document.root.iter())
        for key in [k for k in self._pcount if k[0] not in live]:
            del self._pcount[key]
        if not tokens:
            return
        for nid in [k for k in self._cancel_tokens if k not in live]:
            ev = self._cancel_tokens.pop(nid)
            ev.set()  # abort any in-flight compression of a vanished node

    def _revive_cancel_tokens(self, session):
        """Drop SET cancel tokens of ids that are (back) in the document — a
        delete→undo revives the node, and a stale set token would make every later
        compression abort instantly (compress_options == [] forever). The next
        compress call recreates a fresh, unset Event on demand."""
        with self._lock:
            s = self._sessions.get(session)
            if s is None:
                return
            for n in s.document.root.iter():
                ev = self._cancel_tokens.get(n.id)
                if ev is not None and ev.is_set():
                    del self._cancel_tokens[n.id]

    def _all_live_node_ids(self):
        """Every node id across all open documents (the cache is shared) — anything not
        in this set is stale and can be dropped from the render cache."""
        ids = set()
        with self._lock:
            for s in self._sessions.values():
                for n in s.document.root.iter():
                    ids.add(n.id)
        return ids

    def _history_locked(self, session, redo: bool = False):
        """Undo/redo may reverse ANY earlier command (incl. content changes of a node the
        PDF-Tool holds), so they are refused while this session has a node locked
        (audit v2 A-2; stricter than the per-step R4-PT3 check, which it subsumes).
        Returns the locked node id or None."""
        with self._lock:
            return next((nid for (own, nid) in self._node_locks if own == session), None)

    def _history_step(self, session, redo: bool) -> dict:
        locked = self._history_locked(session, redo)
        if locked is not None:
            return {"ok": False, "code": "node_locked", "node_id": locked,
                    "error": "Dieser Eintrag wird gerade im PDF-Tool bearbeitet und kann "
                             "nicht gleichzeitig geändert werden."}
        return self._after_mutate(session, self._mutate(
            session, (lambda s: s.redo()) if redo else (lambda s: s.undo())))

    def undo(self, session: str) -> dict:
        return self._history_step(session, False)

    def redo(self, session: str) -> dict:
        return self._history_step(session, True)

    def doc_state(self, session: str) -> dict:
        """The current document response of a session (tree, undo flags, dirty) without
        mutating it — the organizer re-reads it after a PDF-Tool save-back (R4-PT2)."""
        with self._lock:
            if session not in self._sessions:
                return {"ok": False, "error": "unknown session"}
            return self._doc_response_locked(session)

    def get_state(self, session: str) -> dict:
        """Read-only current document state (same shape as a dispatch/undo response);
        lets a window re-sync after e.g. another window/PDF-Tool changed the session."""
        with self._slock(session):
            with self._lock:
                if session not in self._sessions:
                    return {"ok": False, "error": "unknown session"}
                return self._doc_response_locked(session)

    # ----------------------------------------------------------------------
    # Rendering: whole-doc (IPC/test-only) + windowed + render-cache stats
    # ----------------------------------------------------------------------
    def render(self, session: str, node_id: str, dpi: int = 100) -> dict:
        """Render a leaf node's effective pages to base64 PNG data-URLs.

        IPC/test-only: the named-pipe server still dispatches ``op == "render"``
        here, but the React UI renders exclusively through ``render_window`` (the
        JS-bridge wrapper was removed)."""
        with self._lock:
            s = self._sessions.get(session)
            if s is None:
                return {"ok": False, "error": "unknown session"}
            node = s.document.find(node_id)
            if node is None:
                return {"ok": False, "error": f"node not found: {node_id}"}
            data = node.current_data or node.original_data
        # render outside the lock (CPU-bound); folders carry no bytes -> []
        from base64 import b64encode
        from services.render import render_pdf_to_pngs
        pages = [
            "data:image/png;base64," + b64encode(p).decode("ascii")
            for p in render_pdf_to_pngs(data, dpi=dpi)
        ]
        return {"ok": True, "session": session, "node": node_id, "pages": pages}

    @_epoch_scoped
    def render_compressed(self, session: str, node_id: str,
                          dpi: int = DEFAULT_COMPRESSION_DPI, method: str = None) -> dict:
        """Render a *transient* compressed preview of a leaf — compress its
        original bytes with ``method`` at ``dpi`` and rasterise the result, WITHOUT
        mutating the document. Falls back to the original bytes if the method
        yields no gain / no_compression.

        Test-only: not on the JS bridge and not an IPC op — the working-preview UI
        uses the windowed ``render_compressed_window`` exclusively."""
        with self._lock:
            s = self._sessions.get(session)
            if s is None:
                return {"ok": False, "error": "unknown session"}
            node = s.document.find(node_id)
            if node is None:
                return {"ok": False, "error": f"node not found: {node_id}"}
            data = node.original_data
            no_comp = node.no_compression
        if not data:
            return {"ok": True, "session": session, "node": node_id, "pages": [], "compressed": False}
        # compress + render outside the lock (CPU-bound); never stored back.
        # "original"/None → render the original bytes directly (no compression run).
        if no_comp or not method or method == "original":
            compressed = None
        else:
            compressed = self._engine.compress(data, dpi, method)
        effective = compressed if compressed is not None else data
        from base64 import b64encode
        from services.render import render_pdf_to_pngs
        pages = [
            "data:image/png;base64," + b64encode(p).decode("ascii")
            for p in render_pdf_to_pngs(effective)
        ]
        return {"ok": True, "session": session, "node": node_id,
                "pages": pages, "compressed": compressed is not None}

    # --- windowed render cache --------------------------------------------
    def _effective(self, node):
        """Effective bytes of a node. The content-derived version (so a compress/rotate/
        edit auto-invalidates the cache) is computed by the caller via ``_version_of``
        OUTSIDE ``self._lock`` — memoised, never an unmemoised crc32 under the lock (R3-C4)."""
        return node.current_data or node.original_data

    def _leaf_data(self, session, node_id):
        with self._lock:
            s = self._sessions.get(session)
            if s is None:
                return None, None, {"ok": False, "error": "unknown session"}
            node = s.document.find(node_id)
            if node is None:
                return None, None, {"ok": False, "error": f"node not found: {node_id}"}
            return node, (node.current_data or node.original_data), None

    def render_stats(self) -> dict:
        """Render-cache occupancy + background prefetch state, for the UI status bar.
        Cheap; safe to poll. The render service is shared across windows/sessions."""
        stats = self._renderer().stats()
        return {"ok": True, **stats}

    def set_render_budget(self, mb: int) -> dict:
        """Set the render-cache budget (MB). Returns the refreshed stats."""
        # R4-BI-4 / SEC-4: bounded both ways — an absurd value (from JS) must not lift the RAM cap
        mb = _clamp_int(mb, MIN_BUDGET_MB, self.MAX_RENDER_BUDGET_MB, None)
        if mb is None:
            return {"ok": False, "error": "ungültiger Wert"}
        self._renderer().set_budget(mb * 1024 * 1024)
        seed = self._last_seed  # snapshot once — close_session may null it concurrently (cf. line 198)
        if seed:  # fill the new headroom right away
            self._kick_prewarm(seed[0])
        return {"ok": True, **self._renderer().stats()}

    def page_count(self, session: str, node_id: str) -> dict:
        node, data, err = self._leaf_data(session, node_id)
        if err:
            return err
        # Route through the shared _pcount cache (same key the windowed render path
        # uses) so this IPC-only call doesn't re-open the PDF on every hit.
        count = self._count_for(node_id, self._version_of(data), data) if data else 0
        return {"ok": True, "session": session, "node": node_id, "count": count}

    def page_dims(self, session: str, node_id: str) -> dict:
        """(width, height) per page in points — for stable placeholder boxes."""
        node, data, err = self._leaf_data(session, node_id)
        if err:
            return err
        from services.render import page_dims
        return {"ok": True, "session": session, "node": node_id,
                "dims": [[w, h] for (w, h) in page_dims(data)],
                # content version: a 180-degree rotation keeps every width/height, the UI still
                # needs to notice it (redaction bars drawn before no longer sit on the text)
                "version": self._version_of(data)}

    _MAX_WINDOW = 32  # pages per render_window call (bridge input is untrusted — R1-06)

    def _clamp_window(self, session, node_id, version, data, first, count):
        """Clamp a requested window to [0, page_count) and at most ``_MAX_WINDOW`` pages.
        Accepted (N-3): a longer contiguous request is silently cut to 32 pages; the caller
        (Preview.jsx fetchMissing) fills the remainder on the next scroll event."""
        try:
            first, count = int(first), int(count)
        except (TypeError, ValueError):
            return 0, 0
        total = self._count_for(node_id, version, data, session=session)
        first = max(0, first)
        return first, max(0, min(count, self._MAX_WINDOW, total - first))

    def render_window(self, session: str, node_id: str, first: int = 0,
                      count: int = 10, dpi: int = 100) -> dict:
        """``_render_window_once``, repeated if a redaction purged the caches while it rendered
        (the answer then came from the old bytes: drop it, forget what it cached, ask again)."""
        for _ in range(3):
            epoch = self._purge_epoch
            resp = self._render_window_once(session, node_id, first, count, dpi)
            if epoch == self._purge_epoch:
                return resp
            with self._lock:
                self._vcache.clear()
            if self._render_service is not None:
                self._render_service.invalidate(node_id)
        return {"ok": False, "error": "Das Dokument wurde währenddessen geändert."}

    def _render_window_once(self, session: str, node_id: str, first: int = 0,
                            count: int = 10, dpi: int = 100) -> dict:
        """Render only pages ``[first, first+count)`` of a leaf, cache-first via the
        shared RenderService. The windowed replacement for ``render`` (all pages)."""
        first = _clamp_int(first, 0, 10**6, 0)
        count = _clamp_int(count, 0, MAX_WINDOW_COUNT, 10)
        dpi = _clamp_int(dpi, MIN_DPI, MAX_DPI, 100)
        with self._lock:
            s = self._sessions.get(session)
            if s is None:
                return {"ok": False, "error": "unknown session"}
            node = s.document.find(node_id)
            if node is None:
                return {"ok": False, "error": f"node not found: {node_id}"}
            data = self._effective(node)
            view_dir = self._view_dirs.get(session)
        version = self._version_of(data) if data else 0
        if view_dir:
            self._maybe_touch_view_dir(view_dir)  # a rendering view window is alive
        if not data:
            return {"ok": True, "session": session, "node": node_id, "first": first, "pages": []}
        from base64 import b64encode
        first, count = self._clamp_window(session, node_id, version, data, first, count)
        # render the requested (small) window now — foreground priority — then ask
        # the middleware to warm the cache around it in the background.
        pages = self._renderer().render_window(node_id, version, data, first, count, dpi)
        self._seed_around(session, node_id, first, dpi)  # warm this node + neighbours
        urls = ["data:image/png;base64," + b64encode(p).decode("ascii") if p else None
                for p in pages]
        return {"ok": True, "session": session, "node": node_id, "first": first, "pages": urls}

    @_epoch_scoped
    def render_compressed_window(self, session: str, node_id: str,
                                 dpi: int = DEFAULT_COMPRESSION_DPI, method: str = None,
                                 first: int = 0, count: int = 10) -> dict:
        """Windowed render of a **transient** compressed variant: compress the node's
        original bytes with ``method``@``dpi`` (engine-memoised), then render pages
        ``[first, first+count)`` of the result through the same RenderService —
        keyed by the *variant's* content hash, so re-browsing a method/DPI is
        instant and only the visible window renders. Never mutates the document.
        ``method`` None/"original" (or ``no_compression``) renders the original
        bytes, reusing the plain preview's cache."""
        first = _clamp_int(first, 0, 10**6, 0)
        count = _clamp_int(count, 0, MAX_WINDOW_COUNT, 10)
        dpi = _clamp_int(dpi, MIN_DPI, MAX_DPI, DEFAULT_COMPRESSION_DPI)
        with self._lock:
            s = self._sessions.get(session)
            if s is None:
                return {"ok": False, "error": "unknown session"}
            node = s.document.find(node_id)
            if node is None:
                return {"ok": False, "error": f"node not found: {node_id}"}
            data = node.original_data
            no_comp = node.no_compression
        if not data:
            return {"ok": True, "session": session, "node": node_id, "first": first,
                    "pages": [], "compressed": False}
        # compress + render outside the lock (CPU-bound); never stored back.
        if no_comp or not method or method == "original":
            variant = data
        else:
            try:
                with self._compressing():
                    variant = self._engine.compress(data, dpi, method,
                                                    cancel=self._cancel_token(node_id).is_set) or data
            except Exception:
                logger.exception("compressed preview failed for node %s", node_id)
                return {"ok": False, "error": "Komprimierung fehlgeschlagen."}
        version = zlib.crc32(variant)  # variant bytes → its own cache identity
        from base64 import b64encode
        first, count = self._clamp_window(session, node_id, version, variant, first, count)
        pages = self._renderer().render_window(node_id, version, variant, first, count, 100)
        self._seed_single(node_id, version, variant, first, 100)  # warm this variant's pages
        self._seed_around(session, node_id, first, 100)  # keep warming the whole document
        urls = ["data:image/png;base64," + b64encode(p).decode("ascii") if p else None
                for p in pages]
        return {"ok": True, "session": session, "node": node_id, "first": first,
                "pages": urls, "compressed": variant is not data}

    # ----------------------------------------------------------------------
    # Save / persistence (lock-aware in-place save vs. plain save-as)
    # ----------------------------------------------------------------------
    # ----------------------------------------------------------------------
    # Overwriting an opened plain PDF (policy: core/save_policy.py)
    # ----------------------------------------------------------------------
    _BACKUP_FAILED_MSG = "Die Sicherungskopie konnte nicht angelegt werden – die Originaldatei wurde nicht überschrieben: {reason}"

    def confirm_overwrite(self, session: str, path: str) -> bool:
        """The user agreed to replace this opened plain PDF. False for any other path."""
        return isinstance(path, str) and self._overwrite.confirm(session, path)

    def _ask_overwrite(self, session: str, path: str):
        """The answer for the UI while ``path`` still needs the confirmation, else None."""
        if not self._overwrite.needs_confirmation(session, path):
            return None
        return {"ok": False, "code": "confirm_overwrite", "path": path,
                "name": os.path.basename(path),
                # None = the user skipped the backup after a redaction (forgo_original_backup)
                "backup": (os.path.basename(save_policy.next_backup_path(path))
                           if self._overwrite.will_backup(session, path) else None),
                "error": "Die Originaldatei wurde nicht überschrieben – zum Überschreiben bitte speichern."}

    _PROTECTED_MSG = ("Die beschädigte Originaldatei wird nicht überschrieben – "
                      "bitte einen anderen Namen wählen.")

    def _is_protected(self, session: str, path: str) -> bool:
        """``path`` is the damaged original this session holds the repaired copy of."""
        return self._same_path(self._protected.get(session), path)

    def _is_open_document(self, path: str) -> bool:
        """``path`` is a BelegTool working document open in some window."""
        with self._lock:
            bound = [p for sid, p in self._paths.items()
                     if p and sid in self._sessions and self._sessions[sid].belegtool_file]
        return any(self._same_path(p, path) for p in bound)

    _OPEN_ELSEWHERE_MSG = "Diese Datei ist in einem anderen Fenster geöffnet. Bitte einen anderen Namen wählen."

    _ALSO_OPEN_MSG = ("Diese Datei ist bereits in einem anderen Fenster geöffnet. "
                      "Bitte nur in einem Fenster ändern: Wer zuletzt speichert, ersetzt den Stand des anderen.")

    def _open_elsewhere(self, session: str, path: str) -> bool:
        """A save to ``path`` would hit a file only ANOTHER window has open: its next save replaces it."""
        return not self._same_path(self.document_path(session), path) and self._in_other_window(session, path)

    def _in_other_window(self, session: str, path: str) -> bool:
        with self._lock:
            others = [p for sid, p in self._paths.items() if p and sid != session and sid in self._sessions]
        return any(self._same_path(p, path) for p in others)

    def _secure_original(self, session: str, path: str):
        """Backup before the first overwrite. Returns None, or the reason nothing may be written."""
        try:
            self._overwrite.secure(session, path)
        except OSError as e:
            logger.warning("backup before overwrite failed", exc_info=True)
            return self._BACKUP_FAILED_MSG.format(reason=e.strerror or str(e))
        return None

    def save_info(self, session: str) -> dict:
        """Preflight for the save dialog: are there computed compression
        alternatives this save would embed? Lets the UI decide whether to ask
        'store alternatives' vs 'save original' before committing to a path."""
        with self._lock:
            s = self._sessions.get(session)
            if s is None:
                return {"ok": False, "error": "unknown session"}
            document = s.document
        from services.variant_store import pending_variant_count
        count = pending_variant_count(document, self._engine)
        return {"ok": True, "has_alternatives": count > 0, "count": count}

    def save(self, session: str, path: str, store_alternatives: bool = True, expect=None) -> dict:
        """Save the document to ``path``. When ``store_alternatives`` is False the
        computed compression variants are NOT embedded (smaller file; the options
        recompute on reopen) — the 'Original speichern' choice in the save dialog."""
        if not isinstance(path, str) or not path.strip():  # IO-8: never write a file named "None"
            return {"ok": False, "error": "Kein gültiger Speicherpfad."}
        # HA-1: saves to one target run one after the other (key-repeat, two windows); the
        # second reads the then-current document, so nothing is lost and no temp is shared.
        with self._save_path_lock(path):
            return self._save_locked(session, path, store_alternatives, expect)

    @contextmanager
    def _save_path_lock(self, path):
        try:
            key = os.path.normcase(os.path.realpath(path))
        except (OSError, ValueError):
            key = path
        with self._save_locks_guard:
            ent = self._save_locks.get(key)
            if ent is None:
                ent = self._save_locks[key] = [threading.Lock(), 0]
            ent[1] += 1
        try:
            with ent[0]:
                yield
        finally:
            with self._save_locks_guard:
                ent[1] -= 1
                if ent[1] == 0:
                    self._save_locks.pop(key, None)

    def discard_view_dir(self, view_dir: str) -> None:
        """Remove a materialized view temp dir whose window could not be opened (HA-3)."""
        with self._lock:
            self._pending_view_dirs.discard(view_dir)
        shutil.rmtree(view_dir, ignore_errors=True)

    def _save_locked(self, session: str, path: str, store_alternatives: bool, expect=None) -> dict:
        # first: a stale call must not ask about the newly shown document's original
        if expect is not None and self._replaced(session, expect):
            return {"ok": False, "stale": True, "error": self._SWAPPED_NOT_SAVED}
        if self._is_protected(session, path):
            return {"ok": False, "error": self._PROTECTED_MSG}
        if self._open_elsewhere(session, path):
            return {"ok": False, "error": self._OPEN_ELSEWHERE_MSG}
        ask = self._ask_overwrite(session, path)
        if ask is not None:
            return ask
        with self._lock:
            s = self._sessions.get(session)
            if s is None:
                return {"ok": False, "error": "unknown session"}
            if expect is not None and s is not expect:
                return {"ok": False, "stale": True, "error": self._SWAPPED_NOT_SAVED}
            document = s.document
            snap_session, snap_doc = s, document  # ST-1/ST-2: what we write / whose it is
            old_path = self._paths.get(session)
            lock = self._locks.get(session)
        document = self._bake_no_gain(document)  # persist auto-confirmed no-gain leaves
        # Save As breaks the DATEV link (D1, audit r1): a save to a DIFFERENT path than the
        # bound one must neither write the provenance into the copy nor keep it in the session.
        def _norm(p):
            return os.path.normcase(os.path.normpath(os.path.abspath(p)))
        breaks_link = (old_path is not None and _norm(path) != _norm(old_path)
                       and document.root.datev is not None)
        if breaks_link:
            document = document.update_node(document.root.id, datev=None)
        # DV-1: Save As (target differs from the bound file) breaks the DATEV link — the copy
        # must not carry the provenance. In-place saves keep it.
        bound = old_path
        was_untitled = bound is None and session not in self._degraded
        is_save_as = not (self._same_path(path, bound)
                          or (lock is not None and self._same_path(path, getattr(lock, "path", None))))
        # The first save of a document filed before it was ever saved writes THAT document: no copy.
        first_save = is_save_as and was_untitled and session not in self._view_dirs
        drop_datev = breaks_link or (is_save_as and not first_save and document.root.datev is not None)
        if drop_datev and document.root.datev is not None:
            document = document.update_node(document.root.id, datev=None)
        in_place_locked = lock is not None and (
            self._same_path(path, old_path)
            or self._same_path(path, getattr(lock, "path", None)))  # degraded session: _paths is None
        failed = self._secure_original(session, path)
        if failed:
            return {"ok": False, "error": failed}
        try:
            if in_place_locked:
                self._save_through_lock(lock, path, document, store_alternatives)
            else:
                from core.bridge import save_belegtool
                save_belegtool(document, path)
                if store_alternatives:
                    from services.variant_store import embed_variants
                    embed_variants(path, document, self._engine)  # persist computed variants
                # R6-I-2: the target was just written completely (atomic) — a stale copy and marker of
                # its PREVIOUS life would make a later restore_from_bak overwrite this save with the
                # old bytes, also when the lock is off now and on again later (audit round 78).
                from infra.file_lock import forget_interrupted_save
                forget_interrupted_save(path)
                if not self._replaced(session, snap_session):  # never re-lock for another document
                    self._relock_after_save_as(session, path)  # save-as under lock → lock the new file
        except Exception as e:
            logger.exception("save failed")
            return {"ok": False, "error": _write_error(path, e)}
        with self._lock:
            same_session = self._sessions.get(session) is snap_session
        if same_session:  # ST-2: never strip the provenance of a document opened meanwhile
            if drop_datev:
                self._datev_set_provenance(session, None)
                self._datev_baseline.pop(session, None)
            if is_save_as and not first_save:
                self._datev_created_unlinked.pop(session, None)  # R2-2: the new file is a new document
        stale = False
        renamed = False
        with self._lock:
            s = self._sessions.get(session)
            if s is not None and s is snap_session:
                s.mark_saved(snap_doc)  # the snapshot we wrote, not edits made meanwhile (ST-1)
                s.belegtool_file = True  # a save always writes the BelegTool format
                # CC-2: a session closed meanwhile must not be re-bound
                self._paths[session] = path  # bind the session to this file for in-place saves
                self._degraded.discard(session)  # the rescue is saved — a normal session again
            else:
                # ST-2: closed or replaced (open on the same id) while we wrote: the file is
                # written, but the new binding/dirty state belongs to the new document
                stale = s is not None
            view_dir = self._view_dirs.get(session)
        if was_untitled:  # AC-3; under the mutation lock: a running merge would write the old name back
            with self._slock(session), self._lock:
                if self._sessions.get(session) is snap_session:
                    renamed = self._adopt_file_name_locked(snap_session, path)
        if view_dir:
            self._touch_view_dir(view_dir)  # saving through a view keeps it sweep-safe
        out = {"ok": True, "session": session, "path": path, "dirty": False}
        with self._lock:
            # Read last, with its number: an edit made while we wrote, or while the name above waited
            # for a running one, keeps the document dirty, and the page can tell which answer is newer.
            s = self._sessions.get(session)
            if s is not None and s is snap_session:
                out.update(self._doc_response_locked(session))
                if renamed:  # AC-3: the UI shows the new document name (root is not persisted in the file)
                    out["name"] = s.document.root.name
        if stale:
            out["stale"] = True
        return out

    @staticmethod
    def _adopt_file_name_locked(s, path) -> bool:
        """AC-3: the first Save-As of an untitled document gives it the new file's name
        (what a re-open would show — the root name is not stored in the file). Silent: a
        derived name, no undo step, no dirty. Caller holds ``self._lock``."""
        from core.commands import Rename
        stem = os.path.splitext(os.path.basename(str(path)))[0].strip()
        root = s.document.root
        if not stem or stem == root.name:
            return False
        s.apply_silent(Rename(root.id, stem))
        return True

    def _save_through_lock(self, lock, path, document, store_alternatives) -> None:
        """Single-write save through the held handle (the lock denies our own open('wb')).
        Guards the non-atomic in-place overwrite with a sibling .bak of the previous bytes,
        removed only after a successful flush."""
        from core.bridge import document_to_storage
        from infra import file_lock
        data = document_to_storage(document).to_bytes()
        if store_alternatives:
            from services.variant_store import embed_variants_bytes
            data, _ = embed_variants_bytes(data, document, self._engine)
        file_lock.write_through_lock(lock, path, data)

    def _write_pdf(self, session, path, data: bytes) -> None:
        """A plain PDF: through our own lock if it holds ``path`` (it denies any other write, also ours),
        else temp file + replace with the .bak-guarded fallback (IO-5)."""
        from formats.pdf_storage import write_file_atomic
        from infra import file_lock
        with self._lock:
            lock = self._locks.get(session)
        if lock is not None and self._same_path(path, getattr(lock, "path", None)):
            file_lock.write_through_lock(lock, path, data)
        else:
            write_file_atomic(path, data)
            file_lock.forget_interrupted_save(path)

    def _relock_after_save_as(self, session, new_path) -> None:
        """After a normal (unlocked) save to a NEW path while file-lock is on: release the
        old lock and lock the just-written file so the session keeps its single-writer hold."""
        if not self._file_lock_enabled:
            return
        with self._lock:
            if new_path == self._paths.get(session):
                return
        self._release_lock(session)
        try:
            from infra import file_lock
            lock = file_lock.FileLock(new_path).acquire()  # R6-I-2: lock only, never restore here
            if lock is not None:
                with self._lock:
                    self._locks[session] = lock
        except Exception:
            logger.warning("[lock] could not lock the new file after save-as", exc_info=True)

    def release(self, session: str) -> dict:
        """Release the session's file lock — called when its window closes so another
        person/window can open the file without quitting the app. Idempotent."""
        self._release_lock(session)
        return {"ok": True}

    @staticmethod
    def _session_docs(s):
        """Every Document a session ever held (current, initial, undo + redo snapshots),
        de-duplicated by identity — nodes that only live in the history still own
        runtime state (variants, page counts, cancel tokens) until the session is gone."""
        docs = {id(s.document): s.document, id(s.initial): s.initial}
        for prev, _cmd in getattr(s, "_undo", ()):
            docs[id(prev)] = prev
        for nxt, _cmd in getattr(s, "_redo", ()):
            docs[id(nxt)] = nxt
        return list(docs.values())

    def _release_documents_locked(self, closed_docs):
        """R3-C2/C3: free the per-document runtime state of ``closed_docs`` that no
        remaining session still uses (closed minus live, live = every document of every
        OTHER session incl. their history — node uids persist, so the same file open
        twice shares ids). Call with ``self._lock`` held, AFTER the session was removed or
        replaced. Returns what ``_release_documents_after`` needs outside the lock."""
        live_docs = []
        for other in self._sessions.values():
            live_docs.extend(self._session_docs(other))
        live_ids, live_src, live_data = set(), [], set()
        for d in live_docs:
            for n in d.root.iter():
                live_ids.add(n.id)
                if n.original_data:
                    live_src.append(n.original_data)
                    live_data.add(id(n.original_data))
                if n.current_data:
                    live_data.add(id(n.current_data))
        closed_ids, closed_src, closed_data = set(), [], set()
        for d in closed_docs:
            for n in d.root.iter():
                closed_ids.add(n.id)
                if n.original_data:
                    closed_src.append(n.original_data)
                    closed_data.add(id(n.original_data))
                if n.current_data:
                    closed_data.add(id(n.current_data))
        gone = closed_ids - live_ids
        for key in [k for k in self._pcount if k[0] in gone]:
            del self._pcount[key]
        for nid in gone:
            ev = self._cancel_tokens.pop(nid, None)
            if ev is not None:
                ev.set()  # abort any in-flight compression of a vanished node
        for k in closed_data - live_data:  # R3-C3: _vcache values pin the bytes themselves
            ent = self._vcache.get(k)
            if ent is not None and id(ent[0]) == k:
                del self._vcache[k]
        return closed_src, live_src

    def _release_documents_after(self, released):
        closed_src, live_src = released
        if hasattr(self._engine, "prune_persisted"):
            # Free the engine's persisted variant bytes of the closed documents, unless
            # another open session still shares them (closed-minus-live, never "all not
            # live": open() seeds variants BEFORE registering the session).
            self._engine.prune_persisted(closed_src, live_src)

    def close_session(self, session: str) -> dict:
        """Free everything a closed window held: its DocumentSession (full bytes +
        undo log), path binding, page-count entries, cancel tokens, file lock and —
        for a materialized tag view — its temp beleg_view_* dir. Then prune the
        shared render cache so the gone nodes' renders can be evicted. Idempotent."""
        with self._lock:
            s = self._sessions.pop(session, None)
            self._paths.pop(session, None)
            self._degraded.discard(session)
            self._protected.pop(session, None)
            self._overwrite.forget(session)
            lock = self._locks.pop(session, None)
            self._datev_baseline.pop(session, None)  # free the DATEV write-back baseline
            self._datev_created_unlinked.pop(session, None)
            with self._slocks_guard:
                self._slocks.pop(session, None)
            # A-7: PDF-Tool sessions bound to nodes of this (organizer) window die with it
            tool_sessions = [pt for pt, (own, _nid) in self._pdftool_bindings.items() if own == session]
            for pt in tool_sessions:
                binding = self._pdftool_bindings.pop(pt, None)
                if binding is not None:
                    self._node_locks.pop(binding, None)
                self._sessions.pop(pt, None)
            view_dir = self._view_dirs.pop(session, None)
            if view_dir is not None:
                self._view_touched.pop(view_dir, None)  # drop its keep-alive timestamp too
            released = self._release_documents_locked(self._session_docs(s)) if s is not None else None
            if self._last_seed and self._last_seed[0] == session:
                self._last_seed = None  # never resume prefetch for a closed session
        if lock is not None:
            lock.release()
        if view_dir is not None:
            import shutil
            shutil.rmtree(view_dir, ignore_errors=True)
        if self._render_service is not None:
            self._render_service.prune(self._all_live_node_ids())
        if released is not None:
            self._release_documents_after(released)
        self._refresh_live_bytes()
        self._release_idle_caches()
        return {"ok": True}

    def _release_idle_caches(self) -> None:
        """SK-1: once NO session remains, free the byte-pinning caches (version memo, page
        counts, cancel tokens, engine variant/digest memos, render cache) so an idle app
        doesn't hold ~100 MB of closed documents. No-op while any window is open."""
        with self._lock:
            if self._sessions:
                return
            self._vcache.clear()
            self._pcount.clear()
            self._live_sizes.clear()
            for ev in self._cancel_tokens.values():
                ev.set()  # nothing is open: abort any in-flight compression
            self._cancel_tokens.clear()
            self._last_seed = None
        if self._render_service is not None:
            self._render_service.prune(())
        release = getattr(self._engine, "release_all", None)
        if release is not None:
            release()

    # ----------------------------------------------------------------------
    # Export (PDF + TOC) and materialize-subset (tag view → new window)
    # ----------------------------------------------------------------------
    def export(self, session: str, path: str, node_ids=None, options=None, expect=None) -> dict:
        """Export to a single PDF. ``node_ids`` exports only those subtrees; otherwise
        the whole document. ``options`` (see toc_export.DEFAULT_EXPORT_OPTIONS) toggles
        the printed TOC (+links), the tag index (+links), and the PDF bookmarks."""
        with self._lock:
            s = self._sessions.get(session)
            if s is None:
                return {"ok": False, "error": "unknown session"}
            if expect is not None and s is not expect:
                return {"ok": False, "stale": True, "error": self._SWAPPED_NOT_SAVED}
            doc = s.document
        from core.bridge import document_to_storage
        storage = document_to_storage(doc)  # immutable → PDFNode tree (bytes, no preview)
        if node_ids:
            wanted = set(node_ids)
            nodes = []

            def walk(pn, above=()):
                if getattr(pn, "uid", None) in wanted:
                    # the tags of the folders left out count for what lies in them (index)
                    pn.tags = list(dict.fromkeys([*pn.tags, *above]))
                    nodes.append(pn)  # whole subtree (export dedupes ancestors)
                    return
                for c in pn.children:
                    walk(c, (*above, *pn.tags))

            for child in storage.root.children:
                walk(child)
        else:
            nodes = list(storage.root.children)
        if not nodes:
            return {"ok": False, "error": "nichts zu exportieren"}
        from formats.toc_export import (
            export_pdf, export_pdf_split_with_toc, plan_split_paths,
            count_total_pages, empty_leaf_names)

        # Leaves with no pages are silently dropped from the export/TOC; collect
        # their names so the UI can tell the user what was left out.
        skipped = empty_leaf_names(nodes)
        if count_total_pages(nodes) == 0:  # AC-2: only empty folders / 0-page leaves
            return {"ok": False, "error": "nichts zu exportieren"}
        # #13: split into several files when a page threshold is set and exceeded.
        if options is not None and not isinstance(options, dict):
            return {"ok": False, "error": "ungültige Daten"}
        opts = options or {}
        split_pages = opts.get("split_pages")
        split_level = opts.get("split_level", "top")
        if split_pages is not None and not isinstance(split_pages, bool):
            try:
                split_pages = int(split_pages)
            except (TypeError, ValueError):
                return {"ok": False, "error": "ungültige Daten"}
        elif split_pages is not None:
            split_pages = None
        if split_level not in ("top", "folder", "page"):
            return {"ok": False, "error": "ungültige Daten"}
        if split_pages is not None and split_pages < 1:
            return {"ok": False, "error": "ungültige Daten"}
        will_split = bool(split_pages) and count_total_pages(nodes) > int(split_pages)
        planned = None
        if will_split:
            try:  # N-2: plan ONCE (page level slices pages), reuse for the guard
                planned = plan_split_paths(nodes, path, int(split_pages), split_level)
            except Exception as e:
                logger.exception("export planning failed")
                return {"ok": False, "error": str(e)}
            planned_n = len(planned)
            if planned_n > MAX_EXPORT_PARTS:
                return {"ok": False, "error": f"Zu viele Teile ({planned_n}, höchstens {MAX_EXPORT_PARTS}) – bitte größere Seitenzahl wählen"}
            if planned_n <= 1:
                will_split = False  # a single part is a plain export: user-confirmed path + options (C5)
        targets = planned if will_split else [path]  # every file this export writes
        if any(self._is_protected(session, t) for t in targets):
            return {"ok": False, "error": self._PROTECTED_MSG}
        if any(self._is_open_document(t) for t in targets):
            return {"ok": False, "error": "Diese Datei ist das geöffnete Dokument – der Export würde Ordner "
                                          "und Namen verwerfen. Bitte einen anderen Namen wählen."}
        # Guard the ACTUAL part files (not just the base name) against overwriting —
        # the host confirms before we clobber them, then re-calls with overwrite=True.
        if will_split and not opts.get("overwrite"):
            existing = [p for p in planned if os.path.exists(p)]
            if existing:
                return {"ok": False, "code": "exists", "existing": existing, "paths": planned}
        for target in targets:  # an opened plain PDF: same consent as for saving over it
            ask = self._ask_overwrite(session, target)
            if ask is not None:
                return ask
        for target in targets:
            failed = self._secure_original(session, target)
            if failed:
                return {"ok": False, "error": failed}
        problems: list = []  # export degradations (failed page slices, N-3) → warning
        try:
            if will_split:
                paths = export_pdf_split_with_toc(nodes, path, int(split_pages), split_level,
                                                  problems=problems, options=options)
            else:
                export_pdf(nodes, path, options, problems)
                paths = [path]
        except Exception as e:
            logger.exception("export failed")
            return {"ok": False, "error": _write_error(path, e)}
        result = {"ok": True, "session": session, "path": paths[0],
                  "paths": paths, "count": len(nodes)}
        warn_parts = list(problems)
        if skipped:  # last: the UI reads everything after it as names
            warn_parts.append("Ohne Seiten übersprungen: " + ", ".join(skipped))
        if warn_parts:
            result["warning"] = "; ".join(warn_parts)
        return result

    _RESERVED_NAMES = {"CON", "PRN", "AUX", "NUL",
                       *(f"COM{i}" for i in range(1, 10)),
                       *(f"LPT{i}" for i in range(1, 10))}
    _MAX_COMPONENT = 120
    _MAX_PATH_BUDGET = 240

    MAX_RENDER_BUDGET_MB = MAX_BUDGET_MB  # R4-BI-4 ceiling for set_render_budget (SEC-4 bound)

    @classmethod
    def _is_reserved_name(cls, name):
        """Windows device name test: case-insensitive, superscript digits (COM¹..³) mapped,
        and trailing spaces/dots before the extension ignored ('NUL .pdf', 'nul.tar.gz')."""
        head = str(name).split(".")[0].rstrip(" ").upper()
        head = head.translate({0xB9: "1", 0xB2: "2", 0xB3: "3"})
        return head in cls._RESERVED_NAMES

    @classmethod
    def _safe_filename(cls, name, default, dir_len=None, ext_len=0):
        """A filesystem-safe base name (no extension) from an arbitrary user/tag/document
        string: strip illegal chars, control/bidi chars, trailing dots/spaces (also per dotted
        component), and Windows-reserved device names (also superscript/space variants).
        Capped at ``_MAX_COMPONENT`` chars; when the target directory length ``dir_len`` is known
        the whole path (dir + sep + name + ``ext_len``) stays below ``_MAX_PATH_BUDGET``, else the
        default is used. Used wherever such a name becomes a real temp/disk path with no native
        dialog to vet it (materialize_subset's view title, datev_export's part files)."""
        import re as _re
        raw = _re.sub("[\x00-\x1f\x7f-\x9f\u200b\u202a-\u202e\u2066-\u2069\ufeff]", "",
                      str(name or default))
        safe = _re.sub(r'[<>:"/\\|?*]', "_", raw)
        safe = safe.strip().rstrip(". ")  # ZWJ/ZWNJ/LRM/RLM kept (R13-2)
        limit = cls._MAX_COMPONENT
        if dir_len is not None:
            limit = min(limit, cls._MAX_PATH_BUDGET - int(dir_len) - 1 - int(ext_len))
        if limit < 1:
            return default
        # R9-E2/E3: cap the base name, keeping a short extension, so a huge document/file
        # name can't push a temp path past the OS limit.
        stem, ext = _split_name(safe)
        if (len(safe) > limit and stem and 1 < len(ext) <= len(".belegtool") and ext.replace(".", "").isalnum()
                and limit > len(ext)):
            safe = stem[:limit - len(ext)].rstrip(". ") + ext
        else:
            safe = safe[:limit].rstrip(". ")
        if not safe or cls._is_reserved_name(safe):
            return default
        import unicodedata as _ud
        if not any(_ud.category(c) not in ("Cf", "Zs", "Zl", "Zp", "Cc", "Cn")
                   and not "\ufe00" <= c <= "\ufe0f" and not "\U000e0100" <= c <= "\U000e01ef"
                   for c in safe):
            return default  # R14-1: ZWJ/LRM/word-joiner/variation selectors only = invisible name
        return safe

    def materialize_subset(self, session: str, node_ids, name=None) -> dict:
        """Write a NEW .belegtool containing only ``node_ids`` — the nodes a tag view
        is currently displaying — kept in the document's **normal order and structure**
        (an ancestor of a kept node is itself kept). The view's grouping is NOT applied:
        the copy mirrors the real tree, just without the hidden nodes. ``name`` renames
        the new document's root (the used tag prefixed onto the old name). Returns the
        temp file path so the host can open it in a fresh, fully-editable window."""
        from dataclasses import replace
        with self._lock:
            s = self._sessions.get(session)
            if s is None:
                return {"ok": False, "error": "unknown session"}
            document = s.document
        ids = set(node_ids or [])
        if not ids:
            return {"ok": False, "error": "nichts angezeigt"}

        # keep a child only if it is displayed; ancestors of a displayed node are
        # themselves displayed (the view always shows the path), so a node absent from
        # ``ids`` has no displayed descendants and is dropped whole.
        def prune(n):
            return replace(n, children=tuple(prune(c) for c in n.children if c.id in ids))

        new_root = replace(prune(document.root), datev=None)  # a part is not the document DATEV holds
        if not new_root.children:
            return {"ok": False, "error": "nichts angezeigt"}
        import tempfile
        from core.bridge import save_belegtool
        # open() titles a document from its FILE NAME (stem), so encode the wanted name
        # there — in its own temp dir to avoid mkstemp's random suffix in the title.
        # The name flows from a tag string → window title: make it a safe base name.
        view_dir = tempfile.mkdtemp(prefix="beleg_view_")
        safe = self._safe_filename(name, "Ansicht", dir_len=len(view_dir), ext_len=len(".belegtool"))
        path = os.path.join(view_dir, f"{safe}.belegtool")
        try:
            save_belegtool(Document(new_root), path)
        except BaseException as e:
            import shutil
            shutil.rmtree(os.path.dirname(path), ignore_errors=True)  # don't orphan the temp dir (IO-7)
            if not isinstance(e, Exception):
                raise
            logger.exception("materialize_subset failed")
            return {"ok": False, "error": str(e)}
        with self._lock:  # remember the temp dir until its new window opens (then per-session)
            self._pending_view_dirs.add(os.path.dirname(path))
            self._view_origin[os.path.dirname(path)] = session
        return {"ok": True, "path": path, "count": sum(1 for _ in new_root.iter()) - 1}

    # ----------------------------------------------------------------------
    # Compression options + import (paths / base64 bytes)
    # ----------------------------------------------------------------------
    @_epoch_scoped
    def compress_options(self, session: str, node_id: str, dpi: int = 150) -> dict:
        """Available compression methods for a leaf at ``dpi`` (smallest first)."""
        dpi = _clamp_int(dpi, MIN_DPI, MAX_DPI, 150)
        with self._lock:
            s = self._sessions.get(session)
            if s is None:
                return {"ok": False, "error": "unknown session"}
            node = s.document.find(node_id)
            if node is None:
                return {"ok": False, "error": f"node not found: {node_id}"}
            data = node.original_data
        if not data:
            return {"ok": True, "session": session, "node": node_id, "dpi": dpi,
                    "original_size": 0, "options": []}
        token = self._cancel_token(node_id)
        try:
            with self._compressing():
                sizes = self._engine.compress_methods(data, dpi, cancel=token.is_set)
        except Exception:
            # CP-4: a failed evaluation is NOT a 'nothing smaller' verdict — log it, surface
            # it, and never persist no-gain for it.
            logger.exception("compress_options failed for node %s", node_id)
            return {"ok": False, "error": "Komprimierung fehlgeschlagen."}
        options = sorted(
            ({"method": m, "size": sz} for m, sz in sizes.items()),
            key=lambda o: o["size"],
        )
        if not options and not token.is_set() and dpi <= DEFAULT_COMPRESSION_DPI:
            # R2-C1: only an evaluation at the reference DPI (or lower) may decide
            # 'no gain' — an empty list at 300 says nothing about 150.
            # Genuinely evaluated, nothing smaller -> persist the derived 'no gain'
            # verdict so the red 'undecided' dot stays resolved across moves/reopen.
            # A cancelled run (token set) ALSO yields no options but wasn't evaluated,
            # so it is skipped. Silent: this is not a human edit (no undo, no dirty).
            self._mark_no_gain(session, node_id, data)
        elif options:
            # R2N-2: a variant exists at THIS dpi → 'nothing smaller' no longer holds for
            # the document; withdraw a persisted verdict from an earlier evaluation.
            self._clear_no_gain(session, node_id, data)
        return {"ok": True, "session": session, "node": node_id, "dpi": dpi,
                "original_size": len(data), "options": options}

    def _clear_no_gain(self, session: str, node_id: str, evaluated) -> None:
        with self._slock(session), self._lock:
            s = self._sessions.get(session)
            if s is None:
                return
            node = s.document.find(node_id)
            if (node is not None and not node.is_folder and node.compression_no_gain
                    and (node.original_data is evaluated or node.original_data == evaluated)):
                s.apply_silent(_ClearNoGain((node_id,)))

    def _mark_no_gain(self, session: str, node_id: str, evaluated=None) -> None:
        """Record the derived 'nothing smaller found' verdict on a still-compressible
        leaf (no source dropped, not already applied/blocked/decided). Applied silently
        so it neither enters undo/redo nor marks the document dirty."""
        from core.commands import SetNoGain
        with self._slock(session), self._lock:
            s = self._sessions.get(session)
            if s is None:
                return
            node = s.document.find(node_id)
            # C3: only if the node still holds the bytes that were evaluated (a Rotate /
            # SetNodeBytes during a slow evaluation replaced them → verdict is stale).
            if (node is not None and not node.is_folder and node.original_data is not None
                    and (evaluated is None or node.original_data is evaluated
                         or node.original_data == evaluated)
                    and not node.is_compressed and not node.no_compression
                    and not node.compression_no_gain):
                s.apply_silent(SetNoGain((node_id,)))

    _MULTI_SHEET_MSG = ("Das Dokument hat mehrere Blätter oder eine Struktur — bitte im "
                        "Organizer öffnen; das PDF-Tool würde nur das erste Blatt speichern.")

    @staticmethod
    def _is_single_sheet(s) -> bool:
        """R4-PT1: the session holds exactly ONE leaf and no folder besides the root —
        the only shape the PDF-Tool (one PDF) can round-trip without dropping content."""
        root = s.document.root
        nodes = list(root.iter())
        leaves = [n for n in nodes if not n.is_folder]
        return len(leaves) == 1 and all(n is root for n in nodes if n.is_folder)

    def get_pdf_bytes(self, session: str) -> dict:
        """Effective PDF bytes of a PDF-bound session (a single-leaf document, as
        produced by opening a plain .pdf) as base64 — handed to PDF.js in the
        PDF-Tool surface. Returns the first leaf's current (else original) bytes."""
        import base64
        with self._lock:
            s = self._sessions.get(session)
            if s is None:
                return {"ok": False, "error": "unknown session"}
            if not self._is_single_sheet(s):
                return {"ok": False, "error": self._MULTI_SHEET_MSG}
            leaves = [n for n in s.document.root.iter() if not n.is_folder]
            data = (leaves[0].current_data or leaves[0].original_data) if leaves else None
        if not data:
            return {"ok": False, "error": "no pdf bytes in session"}
        return {"ok": True, "name": leaves[0].name, "data_b64": base64.b64encode(data).decode("ascii")}

    # --- PDF-Tool node binding (lock + save-back) --------------------------
    @staticmethod
    def _content_mutated_ids(cmd) -> list:
        """Node ids whose CONTENT/existence a command changes (not mere reposition /
        metadata). These conflict with a PDF-Tool lock; Move/Rename/SetStatus/SetTags/
        collapse do not."""
        name = type(cmd).__name__
        if name in ("Compress", "Rotate", "Redact", "Split", "SplitInto", "Commit", "Reset", "Delete"):
            return [cmd.node_id]
        if name in ("Merge", "DeleteMany"):
            return list(cmd.node_ids)
        return []

    @staticmethod
    def _with_descendants(doc, ids) -> list:
        """``ids`` plus every descendant id — deleting a FOLDER removes the locked leaf below it."""
        out = []
        for nid in ids:
            node = doc.find(nid)
            out.extend(n.id for n in node.iter()) if node is not None else out.append(nid)
        return out

    def _locked_conflict(self, session, cmd):
        """The locked node id a command would content-mutate, or None."""
        with self._lock:
            s = self._sessions.get(session)
            for nid in self._content_mutated_ids(cmd):
                if (session, nid) in self._node_locks:
                    return nid
                # deleting/merging an ANCESTOR folder content-mutates every descendant
                node = s.document.find(nid) if s is not None else None
                if node is not None and node.is_folder:
                    for d in node.iter():
                        if (session, d.id) in self._node_locks:
                            return d.id
        return None

    def node_locked(self, session: str, node_id: str) -> bool:
        with self._lock:
            return (session, node_id) in self._node_locks

    def open_node_in_pdftool(self, session: str, node_id: str) -> dict:
        """Bind a leaf to a new PDF-Tool session and LOCK it in its organizer session.
        Returns the new session id (its single-leaf doc carries the node's effective
        bytes; ``get_pdf_bytes`` serves them to PDF.js)."""
        from core.model import Document, Node
        with self._slock(session), self._lock:  # waits for a running redaction of this session
            owner = self._sessions.get(session)
            if owner is None:
                return {"ok": False, "error": "unknown session"}
            node = owner.document.find(node_id)
            if node is None:
                return {"ok": False, "error": f"node not found: {node_id}"}
            if node.is_folder:
                return {"ok": False, "error": "Ordner können nicht im PDF-Tool geöffnet werden."}
            if (session, node_id) in self._node_locks:
                return {"ok": False, "code": "node_locked",
                        "error": "Dieser Eintrag ist bereits im PDF-Tool geöffnet."}
            data = node.current_data or node.original_data
            if not data:
                return {"ok": False, "error": "Eintrag hat keine PDF-Daten."}
            leaf = Node(name=node.name, original_data=data, pdf_length=node.pdf_length)
            doc = Document(Node(name=node.name, is_folder=True, children=(leaf,)))
            pt = self._new_locked(doc)
            self._node_locks[(session, node_id)] = pt
            self._pdftool_bindings[pt] = (session, node_id)
            return {"ok": True, "session": pt}

    def save_node_back(self, pdftool_session: str, data_b64: str = None) -> dict:
        """Write the PDF-Tool session's edited bytes back into the bound node (new source
        → compression reset), marking the organizer session dirty. Undoable there.
        ``data_b64`` (PDF.js ``saveDocument()`` output: filled forms + added FreeText) is
        the edited PDF — it also updates the tool session so a later reopen shows (and can
        re-edit) the additions. Without it, the tool session's current bytes are used."""
        import base64
        from core.commands import SetNodeBytes
        with self._lock:
            binding = self._pdftool_bindings.get(pdftool_session)
            tool_alive = pdftool_session in self._sessions
        if binding is None:
            if not tool_alive:  # R2-08: the organizer window was closed (A-7 freed the tool session)
                return {"ok": False, "error": "Sitzung nicht mehr vorhanden — bitte als Datei speichern"}
            return {"ok": False, "error": "kein an einen Eintrag gebundenes PDF-Tool"}
        owner_session, node_id = binding
        with self._slock(owner_session), self._lock:
            binding = self._pdftool_bindings.get(pdftool_session)
            if binding is None:
                return {"ok": False, "error": "kein an einen Eintrag gebundenes PDF-Tool"}
            owner_session, node_id = binding
            t = self._sessions.get(pdftool_session)
            owner = self._sessions.get(owner_session)
            if t is None or owner is None:
                return {"ok": False, "error": "Sitzung nicht mehr vorhanden — bitte als Datei speichern"}
            leaves = [n for n in t.document.root.iter() if not n.is_folder]
            data = (leaves[0].current_data or leaves[0].original_data) if leaves else None
            # A-8: validate the target BEFORE touching the tool session
            if owner.document.find(node_id) is None:
                return {"ok": False, "error": "Zieleintrag nicht mehr vorhanden"}
            if data_b64 is not None and leaves:
                # R4-PT5: a payload that is given but undecodable/empty is an error — never a
                # silent fall-back to the old bytes reported as ok:True.
                edited, err = self._decode_pdf_b64(data_b64)
                if err:
                    return err
                err = self._check_pdf_payload(edited, leaves[0].pdf_length)
                if err:
                    return err
                try:
                    # keep the tool session in sync (reopen shows + re-edits the additions)
                    # AND write these edited bytes to the owner — the immutable document means
                    # the post-dispatch leaf is a new object, so use `edited` directly here.
                    t.dispatch(SetNodeBytes(leaves[0].id, edited))
                except CommandError as e:
                    return {"ok": False, "error": str(e)}
                data = edited
            if not data:
                return {"ok": False, "error": "keine Daten zum Speichern"}
            target = owner.document.find(node_id)
            if target is None:
                return {"ok": False, "error": "Zieleintrag nicht mehr vorhanden"}
            if data == (target.current_data or target.original_data):
                # PT-4 (audit x4): an unedited save must not replace the node's source (that
                # would reset the compression decision and make the compressed bytes the
                # "source"). Nothing changed → nothing to write.
                return {"ok": True, "owner": owner_session, "node": node_id, "unchanged": True}
            try:
                owner.dispatch(SetNodeBytes(node_id, data))  # bypasses the dispatch lock guard (legit holder)
            except CommandError as e:
                return {"ok": False, "error": str(e)}
        self._after_mutate(owner_session, {"ok": True})  # token revive / cache prune / prefetch kick
        return {"ok": True, "owner": owner_session, "node": node_id}

    @staticmethod
    def _decode_pdf_b64(data_b64):
        """Decode a PDF-Tool save payload. Returns ``(bytes, None)`` or ``(None, error_dict)``."""
        import base64
        if not data_b64:
            return None, {"ok": False, "error": "keine Daten zum Speichern"}
        try:
            data = base64.b64decode(data_b64)
        except Exception:
            return None, {"ok": False, "error": "ungültige Daten"}
        if not data:
            return None, {"ok": False, "error": "ungültige Daten"}
        return data, None

    @staticmethod
    def _check_pdf_payload(data, old_pages=None):
        """T-4: ``None`` if ``data`` opens as a PDF with >= 1 page (0 pages only when the
        node legitimately had 0), else an error dict. Nothing is changed by the caller then."""
        import io
        import pikepdf
        try:
            with pikepdf.open(io.BytesIO(data)) as pdf:
                pages = len(pdf.pages)
        except Exception:
            return {"ok": False, "error": "ungültiges PDF"}
        if pages < 1 and old_pages != 0:
            return {"ok": False, "error": "ungültiges PDF"}
        return None

    def _dispatch_pdf_bytes(self, session, data, needs_path=False):
        """SESSION-ONLY: write ``data`` into a PDF-Tool **bridge** session's first leaf
        (``SetNodeBytes``). No disk write. Returns ``{ok}`` or an error dict."""
        from core.commands import SetNodeBytes  # CommandError is module-level (line 25)
        with self._slock(session), self._lock:  # R-1: serialise with the unlocked slow _mutate
            s = self._sessions.get(session)
            if s is None:
                return {"ok": False, "error": "unbekannte Sitzung"}
            leaves = [n for n in s.document.root.iter() if not n.is_folder]
            if not leaves:
                return {"ok": False, "error": "kein PDF im Dokument"}
            if not self._is_single_sheet(s):
                return {"ok": False, "error": self._MULTI_SHEET_MSG}
            err = self._check_pdf_payload(data, leaves[0].pdf_length)
            if err:
                return err
            if needs_path and not self._paths.get(session):  # opened with damage: the UI asks for a file name
                return {"ok": False, "code": "no_path", "error": "Kein lokaler Speicherort gebunden."}
            try:
                s.dispatch(SetNodeBytes(leaves[0].id, data))
            except CommandError as e:
                return {"ok": False, "error": str(e)}
        return {"ok": True}

    def update_pdf_bytes(self, session: str, data_b64: str) -> dict:
        """Bake PDF.js-edited bytes into a PDF-Tool **bridge** session (a single-leaf ``.pdf``
        opened via ``open``) — **SESSION ONLY, no disk write**. Used to bake an edit BEFORE a
        guarded DATEV write-back/file: the on-disk ``.pdf`` is written only AFTER a successful
        verdict (by ``_datev_local_persist``), so a refused/declined write-back never clobbers
        the local checkout file. Returns ``{ok}``."""
        data, err = self._decode_pdf_b64(data_b64)
        if err:
            return err
        return self._dispatch_pdf_bytes(session, data)

    def save_pdf_bytes(self, session: str, data_b64: str) -> dict:
        """The plain „Speichern" for a directly-opened ``.pdf`` (bridge session, NOT a node
        binding; that path uses ``save_node_back``): bake the edits into the session AND write
        them to the bound ``.pdf`` on disk now. (A DATEV write-back/file instead bakes via
        ``update_pdf_bytes`` and persists only after its guard passes.) Returns
        ``{ok, local_saved, local_kind, local_error}`` — ``local_error`` is set (and
        ``local_saved`` None) when the on-disk write failed though ``ok`` stays True; the JS
        caller must check it to avoid reporting a false success."""
        data, err = self._decode_pdf_b64(data_b64)
        if err:
            return err
        ask = self._ask_overwrite(session, self.document_path(session))
        if ask is not None:
            return ask  # nothing changed yet
        res = self._dispatch_pdf_bytes(session, data, needs_path=True)
        if not res.get("ok"):
            return res
        res.update(self._datev_local_persist(session, data))   # write the .pdf on disk too
        return res

    def save_pdf_as(self, session: str, data_b64: str, path: str) -> dict:
        """„Speichern unter“ of the PDF-Tool: write the edited PDF to ``path`` and bind the
        session to it. The previously opened file stays as it is."""
        if not isinstance(path, str) or not path.lower().endswith(".pdf"):
            return {"ok": False, "error": "Bitte einen Dateinamen mit der Endung .pdf wählen."}
        data, err = self._decode_pdf_b64(data_b64)
        if err:
            return err
        if self._is_protected(session, path):
            return {"ok": False, "error": self._PROTECTED_MSG}
        if self._open_elsewhere(session, path):
            return {"ok": False, "error": self._OPEN_ELSEWHERE_MSG}
        ask = self._ask_overwrite(session, path)
        if ask is not None:
            return ask
        res = self._dispatch_pdf_bytes(session, data)
        if not res.get("ok"):
            return res
        bound = self.document_path(session)
        with self._save_path_lock(path):
            failed = self._secure_original(session, path)
            if failed:
                return {"ok": False, "error": failed}
            try:
                self._write_pdf(session, path, data)
            except OSError as e:
                return {"ok": False, "error": _write_error(path, e)}
        if not self._same_path(path, bound):
            # Save As breaks the DATEV link, like the organizer's save (DV-1)
            self._datev_set_provenance(session, None)
            with self._lock:
                self._datev_baseline.pop(session, None)
                self._datev_created_unlinked.pop(session, None)
            self._relock_after_save_as(session, path)
        with self._lock:
            s = self._sessions.get(session)
            if s is not None:
                s.mark_saved()
                self._paths[session] = path
        return {"ok": True, "path": path, "local_saved": path, "local_error": None, "local_kind": "pdf"}

    def break_node_binding(self, session: str, node_id: str) -> dict:
        """Release a node's PDF-Tool lock so the organizer op can proceed; the bound
        pdf-tool session is detached (its later save-back will report no binding)."""
        with self._lock:
            pt = self._node_locks.pop((session, node_id), None)
            if pt is not None:
                self._pdftool_bindings.pop(pt, None)
        return {"ok": True}

    def has_open_pdftool(self, session: str) -> bool:
        """R2-08: whether PDF-Tool windows are still bound to this organizer session."""
        with self._lock:
            return any(b[0] == session for b in self._pdftool_bindings.values())

    def pdftool_owner(self, pdftool_session: str):
        """Organizer session a node-bound PDF-Tool session belongs to (None if unbound)."""
        with self._lock:
            binding = self._pdftool_bindings.get(pdftool_session)
        return binding[0] if binding else None

    def close_pdftool(self, pdftool_session: str) -> dict:
        """Close a PDF-Tool session: release its node lock and free the session."""
        with self._lock:
            binding = self._pdftool_bindings.pop(pdftool_session, None)
            if binding is not None:
                self._node_locks.pop(binding, None)
            self._sessions.pop(pdftool_session, None)
            with self._slocks_guard:
                self._slocks.pop(pdftool_session, None)
            self._prune_dead_ids_locked()  # R16-3: its page counts / cancel tokens
        if self._render_service is not None:
            self._render_service.prune(self._all_live_node_ids())
        return {"ok": True}

    # ----------------------------------------------------------------------
    # DATEV mode (lazy; the datev package is imported only when mode is ON)
    # docs/datev-integration-design.md
    # ----------------------------------------------------------------------
    def _datev_connect_worker(self, epoch):
        """Build the DatevService off the bridge thread (the curl SSO handshake is slow).
        Stores the result and clears the in-flight flag; on failure records it so status
        polls don't re-arm an endless reconnect loop (only a mode toggle / explicit op retries).
        Re-checks mode AND the connect epoch under the lock so a connect that finishes AFTER a
        mode-off — or after an off→on toggle already started a fresh connect — isn't adopted: a
        worker from a superseded epoch discards its result and leaves the current state untouched."""
        svc = None
        err = None
        try:
            from datev import _log as datev_log
            from datev.inapp import DatevService
            from infra.settings import load_settings
            # datev has no host imports: inject the always-on diag sink and mirror the host
            # logger's level/handlers onto datev's own logger so behaviour stays identical.
            datev_log.set_diag(diag)
            datev_log.logger.setLevel(logger.level)
            for h in logger.handlers:
                if h not in datev_log.logger.handlers:
                    datev_log.logger.addHandler(h)
            svc = DatevService.connect(load_settings())
        except Exception as e:
            logger.warning("[datev] connect failed", exc_info=True)
            err = str(e).strip() or None  # R2-1: keep the reason (e.g. broken datev.config.json)
        with self._datev_lock:
            if epoch != self._datev_connect_epoch:
                return  # superseded by a newer connect epoch (mode toggled since) — discard silently
            self._datev_connect_error = err if svc is None else None
            self._datev_service = svc if self._datev_mode else None  # drop a now-stale result
            self._datev_connecting = False
            self._datev_failed = self._datev_mode and svc is None

    def _datev_start_connect(self, force: bool = False):
        """Kick off a single background connect if mode is on and none is ready/in-flight.
        Idempotent: a second call while connecting (or after success) is a no-op. After a failed
        connect it stays a no-op (no auto-retry storm) UNLESS ``force`` — an explicit user op
        retries once; status polls do not."""
        with self._datev_lock:
            if (not self._datev_mode or self._datev_service is not None
                    or self._datev_connecting or (self._datev_failed and not force)):
                return
            self._datev_connecting = True
            self._datev_attempted = True
            self._datev_failed = False
            self._datev_connect_error = None
            epoch = self._datev_connect_epoch
        threading.Thread(target=self._datev_connect_worker, args=(epoch,), daemon=True,
                         name="datev-connect").start()

    def _datev_get_service(self, block: bool = False, timeout: float = 45.0):
        """The live DatevService (mode must be ON). NON-BLOCKING by default: returns the
        service if the background connect has finished, else None — so status polls never
        freeze the UI and a failed connect doesn't spin. ``block=True`` waits up to ``timeout`` s
        for an in-flight connect (and forces ONE retry after a prior failure), for the few
        user-initiated ops that genuinely need the service (checkout capture, file-anew, write-back)."""
        if not self._datev_mode:
            return None
        with self._datev_lock:
            if self._datev_service is not None:
                return self._datev_service
        self._datev_start_connect(force=block)  # status polls: respect the failed gate; ops: retry once
        if not block:
            return None
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self._datev_lock:
                if self._datev_service is not None:
                    return self._datev_service
                if not self._datev_connecting:
                    return None  # connect finished and failed — don't spin
            time.sleep(0.05)
        return None

    def datev_status(self) -> dict:
        """DATEV-mode + connection state for the UI. When mode is OFF this never imports
        the datev package (cheap, safe to call on every launch). NON-BLOCKING: while the
        background connect is still running it reports ``connecting`` so the UI can poll
        instead of freezing for the whole SSO handshake."""
        if not self._datev_mode:
            return {"ok": True, "datev_mode": False, "connected": False}
        svc = self._datev_get_service()  # non-blocking; starts the connect if needed
        if svc is not None:
            st = svc.status()
            st["datev_mode"] = True
            return st
        with self._datev_lock:
            connecting = self._datev_connecting
            connect_error = self._datev_connect_error
        if connecting:
            return {"ok": True, "datev_mode": True, "connected": False, "connecting": True}
        return {"ok": True, "datev_mode": True, "connected": False,
                "error": connect_error or "Keine Verbindung zur DATEV-Schnittstelle."}

    def set_datev_mode(self, on: bool) -> dict:
        """Persist the DATEV-mode flag (per-user settings.json) and (re)build/drop the
        service. Returns the refreshed status."""
        from infra.settings import update_settings
        on = bool(on)
        try:
            update_settings(datev_mode=on)
        except OSError:  # IO-6: don't claim a mode that was not persisted; runtime state unchanged
            logger.warning("set_datev_mode: settings not persisted", exc_info=True)
            return {"ok": False, "error": "DATEV-Einstellung konnte nicht gespeichert werden."}
        with self._datev_lock:
            self._datev_mode = on
            self._datev_service = None  # rebuild on next use (or drop when off)
            self._datev_clients_cache = None
            # reset the connect flags so a re-enable starts a fresh connect (and a connect that
            # was in flight during a mode-off can't block the next start via a stale _connecting).
            self._datev_connecting = False
            self._datev_attempted = False
            self._datev_failed = False
            self._datev_connect_error = None
            self._datev_connect_epoch += 1  # supersede any in-flight connect from the previous epoch
        if not on:
            # The baselines stay: they say what each open document looked like in DATEV when it was
            # opened. Rebuilt later from edited bytes they could never match (audit round 52).
            with self._lock:
                self._datev_created_unlinked.clear()
        else:
            self._datev_start_connect()  # warm the connection in the background
        return self.datev_status()

    @staticmethod
    def _datev_backup_dir():
        # R6-P3: local (not roaming) — a copy of a client document must not follow the profile
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(base, APP_NAME, "datev_backups")

    @staticmethod
    def _legacy_datev_backup_dir():
        """Pre-R6 location (Roaming). Never migrated, only swept."""
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
        return os.path.join(base, APP_NAME, "datev_backups")

    def _datev_effective_bytes(self, session):
        """The current document's bytes for DATEV (the upload AND the content-guard baseline).
        A BelegTool working document (``belegtool_file``) is sent as the complete file a normal
        save would write (pages + ``/JSONStructure`` + variant attachments), never flattened;
        anything else is the plain combined PDF."""
        with self._lock:
            s = self._sessions.get(session)
            doc = s.document if s else None
            belegtool = s is not None and s.belegtool_file
        if doc is None:
            return None
        from core.bridge import document_to_storage
        if not belegtool:
            root = document_to_storage(doc).root
            data = root.current_pdf_data
            if root.missing:
                raise ValueError("pages missing: " + ", ".join(root.missing))
            return data
        storage = document_to_storage(self._bake_no_gain(doc))
        if not storage.root.current_pdf_data:
            return b""  # no pages: never file or write back an empty document
        from services.variant_store import embed_variants_bytes
        data, _ = embed_variants_bytes(storage.to_bytes(), doc, self._engine)
        return data

    def _datev_upload_bytes(self, session):
        """``(bytes, None)`` or ``(None, answer)``: never send a document with pages missing."""
        try:
            return self._datev_effective_bytes(session), None
        except Exception:
            logger.exception("[datev] document could not be put together")
            return None, {"ok": False, "error": "Nicht alle Seiten konnten übernommen werden "
                                                "– nichts nach DATEV gesendet."}

    def _datev_is_belegtool(self, session) -> bool:
        with self._lock:
            s = self._sessions.get(session)
            return s is not None and s.belegtool_file

    def _datev_provenance(self, session):
        with self._lock:
            s = self._sessions.get(session)
            prov = s.document.root.datev if s else None
            return prov if isinstance(prov, dict) else None  # u4 BP-7: never a non-dict

    def _datev_set_provenance(self, session, provenance, expect=None):
        """Set/clear the root's provenance SILENTLY (origin metadata, not a user edit;
        no undo/dirty), so a later save persists it. ``expect``: only for that document."""
        from core.commands import SetDatev
        with self._slock(session), self._lock:  # R-1
            s = self._sessions.get(session)
            if s is not None and (expect is None or s is expect):
                s.apply_silent(SetDatev(provenance))

    def _datev_capture_on_open(self, session, path, resp):
        """On open in DATEV mode: capture a checkout's provenance + open-time content baseline,
        persist provenance on the root, and annotate ``resp`` (badge + 'checked out at open').

        ⚠️ NON-BLOCKING (v3.11.0 fix for the "12-20 s PDF-Tool checkout open" regression). The
        open path must NEVER wait on the slow SSO handshake. So we peek at the service
        NON-BLOCKING (``block=False``):
        - service already up → full capture exactly as before (``svc.capture_provenance``);
        - service still connecting AND this is a checkout path → capture only the CHEAP, service-
          free half (provenance from the path + the content guard ``opened_sha256`` hashed from
          the LOCAL checkout file, which IS the server file DATEV materialised) and mark the
          server half ``pending_server``; ``datev_save_back`` completes it later
          (``_datev_complete_baseline``) since it blocks for the service anyway;
        - not a checkout and no service → nothing to capture (a normal .pdf is never connected).
        Trade-off when still connecting: the up-front 'already checked out by someone else' hint
        surfaces as a LOCKED verdict at write-back instead of on open — still safe, just later."""
        try:
            from datev.provenance import parse_checkout_path
            _parsed = parse_checkout_path(path)
        except Exception:  # e.g. '²' stem: isdigit() but int() fails → just not a checkout
            logger.warning("[datev] checkout path not parseable: %r", os.path.basename(str(path)), exc_info=True)
            _parsed = {}
        is_checkout = bool(_parsed.get("doc_guid"))
        # breadcrumb (belegtool_diag.log next to the exe): whether this open was recognized as a
        # DATEV checkout. A "nicht verknüpft" write-back means is_checkout=False here.
        # S-6 (r20): basename + GUID only — the full path carries the Windows user name
        diag(f"[datev] open: is_checkout={is_checkout} file={os.path.basename(str(path))!r} "
             f"doc_guid={_parsed.get('doc_guid')!r}")
        svc = self._datev_get_service(block=False)  # ⚠️ never block the open on the SSO connect
        if svc is None and not is_checkout:
            return resp  # not a checkout and no service yet → nothing to capture, no wasted read
        opened = b""
        if is_checkout:
            # Hash the RAW checkout file on disk — for a checkout this IS the server file. Hashing
            # the re-serialised *effective* bytes (PdfWriter normalises xref/streams) would make
            # every first write-back of an unedited checkout falsely report conflict_content. Only
            # a checkout needs these bytes; a normal .belegtool open never reads the whole file.
            try:
                with open(path, "rb") as f:
                    opened = f.read()
            except OSError:
                opened, _ = self._datev_upload_bytes(session)  # fallback (in-memory effective)
        if svc is not None:
            try:
                prov, baseline = svc.capture_provenance(path, opened)  # non-checkout → (None, None)
            except Exception:
                logger.warning("[datev] capture on open failed", exc_info=True)
                return resp
            if prov and baseline and not (baseline.get("open_change_dt")
                                          and prov.get("structure_item_id") is not None):
                baseline["pending_server"] = True  # a failed server read: asked again at write-back
        elif is_checkout:
            # mode off, or connect still in flight → cheap, service-free capture so the file opens instantly
            # and write-back stays enabled; the server half is filled at write-back.
            parsed = _parsed
            prov = {"doc_guid": parsed.get("doc_guid"), "file_id": parsed.get("file_id"),
                    "structure_item_id": None, "correspondence_partner_guid": None,
                    "source_name": os.path.basename(str(path)) or None}
            baseline = {"open_change_dt": None, "was_checked_out_at_open": False,
                        "opened_sha256": hashlib.sha256(opened or b"").hexdigest(),
                        "pending_server": True}
        else:
            return resp  # not a checkout and no service yet → nothing to capture
        if not prov:
            return resp
        with self._lock:
            self._datev_baseline[session] = baseline
        self._datev_set_provenance(session, prov)
        with self._lock:
            resp = {**resp, **self._doc_response_locked(session)}  # tree now carries root.datev
        resp["datev"] = {"connected": True, "source_name": prov.get("source_name"),
                         "checked_out_at_open": baseline.get("was_checked_out_at_open", False)}
        return resp

    def _datev_complete_baseline(self, svc, session, expect=None):
        """Fill the SERVER half of a checkout baseline (``open_change_dt`` /
        ``was_checked_out_at_open`` + the provenance's ``structure_item_id`` /
        ``correspondence_partner_guid``) without re-hashing — preserves the open-time
        ``opened_sha256`` (the real content guard). Called synchronously by ``datev_save_back``
        once the service is up, so the non-blocking open above stays correct for write-back."""
        prov = self._datev_provenance(session) or {}
        doc_guid, file_id = prov.get("doc_guid"), prov.get("file_id")
        if not doc_guid:
            return
        try:
            # reuse capture_provenance with a synthetic path; the bytes only affect its own
            # opened_sha256, which we ignore (we keep the open-time hash). They must not be
            # empty: datev-dokab >= 0.2.0 then returns no baseline at all.
            fresh_prov, fresh_baseline = svc.capture_provenance(f"x/{doc_guid}/{file_id}", b"unused")
        except Exception:
            logger.warning("[datev] complete baseline failed", exc_info=True)
            return
        with self._lock:
            if expect is not None and self._sessions.get(session) is not expect:
                return  # another document meanwhile: these server ids are not its own
            b = self._datev_baseline.get(session)
            if b is not None and b.get("pending_server"):
                b["open_change_dt"] = (fresh_baseline or {}).get("open_change_dt")
                b["was_checked_out_at_open"] = bool((fresh_baseline or {}).get("was_checked_out_at_open"))
                # a failed server read keeps the half open, so the next write-back asks again
                b["pending_server"] = not (b["open_change_dt"]
                                           and (fresh_prov or {}).get("structure_item_id") is not None)
        if fresh_prov:
            merged = dict(prov)
            if fresh_prov.get("structure_item_id") is not None:
                merged["structure_item_id"] = fresh_prov["structure_item_id"]
            if fresh_prov.get("correspondence_partner_guid"):
                merged["correspondence_partner_guid"] = fresh_prov["correspondence_partner_guid"]
            # the cheap (non-blocking) open captured file_id from the PATH number, which may be a
            # DokOrg working-copy id; adopt the server-resolved document_file_id so the write-back
            # reads/guards the real file (avoids "document_file <n> not found").
            if fresh_prov.get("file_id") is not None:
                merged["file_id"] = fresh_prov["file_id"]
            self._datev_set_provenance(session, merged, expect)

    @staticmethod
    def _datev_bytes_hold_tree(s, doc) -> bool:
        """True when the bytes DATEV received for ``doc`` lose nothing the user did. A BelegTool
        working document goes as the complete file; a flat PDF holds pages only, so every
        folder/name/tag/status must still be as opened."""
        def shape(n):
            return [(c.name, c.is_folder, c.tags, c.status, c.vz_start, c.vz_end, shape(c))
                    for c in n.children]
        return s.belegtool_file or shape(doc.root) == shape(s.initial.root)

    def _datev_mark_saved(self, session, doc_session, snapshot) -> None:
        with self._lock:
            s = self._sessions.get(session)
            if s is not None and s is doc_session:
                doc = snapshot if snapshot is not None else s.document
                if self._datev_bytes_hold_tree(s, doc):
                    s.mark_saved(doc)

    def _datev_local_persist(self, session, edited, expect=None, snapshot=None):
        """Persist the working doc to its bound local path after a DATEV write/file, in sync.
        A ``.belegtool`` path keeps the full structure + provenance (``save`` → mark_saved,
        clears dirty); any OTHER path (a DATEV checkout file) is overwritten with ``edited``, the
        bytes DATEV received: the plain PDF, or the complete BelegTool file for a BelegTool
        working document. Returns ``{local_saved, local_error, local_kind}`` — ``local_kind`` ('belegtool'
        | 'pdf') lets the UI state WHICH format was saved (the two surfaces save different
        formats, so the user must be able to tell which one landed on disk).
        ``expect``/``snapshot``: the document (session object / tree) ``edited`` was made from;
        nothing is written once the window shows another one."""
        with self._lock:
            doc_session = self._sessions.get(session)
            if expect is not None and doc_session is not expect:
                return {"local_saved": None, "local_error": self._SWAPPED_NOT_SAVED,
                        "local_kind": None}
            local_path = self.document_path(session)
        if not local_path:
            # A PDF-Tool NODE BINDING (a node opened "in PDF-Tool") has no disk path — its local
            # target is the OWNER node in the organizer document. Push the filed bytes there so
            # the organizer reflects the edit (mirrors save_node_back) instead of a misleading
            # "no local path" error.
            from core.commands import SetNodeBytes
            with self._lock:
                _b = self._pdftool_bindings.get(session)
            # R-1: owner's per-session lock first (order _slock -> _lock), then re-read.
            changed = None
            with (self._slock(_b[0]) if _b else threading.RLock()), self._lock:
                binding = self._pdftool_bindings.get(session)
                owner = self._sessions.get(binding[0]) if binding else None
                node_id = binding[1] if binding else None
                if owner is not None and node_id is not None and owner.document.find(node_id) is not None:
                    # Unedited in the tool → nothing to write: it would reset the compression decision
                    # and drop the source. Compare the tool's own bytes; ``edited`` is re-serialised.
                    target = owner.document.find(node_id)
                    tool = self._sessions.get(session)
                    leaf = next((n for n in tool.document.root.iter() if not n.is_folder), None) if tool else None
                    raw = (leaf.current_data or leaf.original_data) if leaf else None
                    if raw and raw == (target.current_data or target.original_data):
                        return {"local_saved": node_id, "local_error": None, "local_kind": "node"}
                    try:
                        owner.dispatch(SetNodeBytes(node_id, raw or edited or b""))
                    except CommandError as e:
                        return {"local_saved": None, "local_error": str(e), "local_kind": "node"}
                    changed = binding[0]
            if changed is not None:
                self._after_mutate(changed, {"ok": True})  # as in save_node_back, outside the locks
                # ``owner``: the host tells that window to re-read its document
                return {"local_saved": node_id, "local_error": None, "local_kind": "node", "owner": changed}
            logger.warning("[datev] no local path bound; local save skipped")
            # ``local_unbound``: nothing failed, the document just has no file of its own yet
            return {"local_saved": None, "local_error": "Kein lokaler Speicherort gebunden.",
                    "local_unbound": True, "local_kind": None}
        if local_path.lower().endswith(".belegtool"):
            save_res = self.save(session, local_path, expect=doc_session)
            return {"local_saved": save_res.get("path") if save_res.get("ok") else None,
                    "local_error": None if save_res.get("ok") else save_res.get("error"),
                    "local_kind": "belegtool"}
        ask = self._ask_overwrite(session, local_path)
        failed = ask["error"] if ask else self._secure_original(session, local_path)
        if failed:  # a normal opened PDF is never replaced unconfirmed or without its backup
            return {"local_saved": None, "local_error": failed, "local_kind": "pdf"}
        try:
            self._write_pdf(session, local_path, edited or b"")
            self._datev_mark_saved(session, doc_session, snapshot)  # not if the tree was lost
            return {"local_saved": local_path, "local_error": None, "local_kind": "pdf"}
        except PermissionError as e:
            # The local file is locked — for a DATEV checkout .pdf this is the NORMAL case: DokOrg
            # keeps the materialized copy open while it is checked out in the app, so the in-sync
            # overwrite can't land (Errno 13). Flag it with ``local_locked`` so a caller that has
            # ALREADY written to DATEV can treat it as non-fatal (DATEV is authoritative and
            # re-materializes the file on next checkout), while a caller that RELIES on the local
            # save (declined / DATEV-refused fallback) still surfaces the error.
            return {"local_saved": None, "local_error": _write_error(local_path, e), "local_locked": True,
                    "local_kind": "pdf"}
        except OSError as e:
            return {"local_saved": None, "local_error": _write_error(local_path, e), "local_kind": "pdf"}

    def datev_save_back(self, session: str, confirmed: bool = True, comment: str = None,
                        expect=None) -> dict:
        """Guarded write-back of the working document to its connected DATEV document.
        Re-reads the server, runs the pure guard, and only on ``ok`` overwrites (after a
        local backup). Any non-ok verdict is returned so the UI offers a filesystem save."""
        # the document the user asked to write back (``expect``: captured before the dialog)
        doc_session = expect if expect is not None else self.session_token(session)
        swapped = {"ok": False, "stale": True, "error": self._SWAPPED_NOT_SENT}
        if not self._datev_mode:
            diag("[datev] save_back ABORT: DATEV mode off")
            return {"ok": False, "error": "DATEV-Modus ist aus."}
        svc = self._datev_get_service(block=True)  # user-initiated op → wait for the connect
        if svc is None:
            diag("[datev] save_back ABORT: no service (Keine Verbindung)")
            return {"ok": False, "error": "Keine Verbindung zur DATEV-Schnittstelle."}
        # A checkout opened NON-BLOCKING (api fix for the 12-20 s freeze) carries only the LOCAL
        # half of its baseline; now that the service is up, fill the server half
        # (open_change_dt / checked_out + the provenance structure_item_id) BEFORE the guard.
        if self._replaced(session, doc_session):  # swapped during the dialog / connect
            return swapped
        with self._lock:
            _pending = (self._datev_baseline.get(session) or {}).get("pending_server")
        if _pending:
            self._datev_complete_baseline(svc, session, doc_session)
        prov = self._datev_provenance(session)
        from datev.writeback import valid_provenance
        if not valid_provenance(prov):
            # not connected, OR a crafted/garbled provenance from an untrusted .belegtool
            # (non-GUID doc_guid / non-int ids) — refuse before any server call.
            diag("[datev] save_back ABORT: invalid provenance")
            return {"ok": False, "error": "Dieses Dokument ist nicht (gültig) mit DATEV verknüpft."}
        with self._lock:
            baseline = self._datev_baseline.get(session)
        if baseline is None:
            # reopened .belegtool: provenance persisted but no live baseline — re-establish
            # it from the server now (the opened bytes are the current effective bytes) and
            # cache it, so repeated write-back attempts on the same reopened file don't re-read.
            baseline = self._datev_reestablish_baseline(svc, session, prov)
            if baseline["open_change_dt"]:  # never cache a failed server read
                with self._lock:
                    if self._sessions.get(session) is doc_session:
                        self._datev_baseline.setdefault(session, baseline)
        snapshot = doc_session.document if doc_session else None
        edited, incomplete = self._datev_upload_bytes(session)
        if self._replaced(session, doc_session):  # nothing was sent yet
            return swapped
        if incomplete:
            return incomplete
        if not edited:
            diag("[datev] save_back ABORT: empty effective bytes (Keine Daten)")
            return {"ok": False, "error": "Keine Daten zum Zurückschreiben."}
        try:
            res = svc.writeback(prov, baseline, edited, user_confirmed=confirmed,
                                comment=comment or APP_NAME, backup_dir=self._datev_backup_dir())
        except Exception as e:  # never let a write-back error cross the bridge as a raw rejection
            logger.exception("[datev] write-back failed")
            diag(f"[datev] save_back ABORT: writeback raised {e!r}")
            return {"ok": False, "verdict": "error", "error": str(e)}
        diag(f"[datev] save_back result: ok={res.get('ok')} verdict={res.get('verdict')!r} "
             f"error={res.get('error')!r}")
        if self._replaced(session, doc_session):
            return self._datev_swapped_result(res)
        if res.get("verdict") == "checked_out_self":
            # The document is checked out by ME → DATEV refuses an API write-back ("can't be changed
            # because it is checked out"). Persist the edit to the LOCAL working copy instead; the
            # user checks it in via DATEV (which uploads this file as the new version). This is the
            # native DokOrg flow and the only thing that works for a checked-out doc.
            local = self._datev_local_persist(session, edited, doc_session, snapshot)
            diag(f"[datev] save_back checked_out_self → local save: "
                 f"saved={os.path.basename(local.get('local_saved') or '')!r} error={local.get('local_error')!r}")
            if local.get("local_saved"):
                return {"ok": True, "verdict": "checked_out_self", **local,
                        **self._dirty_state(session)}
            return {"ok": False, "verdict": "checked_out_self", **local,
                    "error": local.get("local_error") or "Ausgecheckte Datei ist nicht beschreibbar."}
        if res.get("ok"):
            new_prov = res.get("provenance") or prov
            self._datev_set_provenance(session, new_prov, doc_session)
            with self._lock:
                if self._sessions.get(session) is doc_session:
                    self._datev_baseline[session] = {
                        "open_change_dt": res.get("new_change_dt"),
                        "was_checked_out_at_open": False,
                        # prefer the server's stored-bytes hash (the service reads it back); fall
                        # back to the uploaded bytes only if the service didn't supply it.
                        "opened_sha256": res.get("new_sha256") or hashlib.sha256(edited).hexdigest()}
                    if not res.get("new_change_dt"):  # written, but the stamp could not be read
                        self._datev_baseline[session]["pending_server"] = True  # ask again next time
            # Persist the LOCAL destination alongside DATEV, in sync (no Save As prompt): a
            # .belegtool keeps its structure+provenance; a DATEV checkout .pdf is overwritten
            # with the clean effective bytes (see _datev_local_persist). local_kind tells the UI
            # which format landed so it can say so.
            # NOTE (accepted residual): the write-back snapshot (`edited`) was taken before the
            # network round-trip; a .belegtool local save re-reads the *current* document, so an
            # edit made meanwhile is in the local file but not yet in DATEV.
            res.update(self._datev_local_persist(session, edited, doc_session, snapshot))
            if res.get("local_locked"):
                self._datev_mark_saved(session, doc_session, snapshot)  # DATEV holds it
                # DATEV already has the edit (this is the ok-path); a locked local checkout file
                # is expected, not a failure → drop the noise error so the UI shows a clean ✓.
                res["local_error"] = None
            res.update(self._dirty_state(session))
            if self._replaced(session, doc_session):
                res["stale"] = True
        return res

    def _dirty_state(self, session) -> dict:
        """``dirty`` for an answer without a tree, numbered like a document state: the page ignores
        it once it shows a newer one."""
        with self._lock:
            s = self._sessions.get(session)
            return {"dirty": s is not None and s.dirty, "rev": next(self._revs)}

    def _datev_swapped_result(self, res) -> dict:
        """The window got another document during the upload: report DATEV's verdict, but
        set no provenance/baseline and write no file for the new one."""
        if res.get("verdict") == "checked_out_self":
            return {"ok": False, "verdict": "checked_out_self", "stale": True,
                    "local_saved": None, "error": self._SWAPPED_NOT_SAVED}
        out = dict(res, stale=True)
        if res.get("ok"):
            out.pop("provenance", None)
            out.update(local_saved=None, local_error=self._SWAPPED_NOT_SAVED, local_kind=None)
        return out

    def _datev_reestablish_baseline(self, svc, session, prov):
        """Best-effort baseline for a reopened .belegtool (no live open-time baseline): the
        content guard will compare server bytes to the current effective bytes, which only
        matches when the file is byte-identical to the DATEV original — otherwise the guard
        safely reports conflict_content and the UI falls back to a filesystem save."""
        edited, _ = self._datev_upload_bytes(session)
        baseline = {"open_change_dt": None, "was_checked_out_at_open": False,
                    "opened_sha256": hashlib.sha256(edited or b"").hexdigest()}
        try:
            _, fresh = svc.capture_provenance(
                f"x/{prov.get('doc_guid')}/{prov.get('file_id')}", edited)
            if fresh:
                baseline["open_change_dt"] = fresh.get("open_change_dt")
        except Exception:
            pass
        return baseline

    @staticmethod
    def _datev_resolve_guid(svc, client_guid, mandant_number):
        """Resolve the target client GUID: an explicit ``client_guid`` wins, else resolve the
        Mandant number via the service. Returns ``(guid_or_None, error_dict_or_None)`` — the
        caller applies its own fallback (datev_export defaults to the connected source's Mandant)."""
        if client_guid:
            return client_guid, None
        if mandant_number is not None:
            try:
                return svc.resolve_client(mandant_number).get("guid"), None
            except Exception as e:
                return None, {"ok": False, "error": str(e)}
        return None, None

    def _datev_list_clients(self, svc):
        """R12-6: the Mandant list, cached per service + connect epoch for a short TTL (one
        filing = several calls; master data rarely changes). Only a non-empty successful
        result is cached; a mode toggle / reconnect (new service or epoch) invalidates it."""
        with self._datev_lock:
            epoch = self._datev_connect_epoch
            ent = self._datev_clients_cache
        if (ent is not None and ent[0] is svc and ent[1] == epoch
                and time.monotonic() - ent[2] < self._datev_clients_ttl):
            return ent[3]
        clients = svc.list_clients()
        if clients:
            with self._datev_lock:
                self._datev_clients_cache = (svc, epoch, time.monotonic(), clients)
        return clients

    def _datev_require_clients(self, svc):
        """Backend twin of the filing dialog's rule: without a readable, non-empty client
        list there is no safe target, so filing is refused (None = ok)."""
        try:
            clients = self._datev_list_clients(svc)
        except Exception:
            logger.warning("[datev] list_clients failed", exc_info=True)
            return {"ok": False, "error": "Mandantenliste nicht verfügbar"}
        if not clients:
            return {"ok": False, "error": "Keine Mandanten gefunden — DATEV-Ablage nicht möglich."}
        return None

    def datev_clients(self) -> dict:
        """The DATEV client list for the filing dialog's searchable dropdown. Non-empty list ⇒
        DATEV filing is possible; an error/empty list ⇒ the UI DISABLES filing (no client data,
        no safe target — the user's rule). Blocks briefly to wait for the connect."""
        svc = self._datev_get_service(block=True)
        if svc is None:
            return {"ok": False, "error": "Keine Verbindung zur DATEV-Schnittstelle."}
        try:
            return {"ok": True, "clients": self._datev_list_clients(svc)}
        except Exception as e:
            logger.warning("[datev] list_clients failed", exc_info=True)
            return {"ok": False, "error": str(e)}

    def datev_placements(self, domain_id: int = 1) -> dict:
        """Folders (+ registers) of a domain for the dialog's optional placement pickers.
        Best-effort: an empty list just means the dialog falls back to plain id entry."""
        svc = self._datev_get_service(block=True)
        if svc is None:
            return {"ok": False, "error": "Keine Verbindung zur DATEV-Schnittstelle."}
        try:
            return {"ok": True, "folders": svc.list_placements(domain_id)}
        except Exception as e:
            logger.warning("[datev] list_placements failed", exc_info=True)
            return {"ok": False, "error": str(e)}

    _DATEV_CREATED_UNLINKED_MSG = ("In DATEV angelegt, aber nicht verknüpft — NICHT erneut ablegen, "
                                   "bitte zuerst in DATEV prüfen.")
    _DATEV_MAYBE_CREATED_MSG = ("In DATEV möglicherweise angelegt — NICHT erneut ablegen, "
                                "bitte zuerst in DATEV prüfen.")
    _DATEV_REFILE_REFUSED_MSG = ("Dieses Dokument wurde bereits in DATEV angelegt, aber nicht verknüpft — "
                                 "bitte zuerst in DATEV prüfen, bevor es erneut abgelegt wird.")

    def _datev_refuse_refile(self, session, force_refile):
        with self._lock:
            pending = session in self._datev_created_unlinked
        if pending and not force_refile:
            return {"ok": False, "created_unlinked": True, "error": self._DATEV_REFILE_REFUSED_MSG}
        return None

    def datev_file(self, session: str, client_guid: str = None, mandant_number=None,
                   description: str = None, domain_id: int = 1, folder_id=None,
                   register_id=None, document_date=None, fiscal_year=None,
                   fiscal_month=None, force_refile: bool = False) -> dict:
        """File the working document as a NEW DATEV document (the create flow), then adopt
        its provenance (→ connected). ``client_guid`` direct, or ``mandant_number`` resolved.
        ``document_date`` (ISO) + ``fiscal_year``/``fiscal_month`` (Veranlagungszeitraum/-monat)
        and ``folder_id``/``register_id`` are the optional metadata from the filing dialog.
        R2-2: after a filing that CREATED a document without linking it, a repeat is refused
        (it would silently duplicate) unless ``force_refile`` (explicit user confirmation)."""
        doc_session = self.session_token(session)  # the document the dialog was filled for
        if self._datev_provenance(session):
            # A second filing would create a duplicate (DokAb has no rollback) — audit r7 D2.
            return {"ok": False, "error": "Dokument ist bereits mit DATEV verknüpft."}
        if not self._datev_busy_enter(session):
            return {"ok": False, "error": "DATEV-Ablage läuft bereits."}
        try:
            return self._datev_file_locked(session, client_guid, mandant_number, description,
                                           domain_id, folder_id, register_id, document_date,
                                           fiscal_year, fiscal_month, force_refile, doc_session)
        finally:
            self._datev_busy_leave(session)

    def _datev_busy_enter(self, session) -> bool:
        with self._lock:
            if session in self._datev_busy:
                return False
            self._datev_busy.add(session)
            return True

    def _datev_busy_leave(self, session):
        with self._lock:
            self._datev_busy.discard(session)

    def _datev_file_locked(self, session, client_guid, mandant_number, description,
                           domain_id, folder_id, register_id, document_date,
                           fiscal_year, fiscal_month, force_refile=False, doc_session=None) -> dict:
        svc = self._datev_get_service(block=True)  # user-initiated op → wait for the connect
        if svc is None:
            return {"ok": False, "error": "Keine Verbindung zur DATEV-Schnittstelle."}
        refused = self._datev_refuse_refile(session, force_refile)
        if refused:
            return refused
        err = self._datev_require_clients(svc)  # AC-4: no client list => no DATEV write
        if err:
            return err
        guid, err = self._datev_resolve_guid(svc, client_guid, mandant_number)
        if err:
            return err
        if not guid:
            return {"ok": False, "error": "Kein Mandant angegeben."}
        snapshot = doc_session.document if doc_session else None
        data, incomplete = self._datev_upload_bytes(session)
        if incomplete:
            return incomplete
        if not data:
            return {"ok": False, "error": "Keine Daten zum Ablegen."}
        name = (self.document_name(session) or "Beleg").strip() or "Beleg"
        # DATEV returns a document as the file type it was handed, taken from this name
        ext = ".belegtool" if self._datev_is_belegtool(session) else ".pdf"
        file_name = name if ext == ".belegtool" and name.lower().endswith(ext) else name + ext
        if self._replaced(session, doc_session):  # nothing was sent yet
            return {"ok": False, "stale": True, "error": self._SWAPPED_NOT_SENT}
        try:
            res = svc.file_document(data, client_guid=guid, description=description or name,
                                    domain_id=domain_id, folder_id=folder_id,
                                    register_id=register_id, structure_name=file_name,
                                    document_date=document_date, fiscal_year=fiscal_year,
                                    fiscal_month=fiscal_month)
        except Exception as e:  # never let a create error cross the bridge as a raw rejection
            logger.exception("[datev] file_document failed")
            return {"ok": False, "verdict": "error", "error": str(e)}
        if res.get("created") and not res.get("ok"):
            # R2-2: DATEV created the document but it could not be linked → no doc_guid to adopt;
            # the host owns the warning text (old packages only carry `created` + their own text).
            diag(f"[datev] file_document created-but-unlinked (file_id={res.get('file_id')})")
            with self._lock:
                if self._sessions.get(session) is doc_session:
                    self._datev_created_unlinked[session] = res.get("file_id") or True
            res = dict(res)
            res["error"] = self._DATEV_CREATED_UNLINKED_MSG
            res["created_unlinked"] = True
            return res
        if res.get("maybe_created") and not res.get("ok"):
            # The create timed out / failed with 5xx: the document MAY exist → same guard as above.
            diag("[datev] file_document maybe-created (unconfirmed)")
            with self._lock:
                if self._sessions.get(session) is doc_session:
                    self._datev_created_unlinked[session] = res.get("file_id") or True
            res = dict(res)
            res["error"] = self._DATEV_MAYBE_CREATED_MSG
            res["created_unlinked"] = True
            return res
        if res.get("ok") and res.get("provenance"):
            if self._replaced(session, doc_session):
                # The window's document was swapped (open/new) while the upload ran: the DATEV
                # document exists, but its link must NOT be adopted into / persisted over the
                # NEW document (audit r7 D1).
                return {"ok": True, "stale": True, "provenance": res["provenance"],
                        "local_saved": None,
                        "local_error": "Das Dokument wurde während des Ablegens gewechselt – Verknüpfung nicht übernommen."}
            self._datev_set_provenance(session, res["provenance"], doc_session)
            with self._lock:
                if self._sessions.get(session) is doc_session:
                    # DATEV now holds exactly these bytes; its change stamp is read at write-back
                    self._datev_baseline[session] = {
                        "open_change_dt": None, "was_checked_out_at_open": False,
                        "opened_sha256": hashlib.sha256(data).hexdigest(), "pending_server": True}
            # Persist the new DATEV link locally NOW (a .belegtool keeps the provenance so the
            # link survives a window close; a .pdf is overwritten with the filed bytes). Mirror
            # datev_save_back. local_kind tells the UI which format was saved.
            res.update(self._datev_local_persist(session, data, doc_session, snapshot))
            res.update(self._dirty_state(session))
        return res

    def datev_export(self, session: str, node_ids=None, options=None, client_guid: str = None,
                     mandant_number=None, description: str = None, domain_id: int = 1,
                     folder_id=None, register_id=None, force_refile: bool = False) -> dict:
        """Export to PDF (single or **split**, honouring ``options``) and file EVERY produced
        PDF as a new DATEV document under the same client. Returns ``{ok, filed, parts}``.
        R2-2: refused after a part was created-but-unlinked unless ``force_refile``."""
        doc_session = self.session_token(session)
        if not self._datev_busy_enter(session):
            return {"ok": False, "error": "DATEV-Ablage läuft bereits."}
        try:
            return self._datev_export_locked(session, node_ids, options, client_guid,
                                             mandant_number, description, domain_id,
                                             folder_id, register_id, force_refile, doc_session)
        finally:
            self._datev_busy_leave(session)

    def _datev_export_locked(self, session, node_ids, options, client_guid, mandant_number,
                             description, domain_id, folder_id, register_id,
                             force_refile=False, doc_session=None) -> dict:
        svc = self._datev_get_service(block=True)  # user-initiated op → wait for the connect
        if svc is None:
            return {"ok": False, "error": "Keine Verbindung zur DATEV-Schnittstelle."}
        refused = self._datev_refuse_refile(session, force_refile)
        if refused:
            return refused
        err = self._datev_require_clients(svc)  # AC-4: no client list => no DATEV write
        if err:
            return err
        guid, err = self._datev_resolve_guid(svc, client_guid, mandant_number)
        if err:
            return err
        if not guid:
            # default to the connected source's Mandant ("same client"); a checkout opened before the
            # connection stood does not know it yet
            with self._lock:
                pending = (self._datev_baseline.get(session) or {}).get("pending_server")
            if pending:
                self._datev_complete_baseline(svc, session, doc_session)
            prov = self._datev_provenance(session) or {}
            guid = prov.get("correspondence_partner_guid")
        if not guid:
            return {"ok": False, "error": "Kein Mandant angegeben."}
        import tempfile
        import shutil
        # The document name becomes a real temp path here (no native dialog to vet it), so make
        # it a safe base name (path separators / illegal chars / reserved device names stripped)
        # — shared with materialize_subset via _safe_filename.
        tmpdir = tempfile.mkdtemp(prefix="beleg_datev_export_")
        # room for "_Teil_NN" + ".pdf" appended by the split export
        base_name = self._safe_filename(self.document_name(session), "Export",
                                        dir_len=len(tmpdir), ext_len=len("_Teil_99.pdf"))
        try:
            out = self.export(session, os.path.join(tmpdir, f"{base_name}.pdf"),
                              node_ids, options)
            if not out.get("ok"):
                return out
            if out.get("warning"):
                # DV-2: incomplete export (failed page slices / skipped empty leaves) — DokAb has
                # no revision/rollback, so never file truncated parts; surface the warning instead.
                return {"ok": False, "error": out["warning"], "warning": out["warning"]}
            if self._replaced(session, doc_session):  # nothing was sent yet
                return {"ok": False, "stale": True, "error": self._SWAPPED_NOT_SENT}
            # defensive: an ok export must yield at least one path; never open(None).
            paths = [p for p in (out.get("paths") or [out.get("path")]) if p]
            if not paths:
                return {"ok": False, "error": "Export lieferte keine Datei."}
            filed = []
            multi = len(paths) > 1
            for p in paths:
                with open(p, "rb") as f:
                    data = f.read()
                label = os.path.splitext(os.path.basename(p))[0]
                # On a split each part is its own DATEV document — give each a DISTINCT
                # description (suffix the per-part label) so the N (revision-less, no-rollback)
                # documents are identifiable; a single export keeps the plain description.
                part_desc = (f"{description} — {label}" if description and multi
                             else (description or label))
                try:
                    r = svc.file_document(data, client_guid=guid,
                                          description=part_desc,
                                          domain_id=domain_id, folder_id=folder_id,
                                          register_id=register_id, structure_name=f"{label}.pdf")
                except Exception as e:  # one part's failure must not abort the rest / crash
                    r = {"ok": False, "error": str(e)}
                filed.append({"name": label, "ok": r.get("ok"),
                              "doc_guid": (r.get("provenance") or {}).get("doc_guid"),
                              "created": bool(r.get("created")),
                              "maybe_created": bool(r.get("maybe_created")) and not r.get("created"),
                              "error": r.get("error")})
            done = sum(1 for f in filed if f["ok"])
            unlinked = sum(1 for f in filed if f["created"] and not f["ok"])
            maybe = sum(1 for f in filed if f["maybe_created"] and not f["ok"])
            if unlinked or maybe:
                with self._lock:
                    if self._sessions.get(session) is doc_session:
                        self._datev_created_unlinked[session] = True
            ok = done == len(filed) and bool(filed)
            result = {"ok": ok, "filed": filed, "parts": len(filed), "filed_ok": done}
            if unlinked or maybe:
                if unlinked:
                    result["created_unlinked"] = unlinked
                if maybe:
                    result["maybe_created"] = maybe
                if unlinked and maybe:
                    result["error"] = (f"Nur {done} von {len(filed)} Teil(en) nach DATEV abgelegt, "
                                       f"{unlinked} weitere in DATEV angelegt, aber nicht verknüpft, "
                                       f"{maybe} möglicherweise angelegt — "
                                       "NICHT erneut exportieren, bitte zuerst in DATEV prüfen.")
                elif unlinked:
                    result["error"] = (f"Nur {done} von {len(filed)} Teil(en) nach DATEV abgelegt, "
                                       f"{unlinked} weitere in DATEV angelegt, aber nicht verknüpft — "
                                       "NICHT erneut exportieren, bitte zuerst in DATEV prüfen.")
                else:
                    result["error"] = (f"Nur {done} von {len(filed)} Teil(en) nach DATEV abgelegt, "
                                       f"{maybe} weitere möglicherweise in DATEV angelegt — "
                                       "NICHT erneut exportieren, bitte zuerst in DATEV prüfen.")
            elif not done and filed:
                result["error"] = f"Nichts nach DATEV abgelegt: {filed[0]['error'] or 'Unbekannter Fehler.'}"
            elif not ok:
                # DokAb has no rollback — a half-filed split leaves the OK parts in DATEV.
                # Tell the user exactly how many landed (and where) so duplicates can be cleaned.
                n_parts = len(filed)
                result["error"] = f"Nur {done} von {n_parts} Teil(en) nach DATEV abgelegt — die bereits abgelegten bleiben in DATEV."
            return result
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    # --- import ------------------------------------------------------------
    def _import_path(self, path: str, notices: list = None, warnings: list = None) -> list:
        """Import one file from disk into immutable Node(s):
        .belegtool/PDF/zip/tar/email via PDFStorage, everything else (images,
        Office, …) via UniversalImporter. Heavy; call outside the lock."""
        from core.bridge import node_from_pdfnode
        low = path.lower()
        with self._as_content(path, notices) as real:
            return self._import_checked(real, notices, warnings)

    @contextmanager
    def _as_content(self, path: str, notices: list = None):
        """Check the content of ``path``; yield the path to import. That is a temp copy
        with the matching extension when the content contradicts the file name."""
        name = os.path.basename(path)
        ext = os.path.splitext(name)[1].lower()
        target = None
        if ext == ".dbeleg":  # a PDF under its own extension: judged like one, name kept
            ext = ".pdf"
        if not path.lower().endswith(_TAR_SUFFIXES):
            with open(path, "rb") as f:
                head = f.read(5)
                sniffed = ext in _SNIFFED_EXTENSIONS
                data = head + f.read() if sniffed or head == b"%PDF-" else b""
            if sniffed or data:
                found = sniff.sniff_bytes(data, ext)
                refused = _refusal(name, ext, found, data)
                if refused is not None:
                    raise refused
                target = {sniff.PDF: (".pdf", sniff.PDF_EXTENSIONS),
                          sniff.BELEGTOOL: (".belegtool", sniff.PDF_EXTENSIONS),
                          sniff.ZIP: (".zip", (".zip",)),
                          sniff.MAIL: (".msg" if data.startswith(b"\xd0\xcf") else ".eml",
                                       sniff.MAIL_EXTENSIONS)}.get(found.kind)
        if target is None or ext in target[1]:
            yield path
            return
        if ext and notices is not None:
            kind = sniff.PDF if found.kind == sniff.BELEGTOOL else found.kind
            notices.append(f"{name}: {_MISMATCH_TEXT[kind]}")
        with tempfile.TemporaryDirectory(prefix="beleg_import_") as tmp:
            real = os.path.join(tmp, (os.path.splitext(name)[0] or "Datei")[:80] + target[0])
            shutil.copyfile(path, real)
            yield real

    def _import_checked(self, path: str, notices: list = None, content_warnings: list = None) -> list:
        from core.bridge import node_from_pdfnode
        low = path.lower()
        if low.endswith(".belegtool"):
            warnings: list = []
            children = list(load_belegtool(path, collect_warnings=warnings).root.children)
            if warnings:
                # Importing a degraded fragment would hide the corruption inside a
                # healthy document — refuse with the reason (open the file solo instead).
                raise ValueError("Datei beschädigt – nicht importiert: " + "; ".join(warnings))
            return children
        if low.endswith((".pdf", ".zip", ".tar", ".tgz", ".tar.gz", ".eml", ".msg")):
            from formats.pdf_storage import PDFStorage, create_wrapper_node
            storage = PDFStorage(path)
            if getattr(storage, "load_warnings", None):
                raise ValueError("Datei beschädigt – nicht importiert: "
                                 + "; ".join(storage.load_warnings))
            if notices is not None:  # e.g. empty-password encrypted PDF: imported, but say so
                notices.extend(getattr(storage, "load_notices", None) or [])
            if content_warnings is not None:
                content_warnings.extend(storage.content_warnings)
            return [node_from_pdfnode(create_wrapper_node(storage, path))]
        from formats.pdf_node import PDFNode
        from universal_importer import UniversalImporter
        result = UniversalImporter.convert(path)  # images / Office / …
        if result.warning and content_warnings is not None:
            content_warnings.append(f"{os.path.basename(path)}: {result.warning}")
        data = result.data.getvalue() if hasattr(result.data, "getvalue") else result.data
        pn = PDFNode(name=result.name)
        pn.set_original_and_current_data(data, None, None, None, False)
        return [node_from_pdfnode(pn)]

    def import_paths(self, session: str, paths, parent_id: str = None, index: int = None,
                     expect=None, after=None, before=None) -> dict:
        """Import real file paths (from the native dialog) under a folder (or root),
        optionally at a position (index) within that folder. ``expect``: the document the
        import was started for — nothing lands in one opened meanwhile. ``after`` / ``before``:
        ids of the neighbours the user aimed at; they win over ``index``, because the folder may
        have changed while the files were converted."""
        from core.commands import InsertNodes
        doc_session = expect if expect is not None else self.session_token(session)
        paths = list(paths)
        nodes, errors, notices, repairs = [], [], [], []
        for path in paths:
            if self._replaced(session, doc_session):
                break  # do not convert the remaining files for nothing
            try:
                nodes.extend(self._import_path(path, notices, errors))
            except _Refused as e:
                logger.warning("import refused: %s", e)
                errors.append(str(e))
                if e.data is not None:
                    repairs.append(self._offer_repair(os.path.basename(path), e.data, path))
            except Exception as e:
                logger.exception("import failed: %s", path)
                errors.append(_friendly_import_error(path, e))
        with self._slock(session), self._lock:
            s = self._sessions.get(session)
            if s is None:
                return {"ok": False, "error": "unknown session"}
            if s is not doc_session:
                names = ", ".join(os.path.basename(p) for p in paths)
                return {"ok": False, "stale": True,
                        "error": "Import abgebrochen, weil inzwischen ein anderes Dokument "
                                 f"geöffnet wurde. Nicht importiert: {names}"}
            if not nodes:
                resp = {"ok": False, "error": "; ".join(errors) or "nichts importiert"}
                if repairs:
                    resp["repair"] = repairs
                return resp
            node = s.document.find(parent_id) if parent_id else None
            into = node if (node is not None and node.is_folder) else s.document.root
            target = into.id
            siblings = [c.id for c in into.children]
            if after is not None and after in siblings:
                index = siblings.index(after) + 1
            elif before is not None and before in siblings:
                index = siblings.index(before)
            elif parent_id and target != parent_id:
                index = None  # that folder is gone: its position means nothing here
            nodes = _reid_conflicts(s.document, nodes)  # C1: a re-imported .belegtool keeps its uids
            try:
                s.dispatch(InsertNodes(parent_id=target, nodes=tuple(nodes), index=index))
            except CommandError as e:
                return {"ok": False, "error": str(e)}
            resp = self._doc_response_locked(session)
            resp["imported"] = [os.path.basename(p) for p in paths]
            resp["imported_last"] = nodes[-1].id  # the next file of the same drop goes behind it
        # re-importing a persisted uid that was deleted elsewhere (set token) must
        # leave the node compressible — same revive as dispatch/undo/redo.
        self._revive_cancel_tokens(session)
        self._refresh_live_bytes()
        self._kick_prewarm(session)  # warm the freshly imported pages without a click
        if errors:
            resp["warning"] = "; ".join(errors)
        if notices:
            resp["notice"] = "; ".join(notices)
        if repairs:
            resp["repair"] = repairs
        return resp

    @classmethod
    def _safe_import_name(cls, name):
        """A single, drive-/stream-free file name for the import temp dir (identical on every
        platform: judged with ntpath rules). Keeps the extension."""
        import ntpath
        import re as _re
        n = ntpath.splitdrive(str(name))[1]
        n = _re.sub(r'[<>:"|?*/\\]', "_", n).lstrip(". ").rstrip(". ")
        if not n:
            return "Datei"
        if cls._is_reserved_name(n):
            n = "_" + n
        return n

    @staticmethod
    def _inside_dir(path, directory):
        import ntpath
        if ntpath.splitdrive(os.path.basename(path))[0]:
            return False
        try:
            rp, rd = os.path.realpath(path), os.path.realpath(directory)
            return os.path.commonpath([rp, rd]) == rd and os.path.dirname(rp) == rd
        except ValueError:
            return False

    def import_bytes(self, session: str, name: str, data_b64: str, parent_id: str = None, index: int = None,
                     after: str = None, before: str = None) -> dict:
        """Import a single dropped file given as base64 / data-URL — written to a
        temp file (keeping its name) so the path pipeline (and COM) handle it."""
        import base64
        import shutil
        import tempfile
        try:
            data = base64.b64decode((data_b64 or "").split(",")[-1])
        except Exception as e:
            return {"ok": False, "error": f"ungültige Daten: {e}"}
        doc_session = self.session_token(session)
        from universal_importer.converters import sanitize_node_name
        # R4-BI-2: keep only the last path component (sanitize_node_name), then neutralise
        # ADS/reserved/illegal names; WP-1: never a leading dot / drive / stream name.
        leaf = sanitize_node_name(name, max_len=1000)  # shortened below, with its ending
        safe = leaf.lstrip(". ")
        safe = self._safe_filename("_" + safe if self._is_reserved_name(safe) else safe, "import.bin")
        safe = self._safe_import_name(safe) if safe != "import.bin" else safe
        if len(safe) > 100:  # keep the temp path under MAX_PATH; keep the extension
            stem, ext = _split_name(safe)
            safe = stem[:100 - len(ext[:20])] + ext[:20]
        tmpdir = tempfile.mkdtemp(prefix="beleg_import_")
        path = os.path.join(tmpdir, safe)
        if not self._inside_dir(path, tmpdir):  # defence in depth; never write outside tmpdir
            shutil.rmtree(tmpdir, ignore_errors=True)
            return {"ok": False, "error": "Datei nicht importierbar: ungültiger Name"}
        try:
            try:
                with open(path, "wb") as f:
                    f.write(data)
            except OSError as e:  # R9-E2: never reject with the raw temp path
                return {"ok": False, "error": f"{leaf[:80]}: nicht importiert ({e.strerror})"}
            return self.import_paths(session, [path], parent_id, index, expect=doc_session,
                                     after=after, before=before)
        except OSError as e:
            return {"ok": False, "error": f"Datei nicht importierbar: {e}"}
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    # ----------------------------------------------------------------------
    # Internals: session helpers, undecided/no-gain baking, response builder
    # ----------------------------------------------------------------------
    def session_count(self) -> int:
        with self._lock:
            return len(self._sessions)

    # --- internals ---------------------------------------------------------
    def _new_locked(self, document: Document) -> str:
        sid = uuid.uuid4().hex
        self._sessions[sid] = DocumentSession(document, engine=self._engine)
        return sid

    def _slock(self, session):
        """The mutation lock of one session (RLock; created lazily, only for live sessions)."""
        with self._slocks_guard:
            lk = self._slocks.get(session)
            if lk is None:
                lk = threading.RLock()
                if session in self._sessions:
                    self._slocks[session] = lk
            return lk

    def _mutate(self, session: str, action) -> dict:
        # The (possibly slow) action runs outside the global lock, serialised per
        # session, so one window's split/compress/merge never stalls the others.
        with self._slock(session):
            with self._lock:
                s = self._sessions.get(session)
            if s is None:
                return {"ok": False, "error": "unknown session"}
            try:
                action(s)
            except CommandError as e:
                return {"ok": False, "error": str(e)}
            except Exception as e:  # defensive — never crash the host
                logger.exception("CoreApi op failed")
                return {"ok": False, "error": str(e)}
            with self._lock:
                if self._sessions.get(session) is not s:  # closed/reopened meanwhile
                    return {"ok": False, "error": "unknown session"}
                return self._doc_response_locked(session)

    def _compression_undecided(self, node) -> bool:
        """Red-dot signal: a leaf whose compression has NOT been confirmed — neither
        applied ('Lesbarkeit geprüft' = is_compressed) nor auto-confirmed (evaluated and
        nothing smaller found) nor marked no_compression. A leaf with a smaller variant
        available but not applied, or one never evaluated, is undecided."""
        if node.is_folder or node.original_data is None:
            return False
        if node.is_compressed or node.no_compression or node.compression_no_gain:
            return False  # applied, can't-compress, or auto-confirmed no-gain → decided
        eng = self._engine
        if bool(getattr(eng, "variants_for", lambda b: {})(node.original_data)):
            return True  # smaller version available, not applied
        return not getattr(eng, "evaluated", lambda b: False)(node.original_data)

    def _evaluated_at_ref(self, data) -> bool:
        """R2-C1: the engine evaluated this source at the reference DPI or lower (an
        evaluation at 300 alone must not bake a 'no gain' verdict). Engines without a
        variant memo (fakes) are taken at their word."""
        eng = self._engine
        if not (hasattr(eng, "_mcache") and hasattr(eng, "_digest")):
            return True
        digest = eng._digest(data)
        with eng._mcache_lock:
            keys = list(eng._mcache) + list(eng._persisted)
        return any(d == digest and dpi <= DEFAULT_COMPRESSION_DPI for d, dpi in keys)

    def _bake_no_gain(self, document):
        """Persist the auto-confirmed 'nothing smaller found' decision: any leaf the
        engine evaluated with no smaller variant gets ``compression_no_gain=True`` so it
        is neither re-evaluated nor shown as undecided after reload. Runs at save time
        from current engine state (mirrors embed_variants). Returns a new Document."""
        eng = self._engine
        if not hasattr(eng, "evaluated"):
            return document
        for n in document.root.iter():
            if (not n.is_folder and n.original_data is not None
                    and self._evaluated_at_ref(n.original_data)  # R2-C1
                    and not n.is_compressed and not n.no_compression
                    and not n.compression_no_gain
                    and eng.evaluated(n.original_data)
                    and not eng.variants_for(n.original_data)):
                document = document.update_node(n.id, compression_no_gain=True)
        return document

    def _doc_response_locked(self, sid: str) -> dict:
        s = self._sessions[sid]
        tree = s.document.to_dict()
        undecided = {n.id: self._compression_undecided(n) for n in s.document.root.iter()}

        def _mark(d):
            d["compression_undecided"] = undecided.get(d["id"], False)
            for c in d["children"]:
                _mark(c)
        _mark(tree)
        return {
            "ok": True,
            "session": sid,
            "rev": next(self._revs),  # answers can overtake each other; the page keeps the newest
            "tree": tree,
            "can_undo": s.can_undo(),
            "can_redo": s.can_redo(),
            # I-6: the UI mirrors this instead of assuming "any mutation → dirty" —
            # undoing back to the saved state clears the unsaved-changes prompt.
            "dirty": s.dirty,
        }
