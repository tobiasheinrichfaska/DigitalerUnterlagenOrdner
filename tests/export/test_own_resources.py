# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""A page cut out of a file whose pages share ONE list of resources carries only what it draws
itself (audit round 84): otherwise every single receipt went out with the scans of all others."""
import io

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name

import formats.own_resources as own
from core.api import CoreApi
from core.engine import RealEngine
from services.render import render_pdf_to_images
from tests.pdf_support import import_files, pdf_file

WHOLE = [{"page": 0, "x0": 0, "y0": 0, "x1": 1, "y1": 1}]


def shared_list(pages=4, form=False):
    """One list of resources for all pages: per page a picture, a pattern and a soft mask of its own."""
    pdf = pikepdf.new()
    pictures, patterns, states = Dictionary(), Dictionary(), Dictionary()
    for i in range(pages):
        def secret(kind, **entries):
            return pdf.make_stream(entries.pop("data", b"") + f"% {kind}-{i}-".encode(), **entries)
        pictures[f"/I{i}"] = pdf.make_stream(f"PICTURE-{i}-".encode().ljust(2500, bytes([40 * i])), Type=Name.XObject, Subtype=Name.Image,
                                             Width=50, Height=50, BitsPerComponent=8, ColorSpace=Name.DeviceGray)
        patterns[f"/P{i}"] = secret("PATTERN", data=b"0 0 1 rg 0 0 5 5 re f ", Type=Name.Pattern, PatternType=1, PaintType=1,
                                    TilingType=1, BBox=Array([0, 0, 10, 10]), XStep=10, YStep=10, Resources=Dictionary())
        group = secret("STATE", data=b"0.5 g 0 0 600 850 re f ", Type=Name.XObject, Subtype=Name.Form, BBox=Array([0, 0, 600, 850]),
                       Resources=Dictionary(), Group=Dictionary(S=Name.Transparency, CS=Name.DeviceGray))
        states[f"/G{i}"] = Dictionary(SMask=Dictionary(S=Name.Luminosity, G=group))
    shared = pdf.make_indirect(Dictionary(XObject=pdf.make_indirect(pictures), Pattern=pdf.make_indirect(patterns), ExtGState=states, Font=Dictionary(
        F=Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))))
    for i in range(pages):
        pdf.add_blank_page(page_size=(595, 842))
        page = pdf.pages[i].obj
        page.Resources = shared
        page.Contents = pdf.make_stream(
            f"BT /F 20 Tf 50 750 Td (Seite {i}) Tj ET q 300 0 0 300 50 400 cm /I{i} Do Q "
            f"/Pattern cs /P{i} scn 50 100 200 200 re f /G{i} gs 0 g 300 100 200 200 re f".encode())
    if form:
        field = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, FT=Name.Tx, T="a", V="x", Rect=[10, 10, 90, 30]))
        pdf.pages[0].obj.Annots = Array([field])
        pdf.Root.AcroForm = Dictionary(Fields=Array([field]))
    return saved(pdf)


def saved(pdf):
    out = io.BytesIO()
    pdf.save(out)
    return out.getvalue()


def secrets_in(data):
    """The numbers of the pages whose picture, pattern or mask is in the file, per kind."""
    found = {"PICTURE": set(), "PATTERN": set(), "STATE": set()}
    with pikepdf.open(io.BytesIO(data)) as pdf:
        streams = [o.read_bytes() for o in pdf.objects if isinstance(o, pikepdf.Stream) and o.get("/Type") != Name.ObjStm]
    for kind, numbers in found.items():
        numbers.update(i for i in range(9) if any(f"{kind}-{i}-".encode() in s for s in streams))
    return found


def only(*numbers):
    return dict.fromkeys(("PICTURE", "PATTERN", "STATE"), set(numbers))


def looks(data):
    return [image.tobytes() for image in render_pdf_to_images(data, 50)]


@pytest.mark.parametrize("form", [False, True])
@pytest.mark.parametrize("size", [1, 3])
def test_a_split_part_holds_only_its_own_pages(size, form):
    data = shared_list(form=form)
    parts = RealEngine().split_chunks(data, size)
    assert [secrets_in(part) for part, _ in parts] == [only(*range(at, min(at + size, 4))) for at in range(0, 4, size)]
    assert [look for part, _ in parts for look in looks(part)] == looks(data)


def with_boxes(data, of_all):
    """Every page gets a box to tick whose look has no list of its own, or names the list of all pages."""
    pdf = pikepdf.open(io.BytesIO(data))
    fields = []
    for i, page in enumerate(pdf.pages):
        form = dict(Type=Name.XObject, Subtype=Name.Form, BBox=Array([0, 0, 20, 20]), **({"Resources": page.obj.Resources} if of_all else {}))
        look = Dictionary(Yes=pdf.make_stream(b"1 0 0 rg 0 0 9 9 re f", **form), Off=pdf.make_stream(b"", **form))
        fields.append(pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, FT=Name.Btn, T=f"k{i}", F=4, AS=Name.Yes,
                                                   Rect=[10, 10, 30, 30], AP=Dictionary(N=look))))
        page.obj.Annots = Array([fields[-1]])
    pdf.Root.AcroForm = Dictionary(Fields=Array(fields))
    return saved(pdf)


@pytest.mark.parametrize("of_all", [False, True])
def test_the_look_of_a_field_holds_no_other_page_either(of_all):
    """Audit round 85."""
    data = with_boxes(shared_list(), of_all)
    parts = RealEngine().split(data)
    assert [secrets_in(part) for part in parts] == [only(i) for i in range(4)]
    assert [look for part in parts for look in looks(part)] == looks(data)


@pytest.mark.parametrize("name, spelled", [("/Bild %d", b"/Bild#20%d"), ("/Ü%d", b"/#C3#9C%d"), ("/\udcdc%d", b"/\xdc%d")])
def test_a_picture_is_found_however_it_is_named(name, spelled):
    pdf = pikepdf.open(io.BytesIO(shared_list(3)))
    pictures = pdf.pages[0].obj.Resources.XObject
    for i, page in enumerate(pdf.pages):
        pictures[name % i] = pictures[f"/I{i}"]
        del pictures[f"/I{i}"]
        page.Contents = pdf.make_stream(page.Contents.read_bytes().replace(b"/I%d" % i, spelled % i))
    data = saved(pdf)
    parts = RealEngine().split(data)
    assert [secrets_in(part) for part in parts] == [only(i) for i in range(3)]
    assert [look for part in parts for look in looks(part)] == looks(data)


def test_a_list_of_patterns_only_is_cut_down_for_each_page_alone():
    pdf = pikepdf.open(io.BytesIO(shared_list(3)))
    del pdf.pages[0].obj.Resources["/XObject"], pdf.pages[0].obj.Resources["/Font"]
    for i, page in enumerate(pdf.pages):
        page.Contents = pdf.make_stream(f"/Pattern cs /P{i} scn 50 100 200 200 re f".encode())
    assert [secrets_in(part)["PATTERN"] for part in RealEngine().split(saved(pdf))] == [{0}, {1}, {2}]


@pytest.mark.parametrize("form", [False, True])
def test_an_export_cut_within_a_document_holds_only_its_own_pages(tmp_path, form):
    data = shared_list(form=form)
    api, sid, _ = import_files(pdf_file(tmp_path, data))
    done = api.export(sid, str(tmp_path / "x.pdf"), None, {"split_pages": 2, "split_level": "page", "toc": False})
    assert done["ok"], done
    parts = sorted(p for p in tmp_path.glob("x*.pdf"))
    assert [secrets_in(p.read_bytes()) for p in parts] == [only(0, 1), only(2, 3)]


def test_a_page_blackened_after_the_split_is_nowhere_else(tmp_path):
    api, sid, answer = import_files(pdf_file(tmp_path, shared_list()))
    api.dispatch(sid, {"type": "Split", "node_id": answer["tree"]["children"][0]["id"]})
    page = api._sessions[sid].document.root.children[2]
    ask = api.redact(sid, page.id, WHOLE)
    assert api.redact(sid, page.id, WHOLE, confirmation=ask["confirmation"])["ok"]
    assert api.save(sid, str(tmp_path / "x.belegtool"))["ok"]
    assert secrets_in((tmp_path / "x.belegtool").read_bytes()) == only(0, 1, 3)


def test_a_document_split_by_an_older_version_loses_the_foreign_pictures_on_opening(tmp_path, monkeypatch):
    data, path = shared_list(), str(tmp_path / "old.belegtool")
    with monkeypatch.context() as old:
        old.setattr(own._List, "cut", lambda self: 0)
        api, sid, answer = import_files(pdf_file(tmp_path, data))
        api.dispatch(sid, {"type": "Split", "node_id": answer["tree"]["children"][0]["id"]})
        assert api.save(sid, path)["ok"]
    new = CoreApi()
    opened = new.open(path=path)
    assert opened["ok"] and not opened.get("warning"), opened
    leaves = [n.original_data for n in new._sessions[opened["session"]].document.root.children]
    assert [secrets_in(leaf)["PICTURE"] for leaf in leaves] == [{0}, {1}, {2}, {3}]
    assert [look for leaf in leaves for look in looks(leaf)] == looks(data)


def lender(kind):
    """A page on which something without a list of its own draws with the page's list."""
    pdf = pikepdf.open(io.BytesIO(shared_list(1)))
    page = pdf.pages[0].obj
    borrower = dict(Type=Name.XObject, Subtype=Name.Form, BBox=Array([0, 0, 100, 100]))
    if kind == "form":
        page.Resources.XObject["/X"] = pdf.make_stream(b"/I0 Do /G0 gs", **borrower)
        page.Contents = pdf.make_stream(b"/X Do")
    elif kind == "annotation":
        page.Annots = Array([Dictionary(Type=Name.Annot, Subtype=Name.Stamp, Rect=[0, 0, 100, 100],
                                        AP=Dictionary(N=pdf.make_stream(b"/I0 Do", **borrower)))])
        page.Contents = pdf.make_stream(b"")
    elif kind == "letters":
        page.Resources.Font["/T"] = Dictionary(Type=Name.Font, Subtype=Name.Type3, FontBBox=[0, 0, 9, 9], FontMatrix=[1, 0, 0, 1, 0, 0],
                                               CharProcs=Dictionary(a=pdf.make_stream(b"/I0 Do")), FirstChar=97, LastChar=97, Widths=[9],
                                               Encoding=Dictionary(Differences=Array([97, Name("/a")])))
        page.Contents = pdf.make_stream(b"BT /T 9 Tf (a) Tj ET")
    elif kind in ("mask", "tile"):
        inner = dict(borrower) if kind == "mask" else dict(Type=Name.Pattern, PatternType=1, PaintType=1, TilingType=1,
                                                           BBox=Array([0, 0, 100, 100]), XStep=100, YStep=100)
        inner = pdf.make_stream(b"100 0 0 100 0 0 cm /I0 Do", Group=Dictionary(S=Name.Transparency, CS=Name.DeviceGray), **inner)
        page.Resources.ExtGState["/M"] = Dictionary(SMask=Dictionary(S=Name.Luminosity, G=inner) if kind == "mask" else Name("/None"))
        page.Resources.Pattern["/None" if kind == "mask" else "/M"] = inner
        page.Contents = pdf.make_stream(b"/M gs 0 0 90 90 re f" if kind == "mask" else b"/Pattern CS /M SCN 9 w 0 0 m 90 90 l S")
    elif kind == "form of a form":
        form = dict(borrower, Resources=Dictionary(XObject=Dictionary()))
        form["Resources"].XObject["/Y"] = pdf.make_stream(b"/I0 Do", **borrower)
        page.Resources.XObject["/X"] = pdf.make_stream(b"/Y Do", **form)
        page.Contents = pdf.make_stream(b"/X Do")
    elif kind == "broken":
        page.Contents = pdf.make_stream(b"q 9 0 0 9 0 0 cm /I0 Do ( unfinished")
    return saved(pdf)


