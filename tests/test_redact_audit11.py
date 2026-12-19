# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit round 11 (2026-12-18).

F1: a Flate bomb (content stream / form of a kept page) is never decoded without a limit: the page is rasterised
    (the original is not copied anyway), a resource that is too large refuses; a time budget ends a runaway job.
F2: huge inputs (many pages, many widgets with one parent chain, a shared resource dictionary, one OCGs array shared by
    many OCMDs) are refused early or handled in linear time; refusals name their category.
F3: /MK /RC /AS on a field node shared with a burned widget are not carried.
F4: the name of a layer only a burned page uses does not survive through an unlisted key of a kept shared object.
F5: no library text in refusals; a /Parent that is no field node is not followed.
All hang-prone cases run in a child process with a hard timeout."""

import io
import subprocess
import sys
import textwrap
import zlib
from pathlib import Path

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name, Stream, String

from core.redaction import RedactionError
from formats import redact_budget as rb
from formats import redact_copy as rc
from formats.redact_pdf import redact_pdf

ROOT = Path(__file__).resolve().parent.parent
BOX = [(0, 0.0, 0.0, 1.0, 1.0)]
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


def _save(pdf):
    b = io.BytesIO()
    pdf.save(b)
    return b.getvalue()


def _pages(n=2):
    pdf = pikepdf.Pdf.new()
    font = pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))
    for _ in range(n):
        pg = pdf.make_indirect(Dictionary(Type=Name.Page, MediaBox=Array([0, 0, 300, 300]),
                                          Contents=pdf.make_stream(b"BT /F1 12 Tf 10 10 Td (hello) Tj ET"),
                                          Resources=Dictionary(Font=Dictionary(F1=font))))
        pdf.pages.append(pikepdf.Page(pg))
    return pdf


def _child(tmp_path, data, limit=60):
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
    pdf = _pages()
    pdf.pages[1].obj.Contents = _bomb_stream(pdf, 30)
    status, secs, msg = _child(tmp_path, _save(pdf), limit=30)
    assert status == "OK" and secs < 15, (status, secs, msg)


def test_bomb_300mib_in_a_kept_page_is_rastered_fast(tmp_path):
    pdf = _pages()
    pdf.pages[1].obj.Contents = _bomb_stream(pdf, 300)
    status, secs, msg = _child(tmp_path, _save(pdf), limit=40)
    assert status == "OK" and secs < 20, (status, secs, msg)


def test_bomb_in_a_form_of_a_kept_page_is_handled_fast(tmp_path):
    pdf = _pages()
    form = _bomb_stream(pdf, 300, Type=Name.XObject, Subtype=Name.Form, BBox=Array([0, 0, 10, 10]))
    pg = pdf.pages[1].obj
    pg.Resources.XObject = Dictionary(X0=form)
    pg.Contents = pdf.make_stream(b"/X0 Do")
    status, secs, msg = _child(tmp_path, _save(pdf), limit=40)
    assert status in ("OK", "REFUSED") and secs < 20, (status, secs, msg)


def test_limited_decode_refuses_over_the_stream_limit(monkeypatch):
    pdf = _pages()
    s = _bomb_stream(pdf, 3)
    monkeypatch.setattr(rb, "STREAM_LIMIT", 2 * 2 ** 20)
    with pytest.raises(rb.TooLarge):
        rb.decode_limited(s)
    monkeypatch.setattr(rb, "STREAM_LIMIT", 4 * 2 ** 20)
    rb.start()
    assert len(rb.decode_limited(s)) == 3 * 2 ** 20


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


def test_total_decode_budget_refuses_with_a_readable_message(monkeypatch):
    monkeypatch.setattr(rb, "TOTAL_LIMIT", 1500)
    pdf = _pages(4)
    for i in (1, 2, 3):
        pdf.pages[i].obj.Contents = pdf.make_stream(b"BT /F1 12 Tf 10 10 Td (" + b"x" * 700 + b") Tj ET")
    with pytest.raises(RedactionError) as ei:
        redact_pdf(_save(pdf), BOX)
    assert "zu komplex" in str(ei.value)


def test_time_budget_refuses_and_the_next_run_works(monkeypatch):
    monkeypatch.setattr(rb, "TIME_LIMIT", -1.0)
    pdf = _pages()
    with pytest.raises(RedactionError) as ei:
        redact_pdf(_save(pdf), BOX)
    assert "Zeitlimit" in str(ei.value)
    monkeypatch.setattr(rb, "TIME_LIMIT", 120.0)
    assert redact_pdf(_save(pdf), BOX)


def test_streaming_digest_equals_the_digest_of_the_decoded_bytes():
    import hashlib
    pdf = pikepdf.Pdf.new()
    raw = b"hello world " * 5000
    s = Stream(pdf, b"")
    s.write(zlib.compress(raw), filter=Name.FlateDecode)
    s = pdf.make_indirect(s)
    rb.start()
    assert hashlib.sha256(raw).hexdigest() in rc.stream_digests(s)


def test_tokeniser_cache_keeps_digests_not_the_bytes():
    rc._tokenised_usage.cache_clear()
    data = b"/F1 12 Tf (x) Tj " * 100
    rc._content_usage(data)
    assert rc._tokenised_usage.cache_info().currsize == 1
    assert not any(isinstance(k, bytes) and len(k) > 64 for k in rc._tokenised_usage.keys())


def test_tokeniser_is_not_applied_to_a_stream_over_the_limit(monkeypatch):
    called = []
    monkeypatch.setattr(rc.rcont, "used_resources", lambda d: called.append(1))
    monkeypatch.setattr(rc, "_TOKENISE_LIMIT", 100)
    with pytest.raises(rc.Doubt):
        rc._content_usage(b" " * 101)
    assert not called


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
    status, secs, msg = _child(tmp_path, _save(pdf), limit=40)
    assert status == "REFUSED" and secs < 15 and "Seiten" in msg, (status, secs, msg)


def test_many_widgets_with_one_parent_chain_are_linear(tmp_path):
    pdf = _pages()
    chain = None
    for d in range(64):
        ch = pdf.make_indirect(Dictionary(T=String(f"f{d}")))
        if chain is not None:
            ch.Parent = chain
        chain = ch
    ann = [pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, FT=Name.Tx, Rect=Array([0, 0, 10, 10]),
                                        Parent=chain, P=pdf.pages[1].obj)) for _ in range(30000)]
    pdf.pages[1].obj.Annots = Array(ann)
    status, secs, msg = _child(tmp_path, _save(pdf), limit=60)
    assert secs < 20, (status, secs, msg)


def test_many_pages_sharing_a_big_resource_dictionary_are_linear(tmp_path):
    pdf = _pages(1)
    font = pdf.pages[0].obj.Resources.Font.F1
    res = pdf.make_indirect(Dictionary(Font=pdf.make_indirect(Dictionary({f"/F{i}": font for i in range(20000)}))))
    for _ in range(3000):
        pg = pdf.make_indirect(Dictionary(Type=Name.Page, MediaBox=Array([0, 0, 612, 792]), Resources=res,
                                          Contents=pdf.make_stream(b"BT /F1 12 Tf (x) Tj ET")))
        pdf.pages.append(pikepdf.Page(pg))
    status, secs, msg = _child(tmp_path, _save(pdf), limit=60)
    assert secs < 20, (status, secs, msg)


def test_ocmds_sharing_one_big_ocgs_array_are_linear(tmp_path):
    pdf = _pages()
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
    status, secs, msg = _child(tmp_path, _save(pdf), limit=60)
    assert status == "OK" and secs < 15, (status, secs, msg)


def test_invalid_visibility_expression_names_its_category():
    pdf = _pages()
    a = pdf.make_indirect(Array([1, 2, 3]))
    ocmd = pdf.make_indirect(Dictionary(Type=Name.OCMD, VE=a))
    pg = pdf.pages[1].obj
    pg.Resources.Properties = Dictionary(M0=ocmd)
    pg.Contents = pdf.make_stream(b"/OC /M0 BDC EMC")
    with pytest.raises(RedactionError) as ei:
        redact_pdf(_save(pdf), BOX)
    assert str(ei.value) != "Seitenanalyse fehlgeschlagen." and "Sichtbarkeit" in str(ei.value)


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
    out = redact_pdf(_save(pdf), BOX)
    assert out and rc._work.n < rc._WORK_LIMIT // 4, rc._work.n


# --- F3: /MK /RC /AS --------------------------------------------------------------------------------

def _shared_field(extra_top=None, kid_extra=None):
    """Field node with one widget on the burned page 0 and one on the kept page 1."""
    pdf = _pages()
    top = pdf.make_indirect(Dictionary(FT=Name.Tx, T=String("top"), V=String("ZFLDvalue")))
    for k, v in (extra_top or {}).items():
        top["/" + k] = v
    kids = []
    for i in (0, 1):
        w = Dictionary(Type=Name.Annot, Subtype=Name.Widget, Rect=Array([10, 10, 100, 40]), F=4,
                       P=pdf.pages[i].obj, Parent=top)
        for k, v in (kid_extra or {}).items():
            w["/" + k] = v
        w = pdf.make_indirect(w)
        pdf.pages[i].obj.Annots = Array([w])
        kids.append(w)
    top.Kids = Array(kids)
    pdf.Root.AcroForm = pdf.make_indirect(Dictionary(Fields=Array([top])))
    return _save(pdf)


def _all_bytes(out: bytes) -> bytes:
    with pikepdf.open(io.BytesIO(out)) as p:
        b = io.BytesIO()
        p.save(b, object_stream_mode=pikepdf.ObjectStreamMode.disable,
               stream_decode_level=pikepdf.StreamDecodeLevel.generalized, compress_streams=False)
    return out + b.getvalue()


@pytest.mark.parametrize("key", ["MK", "RC", "AS"])
def test_mk_rc_as_of_a_field_shared_with_a_burned_widget_are_not_carried(key):
    val = {"MK": Dictionary(CA=String("ZMKcaption"), AC=String("ZMKalt"), RC=String("ZMKrollover")),
           "RC": String("ZRCrich"), "AS": Name("/ZASstate")}[key]
    data = _shared_field(extra_top={key: val}, kid_extra={key: val})
    out = redact_pdf(data, BOX)
    blob = _all_bytes(out)
    for needle in (b"ZMKcaption", b"ZMKalt", b"ZMKrollover", b"ZRCrich", b"ZASstate", b"ZFLDvalue"):
        assert needle not in blob, needle


def test_mk_of_an_independent_widget_is_kept():
    pdf = _pages()
    w = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, FT=Name.Btn, Ff=1 << 16, T=String("push"),
                                     Rect=Array([10, 10, 100, 40]), F=4, P=pdf.pages[1].obj,
                                     MK=Dictionary(CA=String("KEEPcaption"))))
    pdf.pages[1].obj.Annots = Array([w])
    pdf.Root.AcroForm = pdf.make_indirect(Dictionary(Fields=Array([w])))
    assert b"KEEPcaption" in _all_bytes(redact_pdf(_save(pdf), BOX))


# --- F4: layer names ---------------------------------------------------------------------------------

def _layer_doc(unlisted_key="PieceInfo"):
    pdf = pikepdf.Pdf.new()
    font = pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))
    ocg_b = pdf.make_indirect(Dictionary(Type=Name.OCG, Name=String("SECRET-LAYER-NAME")))
    ocg_k = pdf.make_indirect(Dictionary(Type=Name.OCG, Name=String("Ebene Eins")))
    ocmd = pdf.make_indirect(Dictionary(Type=Name.OCMD, OCGs=Array([ocg_b, ocg_k])))
    form = Stream(pdf, b"q Q")
    form.Type, form.Subtype, form.BBox = Name.XObject, Name.Form, Array([0, 0, 10, 10])
    form["/" + unlisted_key] = Dictionary(App=Dictionary(Private=Dictionary(Layer=ocg_b)))
    form = pdf.make_indirect(form)

    def res():
        return Dictionary(Font=Dictionary(F1=font), Properties=Dictionary(OB=ocg_b, OK=ocg_k, OM=ocmd),
                          XObject=Dictionary(X0=form))
    p0 = pdf.make_indirect(Dictionary(Type=Name.Page, MediaBox=Array([0, 0, 612, 792]), Resources=res(),
                                      Contents=pdf.make_stream(b"/OC /OB BDC BT /F1 12 Tf (burned) Tj ET EMC")))
    p1 = pdf.make_indirect(Dictionary(Type=Name.Page, MediaBox=Array([0, 0, 612, 792]), Resources=res(),
                                      Contents=pdf.make_stream(b"/X0 Do /OC /OK BDC EMC /OC /OM BDC BT /F1 12 Tf (kept) Tj ET EMC")))
    pdf.pages.append(pikepdf.Page(p0))
    pdf.pages.append(pikepdf.Page(p1))
    pdf.Root.OCProperties = Dictionary(OCGs=Array([ocg_b, ocg_k]), D=Dictionary())
    return _save(pdf)


@pytest.mark.parametrize("key", ["PieceInfo", "Parent", "Foo"])
def test_layer_name_does_not_survive_through_an_unlisted_key_of_a_kept_form(key):
    out = redact_pdf(_layer_doc(key), [(0, .1, .1, .9, .9)])
    blob = _all_bytes(out)
    assert b"SECRET-LAYER-NAME" not in blob and "SECRET-LAYER-NAME".encode("utf-16-be") not in blob
    assert b"Ebene Eins" in blob  # the layer the kept page itself uses keeps its name


def test_prove_refuses_a_named_layer_the_planner_took_for_shared(monkeypatch):
    """The proof does not trust the planner: with a planner that forgets the burned-only layers the check still fires."""
    monkeypatch.setattr(rc, "burned_only_ocgs", lambda *a, **k: frozenset())
    with pytest.raises(RedactionError) as ei:
        redact_pdf(_layer_doc("Foo"), [(0, .1, .1, .9, .9)])
    assert "Ebene" in str(ei.value)


# --- F5: messages, parent type ------------------------------------------------------------------------

def test_unreadable_pdf_message_has_no_library_text(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("LIBTEXT Maximum page tree depth reached")
    monkeypatch.setattr(pikepdf, "open", boom)
    with pytest.raises(RedactionError) as ei:
        redact_pdf(b"%PDF-1.4\n", BOX)
    assert "LIBTEXT" not in str(ei.value) and "page tree depth" not in str(ei.value)


def test_raster_failure_message_has_no_library_text(monkeypatch):
    import belegtool_compress.raster as raster

    def boom(*a, **k):
        raise RuntimeError("LIBTEXT pdfium says")
    monkeypatch.setattr(raster, "open_pdf", boom)
    with pytest.raises(RedactionError) as ei:
        redact_pdf(_save(_pages()), BOX)
    assert "LIBTEXT" not in str(ei.value)


def test_a_parent_that_is_no_field_node_is_not_followed():
    pdf = _pages()
    thread = pdf.make_indirect(Dictionary(I=Dictionary(Title=String("ZTHREADsecret"))))
    w = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, FT=Name.Tx, T=String("a"),
                                     Rect=Array([10, 10, 100, 40]), F=4, P=pdf.pages[1].obj, Parent=thread))
    pdf.pages[1].obj.Annots = Array([w])
    pdf.Root.AcroForm = pdf.make_indirect(Dictionary(Fields=Array([w])))
    assert b"ZTHREADsecret" not in _all_bytes(redact_pdf(_save(pdf), BOX))
