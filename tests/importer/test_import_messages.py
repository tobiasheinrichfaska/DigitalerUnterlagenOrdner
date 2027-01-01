# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Reasons shown for a file that could not be imported: right cause, no temp file names, no false password hint."""
import os
import tempfile

import pytest

from core.api import _friendly_import_error
from pdf_support import import_bytes, zip_bytes
from universal_importer import converters, importer


# --- mutation audit x3
class com_error(Exception):  # noqa: N801 - name is matched by type(exc).__name__
    pass


# MU-10  core/api.py:80-90  every branch of the per-file import-error mapping
@pytest.mark.parametrize("path,exc,expected", [
    ("C:/x/a.docx", com_error("boom"),
     "a.docx: Office-Programm zum Konvertieren nicht verfügbar (Word/Excel/PowerPoint erforderlich)"),
    ("a.docx", Exception("Class not registered"),
     "a.docx: Office-Programm zum Konvertieren nicht verfügbar (Word/Excel/PowerPoint erforderlich)"),
    ("a.xyz", Exception("Dateityp nicht unterstützt"), "a.xyz: Dateityp .xyz wird nicht unterstützt"),
    ("a", Exception("unsupported"), "a: Dateityp ? wird nicht unterstützt"),
    ("a.docx", Exception("Dokument verweist auf eine externe Vorlage/Quelle"),
     "a.docx: Dokument verweist auf eine externe Vorlage/Quelle und wird aus Sicherheitsgründen nicht importiert"),
    ("a.pdf", Exception("file is Encrypted"), "a.pdf: Datei ist passwortgeschützt"),
    ("a.pdf", Exception("Passwort falsch"), "a.pdf: Datei ist passwortgeschützt"),
    ("e", Exception("file is encrypted"), "e: Datei ist passwortgeschützt"),
    ("a.pdf", Exception("keine lesbaren Seiten"), "a.pdf: Datei enthält keine lesbaren Seiten"),
    # PR #81 audit 3: Excel's refusal of the dummy password is a com_error naming the password
    ("a.xls", com_error(-2147352567, "Ausnahmefehler", (0, "Microsoft Excel",
                                                         "Das eingegebene Kennwort ist ungültig.", None, 0, 0), None),
     "a.xls: Datei ist passwortgeschützt"),
    ("a.xlsx", com_error("The password you supplied is not correct."), "a.xlsx: Datei ist passwortgeschützt"),
    ("a.docx", ValueError("ist kennwortgeschützt – bitte ohne Kennwort speichern und erneut importieren"),
     "a.docx: ist kennwortgeschützt – bitte ohne Kennwort speichern und erneut importieren"),
    # the converter's own texts mention a password prompt as a possible cause: shown as written
    *[("a.docx", ValueError(t), "a.docx: " + t) for t in (
        converters.TIMEOUT_REFUSAL.format(dauer="5 Minuten") + converters.TIMEOUT_OUTCOME["ended"],
        converters.TIMEOUT_REFUSAL.format(dauer="5 Minuten") + converters.TIMEOUT_OUTCOME["shared"],
        converters.PPT_BUSY, converters.PPT_HUNG, converters.PASSWORD_REFUSAL)],
    # a file NAME with "Passwort" in an Office error is no password hint
    ("C:/x/Passwortliste.xlsx", com_error("'C:\\x\\Passwortliste.xlsx' konnte nicht geöffnet werden"),
     "Passwortliste.xlsx: Office-Programm zum Konvertieren nicht verfügbar (Word/Excel/PowerPoint erforderlich)"),
    # audit round 5: str() of a com_error doubles every backslash, so the path was never cut out and a
    # FOLDER named "Passwort…" made any Office error a password refusal
    ("C:\\Daten\\Passwort-Ordner\\Liste.docx",
     com_error(-2147352567, "Ausnahmefehler", (0, "Microsoft Word",
                                                "Die Datei ist beschädigt (C:\\Daten\\Passwort-Ordner\\Liste.docx)",
                                                None, 0, 0), None),
     "Liste.docx: Office-Programm zum Konvertieren nicht verfügbar (Word/Excel/PowerPoint erforderlich)"),
    # audit round 6: path parts are cut out only as whole pieces; a folder "Word" cut "password" to "pass"
    ("C:\\Users\\x\\Documents\\Word\\Angebot.docx",
     com_error(-2147352567, "Exception occurred.", (0, "Microsoft Word",
                                                     "The password is incorrect. Word cannot open the document.",
                                                     None, 0, 0), None),
     "Angebot.docx: Datei ist passwortgeschützt"),
    ("C:/Kenn/Wort/Liste.xls", com_error("Das eingegebene Kennwort ist ungültig."),
     "Liste.xls: Datei ist passwortgeschützt"),
    # audit round 7: a folder named exactly like the keyword must not swallow Excel's real refusal
    ("C:\\Daten\\Kennwort\\Gehalt.xlsx",
     com_error(-2147352567, "Ausnahmefehler", (0, "Microsoft Excel", "Das eingegebene Kennwort ist ungültig.",
                                                None, 0, 0), None),
     "Gehalt.xlsx: Datei ist passwortgeschützt"),
    ("C:/Daten/Password/Report.xlsx", com_error("The password you supplied is not correct."),
     "Report.xlsx: Datei ist passwortgeschützt"),
    # audit round 8: a UNC path quoted in plain text was folded to one backslash and no longer cut out;
    # a path right after a line break in a com_error had "\\r" before it in the repr and kept its folders
    ("\\\\srv\\Daten\\Kennwort-Ablage\\Liste.pdf",
     ValueError("Die Datei scheint kein gültiges PDF zu sein: \\\\srv\\Daten\\Kennwort-Ablage\\Liste.pdf"),
     "Liste.pdf: beschädigte oder ungültige Datei"),
    ("C:\\Daten\\Kennwort-Ablage\\Liste.docx",
     com_error(-2147352567, "Ausnahmefehler", (0, "Microsoft Word",
                                                "Fehler beim Öffnen.\rC:\\Daten\\Kennwort-Ablage\\Liste.docx",
                                                None, 0, 0), None),
     "Liste.docx: Office-Programm zum Konvertieren nicht verfügbar (Word/Excel/PowerPoint erforderlich)"),
    # audit round 12: EVERY keyword check looks at the text without the path, not only the password one
    ("C:\\Schule\\Klasse 7a\\Arbeitsblatt.pdf",
     ValueError("Die Datei scheint kein gültiges PDF zu sein: C:\\Schule\\Klasse 7a\\Arbeitsblatt.pdf"),
     "Arbeitsblatt.pdf: beschädigte oder ungültige Datei"),
    ("C:/Ablage/Dispatch/Liste.pdf", ValueError("Kein gültiges PDF: C:/Ablage/Dispatch/Liste.pdf"),
     "Liste.pdf: beschädigte oder ungültige Datei"),
    ("a.ZIP", Exception("x" * 100), "a.ZIP: Archiv/E-Mail konnte nicht gelesen werden (" + "x" * 80 + ")"),
    ("m.msg", Exception("kaputt"), "m.msg: Archiv/E-Mail konnte nicht gelesen werden (kaputt)"),
    ("a.belegtool", Exception("Datei beschädigt – nicht importiert: Dokumentstruktur fehlt"),
     "a.belegtool: Datei beschädigt – nicht importiert: Dokumentstruktur fehlt"),
    # audit round 10: our own load warning names NODES; a node "Kennwort ELSTER" made it a password refusal
    ("C:\\Daten\\Mappe 2025.belegtool",
     ValueError("Datei beschädigt – nicht importiert: Kennwort ELSTER: ragt über das Seitenende hinaus – gekürzt"),
     "Mappe 2025.belegtool: Datei beschädigt – nicht importiert: Kennwort ELSTER: ragt über das Seitenende hinaus – gekürzt"),
    ("b.belegtool", Exception("foo – Datei beschädigt – nicht importiert: z"),
     "b.belegtool: Datei beschädigt – nicht importiert: z"),
    ("a.pdf", Exception("No /Root object! - Is this really a PDF? EOF marker not found"),
     "a.pdf: beschädigte oder ungültige Datei"),
    ("a.pdf", Exception("startxref missing"), "a.pdf: beschädigte oder ungültige Datei"),
    ("a.pdf", Exception("Kein gültiges PDF"), "a.pdf: beschädigte oder ungültige Datei"),
    ("a.pdf", Exception("not a pdf"), "a.pdf: beschädigte oder ungültige Datei"),
    ("a.pdf", Exception("something else entirely"), "a.pdf: something else entirely"),
])
def test_friendly_import_error_branches(path, exc, expected):
    if "\\" in path and os.sep != "\\":
        pytest.skip("Windows path: os.path.basename splits at a backslash on Windows only")
    assert _friendly_import_error(path, exc) == expected


