# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Guards for the TEST-ONLY HTTP shim (tests/e2e_host): never shipped, never reachable
from the product, locked down while it runs."""
import ast
import http.client
import json
import os
import re
import subprocess
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SERVER = ROOT / "tests" / "e2e_host" / "server.py"
PRODUCT = ("core", "services", "formats", "infra", "universal_importer", "webui/src")


def _product_files():
    for folder in PRODUCT:
        for suffix in ("*.py", "*.js", "*.jsx"):
            yield from (ROOT / folder).rglob(suffix)
    yield ROOT / "host.py"
    yield ROOT / "version_info.py"


def test_shim_listen_backlog_survives_a_stalled_accept_loop():
    # Regression: the default backlog of 5 overflowed while a CPU-bound call held the GIL, and
    # Windows then refused new connections (ECONNREFUSED in the Playwright fixture, flaky CI).
    # Audit round 19: the class alone is not enough - the server must also be BUILT from it.
    tree = ast.parse(SERVER.read_text(encoding="utf-8"))
    (cls,) = [n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "_Server"]
    sizes = [n.value.value for n in cls.body if isinstance(n, ast.Assign)
             and any(getattr(t, "id", None) == "request_queue_size" for t in n.targets)]
    assert sizes and sizes[0] >= 128
    built = [getattr(n.func, "id", getattr(n.func, "attr", None)) for n in ast.walk(tree) if isinstance(n, ast.Call)]
    assert "_Server" in built
    assert not {"HTTPServer", "ThreadingHTTPServer"} & set(built)  # a server with the default backlog of 5


def test_product_code_never_references_the_shim():
    hits = [str(p) for p in _product_files() if "e2e_host" in p.read_text(encoding="utf-8", errors="replace")]
    assert hits == []


def test_build_and_packaging_never_include_the_shim():
    files = [ROOT / "belegtool.spec", ROOT / "build.ps1", *(ROOT / "packaging").glob("*.ps1")]
    for path in files:
        text = path.read_text(encoding="utf-8", errors="replace")
        assert "e2e_host" not in text, path
        # no quoted path into tests/ (comments may name a test file)
        assert not re.search(r"""['"]\.?[/\\]*tests(?:[/\\]|['"])""", text), path


@pytest.fixture
def shim():
    proc = subprocess.Popen(
        [sys.executable, "-X", "utf8", str(SERVER)], cwd=ROOT, env=os.environ.copy(),
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8")
    try:
        info = json.loads(proc.stdout.readline())
        yield proc, info
    finally:
        if proc.poll() is None:
            proc.stdin.close()
            try:
                proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                proc.kill()


def _post(info, path, body, token=None, host=None):
    conn = http.client.HTTPConnection("127.0.0.1", info["port"], timeout=30)
    try:
        headers = {"Content-Type": "application/json", "Host": host or f"127.0.0.1:{info['port']}"}
        if token is not None:
            headers["X-Beleg-Token"] = token
        conn.request("POST", path, json.dumps(body), headers)
        response = conn.getresponse()
        return response.status, response.read()
    finally:
        conn.close()


def test_a_refusal_reads_the_request_first(shim):
    """Closing with unread data resets the connection: on Windows the 403 was then sometimes lost (flaky CI)."""
    _proc, info = shim
    big = {"uid": "w1", "args": ["x" * 8_000_000]}
    for given in ({}, {"token": "wrong"}, {"token": info["token"], "host": "evil.example"}):
        assert _post(info, "/api/config", big, **given)[0] == 403


def test_shim_is_local_token_guarded_and_has_no_datev(shim):
    proc, info = shim
    work = Path(info["work"])
    assert info["host"] == "127.0.0.1"
    assert len(info["token"]) >= 32
    config = {"uid": "w1", "args": []}
    assert _post(info, "/api/config", config)[0] == 403
    assert _post(info, "/api/config", config, token="wrong")[0] == 403
    assert _post(info, "/api/config", config, token=info["token"], host="evil.example")[0] == 403
    assert _post(info, "/api/config", config, token=info["token"])[0] == 200
    for method in ("set_datev_mode", "save_to_datev", "datev_clients", "datev_file", "datev_export"):
        assert _post(info, f"/api/{method}", config, token=info["token"])[0] == 403, method
    assert work.is_dir()
    proc.stdin.close()
    proc.wait(timeout=30)
    assert not work.exists(), "the temp work directory is removed"


def test_a_window_is_listed_only_with_its_functions():
    # PR 163: the fixture opened a window between create_window and expose, i.e. without any function.
    sys.path.insert(0, str(SERVER.parent))
    try:
        import server
    finally:
        sys.path.remove(str(SERVER.parent))
    shim = server.Shim.__new__(server.Shim)
    shim.host = types.SimpleNamespace(_WINDOW_APIS={})
    shim.desktop = types.SimpleNamespace(windows=[server.FakeWindow(None, "w1", "pdf-tool.html")])
    assert shim.windows() == []
    shim.desktop.windows[0].expose(len)
    assert [w["methods"] for w in shim.windows()] == [["len"]]
