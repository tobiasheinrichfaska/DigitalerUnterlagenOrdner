# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""pywebview host — the single warm process for the React UI.

Embeds the data-driven core (core.api.CoreApi) and exposes it to the React app as
``window.pywebview.api.*``. HostApi adds the methods that need the native window
(open/save file dialogs); everything else delegates to CoreApi. One Python
process; the React build is just static assets.

Run:
  - dev:  cd webui && npm run dev ; then in a second PowerShell:  $env:BELEG_DEV = "1" ; python host.py
  - prod: cd webui && npm run build ; then  python host.py
"""

import functools
import inspect
import io
import json
import os
import sys
import threading
import time
import weakref

import webview

from core import open_policy, save_policy, sniff
from core.api import CoreApi
from infra.dialog_text import tr
from infra.log_config import logger
from version_info import APP_NAME, get_full_title
from infra.window_geometry import geometry_visible, maximized_geometry


def _prewarm():
    """Warm the load/render/compress path in the background so the first real
    open/render doesn't pay the cold-import cost. Runs on a daemon thread at
    startup, concurrent with the user looking at the window / picking a file.

    Deliberately does NOT touch universal_importer (win32com/COM,
    pi-heif, the .msg reader): that ~2.6 s cost is only needed to *import* Office/email/archive/
    HEIC files, so it stays lazy and loads on first such import, not at startup.
    Best-effort; never blocks startup.
    """
    try:
        import tempfile
        from core.api import sweep_stale_view_dirs, sweep_old_datev_backups
        sweep_stale_view_dirs()  # clean up beleg_* temp dirs stranded by a crash
        sweep_old_datev_backups()  # DATEV write-back backups older than 30 days
        from pypdf import PdfWriter
        from formats import pdf_storage  # noqa: F401  (the big one: universal_importer/COM/pikepdf)
        from core.bridge import save_belegtool, load_belegtool
        from core.model import Document, Node
        from services.render import render_pdf_to_pngs   # pypdfium2
        from formats.compress_pdf_bytes import compress_all_methods  # PIL/pikepdf

        writer = PdfWriter()
        writer.add_blank_page(width=72, height=72)
        buf = io.BytesIO()
        writer.write(buf)
        tiny = buf.getvalue()

        doc = Document(Node(name="root", is_folder=True, children=(
            Node(name="w", pdf_length=1, original_data=tiny),)))
        path = os.path.join(tempfile.gettempdir(), "_belegtool_warm.belegtool")
        save_belegtool(doc, path)           # warm the save path
        load_belegtool(path)                # warm the parse/slice load path
        render_pdf_to_pngs(tiny)            # warm the render path
        compress_all_methods(tiny, dpi=72)  # warm the PIL/pikepdf compress path
        try:
            os.remove(path)
        except Exception:
            pass
    except Exception:
        # best-effort; never block startup — but log so a broken import path
        # (missing DLL, library drift) is diagnosable instead of silently slow.
        logger.exception("prewarm failed")

# Frozen (PyInstaller onedir): data files live under sys._MEIPASS, not next to
# this module (which is packed into the archive). Dev: resolve from the source.
HERE = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.abspath(__file__))
# BELEG_DEV mode loads the Vite dev server. webui runs bare `vite` (no --port), so
# this MUST track Vite's default 5173 — NOT the workspace-wide 5178 web-server port
# (that rule targets standalone servers; this is an embedded-SPA dev convenience).
# If webui's dev script ever pins a port, update this in the same change.
DEV_URL = "http://localhost:5173"
PROD_INDEX = os.path.join(HERE, "webui", "dist", "index.html")
PROD_PDFTOOL = os.path.join(HERE, "webui", "dist", "pdf-tool.html")  # the PDF-Tool surface
FILE_TYPES = ("BelegTool (*.belegtool)", "PDF (*.pdf)", "Alle Dateien (*.*)")  # German source (see _file_types)


def _file_types(lang="de"):
    """FILE_TYPES with the localized "all files" filter label."""
    return FILE_TYPES[:2] + (tr(lang, FILE_TYPES[2]),)


def _import_file_types(lang="de"):
    """Import-dialog filter, derived from the importer's ACTUAL supported set so newly
    supported formats (e.g. ODF .odt/.ods/.odp, legacy .doc/.xls/.ppt, .tif/.txt/.html)
    appear without hand-editing — the old hardcoded tuple silently omitted several.
    Imported lazily: universal_importer pulls in the heavy COM/Office/HEIC stack, which
    must stay off the startup path (see _prewarm)."""
    try:
        from universal_importer import UniversalImporter
        # .tar.gz is recognised by the archive import, not by the (single) extension list
        extensions = [*UniversalImporter.get_supported_extensions(), ".tar.gz"]
        all_pattern = ";".join(f"*{e}" for e in extensions)
        return (tr(lang, "Unterstützte Dateien ({pattern})", pattern=all_pattern), tr(lang, "Alle Dateien (*.*)"))
    except Exception:
        return (tr(lang, "Alle Dateien (*.*)"),)


# --- startup timing/diagnostics ------------------------------------------------------------
# Slow first paint on a terminal server is hard to diagnose remotely, so time the startup phases
# and write them to a log NEXT TO THE EXE (falling back to %APPDATA% / temp when the exe sits on
# a read-only share). Always on — it's a handful of lines. Read belegtool_startup.log to see
# WHERE the seconds go (CoreApi build · window create · the gap until WebView2 paints · prewarm).
_T0 = time.perf_counter()
_STARTUP_LOG = []
_first_paint = threading.Event()  # set when the first window paints (gates prewarm)


def _process_start_offset():
    """Seconds from PROCESS creation to now — i.e. the PyInstaller bootloader + Python init +
    top-level imports that run BEFORE this module's _T0. On a terminal server / from a freshly
    downloaded folder (Mark-of-the-Web → per-DLL AV scan of the onedir) this is often the DOMINANT
    startup cost, none of which is our main() code. Windows-only; None on failure."""
    try:
        import ctypes
        from ctypes import POINTER, byref, wintypes
        k = ctypes.windll.kernel32
        # Set proper types — GetCurrentProcess returns a 64-bit pseudo-handle (-1); without an
        # explicit HANDLE restype ctypes passes it as a truncated int and GetProcessTimes fails.
        k.GetCurrentProcess.restype = wintypes.HANDLE
        k.GetProcessTimes.argtypes = [wintypes.HANDLE] + [POINTER(wintypes.FILETIME)] * 4
        c = wintypes.FILETIME(); e = wintypes.FILETIME()
        kt = wintypes.FILETIME(); ut = wintypes.FILETIME()
        if not k.GetProcessTimes(k.GetCurrentProcess(), byref(c), byref(e), byref(kt), byref(ut)):
            return None
        now = wintypes.FILETIME()
        k.GetSystemTimeAsFileTime(byref(now))
        to100ns = lambda ft: (ft.dwHighDateTime << 32) | ft.dwLowDateTime
        return (to100ns(now) - to100ns(c)) / 1e7
    except Exception:
        return None


def _slog(msg):
    line = f"[{time.perf_counter() - _T0:7.3f}s] {msg}"
    _STARTUP_LOG.append(line)
    try:
        logger.info("startup %s", line)
    except Exception:
        pass


def _startup_log_targets():
    name = "belegtool_startup.log"
    here = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) \
        else os.path.dirname(os.path.abspath(__file__))
    # R8-P5: per-machine-user LOCALAPPDATA (not the Roaming profile) as the fallback
    localapp = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), APP_NAME)
    import tempfile
    return [os.path.join(here, name), os.path.join(localapp, name),
            os.path.join(tempfile.gettempdir(), name)]


def _flush_startup_log():
    body = "\n".join(_STARTUP_LOG) + "\n"
    for path in _startup_log_targets():
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(body)
            return path
        except OSError:
            continue
    return None


def _configure_webview2_env():
    """On a terminal-server / RDP session WebView2 has no GPU; GPU-process init can stall startup
    (and software paths glitch). Force software rendering there. Overridable:
    BELEG_WEBVIEW2_GPU=1 keeps GPU on; BELEG_WEBVIEW2_SOFTWARE=1 forces software anywhere."""
    def _flag(name):
        return os.environ.get(name, "").lower() in ("1", "true", "yes", "on")
    if os.environ.get("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS") or _flag("BELEG_WEBVIEW2_GPU"):
        _slog("WebView2: GPU left as-is (override)")
        return
    remote = False
    try:
        from services.cpu import is_remote_session
        remote = is_remote_session()
    except Exception:
        pass
    if _flag("BELEG_WEBVIEW2_SOFTWARE") or remote:
        os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = "--disable-gpu --disable-gpu-compositing"
        _slog(f"WebView2: software rendering forced (remote_session={remote})")
    else:
        _slog(f"WebView2: GPU default (remote_session={remote})")


def _entry():
    return DEV_URL if os.environ.get("BELEG_DEV") else PROD_INDEX


def _entry_for_kind(kind):
    """Front-end surface for a launch target: 'pdf' (file) or 'node' → the PDF-Tool
    surface, anything else → the organizer. Dev serves both HTML entries off one Vite
    server; prod loads the built files (see docs/pdf-tool.md)."""
    if kind not in ("pdf", "node"):
        return _entry()
    return f"{DEV_URL}/pdf-tool.html" if os.environ.get("BELEG_DEV") else PROD_PDFTOOL


# uid -> HostApi of every bound window, so an organizer window can find (and close) the
# node-bound PDF-Tool windows that belong to its session (audit x4 PT-5).
_WINDOW_APIS = {}


def _tool_apis_for(core, session):
    """HostApis of the open PDF-Tool windows bound to a node of organizer ``session``."""
    if not session:
        return []
    out = []
    for a in list(_WINDOW_APIS.values()):
        try:
            if a._pdftool_session and core.pdftool_owner(a._pdftool_session) == session:
                out.append(a)
        except Exception:
            logger.exception("tool window lookup failed")
    return out


def _close_tool_window(core, tool_api):
    """Release a tool window's node binding and destroy the window (organizer is closing)."""
    try:
        if tool_api._pdftool_session:
            core.close_pdftool(tool_api._pdftool_session)
    except Exception:
        logger.exception("close tool window: close_pdftool failed")
    tool_api._pdftool_session = None
    tool_api._dirty = False  # discarded on purpose: its own close guard must not ask again
    try:
        for w in list(webview.windows):
            if w.uid == tool_api._uid:
                w.destroy()
    except Exception:
        logger.exception("close tool window: destroy failed")