@pytest.mark.parametrize("kind", ["form", "annotation", "letters", "broken", "mask", "tile", "form of a form"])
def test_what_something_else_on_the_page_draws_with_stays(kind):
    (part, _), = RealEngine().split_chunks(lender(kind), 1)
    assert secrets_in(part)["PICTURE"] == {0}
    if kind == "form":
        assert secrets_in(part)["STATE"] == {0}


def test_a_form_that_names_its_own_picture_keeps_no_other_of_that_name():
    """Every page calls its picture /I in a form of its own; the list of the pages knows another /I."""
    pdf = pikepdf.open(io.BytesIO(shared_list(3)))
    pictures = pdf.pages[0].obj.Resources.XObject
    for i in range(2):
        pictures[f"/X{i}"] = pdf.make_stream(b"/I Do", Type=Name.XObject, Subtype=Name.Form, BBox=Array([0, 0, 100, 100]),
                                             Resources=Dictionary(XObject=Dictionary(I=pictures[f"/I{i}"])))
        pdf.pages[i].Contents = pdf.make_stream(b"/X%d Do" % i)
    pictures["/I"] = pictures["/I2"]
    assert [secrets_in(part)["PICTURE"] for part in RealEngine().split(saved(pdf))] == [{0}, {1}, {2}]


