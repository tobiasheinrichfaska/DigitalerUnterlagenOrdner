# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit round 44: members of an archive or mail that cannot be read."""
import io
import os
import tempfile
import zipfile
from email.message import EmailMessage

import pikepdf
import pytest

from core.api import CoreApi
from tests.helpers import create_valid_pdf
from universal_importer import converters, importer


def _locked(user="geheim"):
    out = io.BytesIO()
    with pikepdf.open(io.BytesIO(create_valid_pdf())) as pdf:
        pdf.save(out, encryption=pikepdf.Encryption(user=user, owner="chef", R=6))
    return out.getvalue()


def _zip(members):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in members.items():
            z.writestr(name, data)
    return "post.zip", buf.getvalue()


def _mail(members):
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = "a@example.com", "b@example.com", "Post"
    msg.set_content("Text")
    for name, data in members.items():
        msg.add_attachment(data, maintype="application", subtype="octet-stream", filename=name)
    return "post.eml", msg.as_bytes()


def _import(tmp_path, name, data):
    path = tmp_path / name
    path.write_bytes(data)
    api = CoreApi()
    sid = api.open()["session"]
    resp = api.import_paths(sid, [str(path)])
    assert resp["ok"], resp
    names = []

    def walk(node):
        names.append(node["name"])
        for child in node["children"]:
            walk(child)
    walk(resp["tree"])
    return api, sid, resp, names


@pytest.mark.parametrize("pack", [_zip, _mail])
def test_a_password_pdf_in_a_container_is_refused_and_does_not_block_saving(tmp_path, pack):
    api, sid, _resp, names = _import(tmp_path, *pack({"lohn.pdf": _locked(), "gut.pdf": create_valid_pdf()}))
    assert any(n.startswith("lohn.pdf") and "Datei ist passwortgeschützt" in n for n in names), names
    saved = api.save(sid, str(tmp_path / "m.belegtool"))
    assert saved["ok"], saved


def test_a_pdf_with_owner_restrictions_only_is_still_imported(tmp_path):
    api, sid, resp, names = _import(tmp_path, *_zip({"info.pdf": _locked(user="")}))
    assert "verschlüsseltes PDF" in resp["notice"]
    assert not any("nicht importierbar" in n for n in names), names
    assert api.save(sid, str(tmp_path / "m.belegtool"))["ok"]


def test_an_unreadable_picture_names_no_temp_file(tmp_path):
    _api, _sid, _resp, names = _import(tmp_path, *_zip({"bild.jpg": b"\xff\xd8\xffkaputt"}))
    assert any("bild.jpg" in n and "beschädigte oder ungültige Datei" in n for n in names), names
    assert not any("tmp" in n.lower() for n in names), names


def test_no_converter_message_carries_the_temp_file(monkeypatch):
    def fail(path):
        raise OSError(f"cannot read {path!r}")
    monkeypatch.setattr(converters, "standard_image", fail)
    monkeypatch.setattr(importer.UniversalImporter, "verify_content_matches_extension", lambda *a, **k: None)
    with pytest.raises(ValueError) as e:
        importer.UniversalImporter.convert(b"x", name="bild.jpg")
    assert os.path.basename(tempfile.gettempdir()) not in str(e.value) and "beschädigte" in str(e.value)
