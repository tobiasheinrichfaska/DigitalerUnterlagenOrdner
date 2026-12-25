# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit round 54: ticks of a saved form, and pictures with one transparent colour."""

import pytest
from PIL import Image, ImageDraw

from services.render import render_pdf_to_images
from tests.helpers import pdfium_page_texts
from universal_importer.converters import html_to_pdf, standard_image


def _shown(html: str) -> str:
    return " ".join("".join(pdfium_page_texts(html_to_pdf(html, "x.html").data.getvalue())).split())


@pytest.mark.parametrize("tag, mark", [
    ('<input type="checkbox" name="a" value="1">', "[ ]"),
    ('<input type="checkbox" name="a" checked>', "[x]"),
    ('<INPUT CHECKED="checked" TYPE=checkbox />', "[x]"),
    ('<input type="checkbox" name="a" value="checked">', "[ ]"),
    ('<input type="radio" name="r" value="m">', "( )"),
    ('<input type="radio" name="r" value="w" checked>', "(x)"),
])
def test_a_form_shows_what_was_ticked(tag, mark):
    assert f"{mark} Ja" in _shown(f"<table><tr><td>{tag} Ja</td></tr></table>")


def test_other_and_hidden_fields_are_left_alone():
    shown = _shown('<p>A<input type="hidden" name="h" value="1">B <input type="checkbox" hidden checked>C '
                   '<input type="checkbox" style="display:none" checked>D</p>')
    assert "[" not in shown


@pytest.mark.parametrize("mode, clear, ink", [("RGB", (0, 0, 0), (1, 1, 1)), ("L", 0, 1), ("1", 0, 1)])
def test_a_picture_with_one_transparent_colour_gets_a_white_ground(tmp_path, mode, clear, ink):
    img = Image.new(mode, (600, 300), clear)
    ImageDraw.Draw(img).line((50, 200, 550, 100), fill=ink, width=20)
    path = tmp_path / "unterschrift.png"
    img.save(path, transparency=clear)
    page = render_pdf_to_images(standard_image(str(path)).data.getvalue(), 40)[0].convert("L")
    assert page.getpixel((page.width // 2, 5 + page.height // 3)) > 240
    if mode != "1":
        assert page.getextrema()[0] < 60  # the line itself