def test_a_form_without_a_list_may_mean_either_list_around_it():
    """Viewers differ here: what one of them shows must not get lost."""
    pdf = pikepdf.open(io.BytesIO(shared_list(3)))
    form = dict(Type=Name.XObject, Subtype=Name.Form, BBox=Array([0, 0, 100, 100]))
    pictures = pdf.pages[0].obj.Resources.XObject
    pictures["/I"] = pictures["/I0"]
    pictures["/X"] = pdf.make_stream(b"/Y Do", Resources=Dictionary(XObject=Dictionary(
        I=pictures["/I1"], Y=pdf.make_stream(b"/I Do", **form))), **form)
    pdf.pages[0].Contents = pdf.make_stream(b"/X Do")
    assert secrets_in(RealEngine().split(saved(pdf))[0])["PICTURE"] == {0, 1}


def test_the_look_of_a_field_is_cut_down_on_a_page_without_a_list():
    pdf = pikepdf.open(io.BytesIO(with_boxes(shared_list(2), True)))
    for page in pdf.pages:
        page.obj.Resources = Dictionary()
        page.Contents = pdf.make_stream(b"")
    assert [secrets_in(part) for part in RealEngine().split(saved(pdf))] == [only()] * 2


@pytest.mark.parametrize("steps", [50_000, 3])
def test_forms_that_draw_each_other_in_circles_come_to_an_end(steps, monkeypatch):
    monkeypatch.setattr(own, "_MAX_STEPS", steps)
    pdf = pikepdf.open(io.BytesIO(shared_list(2)))
    pictures = pdf.pages[0].obj.Resources.XObject
    for name, text in (("/A", b"/B Do"), ("/B", b"/A Do /C Do"), ("/C", b"/A Do /I0 Do")):
        pictures[name] = pdf.make_stream(text, Type=Name.XObject, Subtype=Name.Form, BBox=Array([0, 0, 9, 9]))
    pdf.pages[0].Contents = pdf.make_stream(b"/A Do")
    first, _ = RealEngine().split(saved(pdf))
    assert secrets_in(first)["PICTURE"] == ({0} if steps > 3 else {0, 1})  # too much to follow: left as it is