def test_friendly_import_error_tail_is_everything_after_the_FIRST_marker():
    # core/api.py:88  msg.split("nicht importiert: ", 1)[-1]  (maxsplit must stay 1)
    exc = Exception("Datei beschädigt – nicht importiert: x nicht importiert: y")
    assert _friendly_import_error("a.belegtool", exc) == \
        "a.belegtool: Datei beschädigt – nicht importiert: x nicht importiert: y"


def test_a_password_folder_in_a_real_com_error_is_no_password_hint():
    pywintypes = pytest.importorskip("pywintypes")
    path = "C:\\Daten\\Kennwort-Ablage\\Liste.xlsx"
    exc = pywintypes.com_error(-2147352567, "Ausnahmefehler",
                               (0, "Microsoft Excel", f"'{path}' ist beschädigt.", None, 0, 0), None)
    assert "\\\\" in str(exc)                                  # the doubled form the probe has to handle
    assert _friendly_import_error(path, exc) != "Liste.xlsx: Datei ist passwortgeschützt"


def test_a_password_folder_in_a_real_pillow_error_is_no_password_hint(tmp_path):
    # audit round 9: Pillow quotes the path as a repr INSIDE its message (doubled backslashes), so the
    # plain path spellings did not match and a broken image in a "Kennwort" folder read as password refusal
    from PIL import Image, UnidentifiedImageError
    folder = tmp_path / "Kennwort-Ablage"
    folder.mkdir()
    bad = folder / "Scan.png"
    bad.write_bytes(b"kein Bild " * 20)
    with pytest.raises(UnidentifiedImageError) as info:
        Image.open(str(bad))
    assert repr(str(bad))[1:-1] in str(info.value)  # the premise: the repr spelling is in the text
    out = _friendly_import_error(str(bad), info.value)
    assert "passwortgeschützt" not in out
    assert out.startswith("Scan.png: ")


