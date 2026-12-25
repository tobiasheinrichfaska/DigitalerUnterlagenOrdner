# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit round 46: pages a damaged PDF has lost are always named, and the entry shows exactly the
pages that are saved."""
import random
import re

import pytest

from core.api import CoreApi
from tests.helpers import pdfium_page_texts
from tests.test_audit45 import _file, _import, _leaves, _pdf, _zip

LOST = "In der Datei beschädigte Seiten fehlen (Anzahl: 1)"


def _lose(data, page):
    kids = re.search(rb"/Kids \[([^\]]*)\]", data)[1].split(b"R")
    number = kids[page - 1].split()[0]
    damaged = data.replace(b"\n" + number + b" 0 obj", b"\n" + number + b" 0 oXj")
    assert damaged != data
    return damaged


def _table_too(data):
    """The cross-reference table is broken as well: qpdf rebuilds it and tidies the page tree."""
    return data.replace(b"startxref\n", b"startxref\n9")


def _document(api, sid):
    return api.session_token(sid).document


def _entry(api, sid):
    return next(n for n in _document(api, sid).root.iter() if not n.is_folder)


@pytest.mark.parametrize("pack", [_file, _zip])
@pytest.mark.parametrize("more", [bytes, _table_too])
def test_a_lost_page_is_named_on_import(tmp_path, pack, more):
    _api, _sid, resp = _import(pack(tmp_path, more(_lose(_pdf(), 2))))
    assert resp["ok"] and LOST in (resp.get("warning") or ""), resp.get("warning")


@pytest.mark.parametrize("pages", [2, 3])
def test_a_lost_page_is_named_on_open_and_the_file_is_not_overwritten(tmp_path, pages):
    path = _file(tmp_path, _lose(_pdf(pages), 2))
    api = CoreApi()
    resp = api.open(None, str(path))
    assert resp["ok"] and LOST in (resp.get("warning") or ""), resp.get("warning")
    assert api.document_path(resp["session"]) is None


def test_a_lost_page_is_named_after_a_repair(tmp_path):
    path = _file(tmp_path, b"GARBAGEGARBAGE\n" + _lose(_pdf(), 2))
    api = CoreApi()
    refused = api.open(None, str(path))
    repaired = api.repair(refused["repair"][0]["token"])
    assert repaired["ok"], repaired
    resp = api.open(None, repaired["path"])
    assert LOST in (resp.get("warning") or ""), resp.get("warning")


@pytest.mark.parametrize("pack", [_file, _zip])
def test_the_preview_shows_the_pages_that_are_saved(tmp_path, pack):
    api, sid, _resp = _import(pack(tmp_path, _lose(_pdf(), 1)))
    entry = _entry(api, sid)
    shown = [t.strip() for t in pdfium_page_texts(entry.original_data)]
    assert shown == ["SEITE 2", "SEITE 3"] and entry.pdf_length == 2


def test_healthy_and_harmlessly_damaged_files_keep_their_bytes(tmp_path):
    for data in (_pdf(), _pdf() + b"\n\n"):
        api, sid, resp = _import(_file(tmp_path, data))
        assert not resp.get("warning") and _entry(api, sid).original_data == data


def test_random_damage_is_never_silent_about_lost_pages(tmp_path):
    source, problems = _pdf(4), []
    for seed in range(1000, 1150):
        rnd = random.Random(seed)
        data = bytearray(source)
        for _ in range(rnd.randint(1, 4)):
            at = rnd.randrange(len(data) - 20)
            if rnd.random() < 0.5:
                data[at:at + rnd.randint(1, 12)] = b""
            else:
                data[at] = rnd.randrange(256)
        api, sid, resp = _import(_file(tmp_path, bytes(data)))
        if not resp["ok"]:
            continue
        entry = _entry(api, sid)
        if len(pdfium_page_texts(entry.original_data)) != entry.pdf_length:
            problems.append((seed, "preview"))
        if sum(n["pdf_length"] for n in _leaves(resp["tree"])) < 4 and not resp.get("warning"):
            problems.append((seed, "silent"))
    assert not problems


def test_the_damaged_original_is_replaced_only_after_asking(tmp_path):
    data = _lose(_pdf(2), 2)
    path = _file(tmp_path, data)
    api = CoreApi()
    sid = api.open(None, str(path))["session"]
    resp = api.save(sid, str(path))
    assert not resp["ok"] and path.read_bytes() == data, resp