def test_a_page_that_unpacks_too_large_is_not_read(monkeypatch):
    monkeypatch.setattr(own, "_MAX_CONTENT", 50)
    parts = RealEngine().split(shared_list(2))
    assert [secrets_in(part) for part in parts] == [only(0, 1)] * 2


def test_a_form_that_cannot_be_read_keeps_its_own_list(monkeypatch):
    """Audit round 88: only the page's list was known to stay whole."""
    pdf = pikepdf.open(io.BytesIO(shared_list(2)))
    pictures = pdf.pages[0].obj.Resources.XObject
    pictures["/X"] = pdf.make_stream(b"/I Do".ljust(200), Type=Name.XObject, Subtype=Name.Form, BBox=Array([0, 0, 9, 9]),
                                     Resources=Dictionary(XObject=Dictionary(I=pdf.make_stream(b"PICTURE-7-", Type=Name.XObject))))
    pdf.pages[0].Contents = pdf.make_stream(b"/X Do")
    monkeypatch.setattr(own, "_MAX_CONTENT", 100)
    assert 7 in secrets_in(RealEngine().split(saved(pdf))[0])["PICTURE"]


@pytest.mark.parametrize("data", [b"%PDF-1.4 kaputt", b""])
def test_what_cannot_be_opened_comes_back_as_it_is(data):
    assert own.without_foreign_resources(data) == data