def _bind_close(win, api):
    """Per-window close guard: confirm before discarding unsaved changes. Uses the
    Python-side dirty flag the React app pushes via set_dirty — NOT evaluate_js,
    which hangs during window teardown (windows then wouldn't close). Return False
    cancels the close."""
    def _on_closing():
        try:
            if api._dirty and not win.create_confirmation_dialog(
                    tr(getattr(api, "_lang", "de"), "Ungespeicherte Änderungen"),
                    tr(getattr(api, "_lang", "de"), "Das Fenster schließen und die ungespeicherten Änderungen verwerfen?")):
                return False  # user cancelled → keep the window open AND keep the lock
        except Exception:
            # Fail SAFE: if the dialog itself breaks while the document is dirty, the
            # close must not proceed unasked — that would discard unsaved work.
            logger.exception("Close-Bestätigung fehlgeschlagen — Fenster bleibt offen")
            if api._dirty:
                return False
        # PT-5: closing an organizer window closes (after asking if they hold unsaved edits)
        # its open node-bound PDF-Tool windows — otherwise their later Save would fail and
        # the edits be lost silently.
        tools = _tool_apis_for(api._core, api._session)
        if tools:
            try:
                if any(t._dirty for t in tools) and not win.create_confirmation_dialog(
                        tr(getattr(api, "_lang", "de"), "Ungespeicherte Änderungen"),
                        tr(getattr(api, "_lang", "de"), "Ein geöffnetes PDF-Tool-Fenster hat ungespeicherte Änderungen. "
                           "Alle Fenster schließen und die Änderungen verwerfen?")):
                    return False
            except Exception:
                logger.exception("Close-Bestätigung (PDF-Tool) fehlgeschlagen — Fenster bleibt offen")
                return False
            for t in tools:
                _close_tool_window(api._core, t)
        _WINDOW_APIS.pop(getattr(win, "uid", None), None)
        try:
            if (api._session and api._core.has_open_pdftool(api._session)
                    and not win.create_confirmation_dialog(
                        tr(getattr(api, "_lang", "de"), "PDF-Tool noch offen"),
                        tr(getattr(api, "_lang", "de"), "Zu diesem Dokument ist noch ein PDF-Tool-Fenster geöffnet. "
                           "Beim Schließen gehen dessen ungespeicherte Änderungen verloren. Trotzdem schließen?"))):
                return False
        except Exception:
            # Fail SAFE like the dirty guard: unknown whether a PDF-Tool window holds
            # unsaved edits → keep the window open rather than discard them unasked.
            logger.exception("Close-Prüfung auf offene PDF-Tool-Fenster fehlgeschlagen — Fenster bleibt offen")
            return False
        try:
            if api._pdftool_session:
                # node-bound PDF-Tool window: release the node lock + free the bound
                # session. Unsaved edits were confirmed above (the tool pushes set_dirty).
                api._core.close_pdftool(api._pdftool_session)
        except Exception:
            logger.exception("window close: close_pdftool failed")
        try:
            if api._session:
                api._core.release(api._session)  # free the file lock for this window
        except Exception:
            logger.exception("window close: release failed")
        try:
            if api._session:
                # free the session itself (document bytes, undo log, caches, temp view)
                api._core.close_session(api._session)
        except Exception:
            # still swallow — never block the window close — but TRACE it: a failed
            # close_session silently leaks the whole session otherwise.
            logger.exception("window close: close_session failed (session leaked)")
        return True
    if api._uid is None:
        api._uid = getattr(win, "uid", None)
    _WINDOW_APIS[getattr(win, "uid", None)] = api
    win.events.closing += _on_closing


