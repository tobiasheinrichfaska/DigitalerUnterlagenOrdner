# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Source-level guard: the research probe must not crash at startup on a broken datev.config.json
(tkinter/GUI is not importable headless, so the file is inspected as text/AST)."""
import ast
import pathlib

SRC = pathlib.Path(__file__).resolve().parent.parent / "tools" / "datev_probe" / "probe_gui.py"


def _calls_outside_try(tree, name):
    bad = []

    def visit(node, in_try):
        if isinstance(node, ast.Call):
            f = node.func
            n = f.id if isinstance(f, ast.Name) else getattr(f, "attr", None)
            if n == name and not in_try:
                bad.append(node.lineno)
        for field, child in ast.iter_fields(node):
            kids = child if isinstance(child, list) else [child]
            for k in kids:
                if isinstance(k, ast.AST):
                    # only the try BODY is protected, not handlers/finalbody
                    protected = in_try or (isinstance(node, ast.Try) and field == "body")
                    visit(k, protected)
    visit(tree, False)
    return bad


def test_probe_config_calls_are_guarded():
    tree = ast.parse(SRC.read_text(encoding="utf-8"))
    for name in ("load_config", "dms_base_url", "self_signed_allowed", "resolve_auth_mode"):
        assert _calls_outside_try(tree, name) == [], f"{name} called outside try/except"


def test_probe_make_client_is_guarded():
    """A bad base URL typed into the GUI must be reported, not raised into the Tk callback
    (round-15 F3: connect() called _make_client() outside any try)."""
    tree = ast.parse(SRC.read_text(encoding="utf-8"))
    assert _calls_outside_try(tree, "_make_client") == []


def test_probe_shows_config_error():
    text = SRC.read_text(encoding="utf-8")
    assert "showerror" in text and "_cfg_error" in text
