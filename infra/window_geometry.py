# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Pure helpers for persisting the main window's geometry (remember size / position /
monitor across launches). The file I/O and the OS virtual-screen query live in
``host.py``; this module holds the validation that a saved geometry is still usable —
so a window saved on a now-disconnected monitor falls back to the default instead of
opening off-screen.
"""

_MIN_W, _MIN_H = 400, 300
_MAX_W, _MAX_H = 20000, 20000


def valid_geometry(g) -> bool:
    """True if ``g`` is a dict with sane integer ``x``/``y``/``width``/``height``."""
    if not isinstance(g, dict):
        return False
    try:
        w, h = int(g["width"]), int(g["height"])
        int(g["x"])
        int(g["y"])
    except (KeyError, TypeError, ValueError, OverflowError):
        return False
    return _MIN_W <= w <= _MAX_W and _MIN_H <= h <= _MAX_H


def geometry_visible(g, virtual_screen, margin: int = 120, top_bar: int = 40,
                     scale: float = 1.0) -> bool:
    """True if a usable slice of the window's title bar lands inside the virtual desktop.

    ``virtual_screen`` is ``(x, y, w, h)`` spanning all monitors, or ``None`` when it
    can't be queried (then a valid geometry is trusted). ``margin`` px of the title bar
    must be horizontally on-screen and its top within the desktop — this rejects a
    geometry whose monitor is gone (the saved x/y would be off the current desktop).
    """
    if not valid_geometry(g):
        return False
    if virtual_screen is None:
        return True
    vx, vy, vw, vh = virtual_screen
    try:
        sc = float(scale)
    except (TypeError, ValueError):
        sc = 1.0
    if not sc > 0:
        sc = 1.0
    # R9-W9: ``scale`` converts saved (logical/DIP) coords to the physical pixels of
    # ``virtual_screen``; default 1.0 = unchanged behaviour.
    x, y, w = int(int(g["x"]) * sc), int(int(g["y"]) * sc), int(int(g["width"]) * sc)
    horizontal = (x + w) >= (vx + margin) and x <= (vx + vw - margin)
    vertical = vy <= y <= (vy + vh - top_bar)
    return horizontal and vertical


def maximized_geometry(last, screen) -> dict:
    """What to save for a maximized window that fills ``screen`` (a geometry a few pixels larger than
    its monitor): the ``last`` normal geometry to go back to, moved to this monitor if it was on another one."""
    g = dict(last) if valid_geometry(last) else {"width": 1280, "height": 820}
    x, y = g.get("x"), g.get("y")
    if x is None or not (screen["x"] <= x < screen["x"] + screen["width"]
                         and screen["y"] <= y < screen["y"] + screen["height"]):
        g.update(x=screen["x"] + 60, y=screen["y"] + 60)
    return {**g, "maximized": True}