def _geom_file():
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, APP_NAME, "window.json")


def _virtual_screen():
    """Windows virtual-desktop bounds (x, y, w, h) spanning all monitors; None elsewhere."""
    try:
        import ctypes
        gsm = ctypes.windll.user32.GetSystemMetrics
        return (gsm(76), gsm(77), gsm(78), gsm(79))  # SM_*VIRTUALSCREEN
    except Exception:
        return None


def _load_geometry():
    """The last saved geometry if it is still on-screen, else None (→ default)."""
    try:
        with open(_geom_file(), encoding="utf-8") as f:
            g = json.load(f)
        if geometry_visible(g, _virtual_screen()):
            return g
    except Exception:
        pass
    return None


def _save_geometry(win, state="normal"):
    """Persist the window's size + position so the next launch restores it (incl. monitor)."""
    try:
        if state == "minimized":
            return  # it has no position now; what was saved before stays
        g = {"x": int(win.x), "y": int(win.y),
             "width": int(win.width), "height": int(win.height)}
        if state == "maximized":
            g = maximized_geometry(_load_geometry(), g)
        path = _geom_file()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(g, f)
    except Exception:
        logger.debug("window geometry save skipped", exc_info=True)


def _finite_json_guard(fn):
    """R9-E1: pywebview json.dumps()es the result with allow_nan=True and the JS side
    JSON.parse()s it — a NaN/Infinity literal leaves the promise pending forever. Check
    every answer strictly and turn an invalid one into an ordinary error reply."""
    @functools.wraps(fn)
    def wrapper(*a, **k):
        res = fn(*a, **k)
        try:
            json.dumps(res, allow_nan=False)
        except ValueError:
            logger.error("bridge response of %s contains NaN/Infinity", fn.__name__)
            return {"ok": False, "error": "Antwort enthält ungültige Werte"}
        except TypeError:
            pass  # not our concern (pywebview reports unserialisable results itself)
        return res
    return wrapper


def _open_window(core, startup_path=None, restore=False,
                 startup_kind="belegtool", startup_session=None):
    """Open a document window with its own HostApi (sharing one CoreApi — sessions
    are independent per window). Used for the first window and every 'new window'.
    ``startup_path`` (or ``startup_session`` for a node binding) is opened by the
    surface on load. ``startup_kind`` selects the surface: 'pdf'/'node' → the PDF-Tool,
    else the organizer. ``restore`` (first window only) re-applies the last saved
    geometry and saves it again on close, so the app remembers its size / position /
    monitor across launches."""
    api = HostApi(core)
    api._startup_path = startup_path
    api._startup_kind = startup_kind
    api._startup_session = startup_session
    api._pdftool_session = startup_session if startup_kind == "node" else None
    kwargs = dict(width=1280, height=820, min_size=(900, 600))
    geom = _load_geometry() if restore else None
    if geom:
        kwargs.update(width=int(geom["width"]), height=int(geom["height"]),
                      x=int(geom["x"]), y=int(geom["y"]))
    if geom and geom.get("maximized"):
        kwargs["maximized"] = True
    win = webview.create_window(
        get_full_title(), _entry_for_kind(startup_kind), js_api=_NO_JS_API, **kwargs)  # title: e.g. "DigitalerUnterlagenOrdner 3.11.4" (from version_info)
    api._uid = win.uid  # bind after creation (storing the window object recurses)
    _expose_api(win, api)
    if restore:
        state = {"now": "maximized" if kwargs.get("maximized") else "normal"}
        win.events.maximized += lambda: state.update(now="maximized")
        win.events.minimized += lambda: state.update(now="minimized")
        win.events.restored += lambda: state.update(now="normal")
        win.events.closing += lambda: _save_geometry(win, state["now"])   # remember geometry on close
        # First-paint timing: the gap between 'webview.start' and this 'loaded' is the WebView2
        # init + content load — the dominant cost of a slow terminal-server startup.
        def _on_loaded():
            _slog("first window CONTENT LOADED (first paint)")
            _first_paint.set()  # release prewarm now that the UI has painted
            _flush_startup_log()
        win.events.loaded += _on_loaded
    _bind_close(win, api)
    return {"ok": True}


_HOST_APIS = weakref.WeakSet()  # every live HostApi (to find the window of an organizer session)


def _notify_owner_refresh(owner_session):
    """R4-PT2: a PDF-Tool save-back changed a node in the organizer session behind its back —
    tell that organizer window to re-read its document (dirty flag, tree, preview). Best
    effort: a window that is gone or busy must never fail the save."""
    def _do():
        try:
            for api in list(_HOST_APIS):
                if api._session == owner_session:
                    win = api._win()
                    if win is not None:
                        win.evaluate_js("window.__belegRefresh && window.__belegRefresh()")
        except Exception:
            logger.debug("owner refresh notification failed", exc_info=True)
    # R9-W8: evaluate_js can hang forever on a dying WebView2 → never block the reply
    threading.Thread(target=_do, daemon=True).start()
class _NullJsApi:
    """js_api stand-in with NO attributes at all. ``js_api=None`` is not enough:
    pywebview's dispatcher does ``getattr(None, name, None)`` so ``__class__`` etc. would
    still resolve (to NoneType). Every attribute lookup here fails -> 'does not exist'."""
    __slots__ = ()

    def __getattribute__(self, name):
        raise AttributeError(name)

    def __dir__(self):
        return []


_NO_JS_API = _NullJsApi()


