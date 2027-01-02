# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Time, memory and work limits of a redaction: bombs are never decoded without a bound, shared structures are walked once,
burned pages are rendered one at a time, everything too large is refused early and readably. Cases that could hang run
in a child process with a hard timeout."""
import io
import random
import subprocess
import sys
import textwrap
import zlib
from pathlib import Path

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name, Stream, String

from core.redaction import RedactionError
from formats import redact_budget as rb, redact_copy as rc, redact_pdf as rp
from formats.redact_pdf import redact_pdf
from redact_api_support import blank_square
from redact_pdf_parts import blank_pages, PAGE_1, save_pdf, text_pages


# --- audit round 10
ROOT = Path(__file__).resolve().parents[2]
_RUNNER = textwrap.dedent("""
    import sys, time
    sys.path.insert(0, %r)
    from core.redaction import RedactionError
    from formats.redact_pdf import redact_pdf
    from formats import redact_copy as rc
    import pypdfium2 as pdfium
    library = [0.0]
    load = pdfium.PdfDocument.get_page
    def timed_load(*a):
        s = time.process_time()
        try:
            return load(*a)
        finally:
            library[0] += time.process_time() - s
    pdfium.PdfDocument.get_page = timed_load  # pdfium itself walks these structures; only OUR walk is measured
    data = open(sys.argv[1], "rb").read()
    t = time.process_time()  # CPU time: a loaded runner must not fail the test
    try:
        out = redact_pdf(data, [(0, 0.0, 0.0, 1.0, 1.0)])
        print("WORK", getattr(rc._work, "n", 0))
        print("OK", len(out), "%%.2f" %% (time.process_time() - t - library[0]))
    except RedactionError as e:
        print("REFUSED", "%%.2f" %% (time.process_time() - t - library[0]), str(e).replace("\\n", " "))
