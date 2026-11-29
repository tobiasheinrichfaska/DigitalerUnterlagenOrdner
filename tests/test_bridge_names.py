# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Every method name the SPA calls over the pywebview bridge must exist on ``host.HostApi``.

The frontend tests mock ``window.pywebview.api`` with a Proxy that answers ANY name, so a
typo or a renamed backend method would stay green there and only fail at runtime. This
test closes that gap by comparing the names used in ``webui/src/lib/core.js`` and the
PDF-Tool (``webui/src/pdftool/``) against the public methods of ``HostApi``.
"""
import re
from pathlib import Path

import pytest

pytest.importorskip("webview", reason="host.py needs pywebview (Windows host dependency)")
import host  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "webui" / "src"


def _host_methods():
    return {n for n in dir(host.HostApi) if not n.startswith("_") and callable(getattr(host.HostApi, n))}


def _core_js_names():
    text = (SRC / "lib" / "core.js").read_text(encoding="utf-8")
    return set(re.findall(r"""\bcall\(\s*['"]([a-z_0-9]+)['"]""", text))


def _pdftool_names():
    names = set()
    for p in (SRC / "pdftool").glob("*.js"):
        if p.name.endswith(".test.js"):
            continue
        text = p.read_text(encoding="utf-8")
        names |= set(re.findall(r"\b(?:bridge|api)\.([a-z_][a-z_0-9]*)\s*\(", text))
        names |= set(re.findall(r"\bbridge\.([a-z_][a-z_0-9]*)\b", text))
        # string list of required bridge methods (BRIDGE_METHODS = ['config', ...])
        for m in re.finditer(r"BRIDGE_METHODS\s*=\s*\[([^\]]*)\]", text):
            names |= set(re.findall(r"['\"]([a-z_][a-z_0-9]*)['\"]", m.group(1)))
    return names


def test_extraction_finds_names():
    # guard against the regexes silently matching nothing (a vacuous pass)
    assert len(_core_js_names()) > 20
    assert {"save_pdf_bytes", "datev_status", "config", "get_pdf_bytes", "open"} <= _pdftool_names()


def test_core_js_calls_exist_on_hostapi():
    missing = sorted(_core_js_names() - _host_methods())
    assert not missing, f"core.js calls bridge methods HostApi does not have: {missing}"


def test_pdftool_bridge_calls_exist_on_hostapi():
    missing = sorted(_pdftool_names() - _host_methods())
    assert not missing, f"pdftool calls bridge methods HostApi does not have: {missing}"