# Parameter names through which page JS hands a session id to the bridge. A value other than None
# must be a session of THIS window (audit 2026-12-21 #15); guard: tests/host/test_host_session_binding.py.
_SESSION_PARAMS = ("session", "pdftool_session")
_FOREIGN_SESSION = {"ok": False, "code": "foreign_session",
                    "error": "Diese Sitzung gehört nicht zu diesem Fenster."}


def _session_args(method):
    """Positions + names of the session parameters of a bound method (for the bridge guard)."""
    try:
        params = list(inspect.signature(method).parameters)
    except (TypeError, ValueError):
        return []
    return [(i, n) for i, n in enumerate(params) if n in _SESSION_PARAMS]


def _foreign_session(api, slots, args, kwargs) -> bool:
    owned = getattr(api, "_owned_sessions", None)
    if owned is None or not slots:
        return False
    mine = owned()
    for i, name in slots:
        value = kwargs[name] if name in kwargs else (args[i] if i < len(args) else None)
        try:
            if value is not None and value not in mine:
                return True
        except TypeError:  # unhashable value from the page
            return True
    return False


def _expose_api(win, api):
    """SEC-1 / R4-BI-1: hand pywebview ONLY plain closures for the public methods of ``api``
    (``win.expose`` + the attribute-less ``_NO_JS_API`` as ``js_api``). pywebview's dispatcher
    resolves a call name with a bare ``getattr`` chain (no underscore filter), so a ``js_api``
    object holding ``_core`` would make every CoreApi method callable from page JS
    (``_core.save`` ...). With the null js_api only exact keys of ``window._functions``
    resolve; the closures are looked up by exact name, never traversed by attribute.
    Every answer additionally passes ``_finite_json_guard`` (R9-E1: NaN/Infinity).
    A session id from the page must belong to this window (``HostApi._owned_sessions``); another
    window's id is refused before the method runs (audit 2026-12-21 #15)."""
    def make(name, method):
        guarded = _finite_json_guard(method)
        slots = _session_args(method)

        def fn(*args, **kwargs):
            if _foreign_session(api, slots, args, kwargs):
                logger.warning("bridge call %s with a session of another window refused", name)
                return dict(_FOREIGN_SESSION)
            return guarded(*args, **kwargs)
        fn.__name__ = name
        try:
            fn.__signature__ = inspect.signature(method)  # stub params for window.pywebview.api
        except (TypeError, ValueError):
            pass
        return fn

    win.expose(*[make(n, m) for n, m in inspect.getmembers(api, inspect.ismethod)
                 if not n.startswith("_")])


def _dialog_error(exc):
    """A native dialog failed: a short static (localizable) German message for the user plus
    the exception CLASS in ``detail`` (never shown; never its text, which may carry paths)
    instead of raising into the bridge (audit aa4 HA-7, R14-2)."""
    logger.exception("native dialog failed")
    return {"ok": False, "error": "Dialog konnte nicht geöffnet werden.", "detail": type(exc).__name__}