""" % str(ROOT))


def _assert_fast_and_small(tmp_path, data, limit=150):
    """Run the redaction in a child process with a hard timeout: a hang fails the test instead of the run."""
    f = tmp_path / "in.pdf"
    f.write_bytes(data)
    try:
        r = subprocess.run([sys.executable, "-c", _RUNNER, str(f)], capture_output=True, text=True, timeout=limit)
    except subprocess.TimeoutExpired:
        pytest.fail(f"redaction did not finish within {limit} s (exponential walk)")
    assert r.returncode == 0, r.stderr[-400:]
    parts = r.stdout.strip().splitlines()[-1].split(" ", 2)
    if parts[0] == "OK":
        assert int(parts[1]) < 2_000_000, "output inflated"
        assert float(parts[2]) < 8
    else:
        assert float(parts[1]) < 8


# --- F1 / F2: shared structures -----------------------------------------------------------------
def test_duplicate_kids_chain_is_linear(tmp_path):
    pdf = blank_pages()
    depth, fan = 7, 10
    chain = [pdf.make_indirect(Dictionary(T=String("n%d" % k), FT=Name.Tx)) for k in range(depth)]
    w = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, Rect=Array([0, 0, 10, 10]),
                                     Parent=chain[-1], P=pdf.pages[1].obj))
    for k in range(depth):
        nxt = chain[k + 1] if k + 1 < depth else w
        chain[k].Kids = Array([nxt] * fan)
        if k:
            chain[k].Parent = chain[k - 1]
    pdf.pages[1].obj.Annots = Array([w])
    pdf.Root.AcroForm = pdf.make_indirect(Dictionary(Fields=Array([chain[0]])))
    _assert_fast_and_small(tmp_path, save_pdf(pdf))


def _nested(pdf, depth, fan, leaf):
    cur = pdf.make_indirect(leaf)
    for _ in range(depth):
        cur = pdf.make_indirect(Array([cur] * fan))
    return cur


def test_border_array_bomb_is_linear_and_not_inflated(tmp_path):
    pdf = blank_pages()
    a = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Square, Rect=Array([0, 0, 10, 10]),
                                     Border=_nested(pdf, 14, 3, Array([1, 2]))))
    pdf.pages[1].obj.Annots = Array([a])
    _assert_fast_and_small(tmp_path, save_pdf(pdf))


def test_ocmd_ve_bomb_is_linear(tmp_path):
    pdf = blank_pages()
    og = pdf.make_indirect(Dictionary(Type=Name.OCG, Name=String("x")))
    ve = pdf.make_indirect(Array([Name.And, og]))
    for _ in range(10):
        ve = pdf.make_indirect(Array([Name.And] + [ve] * 3))
    ocmd = pdf.make_indirect(Dictionary(Type=Name.OCMD, VE=ve))
    page = pdf.pages[1].obj
    page.Resources = Dictionary(Properties=Dictionary(P1=ocmd),
                                Font=Dictionary(F1=pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1,
                                                                                BaseFont=Name.Helvetica))))
    page.Contents = pdf.make_stream(b"/OC /P1 BDC BT /F1 12 Tf 10 10 Td (x) Tj ET EMC")
    pdf.Root.OCProperties = Dictionary(OCGs=Array([og]), D=Dictionary())
    _assert_fast_and_small(tmp_path, save_pdf(pdf))


def test_colour_space_array_bomb_is_linear(tmp_path):
    pdf = blank_pages()
    cs = _nested(pdf, 14, 3, Array([Name.DeviceRGB]))
    page = pdf.pages[1].obj
    page.Resources = Dictionary(ColorSpace=Dictionary(CS0=cs))
    page.Contents = pdf.make_stream(b"/CS0 cs 1 0 0 sc 0 0 10 10 re f")
    _assert_fast_and_small(tmp_path, save_pdf(pdf))


def test_colour_space_parameter_bomb_is_linear(tmp_path):
    pdf = blank_pages()
    attrs = pdf.make_indirect(Dictionary(Foo=_nested(pdf, 14, 3, Array([1, 2]))))
    cs = pdf.make_indirect(Array([Name.DeviceN, Array([Name.A]), Name.DeviceRGB,
                                  pdf.make_indirect(Dictionary(FunctionType=2, Domain=Array([0, 1]), N=1)), attrs]))
    page = pdf.pages[1].obj
    page.Resources = Dictionary(ColorSpace=Dictionary(CS0=cs))
    page.Contents = pdf.make_stream(b"/CS0 cs 1 sc 0 0 10 10 re f")
    _assert_fast_and_small(tmp_path, save_pdf(pdf))


def test_work_budget_refuses_with_a_readable_message(monkeypatch):
    monkeypatch.setattr(rc, "_WORK_LIMIT", 40)
    pdf = blank_pages()
    a = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Square, Rect=Array([0, 0, 10, 10]),
                                     Border=_nested(pdf, 30, 1, Array([1, 2]))))
    pdf.pages[1].obj.Annots = Array([a])
    with pytest.raises(RedactionError) as ei:
        redact_pdf(save_pdf(pdf), PAGE_1)
    assert "zu komplex" in str(ei.value)


# --- audit round 11
def _child(tmp_path, data, limit=150):
    """``(status, seconds, message)`` of a redaction in a child process; a hang fails the test."""
    f = tmp_path / "in.pdf"
    f.write_bytes(data)
    try:
        r = subprocess.run([sys.executable, "-c", _RUNNER, str(f)], capture_output=True, text=True, timeout=limit)
    except subprocess.TimeoutExpired:
        pytest.fail(f"redaction did not finish within {limit} s")
    assert r.returncode == 0, r.stderr[-400:]
    parts = r.stdout.strip().splitlines()[-1].split(" ", 2)
    if parts[0] == "OK":
        return "OK", float(parts[2]), ""
    return "REFUSED", float(parts[1]), parts[2] if len(parts) > 2 else ""


def _bomb(mib: int) -> bytes:
    comp = zlib.compressobj(9)
    blk = b" " * 2 ** 20
    chunks = [comp.compress(blk) for _ in range(mib)]
    chunks.append(comp.flush())
    return b"".join(chunks)


def _bomb_stream(pdf, mib, **keys):
    s = Stream(pdf, b"")
    s.write(_bomb(mib), filter=Name.FlateDecode)
    for k, v in keys.items():
        s["/" + k] = v
    return pdf.make_indirect(s)


# --- F1: decode limits -----------------------------------------------------------------------------
def test_bomb_30mib_in_a_kept_page_is_rastered_fast(tmp_path):
    pdf = text_pages()
    pdf.pages[1].obj.Contents = _bomb_stream(pdf, 30)
    status, secs, msg = _child(tmp_path, save_pdf(pdf))
    assert status == "OK" and secs < 15, (status, secs, msg)


def test_bomb_300mib_in_a_kept_page_is_rastered_fast(tmp_path):
    pdf = text_pages()
    pdf.pages[1].obj.Contents = _bomb_stream(pdf, 300)
    status, secs, msg = _child(tmp_path, save_pdf(pdf))
    assert status == "OK" and secs < 20, (status, secs, msg)


def test_bomb_in_a_form_of_a_kept_page_is_handled_fast(tmp_path):
    pdf = text_pages()
    form = _bomb_stream(pdf, 300, Type=Name.XObject, Subtype=Name.Form, BBox=Array([0, 0, 10, 10]))
    pg = pdf.pages[1].obj
    pg.Resources.XObject = Dictionary(X0=form)
    pg.Contents = pdf.make_stream(b"/X0 Do")
    status, secs, msg = _child(tmp_path, save_pdf(pdf))
    assert status in ("OK", "REFUSED") and secs < 20, (status, secs, msg)


def test_limited_decode_refuses_over_the_stream_limit(monkeypatch):
    pdf = text_pages()
    s = _bomb_stream(pdf, 3)
    monkeypatch.setattr(rb, "STREAM_LIMIT", 2 * 2 ** 20)
    with pytest.raises(rb.TooLarge):
        rb.decode_limited(s)
    monkeypatch.setattr(rb, "STREAM_LIMIT", 4 * 2 ** 20)
    rb.start()
    assert len(rb.decode_limited(s)) == 3 * 2 ** 20


def test_the_clock_of_a_redaction_ends_with_it(monkeypatch):
    """Audit round 87: two minutes later the next import on the same thread would have been "too slow"."""
    pdf = text_pages()
    assert redact_pdf(save_pdf(pdf), PAGE_1)
    monkeypatch.setattr(rb.time, "monotonic", lambda: float("inf"))
    assert len(rb.decode_limited(_bomb_stream(pdf, 1))) == 2 ** 20


def test_too_large_is_a_doubt_so_the_page_is_rastered():
    assert issubclass(rb.TooLarge, rc.Doubt)


def test_limited_decode_handles_plain_and_chained_filters():
    pdf = pikepdf.Pdf.new()
    plain = pdf.make_indirect(Stream(pdf, b"0 0 m 5 5 l S"))
    rb.start()
    assert rb.decode_limited(plain) == b"0 0 m 5 5 l S"
    s = Stream(pdf, b"")
    s.write(zlib.compress(b"q Q " * 50), filter=Name.FlateDecode)
    assert rb.decode_limited(pdf.make_indirect(s)) == b"q Q " * 50
    # a filter we cannot bound is not decoded (DCT is image data, never a content stream)
    d = Stream(pdf, b"\xff\xd8junk")
    d.Filter = Name.DCTDecode
    with pytest.raises(rc.Doubt):
        rb.decode_limited(pdf.make_indirect(d))


def test_a_bomb_packed_twice_is_measured_before_it_is_unpacked():
    """Audit round 101: the outer layer looks small, only what the inner one unpacks to counts."""
    pdf = pikepdf.Pdf.new()
    size = rb.STREAM_LIMIT + 2 ** 20
    chained = Stream(pdf, b"")
    chained.write(zlib.compress(zlib.compress(bytes(size))), filter=Array([Name.FlateDecode, Name.FlateDecode]))
    rb.start()
    assert not rb.fits(pdf.make_indirect(chained))


def _lzw(data, early):
    """LZW as the standard describes it, with a growing table."""
    table, bits, out, word = {bytes([i]): i for i in range(256)}, [], bytearray(), b""
    width, following = 9, 258
    bits.append((256, 9))
    for byte in data:
        longer = word + bytes([byte])
        if longer in table:
            word = longer
            continue
        bits.append((table[word], width))
        table[longer], following, word = following, following + 1, bytes([byte])
        if following + early > 1 << width:
            width += 1
        if following == 4094:
            bits.append((table[word], width))
            word = b""
            bits.append((256, width))
            table, width, following = {bytes([i]): i for i in range(256)}, 9, 258
    if word:
        bits.append((table[word], width))
    bits.append((257, width))
    line = "".join(f"{code:0{size}b}" for code, size in bits)
    line += "0" * (-len(line) % 8)
    out.extend(int(line[i:i + 8], 2) for i in range(0, len(line), 8))
    return bytes(out)


@pytest.mark.parametrize("early", [0, 1])
@pytest.mark.parametrize("data", [b"a", b"a" * 5000, bytes(range(256)) * 90, b"0 0 m 12 7 l S " * 3000,
                                  random.Random(98).randbytes(9000)])  # the last one fills the table twice
def test_the_length_of_an_lzw_stream_is_told_without_unpacking_it(data, early):
    """Audit round 98: nothing looked at a table that grows; a wrong length lets a bomb pass or refuses a good page."""
    packed = _lzw(data, early)
    pdf = pikepdf.new()
    stream = pdf.make_stream(packed, Filter=pikepdf.Name.LZWDecode, DecodeParms=pikepdf.Dictionary(EarlyChange=early))
    assert stream.read_bytes() == data  # the packer is right
    assert rb._lzw_size(packed, 10 ** 9, early) == len(data)
    assert rb._lzw_size(packed, len(data) // 2, early) > len(data) // 2 or len(data) == 1


@pytest.mark.parametrize("packed, size", [
    (b"\x02abc\x80", 3), (b"\xffa\x80", 2), (b"\x81a\x80", 128), (b"\x00a\xfeb\x01cd\x80\x7fx", 6), (b"\x00a", 1),
])
def test_the_length_of_a_run_length_stream(packed, size):
    assert rb._runlength_size(packed, 1000) == size
    assert rb._runlength_size(b"\x81a" * 1000, 500) <= 500 + 128


def test_total_decode_budget_refuses_with_a_readable_message(monkeypatch):
    monkeypatch.setattr(rb, "TOTAL_LIMIT", 1500)
    pdf = text_pages(4)
    for i in (1, 2, 3):
        pdf.pages[i].obj.Contents = pdf.make_stream(b"BT /F1 12 Tf 10 10 Td (" + b"x" * 700 + b") Tj ET")
    with pytest.raises(RedactionError) as ei:
        redact_pdf(save_pdf(pdf), PAGE_1)
    assert "zu komplex" in str(ei.value)


def test_time_budget_refuses_and_the_next_run_works(monkeypatch):
    monkeypatch.setattr(rb, "TIME_LIMIT", -1.0)
    pdf = text_pages()
    with pytest.raises(RedactionError) as ei:
        redact_pdf(save_pdf(pdf), PAGE_1)
    assert "Zeitlimit" in str(ei.value)
    monkeypatch.setattr(rb, "TIME_LIMIT", 120.0)
    assert redact_pdf(save_pdf(pdf), PAGE_1)


def test_streaming_digest_equals_the_digest_of_the_decoded_bytes():
    import hashlib
    pdf = pikepdf.Pdf.new()
    raw = b"hello world " * 5000
    s = Stream(pdf, b"")
    s.write(zlib.compress(raw), filter=Name.FlateDecode)
    s = pdf.make_indirect(s)
    rb.start()
    assert hashlib.sha256(raw).hexdigest() in rc.stream_digests(s)


def test_the_digest_of_a_picture_written_line_by_line_is_that_of_its_pixels():
    """A predictor stores differences; comparing those would miss the same picture stored another way."""
    import hashlib
    pdf = pikepdf.Pdf.new()
    s = Stream(pdf, b"")
    s.write(zlib.compress(b"".join(b"\x01" + bytes([5]) + bytes(9) for _ in range(4))), filter=Name.FlateDecode,
            decode_parms=Dictionary(Predictor=11, Columns=10))
    rb.start()
    assert rb.decoded_digest(pdf.make_indirect(s)) == hashlib.sha256(bytes([5]) * 40).hexdigest()


# --- F2: big inputs ----------------------------------------------------------------------------------
def test_more_than_20000_pages_are_refused_early(tmp_path):
    pdf = pikepdf.Pdf.new()
    c = pdf.make_stream(b"BT ET")
    kids = Array([pdf.make_indirect(Dictionary(Type=Name.Page, MediaBox=Array([0, 0, 612, 792]), Contents=c))
                  for _ in range(25000)])
    pages = pdf.make_indirect(Dictionary(Type=Name.Pages, Kids=kids, Count=25000))
    for k in kids:
        k.Parent = pages
    pdf.Root.Pages = pages
    status, secs, msg = _child(tmp_path, save_pdf(pdf))
    assert status == "REFUSED" and secs < 15 and "Seiten" in msg, (status, secs, msg)


def test_many_widgets_with_one_parent_chain_are_linear(tmp_path):
    pdf = text_pages()
    chain = None
    for d in range(64):
        ch = pdf.make_indirect(Dictionary(T=String(f"f{d}")))
        if chain is not None:
            ch.Parent = chain
        chain = ch
    ann = [pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, FT=Name.Tx, Rect=Array([0, 0, 10, 10]),
                                        Parent=chain, P=pdf.pages[1].obj)) for _ in range(30000)]
    pdf.pages[1].obj.Annots = Array(ann)
    status, secs, msg = _child(tmp_path, save_pdf(pdf))
    assert secs < 20, (status, secs, msg)


def test_many_pages_sharing_a_big_resource_dictionary_are_linear(tmp_path):
    pdf = text_pages(1)
    font = pdf.pages[0].obj.Resources.Font.F1
    res = pdf.make_indirect(Dictionary(Font=pdf.make_indirect(Dictionary({f"/F{i}": font for i in range(20000)}))))
    for _ in range(3000):
        pg = pdf.make_indirect(Dictionary(Type=Name.Page, MediaBox=Array([0, 0, 612, 792]), Resources=res,
                                          Contents=pdf.make_stream(b"BT /F1 12 Tf (x) Tj ET")))
        pdf.pages.append(pikepdf.Page(pg))
    status, secs, msg = _child(tmp_path, save_pdf(pdf))
    assert secs < 20, (status, secs, msg)


def test_ocmds_sharing_one_big_ocgs_array_are_linear(tmp_path):
    pdf = text_pages()
    ocgs = [pdf.make_indirect(Dictionary(Type=Name.OCG, Name=String(f"L{i}"))) for i in range(10000)]
    big = pdf.make_indirect(Array(ocgs))
    props, cont = Dictionary(), b""
    for i in range(1000):
        props[f"/M{i}"] = pdf.make_indirect(Dictionary(Type=Name.OCMD, OCGs=big))
        cont += f"/OC /M{i} BDC EMC ".encode()
    pg = pdf.pages[1].obj
    pg.Contents = pdf.make_stream(cont)
    pg.Resources.Properties = props
    pdf.Root.OCProperties = Dictionary(OCGs=Array(ocgs), D=Dictionary())
    status, secs, msg = _child(tmp_path, save_pdf(pdf))
    assert status == "OK" and secs < 15, (status, secs, msg)


def test_work_limit_does_not_trigger_on_a_large_realistic_tagged_pdf():
    """500 text pages with 20 link annotations each and a structure tree: well below the work budget."""
    pdf = pikepdf.Pdf.new()
    font = pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))
    body = b"\n".join(b"BT /F1 10 Tf 50 %d Td (Zeile %d) Tj ET" % (780 - 12 * j, j) for j in range(60))
    for i in range(500):
        pg = pdf.make_indirect(Dictionary(Type=Name.Page, MediaBox=Array([0, 0, 612, 792]),
                                          Contents=pdf.make_stream(body),
                                          Resources=Dictionary(Font=Dictionary(F1=font))))
        links = [pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Link, Rect=Array([10, 10 + 12 * j, 90, 20 + 12 * j]),
                                              A=Dictionary(S=Name.URI, URI=String("https://example.org/%d" % j))))
                 for j in range(20)]
        pg.Annots = Array(links)
        pdf.pages.append(pikepdf.Page(pg))
    pdf.Root.MarkInfo = Dictionary(Marked=True)
    pdf.Root.StructTreeRoot = pdf.make_indirect(Dictionary(Type=Name.StructTreeRoot, K=Array([
        pdf.make_indirect(Dictionary(S=Name.P, Pg=pdf.pages[i].obj, K=0)) for i in range(500)])))
    rc.reset_work()
    out = redact_pdf(save_pdf(pdf), PAGE_1)
    assert out and rc._work.n < rc._WORK_LIMIT // 4, rc._work.n


# --- audit round 12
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


def test_too_many_burned_pages_refused(monkeypatch):
    monkeypatch.setattr(rp, "_MAX_BURNED_PAGES", 3)
    with pytest.raises(RedactionError, match="Zu viele Seiten"):
        redact_pdf(blank_square(5), [(0, 0, 0, 1, 1)], True)


def test_too_many_burned_pixels_refused(monkeypatch):
    monkeypatch.setattr(rp, "_MAX_BURN_PIXELS", 100_000)
    with pytest.raises(RedactionError, match="in Teilen"):
        redact_pdf(blank_square(3), [(0, 0, 0, 1, 1)], True)


def test_limits_do_not_hit_a_normal_job():
    out = redact_pdf(blank_square(3), [(1, 0, 0, 1, 1)], True)
    assert len(pikepdf.open(io.BytesIO(out)).pages) == 3


def test_every_burned_page_checks_the_clock():
    rb.start()
    rb._state.deadline = 0.0  # long expired
    with pytest.raises(RedactionError, match="Zeitlimit"):
        from belegtool_compress import raster
        with raster.open_pdf(blank_square(1)) as doc:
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
        redact_pdf(blank_square(3), [(0, 0, 0, 1, 1)], True)


# --- F4 -----------------------------------------------------------------------------------------
def test_annotation_limit_message_names_number_and_way_out():
    msg = str(rc._refuse("annots"))
    assert "50000" in msg.replace(".", "").replace(" ", "") or "50 000" in msg or "50000" in msg
    assert "in Teilen" in msg or "alle Seiten" in msg
