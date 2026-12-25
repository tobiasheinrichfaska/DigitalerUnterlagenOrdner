# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""r20 security audit regressions S-1..S-6 (small synthetic inputs, monkeypatched caps)."""
import io
import json
import os
import sys
import types
import zipfile

import pikepdf
import pytest
from PIL import Image

from core.commands import CommandError, command_from_dict
from tests.helpers import create_valid_pdf
from core.model import Document, Node
from core import commands as C
from formats import pdf_storage as ps

for _m in ("pythoncom", "win32com", "win32com.client"):
    if _m not in sys.modules:
        try:
            __import__(_m)
        except ImportError:
            sys.modules[_m] = types.ModuleType(_m)
if not hasattr(sys.modules["win32com"], "client"):
    sys.modules["win32com"].client = sys.modules["win32com.client"]


def _shared_image_belegtool(tmp_path, n, img_bytes=20000, leaves=None):
    p = pikepdf.new()
    img = p.make_stream(os.urandom(img_bytes))
    img.Type = pikepdf.Name.XObject
    img.Subtype = pikepdf.Name.Image
    img.Width, img.Height = 100, img_bytes // 300
    img.ColorSpace = pikepdf.Name.DeviceRGB
    img.BitsPerComponent = 8
    for _ in range(n):
        pg = pikepdf.Dictionary(
            Type=pikepdf.Name.Page, MediaBox=[0, 0, 100, 100],
            Resources=pikepdf.Dictionary(XObject=pikepdf.Dictionary(Im=img)),
            Contents=p.make_stream(b"q 100 0 0 100 0 0 cm /Im Do Q"))
        p.pages.append(pikepdf.Page(pg))
    kids = [{"name": f"n{i}", "is_folder": False, "pdf_length": 1} for i in range(leaves or n)]
    p.docinfo["/JSONStructure"] = pikepdf.String(json.dumps(
        {"name": "root", "is_folder": True, "children": kids}))
    f = tmp_path / "x.belegtool"
    p.save(str(f))
    return str(f)


# S-1 ------------------------------------------------------------------------
def test_s1_slice_multiplication_is_capped(tmp_path, monkeypatch):
    f = _shared_image_belegtool(tmp_path, 40)
    monkeypatch.setattr(ps, "_SLICE_BYTES_FLOOR", 100_000)
    monkeypatch.setattr(ps, "_SLICE_BYTES_RATIO", 1)
    st = ps.PDFStorage(f)
    assert any("Speicherlimit" in w for w in st.load_warnings)
    assert len(st.root.children) < 40


def test_s1_legit_file_unaffected(tmp_path):
    f = _shared_image_belegtool(tmp_path, 5)
    st = ps.PDFStorage(f)
    assert st.load_warnings == []
    assert len(st.root.children) == 5


# S-4 ------------------------------------------------------------------------
def test_s4_node_count_capped(tmp_path, monkeypatch):
    f = _shared_image_belegtool(tmp_path, 30)
    monkeypatch.setattr(ps, "_MAX_NODES", 10)
    st = ps.PDFStorage(f)
    assert any("Zu viele Einträge" in w for w in st.load_warnings)
    assert len(st.root.children) == 10


# S-2 ------------------------------------------------------------------------
def test_s2_image_pixel_cap_checked_before_decode(tmp_path, monkeypatch):
    from universal_importer import converters
    f = tmp_path / "big.png"
    Image.new("RGB", (200, 100)).save(f)
    monkeypatch.setattr(converters, "MAX_IMAGE_PIXELS", 10_000)

    def boom(self, *a, **k):
        raise AssertionError("decoded")
    monkeypatch.setattr(Image.Image, "load", boom)
    with pytest.raises(ValueError, match="Bild zu groß"):
        converters.standard_image(str(f))


def test_s2_normal_image_still_imports(tmp_path):
    from universal_importer import converters
    f = tmp_path / "ok.png"
    Image.new("RGB", (200, 100)).save(f)
    assert converters.standard_image(str(f)).data.getvalue().startswith(b"%PDF")


# S-3 ------------------------------------------------------------------------
def _doc():
    leaf = Node(name="a")
    return Document(root=Node(name="root", is_folder=True, children=(leaf,))), leaf


@pytest.mark.parametrize("name", [123, None, ["x"], "x" * 5000])
def test_s3_rename_rejects_bad_names(name):
    doc, leaf = _doc()
    with pytest.raises(CommandError):
        C.apply(doc, command_from_dict({"type": "Rename", "node_id": leaf.id, "name": name}))


def test_s3_rename_ok():
    doc, leaf = _doc()
    out = C.apply(doc, command_from_dict({"type": "Rename", "node_id": leaf.id, "name": "neu"}))
    assert out.root.children[0].name == "neu"