class HostApi:
    """JS-facing API for one window: shared CoreApi ops + native dialogs on *this*
    window. One HostApi per window; it stores only the window's uid (storing the
    window object makes pywebview recurse when it serialises js_api)."""

    def __init__(self, core, uid=None):
        self._core = core
        self._uid = uid
        self._dirty = False  # pushed from the React app for the close guard
        self._lang = "de"  # UI language pushed by the page (set_language) for native dialog text
        self._startup_path = None  # file to open on load (first window only)
        self._startup_kind = "belegtool"  # 'belegtool' → organizer, 'pdf'/'node' → PDF-Tool
        self._startup_session = None  # a pre-bound session (node binding) the surface fetches
        self._pdftool_session = None  # a node-bound pdf-tool session to release on close
        self._session = None  # this window's session id (for the close-time lock release)
        _HOST_APIS.add(self)

    def _owned_sessions(self) -> frozenset:
        """The session ids page JS of this window may name: its own document session and, for a
        node-bound PDF-Tool window, its bound session. Checked by ``_expose_api``."""
        return frozenset(s for s in (self._session, self._pdftool_session) if s is not None)

    def set_dirty(self, value):
        self._dirty = bool(value)
        return {"ok": True}

    def set_language(self, lang):
        """The page pushes its UI language so native dialog text matches it."""
        self._lang = lang if isinstance(lang, str) and len(lang) <= 16 else "de"
        return {"ok": True}

    def _win(self):
        # this window only — never fall back to windows[0], or a dialog could open
        # against the wrong document if this window was closed mid-call.
        for w in webview.windows:
            if w.uid == self._uid:
                return w
        return None

    # window management
    def new_window(self):
        try:
            return _open_window(self._core)
        except Exception as e:  # never crash the caller
            return {"ok": False, "error": str(e)}

    def open_view_in_new_window(self, session, node_ids, name=None):
        """Materialise the currently displayed tag view (``node_ids``) as a temp
        .belegtool and open it in a fresh window — a real, editable copy of just the
        shown nodes, in normal tree order (grouping not applied). ``name`` becomes the
        new document's title (the used tag prefixed onto the old name)."""
        try:
            res = self._core.materialize_subset(session, node_ids, name)
            if not res.get("ok"):
                return res
            view_dir = os.path.dirname(res["path"])
            try:
                out = _open_window(self._core, startup_path=res["path"])
            except BaseException:
                self._core.discard_view_dir(view_dir)  # HA-3: no orphaned temp view
                raise
            if not out.get("ok"):
                self._core.discard_view_dir(view_dir)
                return out
            return {**out, "count": res.get("count")}  # HA-4: the notice shows the node count
        except Exception as e:
            return {"ok": False, "error": str(e)}

    # core ops (delegate)
    def config(self):
        cfg = dict(self._core.config())
        if self._startup_path:
            cfg["startup_path"] = self._startup_path  # the surface opens this on load
            cfg["startup_kind"] = self._startup_kind  # 'belegtool' | 'pdf'
        if self._startup_session:
            cfg["startup_session"] = self._startup_session  # node binding: fetch its bytes
            cfg["startup_kind"] = self._startup_kind  # 'node'
        cfg["dev"] = bool(os.environ.get("BELEG_DEV"))  # gate dev-only UI (Testmodus)
        return cfg

    def doc_state(self, session):
        """Current document response of a session (no mutation) — the organizer re-reads it
        after a PDF-Tool save-back (R4-PT2)."""
        return self._core.doc_state(session)

    def get_pdf_bytes(self, session):
        """PDF bytes of a PDF-bound session (base64) for the PDF-Tool surface."""
        return self._core.get_pdf_bytes(session)

    # PDF-Tool node binding (docs/pdf-tool.md)
    def open_node_in_pdftool(self, session, node_id):
        """Lock a node and open it in a new PDF-Tool window bound to it."""
        try:
            res = self._core.open_node_in_pdftool(session, node_id)
            if not res.get("ok"):
                return res
            try:
                out = _open_window(self._core, startup_kind="node", startup_session=res["session"])
            except BaseException:
                self._core.close_pdftool(res["session"])  # HA-3: free the node lock + session
                raise
            if not out.get("ok"):
                self._core.close_pdftool(res["session"])
            return out
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def save_node_back(self, pdftool_session, data_b64=None):
        res = self._core.save_node_back(pdftool_session, data_b64)
        if res.get("ok"):
            _notify_owner_refresh(res.get("owner"))
        return res

    def save_pdf_bytes(self, session, data_b64=None):
        """The plain „Speichern" for a PDF-Tool **bridge** session (a directly-opened .pdf, no
        node binding): bake the edits into the session AND write the .pdf on disk."""
        return self._core.save_pdf_bytes(session, data_b64)

    def update_pdf_bytes(self, session, data_b64=None):
        """Bake edits into a PDF-Tool **bridge** session WITHOUT writing disk — used before a
        guarded DATEV write-back/file so a refused write-back never clobbers the local .pdf."""
        return self._core.update_pdf_bytes(session, data_b64)

    def break_node_binding(self, session, node_id):
        return self._core.break_node_binding(session, node_id)

    def _is_granted_path(self, path):
        """Only the file the HOST handed this window at launch may be opened by page JS."""
        if not self._startup_path:
            return False
        try:
            return os.path.normcase(os.path.abspath(path)) == \
                os.path.normcase(os.path.abspath(self._startup_path))
        except (TypeError, ValueError):
            return False

    def open(self, session=None, path=None):
        # H-3 (security review 2026-11-25): this method is reachable by ANY script that obtains
        # the pywebview bridge (e.g. a hostile .html navigated into the window). A path is
        # accepted only if the host itself handed it out (config().startup_path); all other
        # opens go through the native dialogs (open_file / import_dialog), which pick the path
        # in Python, never in page JS.
        if path is not None and not self._is_granted_path(path):
            return {"ok": False, "error": "Dieser Pfad darf nicht direkt geöffnet werden"}
        if session is None:
            session = self._session  # HA-2: a remount re-opens in place, never leaks the old session
        resp = self._core.open(session, path)
        if resp.get("ok"):
            self._session = resp.get("session")  # remember for the close-time lock release
        return resp

    def dispatch(self, session, command):
        return self._core.dispatch(session, command)

    def undo(self, session):
        return self._core.undo(session)

    def redo(self, session):
        return self._core.redo(session)

    def get_state(self, session):
        return self._core.get_state(session)

    # (render/render_compressed bridge wrappers removed 2026-06-12 — the React UI
    # only uses the windowed variants below; CoreApi.render stays for the IPC
    # server, CoreApi.render_compressed for tests.)

    def compress_options(self, session, node_id, dpi=150):
        return self._core.compress_options(session, node_id, dpi)

    def redaction_patterns(self):
        return self._core.redaction_patterns()

    def find_redaction_matches(self, session, node_id, pattern_ids=None):
        """Pattern search for the redaction (read-only): rectangles for IBAN, Steuer-ID, ... in the text layer."""
        return self._core.find_redaction_matches(session, node_id, pattern_ids)

    # windowed render cache
    def render_stats(self):
        return self._core.render_stats()

    def set_render_budget(self, mb):
        return self._core.set_render_budget(mb)

    def page_count(self, session, node_id):
        return self._core.page_count(session, node_id)

    def page_dims(self, session, node_id):
        return self._core.page_dims(session, node_id)

    def render_window(self, session, node_id, first=0, count=10, dpi=100):
        return self._core.render_window(session, node_id, first, count, dpi)

    def render_compressed_window(self, session, node_id, dpi=150, method=None, first=0, count=10):
        return self._core.render_compressed_window(session, node_id, dpi, method, first, count)

    # redaction ("Schwärzen"): the click itself is the UI's consent; the replace mode additionally
    # needs the single-use token CoreApi issues on the first call (no ``markers``, no caller-made bool)
    def redact(self, session, node_id, regions, mode="replace", rasterize_all=False, confirmation=None):
        return self._core.redact(session, node_id, regions, mode, rasterize_all, confirmation)

    def forgo_original_backup(self, session, confirmed=False):
        return self._core.forgo_original_backup(session, confirmed)

    # import (drop path uses bytes; the button uses the native dialog → real paths)
    def import_bytes(self, session, name, data, parent_id=None, index=None, after=None, before=None):
        return self._core.import_bytes(session, name, data, parent_id, index, after, before)

    def _with_ending(self, win, path, ending, *others):
        """``(path, None)``, or ``(path, answer)`` if the user declined. Windows adds the ending only to a
        name without a dot: „Belege 31.12.2026“ became a file no program opens. The dialog did not ask
        about a file that is hit only with the ending."""
        if path.lower().endswith((ending, *others)):
            return path, None
        path += ending
        if os.path.exists(path):
            try:
                if not win.create_confirmation_dialog(
                        tr(self._lang, "Dateien überschreiben?"),
                        tr(self._lang, "Diese Dateien existieren bereits und werden überschrieben:")
                        + "\n" + os.path.basename(path)):
                    return path, {"ok": False, "error": "cancelled"}
            except Exception as e:
                return path, _dialog_error(e)
        return path, None

    def export_dialog(self, session, node_ids=None, options=None):
        win = self._win()
        if win is None:
            return {"ok": False, "error": "Fenster nicht gefunden"}
        doc = self._core.session_token(session)  # before the dialogs: they may not block the window
        name = (self._core.document_name(session) or "Export").strip() or "Export"
        # R4-BI-3: ``overwrite`` is set only by the confirmed path below, never from JS.
        options = {k: v for k, v in (options or {}).items() if k != "overwrite"}
        try:
            path = win.create_file_dialog(
                webview.FileDialog.SAVE, save_filename=f"{name}.pdf", file_types=("PDF (*.pdf)",))
        except Exception as e:
            return _dialog_error(e)
        if not path:
            return {"ok": False, "error": "cancelled"}
        if isinstance(path, (tuple, list)):
            path = path[0]
        path, refused = self._with_ending(win, path, ".pdf")
        if refused:
            return refused
        # SEC-2: "overwrite" is host-owned (set only after the native confirm below);
        # a page-supplied flag would skip that confirmation.
        if isinstance(options, dict):
            options = {k: v for k, v in options.items() if k != "overwrite"}
        result = self._core.export(session, path, node_ids, options, expect=doc)
        # #13: a split would overwrite existing "_Teil_N" files (the native Save dialog
        # only confirmed the base name) — confirm the ACTUAL part files before clobbering.
        opts = dict(options or {})
        # An opened plain PDF among the targets is replaced only like on save: asked here,
        # backed up by the core.
        while not result.get("ok") and result.get("code") in ("exists", "confirm_overwrite"):
            if result["code"] == "exists":
                title = tr(self._lang, "Dateien überschreiben?")
                text = (tr(self._lang, "Diese Dateien existieren bereits und werden überschrieben:")
                        + "\n" + "\n".join(os.path.basename(p) for p in result.get("existing", [])))
            else:
                title = tr(self._lang, "Originaldatei überschreiben?")
                if result["backup"]:
                    text = tr(self._lang, "„{name}“ wird durch den Export ersetzt. Vorher wird die "
                              "Sicherungskopie „{backup}“ angelegt.",
                              name=result["name"], backup=result["backup"])
                else:
                    text = tr(self._lang, "„{name}“ wird durch den Export ersetzt. Es wird keine "
                              "Sicherungskopie angelegt.", name=result["name"])
            try:
                confirmed = win.create_confirmation_dialog(title, text)
            except Exception as e:
                return _dialog_error(e)
            if not confirmed:
                return {"ok": False, "error": "cancelled"}
            if result["code"] == "exists":
                opts["overwrite"] = True
            # consent given for the previous document is not recorded for a newly shown one
            elif (self._core.session_token(session) is doc
                  and not self._core.confirm_overwrite(session, result["path"])):
                return result
            result = self._core.export(session, path, node_ids, opts, expect=doc)
        return result

    def import_dialog(self, session, parent_id=None):
        win = self._win()
        if win is None:
            return {"ok": False, "error": "Fenster nicht gefunden"}
        doc = self._core.session_token(session)  # before the dialog: it may not block the window
        try:
            result = win.create_file_dialog(
                webview.FileDialog.OPEN, allow_multiple=True, file_types=_import_file_types(self._lang))
        except Exception as e:
            return _dialog_error(e)
        if not result:
            return {"ok": False, "error": "cancelled"}
        return self._core.import_paths(session, list(result), parent_id, expect=doc)

    # host-only ops (native dialogs)
    def open_file(self, session=None):
        win = self._win()
        if win is None:
            return {"ok": False, "error": "Fenster nicht gefunden"}
        try:
            result = win.create_file_dialog(webview.FileDialog.OPEN, file_types=_file_types(self._lang))
        except Exception as e:
            return _dialog_error(e)
        if not result:
            return {"ok": False, "error": "cancelled"}
        if self._win() is None:  # HA-6: the window closed while the dialog was up — no orphan session
            return {"ok": False, "error": "Fenster nicht gefunden"}
        # The PDF-Tool windows of this document lose their entry: their text could never be saved again.
        tools = _tool_apis_for(self._core, session)
        if any(t._dirty for t in tools):
            try:
                discard = win.create_confirmation_dialog(
                    tr(self._lang, "Ungespeicherte Änderungen"),
                    tr(self._lang, "Ein geöffnetes PDF-Tool-Fenster hat ungespeicherte Änderungen. "
                       "Das Fenster schließen und die Änderungen verwerfen?"))
            except Exception as e:
                return _dialog_error(e)
            if not discard:
                return {"ok": False, "error": "cancelled"}
        resp = self._core.open(session, result[0])
        if resp.get("ok"):
            self._session = resp.get("session")  # S-7: remember for close-time release
            for t in tools:
                _close_tool_window(self._core, t)
        return resp

    def repair_file(self, token, session=None):
        """Repair a refused file into a new, unsaved document: in this window when it is
        still empty, else in a new one (no open document is ever replaced)."""
        res = self._core.repair(token)
        if not res.get("ok"):
            return res
        view_dir = os.path.dirname(res["path"])
        if session and self._core.is_pristine(session):
            resp = self._core.open(session, res["path"])
            if resp.get("ok"):
                self._session = resp.get("session")
            return resp
        try:
            out = _open_window(self._core, startup_path=res["path"])
        except Exception as e:
            out = {"ok": False, "error": str(e)}
        if not out.get("ok"):
            self._core.discard_view_dir(view_dir)
            return out
        return {"ok": True, "new_window": True}

    def save_info(self, session):
        return self._core.save_info(session)

    def overwrite_original(self, session, path, store_alternatives=True):
        """The user confirmed replacing the opened plain PDF. The core accepts only a path
        this session itself opened, so page JS cannot pick a write target here."""
        if not self._core.confirm_overwrite(session, path):
            return {"ok": False, "error": "Dieser Pfad darf nicht direkt geöffnet werden"}
        return self._core.save(session, path, store_alternatives)

    def overwrite_original_pdf(self, session, path, data_b64=None):
        """Same for the PDF-Tool (the plain edited PDF, not the BelegTool format)."""
        if not self._core.confirm_overwrite(session, path):
            return {"ok": False, "error": "Dieser Pfad darf nicht direkt geöffnet werden"}
        return self._core.save_pdf_as(session, data_b64, path)

    def save_pdf_as(self, session, data_b64=None):
        """PDF-Tool „Speichern unter“: the path comes from the native dialog only."""
        win = self._win()
        if win is None:
            return {"ok": False, "error": "Fenster nicht gefunden"}
        name = self._core.document_name(session) or "unbenannt"
        try:
            path = win.create_file_dialog(
                webview.FileDialog.SAVE, save_filename=f"{name} (bearbeitet).pdf",
                file_types=("PDF (*.pdf)",))
        except Exception as e:
            return _dialog_error(e)
        if not path:
            return {"ok": False, "error": "cancelled"}
        if isinstance(path, (tuple, list)):
            path = path[0]
        path, refused = self._with_ending(win, path, ".pdf")
        return refused or self._core.save_pdf_as(session, data_b64, path)

    def save_file(self, session, store_alternatives=True):
        """Save in place if this document already has a path; otherwise prompt once.
        ``store_alternatives`` False → 'Original speichern' (don't embed variants)."""
        path = self._core.document_path(session)
        if path:
            return self._core.save(session, path, store_alternatives)
        return self.save_file_as(session, store_alternatives)

    def save_file_as(self, session, store_alternatives=True):
        win = self._win()
        if win is None:
            return {"ok": False, "error": "Fenster nicht gefunden"}
        doc = self._core.session_token(session)  # before the dialog: it may not block the window
        name = self._core.document_name(session) or "unbenannt"
        # Degraded session (corrupt file opened with warnings): the document name IS
        # the corrupt original's name — suggesting it invites "Enter, Ersetzen? Ja"
        # and destroys the original after all. Suggest a rescue name instead.
        if self._core.session_degraded(session):
            name += " (wiederhergestellt)"
        try:
            path = win.create_file_dialog(
                webview.FileDialog.SAVE, save_filename=f"{name}.belegtool",
                file_types=("BelegTool (*.belegtool)",))
        except Exception as e:
            return _dialog_error(e)
        if not path:
            return {"ok": False, "error": "cancelled"}
        if isinstance(path, (tuple, list)):
            path = path[0]
        path, refused = self._with_ending(win, path, ".belegtool", ".dbeleg", ".pdf")
        return refused or self._core.save(session, path, store_alternatives, expect=doc)

    # --- DATEV mode (lazy; ops delegate to CoreApi, dialogs run on this window) ---
    def datev_status(self):
        return self._core.datev_status()

    def set_datev_mode(self, on):
        return self._core.set_datev_mode(on)

    def save_to_datev(self, session):
        """Ask „nach DATEV zurückschreiben?" then perform the guarded write-back. Returns
        the verdict so the React app can explain a non-ok result and offer a local save.
        Cancelling the prompt is reported as ``declined`` (→ the UI does a normal save)."""
        win = self._win()
        if win is None:
            return {"ok": False, "error": "Fenster nicht gefunden"}
        doc = self._core.session_token(session)  # the message box does not block the app window
        try:
            confirmed = win.create_confirmation_dialog(
                tr(self._lang, "In DATEV aktualisieren?"),
                tr(self._lang, "OK:  Änderungen nach DATEV zurückschreiben (einchecken). DATEV "
                   "Dokumentenablage behält keine Revision — der alte Stand wird überschrieben; "
                   "eine lokale Sicherung wird vorher angelegt.")
                + "\n\n"
                + tr(self._lang, "Abbrechen:  nicht nach DATEV schreiben, nur die ausgecheckte Datei lokal speichern — Sie checken später in "
                     "DATEV ein."))
        except Exception as e:
            return _dialog_error(e)
        if not confirmed:
            return {"ok": False, "verdict": "declined"}
        return self._core.datev_save_back(session, confirmed=True, expect=doc)

    def datev_clients(self):
        return self._core.datev_clients()

    def datev_placements(self, domain_id=1):
        return self._core.datev_placements(domain_id)

    def datev_file(self, session, client_guid=None, mandant_number=None, description=None,
                   domain_id=1, folder_id=None, register_id=None, document_date=None,
                   fiscal_year=None, fiscal_month=None):
        res = self._core.datev_file(session, client_guid=client_guid,
                                    mandant_number=mandant_number, description=description,
                                    domain_id=domain_id, folder_id=folder_id,
                                    register_id=register_id, document_date=document_date,
                                    fiscal_year=fiscal_year, fiscal_month=fiscal_month)
        if res.get("owner"):  # filed from an entry in the PDF-Tool: the edit is now in the organizer
            _notify_owner_refresh(res["owner"])
        return res

    def datev_export(self, session, node_ids=None, options=None, client_guid=None,
                     mandant_number=None, description=None, domain_id=1, folder_id=None,
                     register_id=None):
        return self._core.datev_export(session, node_ids=node_ids, options=options,
                                       client_guid=client_guid, mandant_number=mandant_number,
                                       description=description, domain_id=domain_id,
                                       folder_id=folder_id, register_id=register_id)


