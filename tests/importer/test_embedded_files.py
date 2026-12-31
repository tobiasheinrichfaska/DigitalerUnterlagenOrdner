# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Files embedded in a PDF are not carried along, so import and open name them; our own variants are none of them."""
import io
import zipfile

import pikepdf
import pytest

from core.api import CoreApi
from pdf_support import import_files, pages_pdf, pdf_file, pdf_in_a_zip, saved_with_variants


# --- audit round 47
def _with_attachment():
    pdf = pikepdf.open(io.BytesIO(pages_pdf(1)))
    pdf.attachments["factur-x.xml"] = pikepdf.AttachedFileSpec(pdf, b"<xml/>", filename="factur-x.xml")
    out = io.BytesIO()
    pdf.save(out)
    return out.getvalue()


@pytest.mark.parametrize("pack", [pdf_file, pdf_in_a_zip])
def test_embedded_files_are_named_on_import(tmp_path, pack):
    _api, _sid, resp = import_files(pack(tmp_path, _with_attachment()))
    assert resp["ok"] and not resp.get("warning")
    assert "factur-x.xml" in (resp.get("notice") or ""), resp.get("notice")


def test_embedded_files_are_named_on_open(tmp_path):
    api = CoreApi()
    resp = api.open(None, str(pdf_file(tmp_path, _with_attachment())))
    assert "factur-x.xml" in (resp.get("notice") or "") and not resp.get("warning")


# --- audit round 50
def test_our_own_variants_are_no_embedded_files_to_warn_about(tmp_path):
    target = saved_with_variants(tmp_path)
    with zipfile.ZipFile(tmp_path / "m.zip", "w") as z:
        z.write(target, "Mappe.belegtool")
    api = CoreApi()
    resp = api.import_paths(api.open(None, None)["session"], [str(tmp_path / "m.zip")])
    assert resp["ok"] and not resp.get("notice") and not resp.get("warning"), resp
