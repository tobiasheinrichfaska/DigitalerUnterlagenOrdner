# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit round 10 (2026-12-18).

F1/F2: shared (multiply referenced) structures must not make the redaction exponential or inflate the output; a
global work budget refuses a too complex file with a readable message instead of hanging.
F3: indirect scalars (name, string, number) are copied as direct values; no raw library error ever reaches the caller.
F4: the appearance streams of a field that also has a widget on a burned page are not carried.
F5: /Lang only as a strict language tag.  F6: refusal text for one field on a burned and a kept page."""

import io
import subprocess
import sys
import textwrap
from pathlib import Path

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name, Stream, String

from core.redaction import RedactionError
from formats import redact_copy as rc
from formats.redact_pdf import redact_pdf

BOX = [(0, 0.0, 0.0, 1.0, 1.0)]
ROOT = Path(__file__).resolve().parent.parent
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
        print("REFUSED", "%%.2f" %% (time.process_time() - t - library[0]), str(e))
""" % str(ROOT))


def _save(pdf):
    b = io.BytesIO()
    pdf.save(b)
    return b.getvalue()


def _pages(n=2):
    pdf = pikepdf.Pdf.new()
    for _ in range(n):
        pdf.add_blank_page(page_size=(300, 300))
    return pdf


def _assert_fast_and_small(tmp_path, data, limit=40):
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
    pdf = _pages()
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
    _assert_fast_and_small(tmp_path, _save(pdf))


def _nested(pdf, depth, fan, leaf):
    cur = pdf.make_indirect(leaf)
    for _ in range(depth):
        cur = pdf.make_indirect(Array([cur] * fan))
    return cur


def test_border_array_bomb_is_linear_and_not_inflated(tmp_path):
    pdf = _pages()
    a = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Square, Rect=Array([0, 0, 10, 10]),
                                     Border=_nested(pdf, 14, 3, Array([1, 2]))))
    pdf.pages[1].obj.Annots = Array([a])
    _assert_fast_and_small(tmp_path, _save(pdf))


def test_ocmd_ve_bomb_is_linear(tmp_path):
    pdf = _pages()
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
    _assert_fast_and_small(tmp_path, _save(pdf))


def test_colour_space_array_bomb_is_linear(tmp_path):
    pdf = _pages()
    cs = _nested(pdf, 14, 3, Array([Name.DeviceRGB]))
    page = pdf.pages[1].obj
    page.Resources = Dictionary(ColorSpace=Dictionary(CS0=cs))
    page.Contents = pdf.make_stream(b"/CS0 cs 1 0 0 sc 0 0 10 10 re f")
    _assert_fast_and_small(tmp_path, _save(pdf))


def test_colour_space_parameter_bomb_is_linear(tmp_path):
    pdf = _pages()
    attrs = pdf.make_indirect(Dictionary(Foo=_nested(pdf, 14, 3, Array([1, 2]))))
    cs = pdf.make_indirect(Array([Name.DeviceN, Array([Name.A]), Name.DeviceRGB,
                                  pdf.make_indirect(Dictionary(FunctionType=2, Domain=Array([0, 1]), N=1)), attrs]))
    page = pdf.pages[1].obj
    page.Resources = Dictionary(ColorSpace=Dictionary(CS0=cs))
    page.Contents = pdf.make_stream(b"/CS0 cs 1 sc 0 0 10 10 re f")
    _assert_fast_and_small(tmp_path, _save(pdf))


def test_work_budget_refuses_with_a_readable_message(monkeypatch):
    monkeypatch.setattr(rc, "_WORK_LIMIT", 40)
    pdf = _pages()
    a = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Square, Rect=Array([0, 0, 10, 10]),
                                     Border=_nested(pdf, 30, 1, Array([1, 2]))))
    pdf.pages[1].obj.Annots = Array([a])
    with pytest.raises(RedactionError) as ei:
        redact_pdf(_save(pdf), BOX)
    assert "zu komplex" in str(ei.value)


def test_shared_nested_array_keeps_its_values():
    pdf = _pages()
    shared = pdf.make_indirect(Array([Array([1, 2]), Array([3, 4])]))
    a = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Square, Rect=Array([0, 0, 10, 10]),
                                     Border=Array([shared, shared])))
    pdf.pages[1].obj.Annots = Array([a])
    out = redact_pdf(_save(pdf), BOX)
    with pikepdf.open(io.BytesIO(out)) as p:
        b = p.pages[1].obj.Annots[0].Border
        assert [[int(x) for x in e] for e in b[0]] == [[1, 2], [3, 4]]
        assert [[int(x) for x in e] for e in b[1]] == [[1, 2], [3, 4]]