@pytest.mark.parametrize("kind", ["AddFolder", "Group"])
@pytest.mark.parametrize("which", ["root", "leaf", 5])
def test_s3_new_id_must_be_fresh_str(kind, which):
    doc, leaf = _doc()
    nid = {"root": doc.root.id, "leaf": leaf.id, 5: 5}[which]
    d = ({"type": "AddFolder", "parent_id": doc.root.id, "name": "F", "new_id": nid} if kind == "AddFolder"
         else {"type": "GroupIntoFolder", "node_ids": [leaf.id], "parent_id": doc.root.id, "new_id": nid})
    with pytest.raises(CommandError):
        C.apply(doc, command_from_dict(d))


def test_s3_fresh_new_id_still_works():
    doc, leaf = _doc()
    out = C.apply(doc, command_from_dict(
        {"type": "AddFolder", "parent_id": doc.root.id, "name": "F", "new_id": "fresh"}))
    assert any(n.id == "fresh" for n in out.root.iter())


# S-5 ------------------------------------------------------------------------
def _zip_bomb():
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("big.pdf", b"%PDF-1.4\n" + b"\0" * (3 * 1024 * 1024))
    return b.getvalue()


def _lower_ratio_threshold(monkeypatch):
    # the guard lives in the package; the host must not carry a copy of it
    from belegtool_archives import archives as pkg
    monkeypatch.setattr(pkg, "ZIP_SUSPECT_MEMBER_BYTES", 1024 * 1024)


def _names(nodes):
    for n in nodes:
        yield n["name"], n
        yield from _names(n.get("children") or [])


def test_s5_host_carries_no_own_ratio_guard():
    from universal_importer import archives
    for name in ("_zip_ratio_guard", "ZIP_SUSPECT_MEMBER_BYTES", "ZIP_SUSPECT_RATIO"):
        assert not hasattr(archives, name), name


def test_s5_absurd_ratio_member_degraded_sibling_kept(monkeypatch):
    from universal_importer import archives
    _lower_ratio_threshold(monkeypatch)
    b = io.BytesIO(_zip_bomb())
    with zipfile.ZipFile(b, "a", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("ok.pdf", create_valid_pdf())
    nodes = dict(_names(archives.extract_zip_to_structure(b.getvalue())))
    bad = [(k, v) for k, v in nodes.items() if k.startswith("big.pdf")]
    assert len(bad) == 1 and "Kompressionsrate" in bad[0][0] and "content" not in bad[0][1]
    assert "content" in nodes["ok.pdf"]


def test_s5_nested_zip_covered(monkeypatch):
    from universal_importer import archives
    _lower_ratio_threshold(monkeypatch)
    outer = io.BytesIO()
    with zipfile.ZipFile(outer, "w", zipfile.ZIP_STORED) as zf:
        zf.writestr("in.zip", _zip_bomb())
    nodes = dict(_names(archives.extract_zip_to_structure(outer.getvalue())))
    assert "big.pdf" not in nodes
    assert any(k.startswith("big.pdf") and "Kompressionsrate" in k for k in nodes)


def test_s5_real_thresholds_come_from_the_pinned_package():
    """Unpatched: a member just above the shipped 100 MiB / ratio 200 limits is never inflated into a node."""
    from universal_importer import archives
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as zf:
        with zf.open("big.pdf", "w") as f:
            f.write(b"%PDF-1.4\n")
            for _ in range(101):
                f.write(bytes(1024 * 1024))
    nodes = dict(_names(archives.extract_zip_to_structure(b.getvalue())))
    assert [k for k in nodes] and all("content" not in v for v in nodes.values())
    assert any("Kompressionsrate" in k for k in nodes)


def test_s5_unsupported_zip_version_is_a_clean_error():
    """R5-5: a "version needed to extract" above 6.3 must not leak zipfile's raw NotImplementedError."""
    from universal_importer import archives
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as zf:
        zf.writestr("a.pdf", b"%PDF-1.4 x")
    raw = bytearray(b.getvalue())
    raw[raw.index(b"PK\x01\x02") + 6] = 255
    with pytest.raises(NotImplementedError):                                  # precondition: zipfile really raises it
        zipfile.ZipFile(io.BytesIO(bytes(raw)))
    with pytest.raises(ValueError, match="Ungültiges ZIP-Archiv"):
        archives.extract_zip_to_structure(bytes(raw))


# S-6 ------------------------------------------------------------------------
def test_s6_diag_logs_basename_not_full_path(tmp_path, monkeypatch):
    from core import api as capi
    lines = []
    monkeypatch.setattr(capi, "diag", lines.append)
    a = capi.CoreApi()
    a._datev_mode = True
    d = tmp_path / "Users_MaxMustermann" / "0a0a0a02-1111-2222-3333-444444444444"
    d.mkdir(parents=True)
    f = d / "12345"
    from reportlab.pdfgen import canvas
    b = io.BytesIO(); c = canvas.Canvas(b); c.drawString(50, 700, "x"); c.showPage(); c.save()
    f.write_bytes(b.getvalue())
    a.open(None, str(f))
    text = "\n".join(lines)
    assert "MaxMustermann" not in text and str(tmp_path) not in text
    assert "0a0a0a02-1111-2222-3333-444444444444" in text
