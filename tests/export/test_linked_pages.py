# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit round 32: a healthy PDF whose pages link to each other (manual, slides).

pypdf's ``add_page`` clones every page a link leads to, recursively: from about 150 pages on
saving and splitting failed, the export silently contained no page of the document, and each
part of a split carried the pages its links lead to."""

import io
import re

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name

from core.api import CoreApi
from core.engine import RealEngine
from infra.pdf_pages import copy_pages
from tests.pdf_synth import make_pdf
from tests.helpers import pdfium_page_texts

N = 300


def _link_targets(data):
    """page index -> target page index of its internal links (None = leads nowhere)"""
    with pikepdf.open(io.BytesIO(data)) as pdf:
        index = {p.obj.objgen: i for i, p in enumerate(pdf.pages)}
        out = {}
        for i, p in enumerate(pdf.pages):
            for a in p.obj.get("/Annots", []):
                dest = a.get("/Dest")
                if dest is None and a.get("/A") is not None:
                    dest = a.A.get("/D")
                if dest is not None:
                    out.setdefault(i, []).append(
                        index.get(dest[0].objgen)
                        if isinstance(dest, Array) and isinstance(dest[0], Dictionary) else None)
        return out


def _chained(n=N, how="dest"):
    """Every page links to the next one; the last to the first."""
    with pikepdf.open(io.BytesIO(make_pdf(pages=n, link_uri=True))) as pdf:
        for i in range(n):
            target = pdf.pages[(i + 1) % n].obj
            link = Dictionary(Type=Name.Annot, Subtype=Name.Link, Rect=Array([72, 20, 200, 50]), P=pdf.pages[i].obj)
            if how == "dest":
                link.Dest = Array([target, Name.Fit])
            else:
                link.A = Dictionary(S=Name.GoTo, D=Array([target, Name.XYZ, 0, 800, 0]))
            pdf.pages[i].obj.Annots.append(pdf.make_indirect(link))
            if how == "bead":  # article threads chain the pages as well
                pdf.pages[i].obj.B = Array([pdf.make_indirect(Dictionary(Type=Name.Bead))])
        if how == "bead":
            beads = [p.obj.B[0] for p in pdf.pages]
            for i, bead in enumerate(beads):
                bead.P, bead.N, bead.V = pdf.pages[i].obj, beads[(i + 1) % n], beads[i - 1]
        buf = io.BytesIO()
        pdf.save(buf)
        return buf.getvalue()


def _session(tmp_path, *files):
    api = CoreApi()
    sid = api.open()["session"]
    paths = []
    for name, data in files:
        path = tmp_path / name
        path.write_bytes(data)
        paths.append(str(path))
    assert api.import_paths(sid, paths)["ok"]
    return api, sid


@pytest.mark.parametrize("how", ["dest", "goto", "bead"])
def test_export_keeps_every_page_and_the_links(tmp_path, how):
    api, sid = _session(tmp_path, ("Handbuch.pdf", _chained(how=how)), ("b.pdf", make_pdf(pages=2)))
    out = tmp_path / "out.pdf"
    res = api.export(sid, str(out), options={"toc": False, "index": False, "bookmarks": False})
    assert res["ok"] and not res.get("warning")
    data = out.read_bytes()
    assert pdfium_page_texts(data) == pdfium_page_texts(_chained()) + pdfium_page_texts(make_pdf(pages=2))
    targets = _link_targets(data)
    assert targets == {i: [(i + 1) % N] for i in range(N)}


def test_save_and_reopen_keep_every_page_and_the_links(tmp_path):
    data = _chained()
    api, sid = _session(tmp_path, ("Handbuch.pdf", data), ("b.pdf", make_pdf(pages=2)))
    path = tmp_path / "m.belegtool"
    assert api.save(sid, str(path))["ok"]
    again = CoreApi()
    res = again.open(path=str(path))
    assert res["ok"] and not res.get("warning")
    leaves = [n for n in again._sessions[res["session"]].document.root.iter() if not n.is_folder]
    assert [len(pdfium_page_texts(n.original_data)) for n in leaves] == [N, 2]
    assert pdfium_page_texts(leaves[0].original_data) == pdfium_page_texts(data)
    assert _link_targets(leaves[0].original_data) == {i: [(i + 1) % N] for i in range(N)}


@pytest.mark.parametrize("split_pages", [100, 7])
def test_page_level_split_export_has_all_pages(tmp_path, split_pages):
    api, sid = _session(tmp_path, ("Handbuch.pdf", _chained()))
    res = api.export(sid, str(tmp_path / "out.pdf"), options={"split_pages": split_pages, "split_level": "page"})
    assert res["ok"] and not res.get("warning")
    texts = [t for p in res["paths"] for t in pdfium_page_texts(open(p, "rb").read())]
    for wanted in pdfium_page_texts(_chained()):
        assert wanted in texts


def test_split_per_page_carries_only_the_own_page():
    data = make_pdf(pages=20, link_uri=True, link_goto=True, payload=20000)
    parts = RealEngine().split(data)
    assert [pdfium_page_texts(p) for p in parts] == [[t] for t in pdfium_page_texts(data)]
    assert sum(map(len, parts)) < 1.3 * len(data)
    assert all(len(p) < 30000 for p in parts)


def test_split_and_merge_of_a_long_linked_document():
    data = _chained()
    parts = RealEngine().split(data)
    assert len(parts) == N
    merged = RealEngine().merge([data, make_pdf(pages=1)])
    assert pdfium_page_texts(merged) == pdfium_page_texts(data) + pdfium_page_texts(make_pdf(pages=1))
    assert _link_targets(merged)[0] == [1]


@pytest.mark.parametrize("how", ["dest", "action"])
def test_the_parts_of_a_linked_form_have_no_dead_links(how):
    """Audit round 84: a form is split on a way of its own."""
    with pikepdf.open(io.BytesIO(_chained(3, how))) as pdf:
        field = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, FT=Name.Tx, T="a", Rect=Array([0, 0, 50, 50])))
        pdf.pages[0].obj.Annots.append(field)
        pdf.Root.AcroForm = Dictionary(Fields=Array([field]))
        buf = io.BytesIO()
        pdf.save(buf)
    assert [_link_targets(part) for part in RealEngine().split(buf.getvalue())] == [{}] * 3


@pytest.mark.parametrize("how", ["dest", "action"])
def test_a_page_selection_leaves_out_links_to_other_pages(how):
    from pypdf import PdfReader, PdfWriter
    writer = PdfWriter()
    copy_pages(writer, PdfReader(io.BytesIO(_chained(6, how))), [0, 1, 4])
    buf = io.BytesIO()
    writer.write(buf)
    assert pdfium_page_texts(buf.getvalue()) == [pdfium_page_texts(_chained(6, how))[i] for i in (0, 1, 4)]
    assert _link_targets(buf.getvalue()) == {0: [1]}
    with pikepdf.open(io.BytesIO(buf.getvalue())) as pdf:
        assert sum(1 for o in pdf.objects if isinstance(o, Dictionary) and o.get("/Type") == Name.Page) == 3
        assert all(any(a.get("/A") is not None for a in p.obj.Annots) for p in pdf.pages)  # URI links stay


def test_a_document_missing_in_the_export_is_reported(tmp_path, monkeypatch):
    import formats.toc_export as toc
    api, sid = _session(tmp_path, ("Handbuch.pdf", make_pdf(pages=3)), ("b.pdf", make_pdf(pages=2)))
    real = toc.append_document

    def broken(writer, data):
        if b"/Count 3" in data:
            raise RecursionError("x")
        return real(writer, data)

    monkeypatch.setattr(toc, "append_document", broken)
    res = api.export(sid, str(tmp_path / "out.pdf"))
    assert res["ok"]
    assert "Handbuch.pdf: Seiten fehlen im Export" in res["warning"].replace("Handbuch:", "Handbuch.pdf:")


def _with_direct_annotations(n=2):
    """Annotations written INTO the page (as fpdf2 does), not as objects of their own."""
    with pikepdf.open(io.BytesIO(make_pdf(pages=n))) as pdf:
        for i, page in enumerate(pdf.pages):
            look = pdf.make_stream(b"1 0 0 rg 0 0 200 60 re f")
            look.Type, look.Subtype, look.BBox = Name.XObject, Name.Form, Array([0, 0, 200, 60])
            page.obj.Annots = Array([
                Dictionary(Type=Name.Annot, Subtype=Name.FreeText, Rect=Array([100, 400, 300, 460]),
                           Contents="Bezahlt", DA="/Helv 12 Tf", AP=Dictionary(N=look)),
                Dictionary(Type=Name.Annot, Subtype=Name.Text, Rect=Array([10, 10, 30, 30]), Contents="Notiz"),
                Dictionary(Type=Name.Annot, Subtype=Name.Link, Rect=Array([72, 60, 200, 90]),
                           A=Dictionary(S=Name.URI, URI="https://example.com/")),
                Dictionary(Type=Name.Annot, Subtype=Name.Link, Rect=Array([72, 20, 200, 50]),
                           Dest=Array([pdf.pages[(i + 1) % n].obj, Name.Fit])),
            ])
        buf = io.BytesIO()
        pdf.save(buf)
        return buf.getvalue()


def _kinds(data):
    with pikepdf.open(io.BytesIO(data)) as pdf:
        return [[str(a.Subtype) + str(a.get("/Contents", "")) for a in p.obj.get("/Annots", [])] for p in pdf.pages]


@pytest.mark.parametrize("way", ["export", "save", "merge"])
def test_annotations_written_into_the_page_are_kept(tmp_path, way):
    """Audit round 33: they were dropped without a word."""
    data = _with_direct_annotations()
    expected = [["/FreeTextBezahlt", "/TextNotiz", "/Link", "/Link"]] * 2
    assert _kinds(data) == expected
    if way == "merge":
        out = RealEngine().merge([data, make_pdf(pages=1)])
    else:
        api, sid = _session(tmp_path, ("Rechnung.pdf", data), ("b.pdf", make_pdf(pages=1)))
        path = tmp_path / ("x.pdf" if way == "export" else "x.belegtool")
        if way == "export":
            assert api.export(sid, str(path), options={"toc": False, "index": False, "bookmarks": False})["ok"]
            out = path.read_bytes()
        else:
            assert api.save(sid, str(path))["ok"]
            again = CoreApi()
            doc = again._sessions[again.open(path=str(path))["session"]].document
            out = next(n for n in doc.root.iter() if not n.is_folder).original_data
    assert _kinds(out)[:2] == expected
    assert _link_targets(out)[0] == [1]


def test_an_annotation_that_cannot_be_adapted_is_copied_as_it_is(monkeypatch):
    import infra.pdf_pages as pages

    def broken(*_args):
        raise AttributeError("x")

    monkeypatch.setattr(pages, "_copy_annotation", broken)
    out = RealEngine().merge([make_pdf(pages=2, link_uri=True), make_pdf(pages=1)])
    assert _kinds(out) == [["/Link"], ["/Link"], []]


def _chained_open_actions(n=N):
    with pikepdf.open(io.BytesIO(make_pdf(pages=n))) as pdf:
        for i, page in enumerate(pdf.pages):
            page.obj.AA = Dictionary(O=pdf.make_indirect(
                Dictionary(S=Name.GoTo, D=Array([pdf.pages[(i + 1) % n].obj, Name.Fit]))))
        buf = io.BytesIO()
        pdf.save(buf)
        return buf.getvalue()


def test_pages_chained_by_open_actions_are_complete(tmp_path):
    api, sid = _session(tmp_path, ("a.pdf", _chained_open_actions()), ("b.pdf", make_pdf(pages=2)))
    assert api.save(sid, str(tmp_path / "x.belegtool"))["ok"]
    out = tmp_path / "x.pdf"
    res = api.export(sid, str(out), options={"toc": False, "index": False, "bookmarks": False})
    assert res["ok"] and not res.get("warning")
    assert len(pdfium_page_texts(out.read_bytes())) == N + 2


def _named_links(kind, n=4, size=(595, 842), form=False):
    """Links by NAME (LaTeX writes them so); every page to the next one. ``bytes``: UTF-8 names,
    ``both``: a name tree next to an unrelated old dictionary."""
    title = "Straße€" if kind == "bytes" else "k"
    with pikepdf.open(io.BytesIO(make_pdf(pages=n, size=size))) as pdf:
        dests = [Array([p.obj, Name.XYZ, 0, 800, 0]) for p in pdf.pages]
        if kind == "old":  # PDF 1.1: a dictionary in the catalog, names instead of strings
            pdf.Root.Dests = Dictionary({f"/k{i}": d for i, d in enumerate(dests)})
        elif kind == "latin":  # audit round 87: the same with names that are no UTF-8
            pdf.Root.Dests = Dictionary()
            for i, d in enumerate(dests):
                pdf.Root.Dests[f"/Kap\udce4{i}"] = d
        else:
            names = Array()
            for i, d in enumerate(dests):
                names.extend([pikepdf.String(f"{title}{i}".encode()), Dictionary(D=d) if i % 2 else d])
            pdf.Root.Names = Dictionary(Dests=Dictionary(Names=names))
            if kind == "tree":  # many names stand in branches
                pdf.Root.Names.Dests = Dictionary(Kids=Array([
                    pdf.make_indirect(Dictionary(Names=names[:4])), Dictionary(Kids=Array([Dictionary(Names=names[4:])]))]))
        if kind == "both":
            pdf.Root.Dests = Dictionary({"/x": dests[0]})
        if form:
            field = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, FT=Name.Tx, T="Feld",
                                                 V="Wert", Rect=Array([72, 100, 200, 120])))
            pdf.Root.AcroForm = Dictionary(Fields=Array([field]))
        for i, page in enumerate(pdf.pages):
            name = f"{title}{(i + 1) % n}"
            name = (Name("/" + name) if kind == "old" else pikepdf.Object.parse(b"/Kap#E4%d" % ((i + 1) % n))
                    if kind == "latin" else pikepdf.String(name.encode()))
            link = Dictionary(Type=Name.Annot, Subtype=Name.Link, Rect=Array([72, 20, 200, 50]))
            if kind == "goto":
                link.A = pdf.make_indirect(Dictionary(S=Name.GoTo, D=name))
            else:
                link.Dest = name
            page.obj.Annots = Array([pdf.make_indirect(link)])
            if form and i == 0:
                page.obj.Annots.append(field)
        buf = io.BytesIO()
        pdf.save(buf)
        return buf.getvalue()


@pytest.mark.parametrize("form", [False, True], ids=["plain", "form"])
@pytest.mark.parametrize("kind", ["dest", "goto", "old", "latin", "bytes", "both", "tree"])
def test_links_by_name_keep_their_target(tmp_path, kind, form):
    """Audit rounds 34 and 35. Two documents may use the same names for their own pages; a form in
    ANY document sends all of them down another copying path."""
    a, b = _named_links(kind), _named_links(kind, n=3, form=form)
    expected = {0: [1], 1: [2], 2: [3], 3: [0], 4: [5], 5: [6], 6: [4]}
    assert _link_targets(RealEngine().merge([a, b])) == expected
    api, sid = _session(tmp_path, ("a.pdf", a), ("b.pdf", b))
    out = tmp_path / "x.pdf"
    assert api.export(sid, str(out), options={"toc": False, "index": False, "bookmarks": False})["ok"]
    assert _link_targets(out.read_bytes()) == expected
    path = tmp_path / "x.belegtool"
    assert api.save(sid, str(path))["ok"]
    again = CoreApi()
    doc = again._sessions[again.open(path=str(path))["session"]].document
    leaves = [n.original_data for n in doc.root.iter() if not n.is_folder]
    assert [_link_targets(d) for d in leaves] == [{0: [1], 1: [2], 2: [3], 3: [0]}, {0: [1], 1: [2], 2: [0]}]


@pytest.mark.parametrize("form", [False, True], ids=["plain", "form"])
def test_an_unknown_name_and_a_page_number_are_harmless(form):
    with pikepdf.open(io.BytesIO(make_pdf(pages=3))) as pdf:
        for page, dest in zip(pdf.pages, (pikepdf.String("fehlt"), Array([2, Name.Fit]), Array([99, Name.Fit]))):
            page.obj.Annots = Array([Dictionary(Type=Name.Annot, Subtype=Name.Link,
                                                Rect=Array([0, 0, 9, 9]), Dest=dest)])
        buf = io.BytesIO()
        pdf.save(buf)
    merged = RealEngine().merge([_named_links("dest", 2, form=form), buf.getvalue()])
    assert _link_targets(merged)[3] == [4]  # „page 3“ of the own document, not of the merged one
    assert len(pdfium_page_texts(merged)) == 5


@pytest.mark.parametrize("how", ["dest", "goto"])
def test_an_internal_link_keeps_its_look(how):
    with pikepdf.open(io.BytesIO(_chained(2, how))) as pdf:
        for page in pdf.pages:
            link = page.obj.Annots[1]
            link.BS = Dictionary(W=2, S=Name.D, D=Array([6, 2]))
            look = pdf.make_stream(b"0 0 9 9 re f")
            look.Type, look.Subtype, look.BBox = Name.XObject, Name.Form, Array([0, 0, 9, 9])
            link.AP = Dictionary(N=look, D=look)
        buf = io.BytesIO()
        pdf.save(buf)
    merged = RealEngine().merge([buf.getvalue(), make_pdf(pages=1)])
    with pikepdf.open(io.BytesIO(merged)) as pdf:
        link = pdf.pages[0].obj.Annots[1]
        assert list(link.BS.D) == [6, 2] and "/D" in link.AP
    assert _link_targets(merged) == {0: [1], 1: [0]}


def _odd_page_tree(kind):
    """Three pages pikepdf and pdfium read, while pypdf counts fewer or refuses the page."""
    data = make_pdf(pages=3)
    with pikepdf.open(io.BytesIO(data)) as pdf:
        buf = io.BytesIO()
        pdf.save(buf, object_stream_mode=pikepdf.ObjectStreamMode.disable)
    with pikepdf.open(io.BytesIO(buf.getvalue())) as pdf:
        first = pdf.pages[0].obj.objgen[0]
    data = buf.getvalue()
    old, new = {
        "wrong type": (rb"/Type /Page\b", b"/Type /Font"),
        "no type": (rb"/Type /Page\b", b" " * 11),
        "root is a page": (rb"/Pages \d+ 0 R", b"/Pages %d 0 R" % first),
    }[kind]
    out, n = re.subn(old, new, data, count=1)
    assert n == 1 and len(pdfium_page_texts(buf.getvalue())) == 3
    return out


@pytest.mark.parametrize("form", [False, True], ids=["plain", "form"])
@pytest.mark.parametrize("kind", ["wrong type", "no type", "root is a page"])
def test_an_odd_page_tree_shifts_no_pages(tmp_path, kind, form):
    """Audit round 35: the second entry got the last page of the first one after reopening."""
    odd, good = _odd_page_tree(kind), _named_links("dest", n=2, form=form, size=(300, 300))
    api, sid = _session(tmp_path, ("odd.pdf", odd), ("good.pdf", good))
    want = pdfium_page_texts(make_pdf(pages=3)) + pdfium_page_texts(good)
    data, error = api._datev_upload_bytes(sid)
    assert not error and pdfium_page_texts(data) == want
    out = tmp_path / "x.pdf"
    res = api.export(sid, str(out), options={"toc": False, "index": False, "bookmarks": False})
    assert res["ok"] and not res.get("warning")
    assert pdfium_page_texts(out.read_bytes()) == want
    assert pdfium_page_texts(RealEngine().merge([odd, good])) == want
    path = tmp_path / "x.belegtool"
    assert api.save(sid, str(path))["ok"]
    again = CoreApi()
    res = again.open(path=str(path))
    assert res["ok"] and not res.get("warning")
    leaves = [n.original_data for n in again._sessions[res["session"]].document.root.iter() if not n.is_folder]
    assert [len(pdfium_page_texts(d)) for d in leaves] == [3, 2]


def test_an_unreadable_annotation_list_costs_only_the_annotations():
    from pypdf import PdfReader, PdfWriter
    with pikepdf.open(io.BytesIO(make_pdf(pages=2, link_uri=True))) as pdf:
        pdf.pages[0].obj.Annots = pdf.make_indirect(pdf.pages[0].obj.Annots)
        buf = io.BytesIO()
        pdf.save(buf, object_stream_mode=pikepdf.ObjectStreamMode.disable)
    with pikepdf.open(io.BytesIO(buf.getvalue())) as pdf:
        number = pdf.pages[0].obj.Annots.objgen[0]
    data = re.sub(rb"(\n%d 0 obj\s*)\[ " % number, rb"\1@@", buf.getvalue(), count=1)
    assert data != buf.getvalue()
    writer = PdfWriter()
    copy_pages(writer, PdfReader(io.BytesIO(data)))
    out = io.BytesIO()
    writer.write(out)
    assert pdfium_page_texts(out.getvalue()) == pdfium_page_texts(make_pdf(pages=2))
    assert _kinds(out.getvalue()) == [[], ["/Link"]]


@pytest.mark.parametrize("kind", ["wrong type", "root is a page"])
def test_page_count_is_the_one_the_preview_goes_by(kind):
    """A count of its own made the engine refuse every compressed version of such a document."""
    assert RealEngine().page_count(_odd_page_tree(kind)) == 3


def test_a_name_that_stands_for_a_page_number_means_the_own_document():
    """Audit round 36: next to a form it led to that page of the merged document."""
    with pikepdf.open(io.BytesIO(_named_links("dest", 3))) as pdf:
        pdf.Root.Names.Dests.Names = Array([pikepdf.String("k1"), Array([2, Name.Fit])])
        buf = io.BytesIO()
        pdf.save(buf)
    merged = RealEngine().merge([_named_links("dest", 2, form=True), buf.getvalue()])
    assert _link_targets(merged)[2] == [4]
