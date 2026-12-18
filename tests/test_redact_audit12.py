# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit round 12 (2026-12-18).

F1: burning pages is streaming (one rendered page alive at a time, time checked per page) and bounded (pages, pixels).
F2: a radio / check box group that has widgets on burned AND kept pages keeps the look of the kept widgets (state
    names, appearance streams, symbol caption); only the selection goes (/V, /AS -> /Off). Text and choice
    fields and push buttons still lose their look and value.
F3: confirmation tokens: regions validated before a token is issued, key is a digest, at most 8 open per session.
F4: the annotation limit names its number and the way out."""

import io
import subprocess
import sys
import textwrap
from pathlib import Path

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name, Stream, String

from core.api import CoreApi
from core.redaction import MAX_REGIONS, RedactionError
from formats import redact_budget as rb
from formats import redact_copy as rc
from formats import redact_pdf as rp
from formats.redact_pdf import redact_pdf
from redact_support import render

ROOT = Path(__file__).resolve().parent.parent


# --- F1 -----------------------------------------------------------------------------------------

_MEM = textwrap.dedent("""
    import ctypes, io, sys
    from ctypes import wintypes
    sys.path.insert(0, %r)
    import pikepdf
    from pikepdf import Dictionary, Name
    from formats.redact_pdf import redact_pdf

    def peak():
        if sys.platform != "win32":
            import resource
            return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
        class PMC(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                        ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                        ("a", ctypes.c_size_t), ("b", ctypes.c_size_t), ("c", ctypes.c_size_t),
                        ("d", ctypes.c_size_t), ("PagefileUsage", ctypes.c_size_t),
                        ("PeakPagefileUsage", ctypes.c_size_t)]
        m = PMC(); m.cb = ctypes.sizeof(m)
        k = ctypes.WinDLL("kernel32", use_last_error=True); k.GetCurrentProcess.restype = ctypes.c_void_p
        p = ctypes.WinDLL("psapi")
        p.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD]
        p.GetProcessMemoryInfo(k.GetCurrentProcess(), ctypes.byref(m), m.cb)
        return m.PeakWorkingSetSize

    pdf = pikepdf.Pdf.new()
    font = pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))
    for i in range(40):
        pdf.add_blank_page(page_size=(595, 842)); p = pdf.pages[-1]
        p.Resources = Dictionary(Font=Dictionary(F1=font))
        p.Contents = pdf.make_stream(b"BT /F1 12 Tf 50 700 Td (Page %%d) Tj ET" %% i)
    b = io.BytesIO(); pdf.save(b); data = b.getvalue()
    before = peak()
    out = redact_pdf(data, [[0, .1, .1, .5, .2]], True)
    print("DELTA_MB", (peak() - before) >> 20, "OUT", len(out))