def _safe_http_port():
    """An OS-assigned free ephemeral port (>=49152) for pywebview's internal file
    server. Chromium/WebView2 hard-blocks a set of "unsafe" ports (1719, 1720, …);
    if pywebview's random pick lands on one the page fails with ERR_UNSAFE_PORT.
    Ephemeral ports are never on that block list, so we hand one in explicitly."""
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]
    finally:
        s.close()


_WEBVIEW2_URL = "https://developer.microsoft.com/microsoft-edge/webview2/"
# Evergreen WebView2 Runtime registration GUID (also where the Win11 in-box runtime registers).
_WEBVIEW2_GUID = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"


def _webview2_installed() -> bool:
    """True if the Edge WebView2 Runtime is present. Without it the React UI renders
    blank (pywebview can't use the Chromium backend). Non-Windows: assume present."""
    if sys.platform != "win32":
        return True
    import winreg
    keys = [
        (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{_WEBVIEW2_GUID}"),
        (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{_WEBVIEW2_GUID}"),
        (winreg.HKEY_CURRENT_USER, rf"Software\Microsoft\EdgeUpdate\Clients\{_WEBVIEW2_GUID}"),
    ]
    for root, path in keys:
        try:
            with winreg.OpenKey(root, path) as k:
                pv = winreg.QueryValueEx(k, "pv")[0]
                if pv and pv != "0.0.0.0":
                    return True
        except OSError:
            continue
    return False


def _warn_missing_webview2():
    """Tell the user plainly (native dialog + open the download page) instead of showing
    a blank window when the WebView2 Runtime is missing."""
    msg = ("Microsoft Edge WebView2 Runtime fehlt.\n\n"
           "BelegTool benötigt die WebView2-Runtime — sonst bleibt das Fenster leer.\n"
           "Bitte installieren und BelegTool neu starten:\n" + _WEBVIEW2_URL)
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, msg, "BelegTool – WebView2 erforderlich", 0x10)
    except Exception:
        print(msg)
    try:
        import webbrowser
        webbrowser.open(_WEBVIEW2_URL)
    except Exception:
        pass


def _is_clr_load_error(exc) -> bool:
    """A pythonnet/.NET assembly that failed to load — almost always because Windows
    flagged the downloaded files with the 'Mark of the Web' and .NET refuses to load
    the (signed) Python.Runtime.dll. Not antivirus, and the DLL is present."""
    s = str(exc).lower()
    return ("python.runtime" in s or "pythonnet" in s
            or "loader.initialize" in s or "clr_loader" in s)


def _warn_clr_load_failed(exc):
    """Explain the Mark-of-the-Web block + how to unblock, instead of a raw traceback."""
    msg = (".NET-Komponente konnte nicht geladen werden.\n\n"
           "Das passiert meist, weil Windows die heruntergeladenen Dateien als "
           "'aus dem Internet' markiert hat (Mark of the Web) und .NET das Laden "
           "blockiert — das ist NICHT der Virenscanner.\n\n"
           "Lösung – die Dateien entsperren:\n"
           "• Am besten VOR dem Entpacken: Rechtsklick auf die ZIP → Eigenschaften → "
           "unten 'Zulassen' (bzw. 'Blockierung aufheben') anhaken → OK → dann entpacken.\n"
           "• Schon entpackt (PowerShell im BelegTool-Ordner):\n"
           "    Get-ChildItem -Recurse . | Unblock-File\n\n"
           f"Technische Meldung: {exc}")
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, msg, "BelegTool – Dateien entsperren", 0x10)
    except Exception:
        print(msg)