# --- F3: indirect scalars -----------------------------------------------------------------------

def test_indirect_name_as_colour_space_entry():
    pdf = _pages()
    page = pdf.pages[1].obj
    page.Resources = Dictionary(ColorSpace=Dictionary(CS0=pdf.make_indirect(Name.DeviceRGB)))
    page.Contents = pdf.make_stream(b"/CS0 cs 1 0 0 sc 0 0 10 10 re f")
    out = redact_pdf(_save(pdf), BOX)
    with pikepdf.open(io.BytesIO(out)) as p:
        assert p.pages[1].obj.Resources.ColorSpace.CS0 == Name.DeviceRGB


def test_indirect_uri_string_in_link():
    pdf = _pages()
    act = pdf.make_indirect(Dictionary(S=Name.URI, URI=pdf.make_indirect(String("http://example.org/x"))))
    a = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Link, Rect=Array([1, 1, 50, 50]), A=act))
    pdf.pages[1].obj.Annots = Array([a])
    out = redact_pdf(_save(pdf), BOX)
    with pikepdf.open(io.BytesIO(out)) as p:
        assert str(p.pages[1].obj.Annots[0].A.URI) == "http://example.org/x"


def test_indirect_contents_string_in_annotation():
    pdf = _pages()
    a = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Text, Rect=Array([1, 1, 50, 50]),
                                     Contents=pdf.make_indirect(String("hallo"))))
    pdf.pages[1].obj.Annots = Array([a])
    out = redact_pdf(_save(pdf), BOX)
    with pikepdf.open(io.BytesIO(out)) as p:
        assert str(p.pages[1].obj.Annots[0].Contents) == "hallo"


def test_indirect_scalars_in_outline_and_labels():
    pdf = _pages(3)
    root = pdf.make_indirect(Dictionary(Type=Name.Outlines))
    item = pdf.make_indirect(Dictionary(Title=pdf.make_indirect(String("Kapitel 2")), Parent=root,
                                        Dest=Array([pdf.pages[1].obj, Name.Fit])))
    root.First = root.Last = item
    root.Count = 1
    pdf.Root.Outlines = root
    pdf.Root.PageLabels = Dictionary(Nums=Array([0, Dictionary(S=Name.D, P=pdf.make_indirect(String("A-")))]))
    out = redact_pdf(_save(pdf), BOX)
    with pikepdf.open(io.BytesIO(out)) as p:
        assert str(p.Root.Outlines.First.Title) == "Kapitel 2"


def test_unexpected_library_error_becomes_a_german_refusal_without_raw_text(monkeypatch):
    def boom(*a, **k):
        raise pikepdf.PdfError("parsed object: trailing data GEHEIM-Wert")
    monkeypatch.setattr(rc, "build_page", boom)
    pdf = _pages()
    with pytest.raises(RedactionError) as ei:
        redact_pdf(_save(pdf), [(1, 0.0, 0.0, 1.0, 1.0)])
    msg = str(ei.value)
    assert "GEHEIM" not in msg and "trailing" not in msg and "PdfError" not in msg


def test_unexpected_error_outside_the_copy_step_is_wrapped_too(monkeypatch):
    def boom(*a, **k):
        raise pikepdf.PdfError("trailing data GEHEIM-Wert")
    monkeypatch.setattr(rc, "plan_page", boom)
    pdf = _pages(3)
    with pytest.raises(RedactionError) as ei:
        redact_pdf(_save(pdf), BOX)
    assert "GEHEIM" not in str(ei.value) and "trailing" not in str(ei.value)


# --- F4 / F6: fields ----------------------------------------------------------------------------

def _ap(pdf, text):
    s = Stream(pdf, f"BT /Helv 12 Tf 2 4 Td ({text}) Tj ET".encode())
    s["/Type"] = Name.XObject
    s["/Subtype"] = Name.Form
    s["/BBox"] = Array([0, 0, 200, 20])
    s["/Resources"] = Dictionary(Font=Dictionary(Helv=Dictionary(Type=Name.Font, Subtype=Name.Type1,
                                                                 BaseFont=Name.Helvetica)))
    return Dictionary(N=pdf.make_indirect(s))


