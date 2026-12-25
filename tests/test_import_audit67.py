# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit round 67: photos taken upright, very large folders, plain text broken inside words."""
import io

import pikepdf
import pytest
from PIL import Image

from core.api import CoreApi
from formats import pdf_storage
from services.render import render_pdf_to_images
from universal_importer.converters import standard_image, txt_to_pdf

_COLOURS = {(0, 0): (220, 0, 0), (1, 0): (0, 180, 0), (0, 1): (0, 0, 220), (1, 1): (230, 200, 0)}
# where a camera's orientation tag puts the raw quarter (column, row)
_SHOWN = {1: lambda c, r: (c, r), 2: lambda c, r: (1 - c, r), 3: lambda c, r: (1 - c, 1 - r),
          4: lambda c, r: (c, 1 - r), 5: lambda c, r: (r, c), 6: lambda c, r: (1 - r, c),
          7: lambda c, r: (1 - r, 1 - c), 8: lambda c, r: (r, 1 - c)}


def _quarters():
    image = Image.new("RGB", (640, 320))
    for (col, row), colour in _COLOURS.items():
        image.paste(colour, (col * 320, row * 160, col * 320 + 320, row * 160 + 160))
    return image


def _picture(pdf: bytes):
    with pikepdf.open(io.BytesIO(pdf)) as doc:
        stream = next(iter(doc.pages[0].Resources.XObject.values()))
        return str(stream.Filter), stream.read_raw_bytes()


@pytest.mark.parametrize("orientation", range(1, 9))
def test_a_photo_keeps_its_jpeg_data_and_stands_as_the_camera_says(tmp_path, orientation):
    exif = Image.Exif()
    exif[0x0112] = orientation
    path = tmp_path / "foto.jpg"
    _quarters().save(path, quality=90, exif=exif)
    pdf = standard_image(str(path)).data.getvalue()
    assert _picture(pdf) == ("/DCTDecode", path.read_bytes())
    page = render_pdf_to_images(pdf, 72)[0].convert("RGB")
    turned = orientation >= 5
    assert (page.width < page.height) == turned
    wide, high = (page.width, page.width * 2) if turned else (page.width, page.width / 2)
    if high > page.height:
        wide, high = page.height * wide / high, page.height
    left, top = (page.width - wide) / 2, (page.height - high) / 2
    for quarter, colour in _COLOURS.items():
        col, row = _SHOWN[orientation](*quarter)
        seen = page.getpixel((int(left + wide * (0.25 + col / 2)), int(top + high * (0.25 + row / 2))))
        assert max(abs(a - b) for a, b in zip(seen, colour)) < 25, (quarter, seen)


def test_a_photo_with_a_second_picture_inside_keeps_the_first_as_it_is(tmp_path):
    """Phones write such files (MPO) under the name .jpg."""
    path = tmp_path / "foto.jpg"
    _quarters().save(path, format="MPO", save_all=True, append_images=[Image.new("RGB", (640, 320))], quality=90)
    with Image.open(path) as check:
        assert check.format == "MPO"
    kind, raw = _picture(standard_image(str(path)).data.getvalue())
    assert kind == "/DCTDecode" and path.read_bytes().startswith(raw) and len(raw) < path.stat().st_size
    with Image.open(io.BytesIO(raw)) as first:
        assert first.convert("RGB").getpixel((100, 50))[0] > 200


def test_such_a_photo_with_a_comment_added_later_keeps_its_lower_edge(tmp_path):
    """Audit round 68: a tool that writes metadata leaves the size named in the file as it was."""
    path = tmp_path / "foto.jpg"
    _quarters().save(path, format="MPO", save_all=True, append_images=[Image.new("RGB", (640, 320))], quality=90)
    data = path.read_bytes()
    note = b"\xff\xfe" + (6002).to_bytes(2, "big") + b"x" * 6000
    path.write_bytes(data[:2] + note + data[2:])
    with Image.open(path) as check:
        assert check.format == "MPO"
    _kind, raw = _picture(standard_image(str(path)).data.getvalue())
    with Image.open(io.BytesIO(raw)) as first:
        first.load()  # raises when cut off
        assert max(abs(a - b) for a, b in zip(first.convert("RGB").getpixel((500, 310)), _COLOURS[1, 1])) < 25


def test_a_document_larger_than_the_limit_of_shared_data_opens_completely(tmp_path, monkeypatch):
    """The limit is there against small files that unfold; everything a save writes must open again."""
    files = []
    for i in range(6):
        path = tmp_path / f"foto{i}.png"
        Image.effect_noise((120, 120), 80 + i).save(path)
        files.append(str(path))
    api = CoreApi()
    sid = api.open(None, None)["session"]
    api.import_paths(sid, files)
    saved = str(tmp_path / "gross.belegtool")
    assert api.save(sid, saved)["ok"]
    monkeypatch.setattr(pdf_storage, "_SLICE_BYTES_FLOOR", 20_000)
    monkeypatch.setattr(pdf_storage, "_SLICE_BYTES_CEILING", 40_000)
    again = CoreApi()
    answer = again.open(None, saved)
    assert not answer.get("warning")
    assert sum(not n.is_folder for n in again._sessions[answer["session"]].document.root.iter()) == 6


def _lines(text):
    import pypdf
    return pypdf.PdfReader(txt_to_pdf(text).data).pages[0].extract_text().splitlines()


def test_plain_text_is_broken_between_words():
    text = "Sehr geehrte Damen und Herren, nach unserer Berechnung sind 12.345,67 Euro offen. " * 6
    lines = _lines(text)
    assert len(lines) > 3
    assert " ".join(line.strip() for line in lines) == text.strip()


def test_a_word_longer_than_the_line_is_still_broken_and_an_indent_stays():
    lines = _lines("Link: " + "x" * 400 + " Ende\n    " + "y" * 200)
    assert "".join(lines).count("x") == 400 and "".join(lines).count("y") == 200
    assert any("Ende" in line for line in lines) and all(line.strip() for line in lines)