def main(startup_target=None):
    _slog(f"main() entry · frozen={getattr(sys, 'frozen', False)} · exe={sys.executable}")
    _pre = _process_start_offset()
    if _pre is not None:
        _slog(f"≈ {_pre:.3f}s elapsed BEFORE main() (bootloader + DLL load + imports; "
              f"dominated by AV/Mark-of-the-Web on a downloaded onedir)")
    _configure_webview2_env()
    # Fail loudly, not blank: without the WebView2 Runtime the window renders empty.
    # (BELEG_SKIP_WEBVIEW2_CHECK=1 bypasses, in case detection ever false-negatives.)
    skip = os.environ.get("BELEG_SKIP_WEBVIEW2_CHECK", "").lower() not in ("", "0", "false", "no")
    if not skip and not _webview2_installed():
        _warn_missing_webview2()
        return
    _slog("WebView2 runtime check done")
    core = CoreApi()  # shared across all windows; sessions are per window
    _slog(f"CoreApi constructed (datev_mode={getattr(core, '_datev_mode', '?')})")
    # The first window remembers its geometry (size / position / monitor across launches).
    if startup_target:
        _open_window(core, startup_target["path"], restore=True,
                     startup_kind=startup_target["kind"])
    else:
        _open_window(core, restore=True)
    _slog("first window created · entering GUI loop (webview.start)")
    # Warm up only AFTER the window is up (start's func runs on its own thread once
    # the GUI loop is live), so warming doesn't compete with window creation.
    # Pin a safe http port so the file server never lands on a Chromium-blocked one.
    def _warm():
        # Wait for the first paint so the heavy, GIL-holding warm-imports don't compete with the
        # initial React/WebView2 content load (the data showed prewarm running 1.7–3.9 s, BEFORE
        # first paint at 5.3 s). Timeout fallback in case 'loaded' never fires.
        _first_paint.wait(timeout=20)
        _slog("prewarm start (after first paint)")
        _prewarm()
        _slog("prewarm done")
        _flush_startup_log()
    try:
        webview.start(_warm, http_port=_safe_http_port())
    except Exception as e:
        # pythonnet/.NET failing to load is almost always Mark-of-the-Web on a
        # downloaded build — give a clear unblock hint, not a cryptic traceback.
        if sys.platform == "win32" and _is_clr_load_error(e):
            # log the real exception too — the dialog may be the user's only view of it
            logger.exception("pythonnet/.NET load failed (likely Mark-of-the-Web)")
            _warn_clr_load_failed(e)
            return
        raise


