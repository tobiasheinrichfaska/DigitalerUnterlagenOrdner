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
    assert r["ok"] and "verschlüsselt" in (r.get("notice") or "")
    assert api._paths[r["session"]] == p and r["session"] not in api._degraded


def test_zip_member_encrypted_pdf_notices(tmp_path):
    p = str(tmp_path / "enc.pdf")
    _enc_pdf(p)
    z = str(tmp_path / "a.zip")
    with zipfile.ZipFile(z, "w") as f:
        f.write(p, "enc.pdf")
    api = CoreApi()
    sid = api.open()["session"]
    assert "verschlüsselt" in (api.import_paths(sid, [z]).get("notice") or "")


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


# ---- r16 ----
def test_r16_encrypted_open_uses_notice_not_warning(tmp_path):
    p = str(tmp_path / "enc.pdf")
    _enc_pdf(p)
    r = CoreApi().open(path=p)
    assert "verschlüsselt" in r.get("notice", "")
    assert "warning" not in r


def test_r16_encrypted_zip_member_notice_field(tmp_path):
    p = str(tmp_path / "enc.pdf")
    _enc_pdf(p)
    z = str(tmp_path / "a.zip")
    with zipfile.ZipFile(z, "w") as f:
        f.write(p, "enc.pdf")
    api = CoreApi()
    r = api.import_paths(api.open()["session"], [z])
    assert "verschlüsselt" in r.get("notice", "") and not r.get("warning")


def test_r16_text_only_shared_stream_bomb_is_fast():
    import time
    import zlib
    raw = b"0 0 m 1 1 l S\n" * (40 * 1024 * 1024 // 14)
    pdf = pikepdf.new()
    st = pikepdf.Stream(pdf, zlib.compress(raw, 9))
    st.Filter = pikepdf.Name.FlateDecode
    st = pdf.make_indirect(st)
    for _ in range(40):
        pdf.add_blank_page()
        pdf.pages[-1].obj.Contents = st
    import io
    b = io.BytesIO()
    pdf.save(b)
    t = time.time()
    assert is_text_only_pdf(b.getvalue()) is False
    assert time.time() - t < 5


def _api_with_doc(n=(3, 5)):
    import base64
    import io
    api = CoreApi()
    r = api.open(None, None)
    sid, rid = r["session"], r["tree"]["id"]
    for k in n:
        b = io.BytesIO()
        pdf = pikepdf.new()
        for _ in range(k):
            pdf.add_blank_page()
        pdf.save(b)
        api.import_bytes(sid, f"a{k}.pdf", base64.b64encode(b.getvalue()).decode(), rid, None)
    return api, sid


def test_r16_export_malformed_options_returns_error(tmp_path):
    api, sid = _api_with_doc()
    for bad in ("str", [1], {"split_pages": "x"}, {"split_level": "zzz", "split_pages": 2}):
        r = api.export(sid, str(tmp_path / "o.pdf"), None, bad)
        assert r["ok"] is False and r.get("error"), bad


def test_r16_close_pdftool_prunes_page_counts():
    # Compare by the PDF-Tool leaf ids, not by the total: the organizer's own background
    # prefetch may legitimately add its node's count at any moment (flaky on CI otherwise).
    api, sid = _api_with_doc((3,))
    nid = api.get_state(sid)["tree"]["children"][0]["id"]
    tool_leaves = set()
    for _ in range(4):
        ps = api.open_node_in_pdftool(sid, nid)["session"]
        leaf = api._sessions[ps].document.root.children[0].id
        tool_leaves.add(leaf)
        api.page_count(ps, leaf)
        api.close_pdftool(ps)
    with api._lock:
        left = {k[0] for k in api._pcount} & tool_leaves
    assert not left, f"page counts of closed PDF-Tool leaves linger: {left}"
