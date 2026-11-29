# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""The core server: accepts multiple pipe clients and dispatches requests.

Each connection gets its own editing session (an immutable Document + undo/redo).
The server handles many connections at once (one per UI window / CLI client).

Ops:
  - ``hello``                       -> new session id
  - ``open`` {path?}                -> document JSON (empty doc if no path)
  - ``dispatch`` {session, command} -> new document JSON (+ undo/redo flags)
  - ``undo`` / ``redo`` {session}   -> document JSON

Request/response are JSON objects framed by core.ipc.protocol. Every response carries
``ok: bool``; on failure also ``error: str``.
"""

import threading

import win32file
import pywintypes
import winerror

from core.api import CoreApi
from core.ipc import protocol
from core.ipc.pipe import PipeConnection, connect, create_server_instance, default_pipe_name
from infra.log_config import logger


class CoreServer:
    """Named-pipe transport over a shared :class:`core.api.CoreApi`."""

    def __init__(self, pipe_name: str = None):
        self.pipe_name = pipe_name or default_pipe_name()
        self.api = CoreApi()
        self._running = False
        self._accept_thread = None
        self._conns = set()  # live connections, so stop() can end them (R3-C6)
        self._conns_lock = threading.Lock()

    # --- lifecycle ---------------------------------------------------------
    def start(self):
        self._running = True
        self._accept_thread = threading.Thread(target=self._accept_loop, daemon=True)
        self._accept_thread.start()
        logger.info("CoreServer listening on %s", self.pipe_name)

    def stop(self):
        self._running = False
        # Unblock the accept loop's ConnectNamedPipe by connecting once.
        try:
            connect(self.pipe_name, timeout=1.0).close()
        except Exception:
            pass
        if self._accept_thread:
            self._accept_thread.join(timeout=2.0)
        with self._conns_lock:
            conns = list(self._conns)
        for conn in conns:  # R3-C6: end the serving threads' blocking reads
            try:
                conn.close()
            except Exception:
                pass

    # --- accept / serve ----------------------------------------------------
    def _accept_loop(self):
        while self._running:
            try:
                handle = create_server_instance(self.pipe_name)
            except pywintypes.error as e:
                logger.error("CreateNamedPipe failed: %s", e)
                break
            try:
                win32pipe_connect(handle)
            except pywintypes.error as e:
                # R3-C8: ERROR_PIPE_CONNECTED = the client connected between
                # CreateNamedPipe and ConnectNamedPipe — that is a SUCCESS, not a failure.
                if getattr(e, "winerror", None) != winerror.ERROR_PIPE_CONNECTED:
                    _close(handle)
                    continue
            if not self._running:
                _close(handle)
                break
            conn = PipeConnection(handle, max_message=protocol.MAX_REQUEST_BYTES)
            threading.Thread(target=self._serve_connection, args=(conn,), daemon=True).start()

    def _serve_connection(self, conn: PipeConnection):
        owned: set = set()  # sessions this connection created (hello / open without session)
        with self._conns_lock:
            self._conns.add(conn)
        try:
            while self._running:
                try:
                    req = conn.recv()
                except protocol.FrameTooLarge as e:
                    # R3N-7: say why instead of dropping silently; the unread payload
                    # desynchronises the stream, so close afterwards.
                    logger.warning("Frame abgelehnt: %s", e)
                    conn.send({"ok": False, "error": str(e)})
                    break
                except ValueError as e:  # bad JSON / UTF-8: payload fully consumed, stay open
                    logger.warning("Ungueltiger Frame: %s", e)
                    conn.send({"ok": False, "error": f"invalid message: {e}"})
                    continue
                if req is None:
                    break  # client disconnected
                conn.send(self._safe_dispatch(req, owned))
        except Exception as e:
            logger.warning("Verbindung beendet: %s", e)
        finally:
            with self._conns_lock:
                self._conns.discard(conn)
            self._cleanup_sessions(owned)  # R3-C6: a closed connection must not leak its sessions
            conn.close()

    def _safe_dispatch(self, req, owned: set) -> dict:
        """``_dispatch`` that never raises: an exception becomes an ``ok: False`` reply
        (instead of a silently dropped connection) and sessions handed out are tracked."""
        try:
            resp = self._dispatch(req)
        except Exception as e:
            logger.exception("IPC op failed")
            return {"ok": False, "error": str(e)}
        # only sessions this connection CREATED (hello / open without a session) — an open into
        # an existing (possibly foreign) session must not make us close it on disconnect
        if (isinstance(req, dict) and isinstance(resp, dict) and resp.get("ok")
                and resp.get("session") and req.get("op") in ("hello", "open")
                and not req.get("session")):
            owned.add(resp["session"])
        return resp

    def _cleanup_sessions(self, owned: set) -> None:
        """Free the sessions (and file locks) of a disconnected client."""
        for sid in list(owned):
            try:
                self.api.release(sid)
                self.api.close_session(sid)
            except Exception:
                logger.warning("Sitzung %s konnte nicht freigegeben werden", sid, exc_info=True)
        owned.clear()

    # --- dispatch (maps pipe ops onto the shared CoreApi) ------------------
    def _dispatch(self, req: dict) -> dict:
        """R3-C5: never let an exception escape — the client gets an error frame, not a
        silently dropped connection."""
        if not isinstance(req, dict):
            return {"ok": False, "error": "request must be a JSON object"}
        try:
            return self._dispatch_op(req)
        except Exception as e:
            logger.warning("Anfrage %r fehlgeschlagen: %s", req.get("op"), e)
            return {"ok": False, "error": str(e) or type(e).__name__}

    def _dispatch_op(self, req: dict) -> dict:
        op = req.get("op")
        if op == "hello":
            return self.api.hello()
        if op == "open":
            return self.api.open(req.get("session"), req.get("path"))
        if op == "dispatch":
            return self.api.dispatch(req.get("session"), req.get("command"))
        if op == "undo":
            return self.api.undo(req.get("session"))
        if op == "redo":
            return self.api.redo(req.get("session"))
        if op == "render":
            return self.api.render(req.get("session"), req.get("node"), req.get("dpi", 100))
        if op == "compress_options":
            return self.api.compress_options(req.get("session"), req.get("node"), req.get("dpi", 150))
        if op == "save":
            return self.api.save(req.get("session"), req.get("path"))
        return {"ok": False, "error": f"unknown op: {op!r}"}


def win32pipe_connect(handle):
    import win32pipe
    win32pipe.ConnectNamedPipe(handle, None)


def _close(handle):
    try:
        win32file.CloseHandle(handle)
    except Exception:
        pass
