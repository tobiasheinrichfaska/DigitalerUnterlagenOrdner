# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Pure validation for window-geometry persistence — so a window saved on a now-gone
monitor falls back to the default instead of opening off-screen."""
from unittest.mock import MagicMock

import pytest

from infra.window_geometry import geometry_visible, maximized_geometry, valid_geometry
from infra import window_geometry

VS = (0, 0, 1920, 1080)            # single monitor
DUAL = (0, 0, 3840, 1080)          # two 1920-wide monitors side by side
G = {"x": 100, "y": 100, "width": 1280, "height": 820}


def test_valid_geometry():
    assert valid_geometry(G)
    assert not valid_geometry({"x": 0, "y": 0, "width": 100, "height": 100})  # too small
    assert not valid_geometry({"x": 0, "y": 0, "width": 1280})                # missing height
    assert not valid_geometry(None)
    assert not valid_geometry({"x": "a", "y": 0, "width": 1280, "height": 820})


def test_visible_on_primary_screen():
    assert geometry_visible(G, VS)


def test_off_to_the_right_disconnected_monitor_is_rejected():
    # saved on a 2nd monitor (x=2000) that is no longer attached
    assert not geometry_visible({**G, "x": 2000}, VS)


def test_above_the_top_is_rejected():
    assert not geometry_visible({**G, "y": -200}, VS)


def test_partial_left_overlap_accepted_but_fully_off_rejected():
    assert geometry_visible({**G, "x": -1100}, VS)      # ~180 px of the title bar visible
    assert not geometry_visible({**G, "x": -1250}, VS)  # only ~30 px → unreachable


def test_second_monitor_geometry_accepted_on_dual_desktop():
    assert geometry_visible({**G, "x": 2100}, DUAL)


def test_no_virtual_screen_trusts_a_valid_geometry():
    assert geometry_visible({**G, "x": 5000, "y": 5000}, None)
    assert not geometry_visible({"width": 1280}, None)   # still must be valid


FULL = {"x": -8, "y": -8, "width": 1936, "height": 1048}  # maximized on a 1920 x 1080 monitor


def test_a_maximized_window_keeps_its_normal_geometry():
    assert maximized_geometry(G, FULL) == {**G, "maximized": True}
    fresh = maximized_geometry(None, FULL)
    assert fresh["maximized"] and geometry_visible(fresh, (0, 0, 1920, 1080))
    second = maximized_geometry(G, {**FULL, "x": 1912})  # now on the monitor to the right
    assert second["x"] == 1972 and second["width"] == G["width"]


def test_the_next_start_is_maximized_again(monkeypatch, tmp_path):
    import types

    import host
    monkeypatch.setattr(host, "_geom_file", lambda: str(tmp_path / "window.json"))
    monkeypatch.setattr(host, "_virtual_screen", lambda: (0, 0, 1920, 1080))
    host._save_geometry(types.SimpleNamespace(**G))
    host._save_geometry(types.SimpleNamespace(**FULL), "maximized")
    assert host._load_geometry() == {**G, "maximized": True}
    host._save_geometry(types.SimpleNamespace(**{**FULL, "x": -32000, "y": -32000}), "minimized")
    assert host._load_geometry() == {**G, "maximized": True}
    host._save_geometry(types.SimpleNamespace(**G))
    assert host._load_geometry() == G


@pytest.mark.parametrize("saved", [None, G, {**G, "maximized": True}])
def test_the_first_window_opens_as_it_was_left(monkeypatch, saved):  # audit round 77
    import host
    seen = {}

    class Window:
        uid = "w"
        events = MagicMock()

        def expose(self, *_functions):
            pass

    monkeypatch.setattr(host, "_load_geometry", lambda: saved)
    monkeypatch.setattr(host.webview, "create_window", lambda *a, **k: seen.update(k) or Window())
    host._open_window(MagicMock(), restore=True)
    want = {"width": 1280, "height": 820, **(saved or {})}
    assert {k: v for k, v in seen.items() if k in ("x", "y", "width", "height", "maximized")} == want


# --- audit R9
def test_w9_geometry_visible_scale():
    vs = (0, 0, 1920, 1080)
    g = {"x": 1000, "y": 100, "width": 1280, "height": 820}  # logical at scale 1.5 -> 1500 physical
    assert geometry_visible(g, vs, scale=1.0)
    # at 1.5 scale the window starts at x=1500 physical with width 1920: still visible
    assert geometry_visible(g, vs, scale=1.5)
    far = {**g, "x": 1400}  # 2100 physical > 1920-120 -> off-screen
    assert geometry_visible(far, vs, scale=1.0)
    assert not geometry_visible(far, vs, scale=1.5)


# --- audit s3 (SV)
def test_sv2_infinity_geometry_is_invalid_not_raising():
    g = {"x": float("inf"), "y": 0, "width": 500, "height": 500}
    assert window_geometry.valid_geometry(g) is False
    g = {"x": 0, "y": 0, "width": float("inf"), "height": 500}
    assert window_geometry.valid_geometry(g) is False
