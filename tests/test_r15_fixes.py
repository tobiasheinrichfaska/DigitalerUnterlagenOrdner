# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit r15 findings 3/4/5."""
import io
import os
import zipfile

import sys
from unittest.mock import MagicMock

import pikepdf

for _m in ("pythoncom", "win32com", "win32com.client"):
    sys.modules.setdefault(_m, MagicMock())

from core.api import CoreApi
from core.engine import is_text_only_pdf


def _enc_pdf(path):
    pdf = pikepdf.new()
    pdf.add_blank_page()
    pdf.save(path, encryption=pikepdf.Encryption(owner="o", user="", R=4))


def test_open_encrypted_pdf_notices_but_stays_bound(tmp_path):
    p = str(tmp_path / "enc.pdf")
    _enc_pdf(p)
    api = CoreApi()
    r = api.open(path=p)
    assert r["ok"] and "verschlüsselt" in (r.get("warning") or "")
    assert api._paths[r["session"]] == p and r["session"] not in api._degraded


def test_zip_member_encrypted_pdf_notices(tmp_path):
    p = str(tmp_path / "enc.pdf")
    _enc_pdf(p)
    z = str(tmp_path / "a.zip")
    with zipfile.ZipFile(z, "w") as f:
        f.write(p, "enc.pdf")
    api = CoreApi()
    sid = api.open()["session"]
    assert "verschlüsselt" in (api.import_paths(sid, [z]).get("warning") or "")


def _mk(content, ap_image=False):
    pdf = pikepdf.new()
    pdf.add_blank_page(page_size=(200, 200))
    p = pdf.pages[0]
    p.Contents = pdf.make_stream(content)
    if ap_image:
        img = pdf.make_stream(b"\x00\xff\xff\x00")
        img.Type, img.Subtype = pikepdf.Name.XObject, pikepdf.Name.Image
        img.Width = img.Height = 2
        img.ColorSpace, img.BitsPerComponent = pikepdf.Name.DeviceGray, 8
        ap = pdf.make_stream(b"q 100 0 0 100 0 0 cm /Im0 Do Q")
        ap.Type, ap.Subtype, ap.BBox = pikepdf.Name.XObject, pikepdf.Name.Form, [0, 0, 100, 100]
        ap.Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary(Im0=img))
        ann = pdf.make_indirect(pikepdf.Dictionary(
            Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Stamp, Rect=[0, 0, 100, 100],
            AP=pikepdf.Dictionary(N=ap)))
        p.Annots = pikepdf.Array([ann])
    b = io.BytesIO()
    pdf.save(b)
    return b.getvalue()


def test_text_only_detection():
    assert is_text_only_pdf(_mk(b"BT /F1 12 Tf 10 10 Td (hi) Tj ET"))
    for sep in (b"/", b" /", b"\n/", b"<<"):
        inl = b"q 100 0 0 100 0 0 cm BI" + sep + b"W 2/H 2/CS/G/BPC 8 ID \x00\xff\xff\x00\nEI Q"
        assert not is_text_only_pdf(_mk(inl)), sep
    assert not is_text_only_pdf(_mk(b"BT ET", ap_image=True))


def test_ac3_rename_survives_undo_redo(tmp_path):
    api = CoreApi()
    o = api.open()
    sid, root = o["session"], o["tree"]["id"]
    api.dispatch(sid, {"type": "AddFolder", "parent_id": root, "name": "X"})
    api.save(sid, str(tmp_path / "Steuer.belegtool"))
    r = api.undo(sid)
    assert r["tree"]["name"] == "Steuer"
    r = api.redo(sid)
    assert r["tree"]["name"] == "Steuer" and not r.get("dirty")
    r = api.undo(sid)
    assert r["tree"]["name"] == "Steuer"
