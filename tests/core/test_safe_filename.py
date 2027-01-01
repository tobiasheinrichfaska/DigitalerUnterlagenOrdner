# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""File names made from entry names or taken from the page: Windows rules, length caps, invisible characters, no way out of the
temp folder."""
import base64
import io
import ntpath
import os
import tarfile

import pytest

from core.api import CoreApi
from helpers import create_valid_pdf


# --- audit R13
def test_r13_2_joiners_and_marks_kept():
    f = CoreApi._safe_filename
    for n in ("👨‍👩‍👧 Familie", "می‌خواهم", "שלום‏ עולם", "a‎b"):
        assert f(n, "X") == n
    for bad, good in (("a​b", "ab"), ("a‮b", "ab"), ("a⁧b", "ab"),
                      ("a﻿b", "ab"), ("a\x85b", "ab"), ("a\x01b", "ab")):
        assert f(bad, "X") == good


def test_r13_2_inner_spaces_before_dot_kept():
    f = CoreApi._safe_filename
    assert f("Beleg 1 .5", "X") == "Beleg 1 .5"
    assert f("Q1 . Q2", "X") == "Q1 . Q2"
    assert f("Rechnung. ", "X") == "Rechnung"
    assert f("a . ", "X") == "a"
    assert f("NUL", "X") == "X"


# --- audit bb3 (SE), R14
@pytest.fixture(autouse=True)
def _guard_dir(tmp_path, monkeypatch):
    import infra.settings as st
    monkeypatch.setattr(st, "guard_dir", lambda: _mk(tmp_path / "guarddir"))


def _mk(p):
    os.makedirs(p, mode=0o700, exist_ok=True)
    return str(p)


# ---------------- R14 ----------------
def test_r14_1_invisible_only_names_fall_back():
    f = CoreApi._safe_filename
    for n in ("\u200d", "\u200c", "\u2060", "\u200e\u200f", "\u2061\u2062\u2064", "\ufe0f", " \u200d \u200c"):
        assert f(n, "Ansicht") == "Ansicht", repr(n)
    assert f("a\u200db", "X") == "a\u200db"
    assert f("👨‍👩‍👧", "X") == "👨‍👩‍👧"


# --- audit R9
def test_e2_safe_filename_caps_and_strips():
    n = CoreApi._safe_filename("a" * 300, "d")
    assert len(n) <= 120
    assert "\x00" not in CoreApi._safe_filename("x\x00y\x01z", "d")
    long_ext = CoreApi._safe_filename("a" * 300 + ".pdf", "d")
    assert long_ext.endswith(".pdf") and len(long_ext) <= 125


@pytest.mark.parametrize("letters", [110, 240])
def test_a_shortened_archive_name_stays_importable(letters):  # audit round 73: „.tar.gz“ became „.gz“
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w:gz") as tar:
        tar.addfile(tarfile.TarInfo("leer.txt"), io.BytesIO())
        note = tarfile.TarInfo("Notiz.txt")
        note.size = 4
        tar.addfile(note, io.BytesIO(b"4711"))
    api = CoreApi()
    sid = api.open()["session"]
    answer = api.import_bytes(sid, "B" * letters + ".tar.gz", base64.b64encode(packed.getvalue()).decode())
    assert answer["ok"], answer
    assert CoreApi._safe_filename("x." + "a" * 300, "d") == "x." + "a" * 118


def test_e2_import_bytes_long_name_never_raises():
    c = CoreApi()
    s = c.open(None, None)["session"]
    b64 = base64.b64encode(create_valid_pdf(1)).decode()
    r = c.import_bytes(s, "a" * 300 + ".pdf", b64)
    assert isinstance(r, dict)
    r = c.import_bytes(s, "x\x00y.pdf", b64)
    assert isinstance(r, dict)


# --- audit z4 (WP)
def _record_import(monkeypatch):
    seen = []
    api = CoreApi()

    def fake_import_paths(session, paths, parent_id=None, index=None, expect=None, after=None, before=None):
        seen.extend(paths)
        return {"ok": True}
    monkeypatch.setattr(api, "import_paths", fake_import_paths)
    return api, seen


@pytest.mark.parametrize("name", ["D:evil.pdf", "d:autorun.inf", "C:foo.pdf", "a:b:c.pdf",
                                  "..\\..\\x.pdf", "a\\b.pdf", ".hidden.pdf", "x.pdf:stream",
                                  "\\\\?\\C:\\x.pdf", "con.pdf"])
def test_import_bytes_stays_inside_tmpdir(monkeypatch, name):
    api, seen = _record_import(monkeypatch)
    captured = {}
    import tempfile
    real = tempfile.mkdtemp

    def mk(*a, **k):
        captured["d"] = real(*a, **k)
        return captured["d"]
    monkeypatch.setattr(tempfile, "mkdtemp", mk)
    api.import_bytes("s", name, base64.b64encode(b"%PDF").decode())
    (path,) = seen
    assert os.path.dirname(os.path.realpath(path)) == os.path.realpath(captured["d"])
    base = os.path.basename(path)
    # identical verdict under Windows semantics
    assert ntpath.splitdrive(base)[0] == ""
    assert not any(c in base for c in '<>:"|?*\\/')
    assert not base.startswith(".")


def test_safe_filename_windows_hardening():
    f = CoreApi._safe_filename
    for bad in ("NUL .pdf", "nul.tar.gz", "COM¹", "COM²", "com³.txt", "LPT¹", "LPT³ .x", "COM1 .txt",
                "CON  ", " NUL"):
        assert f(bad, "Export") == "Export", bad
    for ch in ("\t", "\n", "\x1f", "\x7f", "\x00", "\u202e", "\u200b", "\ufeff"):
        out = f(f"a{ch}b", "Export")
        assert out == "ab" or out == "a_b", (ch, out)
        assert ch not in out
    assert f("a. . b. ", "X") == "a. . b"  # R13-2: inner spaces kept
    assert f("Übergrößenträger ÄÖ", "X") == "Übergrößenträger ÄÖ"
    assert len(f("x" * 500, "X")) <= 120
    assert len(f("x" * 500, "X", dir_len=200, ext_len=10)) <= 240 - 200 - 10 - 1
    assert f("x" * 500, "X", dir_len=300, ext_len=10) == "X"


@pytest.mark.parametrize("ext, kept", [(".tar.gz", True), (".belegtool", True), (".abcdefghijk", False), (".a b", False)])
def test_only_a_short_ending_survives_the_cut(ext, kept):  # audit round 74: of a long .belegtool it was lost
    assert CoreApi._safe_filename("x" * 300 + ext, "X").endswith(ext) == kept


def test_an_ending_longer_than_the_room_left_is_cut_too():  # audit round 74
    assert CoreApi._safe_filename("xxxxxxxx.pdf", "X", dir_len=239 - 4, ext_len=0) == "xxxx"


# --- audit u3 (IM)
@pytest.mark.parametrize("name", [".", "..", "a\x00b.txt", "y" * 400 + ".txt", "..\\..\\x.txt", "‮gpj.exe.txt", "a\nb.txt", ""])
def test_im6_import_bytes_odd_names_never_raise(name):
    from core.api import CoreApi
    api = CoreApi()
    sid = api.open()["session"]
    r = api.import_bytes(sid, name, base64.b64encode(b"hello").decode())
    assert isinstance(r, dict) and "ok" in r


def test_im5_sanitize_name():
    from universal_importer.converters import sanitize_node_name as s
    assert s("../../x.pdf") == "x.pdf"
    assert s("..\\..\\x.pdf") == "x.pdf"
    assert s("a\nb\x00c‮d.txt") == "abcd.txt"
    assert len(s("y" * 5000 + ".txt")) <= 200
    assert s("..") == "Datei" and s(".") == "Datei" and s("") == "Datei"


# --- audit R4
# --- BI-2 -------------------------------------------------------------------
def test_import_bytes_sanitises_the_name(monkeypatch):
    api = CoreApi()
    sid = api.open()["session"]
    seen = []
    monkeypatch.setattr(api, "import_paths",
                        lambda s, paths, *a, **k: seen.extend(paths) or {"ok": True})
    b64 = base64.b64encode(create_valid_pdf(pages=1)).decode()
    api.import_bytes(sid, "NUL.pdf", b64)
    api.import_bytes(sid, "a:b*c?.pdf", b64)
    api.import_bytes(sid, "dir\\sub/ok.pdf", b64)
    names = [os.path.basename(p) for p in seen]
    assert names[0] == "_NUL.pdf"                   # no device name any more; the type stays (audit round 78)
    assert names[1] == "a_b_c_.pdf"                 # illegal chars (ADS ':' etc.)
    assert names[2] == "ok.pdf"                     # directories stripped