def test_a_class_folder_in_a_real_pillow_error_is_no_missing_office(tmp_path):
    # audit round 12: "Klasse" in the quoted path made a broken photo "Office-Programm … nicht verfügbar"
    from PIL import Image, UnidentifiedImageError
    folder = tmp_path / "Klasse 7a"
    folder.mkdir()
    bad = folder / "Klassenfoto.png"
    bad.write_bytes(b"kein Bild " * 20)
    with pytest.raises(UnidentifiedImageError) as info:
        Image.open(str(bad))
    out = _friendly_import_error(str(bad), info.value)
    assert "Office-Programm" not in out
    assert out.startswith("Klassenfoto.png: ")


def test_a_failed_repair_names_no_password_for_a_password_file_name(monkeypatch):
    # audit round 12: str(OSError) carries the target path, which holds the file name "Passwortliste…"
    from core.api import CoreApi
    api = CoreApi()

    def boom(*_a, **_k):
        raise OSError(28, "No space left on device", "C:\\Temp\\beleg_view_x\\Passwortliste.pdf")
    monkeypatch.setattr(api, "_write_repaired", boom)
    token = api._offer_repair("Passwortliste.pdf", b"%PDF-1.4 kaputt")["token"]
    out = api.repair(token)
    assert out["ok"] is False
    assert "passwortgeschützt" not in out["error"]
    assert "No space left on device" in out["error"]


# --- audit round 44
def test_an_unreadable_picture_names_no_temp_file(tmp_path):
    _api, _sid, _resp, names = import_bytes(tmp_path, *zip_bytes({"bild.jpg": b"\xff\xd8\xffkaputt"}))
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


# --- audit round 78
@pytest.mark.parametrize("data", [b"%PDF" + bytes(300), b"%PDF_1.3\nno PDF\n%%EOF\n"])
def test_a_member_that_only_begins_like_a_pdf_is_refused_with_a_reason(tmp_path, data):
    """It became an entry without pages, and only the next save said that something is wrong."""
    api, sid, _resp, names = import_bytes(tmp_path, *zip_bytes({"Rechnung.pdf": data}))
    assert any(n.startswith("Rechnung.pdf") and "nicht importierbar" in n for n in names), names
    assert api.save(sid, str(tmp_path / "a.belegtool"))["ok"]


@pytest.mark.parametrize("name", ["CON.txt", "nul.txt", "COM1 .txt"])
def test_a_dropped_file_with_a_reserved_name_keeps_its_type(name):
    """Dropped on the window it became „import.bin: Dateityp .bin wird nicht unterstützt“."""
    import base64
    from core.api import CoreApi
    api = CoreApi()
    resp = api.import_bytes(api.open()["session"], name, base64.b64encode(b"Hallo").decode())
    assert resp["ok"], resp
    assert resp["tree"]["children"][0]["name"] == "_" + name.replace(".txt", ".pdf")
