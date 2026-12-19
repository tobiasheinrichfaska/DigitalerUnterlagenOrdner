# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Pure geometry of the pattern search: PDF user-space boxes -> fractions (0..1, origin top-left)
of the VISIBLE page (rotation + CropBox applied), grouping of character boxes into line
rectangles, and padding. No PDF library, no I/O."""

from __future__ import annotations

from typing import Iterable, List, Optional, Tuple

Box = Tuple[float, float, float, float]  # x0, y0, x1, y1

PAD_MIN_PT = 1.5
PAD_REL = 0.10  # of the glyph height


def visible_fractions(box: Tuple[float, float, float, float], bbox: Tuple[float, float, float, float],
                      rotation: int) -> Optional[Box]:
    """``box`` = (left, bottom, right, top) in PDF user space; ``bbox`` = the visible (crop) box in the same
    space; ``rotation`` = the page's /Rotate (0/90/180/270, clockwise). Returns fractions of the page AS
    DISPLAYED, origin top-left, or ``None`` for a degenerate box."""
    l, b, r, t = box
    bl, bb, br, bt = bbox
    w, h = br - bl, bt - bb
    if w <= 0 or h <= 0 or r <= l or t <= b:
        return None
    # unrotated, origin top-left
    ax0, ax1 = (l - bl) / w, (r - bl) / w
    ay0, ay1 = 1 - (t - bb) / h, 1 - (b - bb) / h
    rot = rotation % 360
    if rot == 0:
        x0, y0, x1, y1 = ax0, ay0, ax1, ay1
    elif rot == 90:    # clockwise: (a, b) -> (1 - b, a)
        x0, x1, y0, y1 = 1 - ay1, 1 - ay0, ax0, ax1
    elif rot == 180:
        x0, x1, y0, y1 = 1 - ax1, 1 - ax0, 1 - ay1, 1 - ay0
    elif rot == 270:   # (a, b) -> (b, 1 - a)
        x0, x1, y0, y1 = ay0, ay1, 1 - ax1, 1 - ax0
    else:
        return None
    return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))


def clip(rect: Box) -> Optional[Box]:
    """Cut ``rect`` (fractions) to the page 0..1; ``None`` if nothing of it is on the page."""
    x0, y0, x1, y1 = max(0.0, rect[0]), max(0.0, rect[1]), min(1.0, rect[2]), min(1.0, rect[3])
    return (x0, y0, x1, y1) if x1 > x0 and y1 > y0 else None


def _overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    return min(a1, b1) - max(a0, b0)


def group_lines(boxes: Iterable[Box]) -> List[Box]:
    """Merge consecutive character boxes into one rectangle per text line. Works in PDF USER space (before
    rotation is applied), where ordinary text always runs horizontally, whatever /Rotate says: a new rectangle
    starts when the next box shares less than half of its height with the running one. Text that runs
    vertically in user space therefore yields one rectangle per character - more rectangles, same coverage."""
    groups: List[List[float]] = []
    for x0, y0, x1, y1 in boxes:
        if groups:
            g = groups[-1]
            if _overlap(g[1], g[3], y0, y1) >= 0.5 * min(g[3] - g[1], y1 - y0):
                g[0], g[1], g[2], g[3] = min(g[0], x0), min(g[1], y0), max(g[2], x1), max(g[3], y1)
                continue
        groups.append([x0, y0, x1, y1])
    return [tuple(g) for g in groups]


def pad(rect: Box, page_w_pt: float, page_h_pt: float) -> Box:
    """A little margin (in points, converted to fractions) so the bar covers the glyph edges, clamped to the page."""
    x0, y0, x1, y1 = rect
    thickness = min((x1 - x0) * page_w_pt, (y1 - y0) * page_h_pt)  # the glyph height, whatever the text direction
    margin = max(PAD_MIN_PT, PAD_REL * thickness)
    px, py = margin / page_w_pt, margin / page_h_pt
    return (max(0.0, x0 - px), max(0.0, y0 - py), min(1.0, x1 + px), min(1.0, y1 + py))
