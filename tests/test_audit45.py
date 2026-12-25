# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit round 45: a damaged PDF must be repaired or refused, never block the whole document."""
import io
import random
import re
import zipfile

import pytest
from reportlab.pdfgen import canvas

from core.api import CoreApi
from tests.helpers import create_valid_pdf, pdfium_page_texts


def _pdf(pages=3):
    out = io.BytesIO()
    c = canvas.Canvas(out)
    for i in range(1, pages + 1):
        c.drawString(100, 700, f"SEITE {i}")
        c.showPage()
    c.save()
    return out.getvalue()


def _no_startxref():
    data = _pdf()
    return data[:data.rindex(b"startxref")] + b"%%EOF\n"


def _no_endstream():
    return _pdf().replace(b"endstream", b"", 1)


def _file(tmp_path, data):
    path = tmp_path / "b.pdf"
    path.write_bytes(data)
    return path


def _zip(tmp_path, data):
    path = tmp_path / "b.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("b.pdf", data)
    return path


def _leaves(node):
    return [node] if not node["is_folder"] else [x for c in node["children"] for x in _leaves(c)]


def _names(node):
    return [node["name"]] + [x for c in node["children"] for x in _names(c)]


def _import(path, good=None):
    api = CoreApi()
    sid = api.open()["session"]
    return api, sid, api.import_paths(sid, [str(p) for p in (good, path) if p])


@pytest.mark.parametrize("pack", [_file, _zip])
@pytest.mark.parametrize("damage", [_no_startxref, _no_endstream])
def test_a_repairable_pdf_keeps_every_page_through_save_export_and_datev(tmp_path, pack, damage):
    good = tmp_path / "gut.pdf"
    good.write_bytes(create_valid_pdf())
    api, sid, resp = _import(pack(tmp_path, damage()), good)
    assert resp["ok"], resp
    saved = api.save(sid, str(tmp_path / "m.belegtool"))
    assert saved["ok"], saved
    exported = api.export(sid, str(tmp_path / "e.pdf"), None, {"toc": False})
    assert exported["ok"] and not exported.get("warning"), exported
    for data in ((tmp_path / "m.belegtool").read_bytes(), (tmp_path / "e.pdf").read_bytes(),
                 api._datev_effective_bytes(sid)):
        text = " ".join(pdfium_page_texts(data))
        assert re.findall(r"SEITE \d", text) == ["SEITE 1", "SEITE 2", "SEITE 3"]


def test_a_page_level_split_export_keeps_the_pages_of_a_damaged_pdf(tmp_path):
    api, sid, _resp = _import(_file(tmp_path, _no_endstream()))
    resp = api.export(sid, str(tmp_path / "e.pdf"), None, {"split_pages": 1, "split_level": "page"})
    assert resp["ok"] and not resp.get("warning"), resp
    text = " ".join(t for p in sorted(tmp_path.glob("e*.pdf")) for t in pdfium_page_texts(p.read_bytes()))
    assert {"SEITE 1", "SEITE 2", "SEITE 3"} <= set(re.findall(r"SEITE \d", text))


def test_a_member_without_pages_is_named_and_does_not_block_saving(tmp_path):
    api, sid, resp = _import(_zip(tmp_path, b"%PDF-1.4\nkaputt\n%%EOF"))
    names = _names(resp["tree"])
    assert any("nicht importierbar (Datei enthält keine lesbaren Seiten)" in n for n in names), names
    assert api.save(sid, str(tmp_path / "m.belegtool"))["ok"]


def test_a_failed_copy_leaves_nothing_behind_in_the_writer():
    from pypdf import PdfWriter
    from infra.pdf_pages import append_document
    writer = PdfWriter()
    append_document(writer, _pdf(1))
    before = len(writer._objects)
    with pytest.raises(Exception):
        append_document(writer, b"%PDF-1.4\nkaputt\n%%EOF")
    append_document(writer, _no_endstream())
    clean = PdfWriter()
    append_document(clean, _pdf(1))
    append_document(clean, _pdf(3))
    assert len(writer.pages) == 4 and before < len(writer._objects) <= len(clean._objects)


@pytest.mark.parametrize("pack", [_file, _zip])
def test_a_page_missing_in_the_source_is_announced(tmp_path, pack):
    data, n = re.subn(rb"(/Kids \[ \d+ 0 R )(\d+)( 0 R)", lambda m: m[1] + b"9" * len(m[2]) + m[3], _pdf())
    assert n == 1  # the second page is an object the file does not have
    api, sid, resp = _import(pack(tmp_path, data))
    assert "In der Datei beschädigte Seiten fehlen (Anzahl: 1)" in (resp.get("warning") or ""), resp
    assert api.save(sid, str(tmp_path / "m.belegtool"))["ok"]


@pytest.mark.parametrize("pack", [_file, _zip])
def test_whatever_is_imported_can_be_saved(tmp_path, pack):
    """Random damage: refused, or imported and then saved with every page the entry shows."""
    source = _pdf()
    problems = []
    for seed in range(150):
        rnd = random.Random(seed)
        data = bytearray(source)
        for _ in range(rnd.randint(1, 4)):
            at = rnd.randrange(len(data) - 20)
            if rnd.random() < 0.5:
                data[at:at + rnd.randint(1, 12)] = b""
            else:
                data[at] = rnd.randrange(256)
        api, sid, resp = _import(pack(tmp_path, bytes(data)))
        if not resp["ok"] or not _leaves(resp["tree"]):  # refused; in an archive as an entry without pages
            continue
        saved = api.save(sid, str(tmp_path / "m.belegtool"))
        shown = sum(n["pdf_length"] for n in _leaves(resp["tree"]))
        if not saved["ok"] or len(pdfium_page_texts((tmp_path / "m.belegtool").read_bytes())) != shown:
            problems.append((seed, shown, saved.get("error")))
    assert not problems
