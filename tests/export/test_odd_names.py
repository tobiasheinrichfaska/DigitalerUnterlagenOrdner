# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Names of pictures, fonts and layers that are no UTF-8 or hold a lone "#" (audit round 86): the
contents of a page name them byte for byte, so whoever writes the list of names must not respell it."""

import numpy as np
import pytest

from core.api import CoreApi
from services.render import render_pdf_to_images
from tests.pdf_support import current_document, import_files, pdf_file

NAMES = [b"/Bild", b"/B#E4r", b"/B\xe4r", b"/B#C3#A4r", b"/\x83X\x83L", b"/A#20B", b"/A#23B", b"/Bild#1", b"/A#ZZ"]


def _stream(entries, content):
    return b"<<%s/Length %d>>stream\n%s\nendstream" % (entries, len(content), content)


def _pdf(kind, name):
    """Two pages sharing one list with one entry ``name``. pikepdf would respell it: written by hand."""
    thing = {
        b"XObject": _stream(b"/Subtype/Image/Width 1/Height 1/BitsPerComponent 8/ColorSpace/DeviceGray", b"\0"),
        b"Font": b"<</Type/Font/Subtype/Type1/BaseFont/ZapfDingbats>>",
        b"ExtGState": b"<</ca 0>>", b"Properties": b"<</Type/OCG/Name(Entwurf)>>"}[kind]
    use = {b"XObject": b"q 99 0 0 99 50 20 cm %s Do Q", b"Font": b"BT %s 90 Tf 50 50 Td (nn) Tj ET",
           b"ExtGState": b"%s gs 0 0 150 150 re f", b"Properties": b"/OC %s BDC 0 0 150 150 re f EMC"}[kind] % name
    objects = [
        b"<</Type/Catalog/Pages 2 0 R%s>>" % (b"/OCProperties<</OCGs[6 0 R]/D<</OFF[6 0 R]>>>>" if kind == b"Properties" else b""),
        b"<</Type/Pages/Kids[3 0 R 4 0 R]/Count 2/MediaBox[0 0 200 200]/Resources<</%s<<%s 6 0 R>>>>>>" % (kind, name),
        b"<</Type/Page/Parent 2 0 R/Contents 5 0 R>>", b"<</Type/Page/Parent 2 0 R/Contents 5 0 R>>",
        _stream(b"", b"q " + use + b" Q 180 180 9 9 re f"), thing]
    out, places = b"%PDF-1.5\n", []
    for number, body in enumerate(objects, 1):
        places.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    table = b"".join(b"%010d 00000 n \n" % place for place in places)
    return out + b"xref\n0 7\n0000000000 65535 f \n%strailer<</Size 7/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % (table, len(out))


def _pages(data):
    return [np.asarray(image.convert("L")).tobytes() for image in render_pdf_to_images(data, 36)]


def _leaves(api, sid):
    return [n.current_data or n.original_data for n in current_document(api, sid).root.iter() if not n.is_folder]


@pytest.mark.parametrize("kind", [b"XObject", b"Font", b"ExtGState", b"Properties"])
@pytest.mark.parametrize("name", NAMES)
def test_nothing_appears_or_vanishes(tmp_path, kind, name):
    data = _pdf(kind, name)
    look = _pages(data)
    assert look[0] == look[1] and look == _pages(_pdf(kind, b"/Plain"))  # the viewer finds it under this name
    api, sid = import_files(pdf_file(tmp_path, data))[:2]
    assert _pages(_leaves(api, sid)[0]) == look

    target = str(tmp_path / "x.belegtool")
    assert api.save(sid, target)["ok"]
    other = CoreApi()
    assert _pages(_leaves(other, other.open(path=target)["session"])[0]) == look
    assert api.export(sid, str(tmp_path / "x.pdf"), None, {"toc": False, "index": False, "bookmarks": False})["ok"]
    assert _pages((tmp_path / "x.pdf").read_bytes()) == look

    leaf = next(n.id for n in current_document(api, sid).root.iter() if not n.is_folder)
    spot = [{"page": 0, "x0": 0, "y0": 0, "x1": 0.1, "y1": 0.1}]
    token = api.redact(sid, leaf, spot)["confirmation"]
    assert api.redact(sid, leaf, spot, confirmation=token)["ok"]
    assert _pages(_leaves(api, sid)[0])[1] == look[1]  # the page without a bar
    assert api.dispatch(sid, {"type": "Split", "node_id": leaf})["ok"]
    parts = _leaves(api, sid)
    assert len(parts) == 2 and _pages(parts[1]) == look[1:]