""")


def test_rasterize_all_streams_pages_peak_memory_is_bounded():
    r = subprocess.run([sys.executable, "-I", "-c", _MEM % str(ROOT)], capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr[-800:]
    delta = int(r.stdout.split("DELTA_MB")[1].split()[0])
    assert delta < 250, f"peak grew by {delta} MB for 40 burned pages"


def _blank(n):
    pdf = pikepdf.Pdf.new()
    for _ in range(n):
        pdf.add_blank_page(page_size=(200, 200))
    b = io.BytesIO()
    pdf.save(b)
    return b.getvalue()


def test_too_many_burned_pages_refused(monkeypatch):
    monkeypatch.setattr(rp, "_MAX_BURNED_PAGES", 3)
    with pytest.raises(RedactionError, match="Zu viele Seiten"):
        redact_pdf(_blank(5), [(0, 0, 0, 1, 1)], True)


def test_too_many_burned_pixels_refused(monkeypatch):
    monkeypatch.setattr(rp, "_MAX_BURN_PIXELS", 100_000)
    with pytest.raises(RedactionError, match="in Teilen"):
        redact_pdf(_blank(3), [(0, 0, 0, 1, 1)], True)


def test_limits_do_not_hit_a_normal_job():
    out = redact_pdf(_blank(3), [(1, 0, 0, 1, 1)], True)
    assert len(pikepdf.open(io.BytesIO(out)).pages) == 3


def test_every_burned_page_checks_the_clock():
    rb.start()
    rb._state.deadline = 0.0  # long expired
    with pytest.raises(RedactionError, match="Zeitlimit"):
        from belegtool_compress import raster
        with raster.open_pdf(_blank(1)) as doc:
            rp._burn_page(doc, 0, [])


def test_expired_clock_in_the_middle_leaves_nothing(monkeypatch):
    calls = {"n": 0}
    real = rp._burn_page

    def burn(doc, i, regions):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RedactionError("Zeitlimit überschritten: test")
        return real(doc, i, regions)

    monkeypatch.setattr(rp, "_burn_page", burn)
    with pytest.raises(RedactionError, match="Zeitlimit"):
        redact_pdf(_blank(3), [(0, 0, 0, 1, 1)], True)


# --- F2 -----------------------------------------------------------------------------------------

def _state_stream(pdf, gray):
    s = Stream(pdf, b"%s g 0 0 10 10 re f" % gray)
    s.Type, s.Subtype, s.BBox = Name.XObject, Name.Form, Array([0, 0, 10, 10])
    return pdf.make_indirect(s)


def _radio_pdf(flags=1 << 15, ft=Name.Btn):
    pdf = pikepdf.Pdf.new()
    for _ in range(2):
        pdf.add_blank_page(page_size=(200, 200))

    def kid(pg, rect, on, state, with_ap=True):
        d = Dictionary(Type=Name.Annot, Subtype=Name.Widget, Rect=Array(rect), F=4, P=pdf.pages[pg].obj,
                       MK=Dictionary(CA=String("l")))
        if state is not None:
            d.AS = Name("/" + state)
        if with_ap:
            d.AP = Dictionary(N=Dictionary(**{on: _state_stream(pdf, b"0"), "Off": _state_stream(pdf, b"0.5")}))
        return pdf.make_indirect(d)

    k0 = kid(0, [10, 10, 30, 30], "A", "Off")
    k1 = kid(1, [10, 10, 30, 30], "B", "B")
    k2 = kid(1, [50, 10, 70, 30], "C", "Off")
    top = pdf.make_indirect(Dictionary(FT=ft, Ff=flags, T=String("grp"), V=Name.A, Kids=Array([k0, k1, k2])))
    for k in (k0, k1, k2):
        k.Parent = top
    pdf.pages[0].Annots = Array([k0])
    pdf.pages[1].Annots = Array([k1, k2])
    pdf.Root.AcroForm = Dictionary(Fields=Array([top]))
    b = io.BytesIO()
    pdf.save(b)
    return b.getvalue()


def _kept_kids(out):
    r = pikepdf.open(io.BytesIO(out))
    return r, list(r.pages[1].Annots)


def test_radio_group_keeps_state_names_look_and_caption_but_not_the_selection():
    out = redact_pdf(_radio_pdf(), [(0, 0, 0, 1, 1)])
    r, kids = _kept_kids(out)
    assert len(kids) == 2
    for a in kids:
        assert str(a.AS) == "/Off"
        assert "/V" not in a and "/V" not in a.Parent
        assert sorted(a.AP.N.keys()) in (["/B", "/Off"], ["/C", "/Off"])
        assert str(a.MK.CA) == "l"
        assert "/RC" not in a.MK and "/AC" not in a.MK


def test_radio_off_look_is_drawn():
    out = redact_pdf(_radio_pdf(), [(0, 0, 0, 1, 1)])
    img = render(out, 1, 72).convert("L")
    # kid k2 (50..70 x, 10..30 from the bottom) draws its Off state: grey, not white
    px = img.getpixel((60, 200 - 20))
    assert 100 < px < 160, px


def test_checkbox_group_behaves_like_radio():
    out = redact_pdf(_radio_pdf(flags=0), [(0, 0, 0, 1, 1)])
    _r, kids = _kept_kids(out)
    assert all("/AP" in a and str(a.AS) == "/Off" for a in kids)


def test_pushbutton_group_still_loses_look_and_caption():
    out = redact_pdf(_radio_pdf(flags=1 << 16), [(0, 0, 0, 1, 1)])
    _r, kids = _kept_kids(out)
    assert all("/AP" not in a and "/MK" not in a and "/AS" not in a for a in kids)


@pytest.mark.parametrize("ft", [Name.Tx, Name.Ch])
def test_text_and_choice_groups_still_lose_look_and_value(ft):
    out = redact_pdf(_radio_pdf(flags=0, ft=ft), [(0, 0, 0, 1, 1)])
    _r, kids = _kept_kids(out)
    assert all("/AP" not in a and "/MK" not in a and "/V" not in a and "/AS" not in a for a in kids)


def test_radio_symbol_stream_with_text_is_not_a_leak_path():
    # the kept look is the kept widgets' own state streams; the redacted widget's streams do not come along
    out = redact_pdf(_radio_pdf(), [(0, 0, 0, 1, 1)])
    r = pikepdf.open(io.BytesIO(out))
    assert len(list(r.pages[0].get("/Annots", []))) == 0


# --- F3 -----------------------------------------------------------------------------------------

@pytest.fixture
def api_node(tmp_path):
    p = tmp_path / "a.pdf"
    p.write_bytes(_blank(2))
    api = CoreApi()
    sid = api.open()["session"]
    nid = api.import_paths(sid, [str(p)])["tree"]["children"][0]["id"]
    return api, sid, nid


def test_token_not_issued_for_invalid_regions(api_node):
    api, sid, nid = api_node
    too_many = [[0, 0, 0, 0.1, 0.1]] * (MAX_REGIONS + 1)
    for bad in (too_many, "x", [], [[0, "a", 0, 1, 1]], 5):
        r = api.redact(sid, nid, bad)
        assert r["ok"] is False and not r.get("confirmation"), bad
    assert not api._redact_tokens


def test_token_key_is_a_digest_not_the_region_list(api_node):
    api, sid, nid = api_node
    regs = [[0, i / 2000, 0, i / 2000 + 0.0003, 0.5] for i in range(1500)]
    assert api.redact(sid, nid, regs)["code"] == "needs_confirmation"
    (key, _exp), = api._redact_tokens.values()
    assert len(repr(key)) < 300


def test_open_tokens_per_session_are_capped_and_oldest_dropped(api_node):
    api, sid, nid = api_node
    first = api.redact(sid, nid, [[0, 0, 0, 0.5, 0.01]])["confirmation"]
    for i in range(1, 12):
        api.redact(sid, nid, [[0, 0, 0, 0.5, 0.01 + i / 1000]])
    assert sum(1 for k, _e in api._redact_tokens.values() if k[0] == sid) <= 8
    assert first not in api._redact_tokens


def test_expired_tokens_are_swept_on_every_call(api_node):
    api, sid, nid = api_node
    api.redact(sid, nid, [[0, 0, 0, 0.5, 0.01]])
    for t, (k, _e) in list(api._redact_tokens.items()):
        api._redact_tokens[t] = (k, 0.0)
    api.redact(sid, nid, [[0, 0, 0, 0.5, 0.02]])
    assert len(api._redact_tokens) == 1


# --- F4 -----------------------------------------------------------------------------------------

def test_annotation_limit_message_names_number_and_way_out():
    msg = str(rc._refuse("annots"))
    assert "50000" in msg.replace(".", "").replace(" ", "") or "50 000" in msg or "50000" in msg
    assert "in Teilen" in msg or "alle Seiten" in msg