# DATEV DokOrg checkout shape (pure, no datev import on a normal launch): core/save_policy.py
_is_datev_checkout_path = save_policy.is_datev_checkout_path


def _sniff_startup(path):
    """Content check of a command-line file; an unreadable one is left to the loader."""
    try:
        return sniff.sniff_file(path)
    except OSError:
        return None


def _startup_target_from_argv(argv):
    """A document handed on the command line (file association / 'open with' /
    BelegTool.exe <file>): a .belegtool opens the organizer; a .pdf — OR a DATEV
    checkout file (…\\<guid>\\<file-id>, no extension) — opens the PDF-Tool bound to
    that file (see docs/pdf-tool.md). The checkout opens in the PDF-Tool so it captures
    DATEV provenance (the link badge) and offers write-back. Returns
    ``{'path': str, 'kind': 'belegtool'|'pdf'}`` or None when there is nothing
    valid to open. A plain PDF with more than one page opens the organizer instead
    (core/open_policy.py)."""
    if len(argv) < 2:
        return None
    path = argv[1]
    if not os.path.isfile(path):
        return None
    low = path.lower()
    if not (low.endswith((".belegtool", ".pdf")) or _is_datev_checkout_path(path)):
        return None
    found = _sniff_startup(path)
    if found is not None and found.kind in (sniff.EMPTY, sniff.DANGEROUS):
        return None
    # R4-PT1: a structure-bearing file (the organizer saved its tree into a .pdf / an
    # extension-less DATEV checkout) must open in the organizer — the PDF-Tool shows ONE
    # sheet and a save would reduce the document to it. A damaged file goes there too:
    # the organizer explains the refusal and offers the repair.
    if low.endswith(".belegtool") or (
            found is not None and (found.kind == sniff.BELEGTOOL or found.defects)):
        return {"path": path, "kind": "belegtool"}
    if found is not None and found.kind == sniff.PDF and open_policy.file_opens_as_new_document(path):
        return {"path": path, "kind": "belegtool"}
    return {"path": path, "kind": "pdf"}


def _startup_argv_hint(argv):
    """R8-P7: German hint when a command-line argument is NOT going to be opened
    (missing file, unsupported type, extra arguments) — None when all is fine."""
    if len(argv) < 2:
        return None
    path = argv[1]
    if _startup_target_from_argv(argv) is None:
        name = os.path.basename(str(path)) or str(path)
        if not os.path.isfile(path):
            return f"Die Datei „{name}“ wurde nicht gefunden und konnte nicht geöffnet werden."
        found = _sniff_startup(path)
        if found is not None and found.kind == sniff.EMPTY:
            return f"Die Datei „{name}“ ist leer und wird nicht geöffnet."
        if found is not None and found.kind == sniff.DANGEROUS:
            return f"Die Datei „{name}“ sieht aus wie {found.label} und wird abgelehnt."
        return f"Der Dateityp von „{name}“ wird beim Start nicht unterstützt (.belegtool oder .pdf)."
    if len(argv) > 2:
        return "Es wird nur die erste angegebene Datei geöffnet; weitere Argumente wurden ignoriert."
    return None


def _show_startup_hint(msg):
    _slog(f"startup argument not opened: {msg}")
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, msg, APP_NAME, 0x30)
    except Exception:
        print(msg)


if __name__ == "__main__":
    _hint = _startup_argv_hint(sys.argv)
    if _hint:
        _show_startup_hint(_hint)
    main(_startup_target_from_argv(sys.argv))
