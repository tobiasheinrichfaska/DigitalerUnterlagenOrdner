# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit R6: I-2 (save-as vs stale .bak/.wip), I-3 (root fields round-trip),
I-4 (unpaired surrogates in node names), P3/P4 (backup + temp sweeps), cross-platform."""
import os
import time

import pytest

from core.api import CoreApi
from core.bridge import load_belegtool, save_belegtool
from core.model import Document, Node
from infra import file_lock

_PDF = (b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
        b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 72 72]>>endobj\ntrailer<</Root 1 0 R/Size 4>>\n%%EOF\n")


def _pdf():
    from pypdf import PdfWriter
    import io
    w = PdfWriter(); w.add_blank_page(72, 72); b = io.BytesIO(); w.write(b)
    return b.getvalue()


def _doc(name="a"):
    return Document(Node(name="root", id="r", is_folder=True, children=(
        Node(name=name, id="a", pdf_length=1, original_data=_pdf()),)))


def _names(doc):
    return [c.name for c in doc.root.children]


# ---- I-2
def test_save_as_over_stale_bak_wip_keeps_the_new_content(tmp_path):
    target = str(tmp_path / "t.belegtool")
    save_belegtool(_doc("OLD"), target)
    stale = open(target, "rb").read()
    open(target + ".bak", "wb").write(stale)
    open(target + ".wip", "wb").write(b"wip")
    api = CoreApi()
    api._file_lock_enabled = True
    sid = api.open()["session"]
    from core.session import DocumentSession  # replace the doc with a NEW one
    api._sessions[sid] = DocumentSession(_doc("NEW"))
    assert api.save(sid, target)["ok"]
    assert _names(load_belegtool(target)) == ["NEW"]
    assert not os.path.exists(target + ".bak") and not os.path.exists(target + ".wip")


# ---- I-3
def test_root_status_tags_period_roundtrip(tmp_path):
    root = Node(name="root", id="r", is_folder=True, status="erfasst", tags=("x", "y"),
                vz_start=2023, vz_end=2024,
                children=(Node(name="a", id="a", pdf_length=1, original_data=_pdf()),))
    p = str(tmp_path / "d.belegtool")
    save_belegtool(Document(root), p)
    r = load_belegtool(p).root
    assert (r.status, tuple(r.tags), r.vz_start, r.vz_end) == ("erfasst", ("x", "y"), 2023, 2024)


# ---- I-4
@pytest.mark.parametrize("bad", ["a\ud800b", "\udfff", "x\udc80"])
def test_unpaired_surrogate_name_never_blocks_save(tmp_path, bad):
    n = Node(name=bad, id="a", pdf_length=1, original_data=_pdf())
    assert "\ud800" not in n.name and "\udfff" not in n.name and "\udc80" not in n.name
    p = str(tmp_path / "d.belegtool")
    save_belegtool(Document(Node(name="root", id="r", is_folder=True, children=(n,))), p)
    assert load_belegtool(p).root.children[0].name == n.name


def test_surrogate_name_in_stored_json_is_normalised_on_load():
    from formats.pdf_storage import PDFStorage
    node = PDFStorage()._parse_node({"name": "q\ud800", "is_folder": True}, None, [0], 0)
    assert node.name == "q\ufffd"


def test_rename_to_surrogate_is_normalised():
    from core.commands import apply, Rename
    d = apply(_doc(), Rename("a", "n\ud800"))
    assert d.find("a").name == "n�"


# ---- P3: DATEV backups live in LOCALAPPDATA, old ones are swept (also the legacy roaming dir)
def test_datev_backup_dir_is_local_not_roaming(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "roam"))
    d = CoreApi._datev_backup_dir()
    assert d.startswith(str(tmp_path / "local")) and "datev_backups" in d


def _aged(path, days, now):
    path.write_bytes(b"x")
    t = now - days * 86400
    os.utime(path, (t, t))


def test_sweep_old_datev_backups(tmp_path):
    from core.api import sweep_old_datev_backups
    now = time.time()
    d1, d2 = tmp_path / "local", tmp_path / "roam"
    d1.mkdir(); d2.mkdir()
    _aged(d1 / "datev_backup_a_1.pdf", 31, now)
    _aged(d1 / "datev_backup_b_2.pdf", 1, now)
    _aged(d1 / "notes.txt", 90, now)
    _aged(d2 / "datev_backup_c_3.pdf", 40, now)
    removed = sweep_old_datev_backups([str(d1), str(d2)], now=now)
    assert sorted(os.path.basename(r) for r in removed) == ["datev_backup_a_1.pdf", "datev_backup_c_3.pdf"]
    assert (d1 / "datev_backup_b_2.pdf").exists() and (d1 / "notes.txt").exists()


# ---- P4: crash sweep for our other temp prefixes
def test_sweep_stale_temp_only_own_prefixes_and_old(tmp_path):
    from core.api import sweep_stale_view_dirs
    now = time.time()
    for name, age in [("beleg_import_old", 3), ("beleg_import_new", 0), ("beleg_datev_export_old", 3),
                      ("belegtool_office_old", 3), ("datevprobe_out_old", 3), ("beleg_view_old", 3),
                      ("fremd_old", 3)]:
        d = tmp_path / name
        d.mkdir()
        t = now - age * 86400
        os.utime(d, (t, t))
    sweep_stale_view_dirs(root=str(tmp_path), now=now)
    left = sorted(p.name for p in tmp_path.iterdir())
    assert left == ["beleg_import_new", "fremd_old"]
