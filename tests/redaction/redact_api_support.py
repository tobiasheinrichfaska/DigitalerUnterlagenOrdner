# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Documents opened through CoreApi and the two-step confirmation, shared by the API tests."""
import io

import pikepdf
from pikepdf import Dictionary, Name

from core.api import CoreApi

SECRET = "TOPSECRET-XYZ-991"
REGIONS = [[0, 0.05, 0.05, 0.95, 0.2]]


def one_page_pdf(path, extra=b""):
    pdf = pikepdf.Pdf.new()
    pdf.add_blank_page(page_size=(612, 792))
    pg = pdf.pages[0]
    font = pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))
    pg.obj.Resources = Dictionary(Font=Dictionary(F1=font))
    pg.obj.Contents = pdf.make_stream(f"BT /F1 24 Tf 72 700 Td ({SECRET}) Tj ET".encode() + extra)
    pdf.save(str(path))


def open_path(path):
    api = CoreApi()
    r = api.open(path=str(path))
    tree = r["tree"]
    nid = tree["children"][0]["id"] if tree.get("children") else tree["id"]
    return api, r["session"], nid


def redact_confirmed(api, sid, nid, regions=REGIONS, **kw):
    first = api.redact(sid, nid, regions, mode="replace", **kw)
    assert first["ok"] is False and first["code"] == "needs_confirmation" and first["confirmation"]
    return api.redact(sid, nid, regions, mode="replace", confirmation=first["confirmation"], **kw)


def blank_tall(n):
    pdf = pikepdf.Pdf.new()
    for _ in range(n):
        pdf.add_blank_page(page_size=(200, 300))
    b = io.BytesIO()
    pdf.save(b)
    return b.getvalue()


def blank_square(n):
    pdf = pikepdf.Pdf.new()
    for _ in range(n):
        pdf.add_blank_page(page_size=(200, 200))
    b = io.BytesIO()
    pdf.save(b)
    return b.getvalue()


def node_of(api, sid, nid):
    return api._sessions[sid].document.find(nid)