def _widget(pdf, page, parent, **kw):
    return pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, Rect=Array([10, 10, 200, 30]), F=4,
                                        P=page.obj, Parent=parent, **kw))


def test_ap_of_a_field_shared_with_a_burned_page_is_not_carried():
    pdf = _pages(3)
    p = pdf.make_indirect(Dictionary(FT=Name.Tx, T=String("n"), V=String("GEHEIMWERT")))
    ws = [_widget(pdf, pdf.pages[i], p, AP=_ap(pdf, "GEHEIMWERT")) for i in range(3)]
    p.Kids = Array(ws)
    for i in range(3):
        pdf.pages[i].obj.Annots = Array([ws[i]])
    pdf.Root.AcroForm = pdf.make_indirect(Dictionary(Fields=Array([p]), DA=String("/Helv 12 Tf 0 g")))
    out = redact_pdf(_save(pdf), [(1, 0.0, 0.0, 1.0, 1.0)])
    with pikepdf.open(io.BytesIO(out)) as o:
        for i in (0, 2):
            for a in o.pages[i].obj.Annots:
                assert "/AP" not in a and "/V" not in a
        assert o.Root.AcroForm.get("/NeedAppearances") is True
        flat = io.BytesIO()
        o.save(flat, object_stream_mode=pikepdf.ObjectStreamMode.disable,
               stream_decode_level=pikepdf.StreamDecodeLevel.generalized, compress_streams=False)
        assert b"GEHEIMWERT" not in flat.getvalue()


def test_ap_of_an_independent_field_on_a_kept_page_stays():
    pdf = _pages(3)
    w = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, Rect=Array([10, 10, 200, 30]), F=4,
                                     FT=Name.Tx, T=String("own"), V=String("BLEIBT"), AP=_ap(pdf, "BLEIBT"),
                                     P=pdf.pages[2].obj))
    pdf.pages[2].obj.Annots = Array([w])
    pdf.Root.AcroForm = pdf.make_indirect(Dictionary(Fields=Array([w]), DA=String("/Helv 12 Tf 0 g")))
    out = redact_pdf(_save(pdf), [(0, 0.0, 0.0, 1.0, 1.0)])
    with pikepdf.open(io.BytesIO(out)) as o:
        a = o.pages[2].obj.Annots[0]
        assert str(a.V) == "BLEIBT" and "/AP" in a


def test_same_widget_on_burned_and_kept_page_is_refused_with_the_way_out():
    pdf = _pages(3)
    w = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, Rect=Array([10, 10, 200, 30]), F=4,
                                     FT=Name.Tx, T=String("a"), V=String("GEHEIMWERT"), AP=_ap(pdf, "GEHEIMWERT")))
    pdf.pages[0].obj.Annots = Array([w])
    pdf.pages[1].obj.Annots = Array([w])
    pdf.Root.AcroForm = pdf.make_indirect(Dictionary(Fields=Array([w])))
    with pytest.raises(RedactionError) as ei:
        redact_pdf(_save(pdf), [(0, 0.0, 0.0, 1.0, 1.0)])
    msg = str(ei.value)
    assert "Dasselbe Formularfeld" in msg and "rasterize_all" in msg and "GEHEIMWERT" not in msg


# --- F5: /Lang ----------------------------------------------------------------------------------

@pytest.mark.parametrize("tag,kept", [
    ("de", True), ("de-DE", True), ("EN-us", True), ("zh-Hans-CN", True), ("es-419", True), ("fil", True),
    ("Max-Mustermann-Str", False), ("abcdefghij", False), ("de-DE-1996", False), ("de-x-private", False),
    ("de DE", False), ("d", False), ("", False),
])
def test_lang_only_as_strict_tag(tag, kept):
    assert bool(rc._LANG_TAG.fullmatch(tag)) is kept


def test_lang_free_text_is_dropped_in_the_result():
    pdf = _pages(2)
    pdf.Root.Lang = String("Rechnung-Mueller")
    out = redact_pdf(_save(pdf), [(0, 0.0, 0.0, 1.0, 1.0)])
    with pikepdf.open(io.BytesIO(out)) as o:
        assert "/Lang" not in o.Root
