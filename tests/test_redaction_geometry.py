# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Pure geometry of the pattern search (no PDF library): user space -> visible fractions."""

import pytest

from core import redaction_geometry as g

PAGE = (0.0, 0.0, 600.0, 800.0)
BOX = (60.0, 700.0, 180.0, 720.0)  # left, bottom, right, top: near the top-left of the page


def test_clip_cuts_to_the_page_and_drops_what_is_entirely_outside():
    """Audit: a hit outside the CropBox must not become a region."""
    assert g.clip((0.2, 0.2, 0.4, 0.4)) == (0.2, 0.2, 0.4, 0.4)
    assert g.clip((-0.5, 0.2, 0.3, 0.4)) == (0.0, 0.2, 0.3, 0.4)
    assert g.clip((0.9, 0.9, 1.5, 1.5)) == (0.9, 0.9, 1.0, 1.0)
    assert g.clip((1.2, 0.2, 1.5, 0.4)) is None       # right of the page
    assert g.clip((0.2, -0.9, 0.4, -0.1)) is None     # above the page
    assert g.clip((1.0, 0.2, 1.1, 0.4)) is None       # touching the edge only: no area


def approx(t, rel=1e-9):
    return pytest.approx(t, rel=rel, abs=1e-9)


def test_unrotated_origin_is_top_left():
    assert g.visible_fractions(BOX, PAGE, 0) == approx((0.1, 0.1, 0.3, 0.125))


def test_rotation_90_clockwise_moves_the_top_left_to_the_top_right():
    # the visible page is 800 wide / 600 high; what was at the top-left is now at the top-right
    x0, y0, x1, y1 = g.visible_fractions(BOX, PAGE, 90)
    assert (x0, y0, x1, y1) == approx((1 - 0.125, 0.1, 1 - 0.1, 0.3))


def test_rotation_180_and_270():
    assert g.visible_fractions(BOX, PAGE, 180) == approx((0.7, 0.875, 0.9, 0.9))
    assert g.visible_fractions(BOX, PAGE, 270) == approx((0.1, 0.7, 0.125, 0.9))


def test_rotation_by_360_is_the_same_as_0():
    assert g.visible_fractions(BOX, PAGE, 360) == g.visible_fractions(BOX, PAGE, 0)


def test_four_rotations_of_the_whole_page_cover_it():
    for rot in (0, 90, 180, 270):
        assert g.visible_fractions(PAGE, PAGE, rot) == approx((0, 0, 1, 1))


def test_crop_box_with_an_offset_origin():
    crop = (100.0, 100.0, 500.0, 700.0)  # 400 x 600, not at the origin
    box = (100.0, 100.0, 300.0, 400.0)   # its bottom-left half
    assert g.visible_fractions(box, crop, 0) == approx((0.0, 0.5, 0.5, 1.0))


def test_crop_box_and_rotation_combined():
    crop = (100.0, 100.0, 500.0, 700.0)
    box = (100.0, 100.0, 300.0, 400.0)  # bottom-left half; rotated clockwise it ends up top-left
    assert g.visible_fractions(box, crop, 90) == approx((0.0, 0.0, 0.5, 0.5))


@pytest.mark.parametrize("box", [(10, 10, 10, 20), (10, 10, 20, 10), (20, 10, 10, 20), (10, 20, 20, 10)])
def test_degenerate_boxes_are_dropped(box):
    assert g.visible_fractions(box, PAGE, 0) is None


def test_unsupported_rotation_is_dropped_not_guessed():
    assert g.visible_fractions(BOX, PAGE, 45) is None


def test_empty_page_box_is_dropped():
    assert g.visible_fractions(BOX, (0, 0, 0, 800), 0) is None


def test_line_grouping_one_rectangle_per_line():
    line1 = [(0.1 + 0.02 * i, 0.10, 0.12 + 0.02 * i, 0.12) for i in range(5)]
    line2 = [(0.1 + 0.02 * i, 0.20, 0.12 + 0.02 * i, 0.22) for i in range(3)]
    assert g.group_lines(line1 + line2) == [approx((0.1, 0.10, 0.2, 0.12)), approx((0.1, 0.20, 0.16, 0.22))]


def test_text_running_vertically_in_user_space_gets_one_rectangle_per_character():
    col = [(0.50, 0.10 + 0.03 * i, 0.52, 0.12 + 0.03 * i) for i in range(6)]
    assert g.group_lines(col) == col  # same coverage, just more rectangles


def test_wrapped_line_starts_a_new_rectangle():
    wide = [(0.1, 0.1, 0.5, 0.12), (0.1, 0.15, 0.3, 0.17)]
    assert len(g.group_lines(wide)) == 2


def test_no_boxes_no_rectangles():
    assert g.group_lines([]) == []


def test_pad_adds_a_margin_and_clamps_to_the_page():
    x0, y0, x1, y1 = g.pad((0.1, 0.1, 0.3, 0.125), 600, 800)
    assert x0 < 0.1 and y0 < 0.1 and x1 > 0.3 and y1 > 0.125
    assert g.pad((0.0, 0.0, 1.0, 1.0), 600, 800) == (0.0, 0.0, 1.0, 1.0)


def test_pad_margin_follows_the_glyph_height_not_the_text_length():
    # the same glyph height (20 pt) laid out horizontally or vertically gets the same margin in points
    horiz = g.pad((0.1, 0.1, 0.5, 0.1 + 20 / 800), 600, 800)
    vert = g.pad((0.1, 0.1, 0.1 + 20 / 600, 0.6), 600, 800)
    assert (0.1 - horiz[0]) * 600 == approx((0.1 - vert[0]) * 600)
    assert (0.1 - horiz[1]) * 800 == approx((0.1 - vert[1]) * 800)
