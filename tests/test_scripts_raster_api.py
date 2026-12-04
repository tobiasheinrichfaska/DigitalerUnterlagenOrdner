# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""The measuring/smoke scripts (CI job raster-parity) may only use names the pinned rasterizer still has."""
import ast
from pathlib import Path

from belegtool_compress import raster

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


def test_scripts_use_only_existing_raster_names():
    missing = []
    for path in SCRIPTS.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                    and node.value.id == "raster" and not hasattr(raster, node.attr)):
                missing.append(f"{path.name}:{node.lineno} raster.{node.attr}")
    assert missing == []
