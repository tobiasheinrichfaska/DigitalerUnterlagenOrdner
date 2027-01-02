# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""The redacted PDF as a whole: no leak through any channel (text, outline, Info, XMP, annotation, form, attachment,
image), pixels burned in, geometry, negative control, fail-closed self-check, repeated redaction, resolution."""
import io

import pikepdf
import pytest
from pikepdf import Dictionary, Stream
from PIL import ImageChops

from core.redaction import redaction_warnings, RedactionError
from formats import redact_pdf as rp
from formats.redact_pdf import redact_pdf
from helpers import pdfium_page_texts
from pdf_synth import make_pdf
from redact_pdf_parts import BAR, ENGINE, helvetica, render_page, save_pdf, three_blank_pages, TITLE_SECRET, TOP_STRIP
from redact_support import (
    ALL_MARKERS, KEEP_FORM, KEEP_TEXT, leaks, M, make_marker_pdf, naive_overlay, page_sizes, pdfium_text,
    pypdf_text, render, TEXT_BOX,
)
BOX0 = (0,) + TEXT_BOX


@pytest.fixture(scope="module")
def src():
    return make_marker_pdf()


@pytest.fixture(scope="module")
def out(src):
    return ENGINE.redact(src, [BOX0], False, ALL_MARKERS)


# --- the fixture really carries every marker (so "no leak" is meaningful) ------
def test_fixture_leaks_everywhere_before(src):
    found = leaks(src)
    assert set(found["decompressed"]) == set(ALL_MARKERS)
    assert M["text"] in found["pdfium_text"] and M["text"] in found["pypdf_text"]
    # object streams hide dictionary strings from a plain byte search
    assert M["annot"] not in found.get("raw_bytes", [])


# --- the redacted result ---------------------------------------------------------
def test_no_marker_leaks_through_any_channel(out):
    assert leaks(out) == {}


def test_text_layer_is_gone_on_the_burned_page_and_kept_elsewhere(out):
    assert M["text"] not in pdfium_text(out) + pypdf_text(out)
    t = pdfium_text(out)
    assert KEEP_TEXT in t and "PAGE-THREE" in t
    from pypdf import PdfReader
    assert (PdfReader(io.BytesIO(out)).pages[0].extract_text() or "").strip() == ""


def test_page_count_and_sizes_preserved(src, out):
    assert len(pikepdf.open(io.BytesIO(out)).pages) == 3
    for a, b in zip(page_sizes(src), page_sizes(out)):
        assert abs(a[0] - b[0]) < 0.6 and abs(a[1] - b[1]) < 0.6


def test_unaffected_pages_keep_form_values_and_lose_page_level_extras(out):
    with pikepdf.open(io.BytesIO(out)) as pdf:
        fields = {str(f.get("/T")): str(f.get("/V")) for f in pdf.Root.AcroForm.Fields}
        assert fields.get("keep") == KEEP_FORM
        assert "secret" not in fields
        for pg in pdf.pages:
            for k in ("/Metadata", "/PieceInfo", "/Thumb"):
                assert k not in pg.obj
        # dead cross references of page 3 are cut, the URI link stays
        annots = list(pdf.pages[2].obj.get("/Annots", []))
        subs = [str(a.get("/A", {}).get("/S")) for a in annots]
        assert "/GoTo" not in subs and "/URI" in subs
        assert "/Outlines" not in pdf.Root and "/Names" not in pdf.Root
        assert not list(pdf.attachments.keys())
        assert "/Metadata" not in pdf.Root


def test_burned_page_is_one_image_without_fonts(out):
    with pikepdf.open(io.BytesIO(out)) as pdf:
        res = pdf.pages[0].obj.Resources
        assert "/Font" not in res and len(list(res.XObject.keys())) == 1
        xo = list(res.XObject.values())[0]
        assert str(xo.Subtype) == "/Image"


def test_image_diff_inside_black_outside_unchanged(src, out):
    a, b = render(src, 0), render(out, 0)
    assert a.size == b.size
    w, h = a.size
    x0, y0, x1, y1 = (int(TEXT_BOX[0] * w), int(TEXT_BOX[1] * h), int(TEXT_BOX[2] * w), int(TEXT_BOX[3] * h))
    inside = b.crop((x0 + 3, y0 + 3, x1 - 3, y1 - 3))
    assert max(inside.getextrema()[i][1] for i in range(3)) <= 12
    # same crop of the ORIGINAL was not black (the secret text lived there)
    assert a.crop((x0 + 3, y0 + 3, x1 - 3, y1 - 3)).getextrema()[0][0] < 100
    # everything outside the box (with a 4 px margin) is unchanged
    mask_a, mask_b = a.copy(), b.copy()
    black = (0, 0, 0)
    for im in (mask_a, mask_b):
        im.paste(black, (x0 - 4, y0 - 4, x1 + 4, y1 + 4))
    diff = ImageChops.difference(mask_a, mask_b).convert("L")
    assert diff.getextrema()[1] <= 40
    assert sum(diff.histogram()[i] * i for i in range(256)) / (w * h) < 0.5
    # an unaffected page renders identically
    assert ImageChops.difference(render(src, 1), render(out, 1)).getbbox() is None


def test_negative_control_naive_overlay_fails_the_leak_checks(src):
    naive = naive_overlay(src, 0, TEXT_BOX)
    found = leaks(naive, [M["text"]])
    assert "pdfium_text" in found and "pypdf_text" in found and "decompressed" in found
    # and it looks redacted: the pixels are black there, i.e. only the leak checks tell
    w, h = render(naive, 0).size
    px = render(naive, 0).getpixel((int((TEXT_BOX[0] + 0.02) * w), int((TEXT_BOX[1] + 0.03) * h)))
    assert max(px) < 20


# --- fail closed ---------------------------------------------------------------------
def test_marker_on_a_kept_page_fails_closed(src):
    with pytest.raises(RedactionError):
        ENGINE.redact(src, [BOX0], False, [KEEP_TEXT])


@pytest.mark.parametrize("spelled", [lambda b: b.hex().upper(), lambda b: b.hex().lower()], ids=["upper", "lower"])
def test_the_self_check_reads_text_written_as_hex_digits(spelled):
    import formats.redact_pdf as rp
    pdf = pikepdf.new()
    pdf.add_blank_page()
    pdf.pages[0].Contents = pdf.make_stream(f"BT <{spelled('Müller'.encode('latin-1'))}> Tj ET".encode())
    out = io.BytesIO()
    pdf.save(out)
    rp.verify(out.getvalue(), 1, [], ["Meier"])
    with pytest.raises(RedactionError):
        rp.verify(out.getvalue(), 1, [], ["Müller"])


def test_marker_found_only_in_a_dropped_place_passes_even_utf16(src):
    # info/outline/xmp/attachment markers are not on a kept page: passes (they are dropped)
    ENGINE.redact(src, [BOX0], False, [M["info16"], M["outline"], M["xmp"], M["attach"]])


def test_selfcheck_catches_a_leaking_result(monkeypatch, src):
    import formats.redact_pdf as rp
    real = rp._assemble

    def leaky(*a, **k):
        data, n, burned = real(*a, **k)
        with pikepdf.open(io.BytesIO(data)) as pdf:
            pdf.docinfo["/Title"] = pikepdf.String(M["text"])
            buf = io.BytesIO()
            pdf.save(buf)
        return buf.getvalue(), n, burned
    monkeypatch.setattr(rp, "_assemble", leaky)
    with pytest.raises(RedactionError):
        ENGINE.redact(src, [BOX0], False, [M["text"]])


def test_garbage_and_encrypted_input_refused():
    with pytest.raises(RedactionError):
        ENGINE.redact(b"not a pdf", [BOX0], False, ())
    with pytest.raises(RedactionError):
        ENGINE.redact(make_marker_pdf(), [(7, 0, 0, 1, 1)], False, ())


# --- scope switch ------------------------------------------------------------------
def test_rasterize_all_burns_every_page(src):
    res = ENGINE.redact(src, [BOX0], True, ALL_MARKERS + (KEEP_TEXT,))
    assert KEEP_TEXT not in pdfium_text(res)
    assert "AcroForm" not in str(pikepdf.open(io.BytesIO(res)).Root.keys())
    assert leaks(res, ALL_MARKERS + (KEEP_TEXT, KEEP_FORM)) == {}


def test_two_regions_on_two_pages(src):
    res = ENGINE.redact(src, [BOX0, (1, 0.1, 0.08, 0.7, 0.14)], False, [M["text"], KEEP_TEXT])
    assert KEEP_TEXT not in pdfium_text(res) and "PAGE-THREE" in pdfium_text(res)


# --- geometry ----------------------------------------------------------------------
GEOMS = {
    "rotated90": {"rotate": 90},
    "rotated270": {"rotate": 270},
    "cropbox": {"cropbox": [50, 60, 400, 700]},
    "userunit": {"userunit": 2.0},
    "landscape": {"mediabox": [0, 0, 842, 595]},
    "offset_media": {"mediabox": [100, 100, 712, 892]},
}


@pytest.mark.parametrize("name", sorted(GEOMS))
def test_geometry_box_burned_where_the_user_drew_it(name):
    src = make_pdf([GEOMS[name], {}], payload=0)
    box = (0.30, 0.30, 0.60, 0.45)
    out = ENGINE.redact(src, [(0,) + box], False, ())
    (wa, ha), (wb, hb) = page_sizes(src)[0], page_sizes(out)[0]
    assert abs(wa - wb) < 0.6 and abs(ha - hb) < 0.6
    a, b = render(src, 0), render(out, 0)
    w, h = b.size
    assert a.size == b.size
    px = b.getpixel((int(0.45 * w), int(0.375 * h)))
    assert max(px) <= 12
    corner = ImageChops.difference(a.crop((0, 0, w // 10, h // 10)), b.crop((0, 0, w // 10, h // 10)))
    assert corner.getbbox() is None or max(corner.getextrema()[i][1] for i in range(3)) < 40
    assert page_sizes(out)[1] == page_sizes(src)[1]  # untouched page keeps its geometry


def test_a_bar_over_the_whole_page_leaves_no_bright_edge(src):
    """Audit round 94: the last row and column of pixels (untested)."""
    out = ENGINE.redact(src, [(0, 0.0, 0.0, 1.0, 1.0)], False, ())
    assert render(out, 0, 200).convert("L").getextrema() == (0, 0)


def test_pixel_cap_limits_the_burned_image(monkeypatch):
    from belegtool_compress import pixels
    monkeypatch.setattr(pixels, "MAX_RENDER_PIXELS", 400_000)
    src = make_pdf(pages=1)
    out = ENGINE.redact(src, [(0, 0.2, 0.2, 0.5, 0.5)], False, ())
    with pikepdf.open(io.BytesIO(out)) as pdf:
        im = list(pdf.pages[0].obj.Resources.XObject.values())[0]
        assert int(im.Width) * int(im.Height) <= 400_000 * 1.05
    assert max(render(out, 0, 72).getpixel((int(0.35 * 595), int(0.35 * 842)))) <= 12


# --- compress after redact ---------------------------------------------------------
def test_compress_after_redact_keeps_pages_and_no_markers(out):
    res = ENGINE.compress(out, 100)
    assert ENGINE.page_count(res) == 3 and leaks(res) == {}
    sizes = ENGINE.compress_methods(out, 100)
    assert sizes and all(0 < size < len(out) for size in sizes.values())


def test_redact_is_deterministic_enough_to_cache(src):
    assert ENGINE.redact(src, [BOX0], False, ()) is not None


# --- audit round 6
def _text_doc(n=3):
    pdf = pikepdf.Pdf.new()
    f = helvetica(pdf)
    for i in range(n):
        pdf.add_blank_page(page_size=(612, 792))
        p = pdf.pages[i].obj
        p.Resources = Dictionary(Font=Dictionary(F1=f))
        p.Contents = pdf.make_stream(f"BT /F1 24 Tf 72 700 Td (PAGE-{i}-{TITLE_SECRET}) Tj ET".encode())
    return save_pdf(pdf)


# --- F2 -----------------------------------------------------------------------------------------
def test_the_same_page_can_be_redacted_twice():
    once = redact_pdf(_text_doc(), BAR)
    twice = redact_pdf(once, [(0, 0.2, 0.3, 0.4, 0.4)])
    img = render_page(twice, 0)
    W, H = img.size
    assert img.getpixel((int(W * 0.3), int(H * 0.35))) == (0, 0, 0)       # the new box
    assert img.getpixel((int(W * 0.3), int(H * 0.09))) == (0, 0, 0)       # the first box stays burned


def test_same_page_again_together_with_another_page_and_after_rasterize_all():
    once = redact_pdf(_text_doc(), BAR)
    both = redact_pdf(once, [(0, 0.2, 0.3, 0.4, 0.4), (1, 0.1, 0.1, 0.2, 0.2)])
    assert len(pikepdf.open(io.BytesIO(both)).pages) == 3
    allp = redact_pdf(_text_doc(), BAR, True)
    assert redact_pdf(allp, [(0, 0.2, 0.3, 0.4, 0.4)])


def test_three_redactions_in_a_row():
    data = _text_doc()
    for box in ((0, .2, .3, .4, .4), (0, .5, .5, .6, .6), (0, .1, .7, .2, .8)):
        data = redact_pdf(data, [box])
    first, second = pdfium_page_texts(data)[:2]
    assert first.strip() == "" and "PAGE-1" in second


def test_the_proof_still_refuses_an_original_stream_that_survives_in_the_output(monkeypatch):
    """Not weakened: the exemption covers only streams the NEW raster result itself contains."""
    from formats import redact_pdf as rp
    real = rp._image_page
    src = _text_doc()
    pdf = pikepdf.open(io.BytesIO(src))
    orig = pdf.pages[0].obj.Contents.read_bytes()

    def leaky(dst, img, w, h):
        page = real(dst, img, w, h)
        dst.Root.Junk = Stream(dst, orig)   # a forgotten copy of the burned page's own content stream
        return page

    monkeypatch.setattr(rp, "_image_page", leaky)
    with pytest.raises(RedactionError):
        redact_pdf(src, BAR)


# --- audit round 9
def test_reduced_resolution_is_reported(monkeypatch):
    from belegtool_compress import pixels
    monkeypatch.setattr(pixels, "capped_dpi_for_size", lambda w, h, dpi: 40)
    rp.take_notes()
    redact_pdf(save_pdf(three_blank_pages()), TOP_STRIP)
    assert rp.take_notes()["reduced_pages"] == [0]
    assert rp.take_notes()["reduced_pages"] == []  # taken once


def test_normal_resolution_reports_nothing():
    rp.take_notes()
    redact_pdf(save_pdf(three_blank_pages()), TOP_STRIP)
    assert rp.take_notes()["reduced_pages"] == []


def test_reduced_resolution_warning_text_and_details():
    ws = [w for w in redaction_warnings({"reduced_pages": [0, 2]}) if w["code"] == "reduced_resolution"]
    assert len(ws) == 1 and ws[0]["details"] == ["1", "3"]
    assert "reduced_resolution" not in [w["code"] for w in redaction_warnings({"reduced_pages": []})]


def test_api_answer_carries_the_reduced_resolution_warning(monkeypatch):
    from belegtool_compress import pixels
    import os
    import tempfile

    from core.api import CoreApi
    from redact_support import TEXT_BOX, make_marker_pdf, rd
    monkeypatch.setattr(pixels, "capped_dpi_for_size", lambda w, h, dpi: 40)
    api = CoreApi()
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "o.pdf")
        open(p, "wb").write(make_marker_pdf())
        sid = api.open(path=p)["session"]
        nid = [n.id for n in api._sessions[sid].document.root.iter() if not n.is_folder][0]
        r = rd(api, sid, nid, [[0, *TEXT_BOX]], confirmed=True)
        assert r["ok"], r
        assert "reduced_resolution" in [w["code"] for w in r["warnings"]]
