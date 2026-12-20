# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit round 2 (2026-12-18): the copy of the unaffected pages is a WHITELIST. A kept page's link
action, annotation or resource can name an object of a burned page under any key; nothing outside
the whitelisted vocabulary may be followed. Malformed page trees are refused. Plus a bounded fuzz
over random link/annotation/action graphs that all point at burned-page objects."""

import io
import random
import time

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name, String

from core.engine import RealEngine
from core.redaction import RedactionError

ENGINE = RealEngine()
BOX = [(0, 0.05, 0.05, 0.95, 0.95)]
SEC_V, SEC_T, SEC_A, SEC_P = "SECRETVAL-ABC123", "SECRETNAME-ABC", "SECRETANNOT-ABC", "SECRETPOPUP-ABC"
SEC_D, SEC_IMG, SEC_FORM, SEC_TXT = "SECRETDICT-ABC", "SECRETIMG-ABC", "SECRETFORM-ABC", "SECRETTEXT-ABC"
SECRETS = [SEC_V, SEC_T, SEC_A, SEC_P, SEC_D, SEC_IMG, SEC_FORM, SEC_TXT]


def _save(pdf):
    b = io.BytesIO()
    pdf.save(b)
    return b.getvalue()


def _font(pdf):
    return pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))


class World:
    """3 tiny pages; page 0 (burned) owns every secret object, pages 1 and 2 are kept."""

    def __init__(self, size=100):
        pdf = self.pdf = pikepdf.new()
        self.font = _font(pdf)
        mb = [0, 0, size, size]
        self.p = []
        for i in range(3):
            res = Dictionary(Font=Dictionary(F1=self.font))
            pg = Dictionary(Type=Name.Page, MediaBox=mb, Resources=res,
                            Contents=pdf.make_stream(f"BT /F1 8 Tf 5 50 Td ({SEC_TXT if i == 0 else 'keep%d' % i}) Tj ET".encode()))
            pdf.pages.append(pikepdf.Page(pg))
        p0, p1, p2 = (x.obj for x in pdf.pages)
        self.page0, self.page1, self.page2 = p0, p1, p2
        self.widget = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, FT=Name.Tx, T=String(SEC_T),
                                                   V=String(SEC_V), Rect=[5, 5, 50, 20], F=4, P=p0))
        self.note = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Text, Rect=[60, 5, 70, 15],
                                                 Contents=String(SEC_A), P=p0))
        self.popup = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Popup, Rect=[60, 20, 90, 40],
                                                  Contents=String(SEC_P), Parent=self.note, P=p0))
        self.note.Popup = self.popup
        self.extra = pdf.make_indirect(Dictionary(Foo=String(SEC_D)))
        img = pdf.make_stream(SEC_IMG.encode() * 4)
        img.Type, img.Subtype, img.Width, img.Height = Name.XObject, Name.Image, 4, 4
        img.ColorSpace, img.BitsPerComponent = Name.DeviceGray, 8
        self.img = img
        form = pdf.make_stream(f"BT /F1 6 Tf 1 1 Td ({SEC_FORM}) Tj ET".encode())
        form.Type, form.Subtype, form.BBox = Name.XObject, Name.Form, Array([0, 0, 50, 50])
        self.form = form
        p0.Annots = Array([self.widget, self.note, self.popup])
        p0.Foo = self.extra
        p0.Resources.XObject = Dictionary(Im1=img, Fm1=form)
        p0.Contents = pdf.make_stream(f"BT /F1 8 Tf 5 50 Td ({SEC_TXT}) Tj ET /Im1 Do /Fm1 Do".encode())
        pdf.Root.AcroForm = pdf.make_indirect(Dictionary(Fields=Array([self.widget])))
        self.targets = [self.widget, self.note, self.popup, self.extra, img, form, p0, p0.Contents]

    def link(self, action=None, **kw):
        d = Dictionary(Type=Name.Annot, Subtype=Name.Link, Rect=[1, 1, 30, 10], F=4, **kw)
        if action is not None:
            d.A = action
        return self.pdf.make_indirect(d)

    def keep_annots(self, *annots, page=1):
        (self.page1 if page == 1 else self.page2).Annots = Array(list(annots))

    def data(self):
        return _save(self.pdf)


def out_secrets(out, secrets=SECRETS):
    """Secrets found anywhere in the file: raw, every object's text form, decoded and raw stream bytes."""
    needles = [s.encode() for s in secrets]
    hits = set()
    with pikepdf.open(io.BytesIO(out)) as pdf:
        blobs = [out]
        for o in pdf.objects:
            try:
                blobs.append(o.unparse())
            except Exception:
                pass
            if isinstance(o, pikepdf.Stream):
                for rd in (o.read_bytes, o.read_raw_bytes):
                    try:
                        blobs.append(rd())
                    except Exception:
                        pass
    for s, n in zip(secrets, needles):
        if any(n in b for b in blobs):
            hits.add(s)
    return hits


def redact(data):
    return ENGINE.redact(data, BOX, False, ())  # NO markers: the normal UI path


# --- F1: actions of a kept page that name an object of a burned page --------------------------

def _actions(w):
    t = w.widget
    return {
        "reset": lambda: Dictionary(S=Name.ResetForm, Fields=Array([t])),
        "hide": lambda: Dictionary(S=Name.Hide, T=t),
        "hide_arr": lambda: Dictionary(S=Name.Hide, T=Array([t, w.note])),
        "uri_next": lambda: Dictionary(S=Name.URI, URI=String("http://x"), Next=Dictionary(S=Name.Hide, T=Array([t]))),
        "uri_next_arr": lambda: Dictionary(S=Name.URI, URI=String("http://x"), Next=Array([Dictionary(S=Name.ResetForm, Fields=Array([t]))])),
        "rendition": lambda: Dictionary(S=Name.Rendition, AN=w.note, OP=0),
        "ocg": lambda: Dictionary(S=Name.SetOCGState, State=Array([Name.OFF, t])),
        "thread": lambda: Dictionary(S=Name.Thread, D=w.extra, B=t),
        "goto_dict": lambda: Dictionary(S=Name.GoTo, D=Array([w.page0, Name.Fit]), Foo=t),
        "named_unknown": lambda: Dictionary(S=Name("/Evil"), Target=t, Fields=t, T=t, D=t),
        "js": lambda: Dictionary(S=Name.JavaScript, JS=String(SEC_D), Foo=t),
        "submit": lambda: Dictionary(S=Name.SubmitForm, F=t, Fields=Array([t])),
        "goto_embedded": lambda: Dictionary(S=Name.GoToE, T=t, D=t),
    }


@pytest.mark.parametrize("kind", sorted(_actions(World()).keys()))
def test_action_targets_on_burned_pages_are_never_followed(kind):
    w = World()
    w.keep_annots(w.link(_actions(w)[kind]()))
    out = redact(w.data())
    assert out_secrets(out) == set()


def test_annotation_level_keys_pointing_at_burned_objects_are_dropped():
    w = World()
    a = w.link(Dictionary(S=Name.URI, URI=String("http://ok")),
               AA=Dictionary(E=Dictionary(S=Name.Hide, T=w.widget)), Foo=w.widget, Parent=w.widget,
               Popup=w.popup, IRT=w.note, Dest=Array([w.page0, Name.Fit]), OC=w.extra, Evil=w.form, AP=w.extra)
    w.keep_annots(a)
    out = redact(w.data())
    assert out_secrets(out) == set()
    with pikepdf.open(io.BytesIO(out)) as pdf:
        annots = list(pdf.pages[1].obj.Annots)
        assert len(annots) == 1 and "/Foo" not in annots[0] and "/Evil" not in annots[0]
        assert str(annots[0].A.URI) == "http://ok"


def test_unknown_keys_of_page_resources_and_resource_objects_are_dropped():
    w = World()
    p1 = w.page1
    p1.Foo, p1.AA, p1.B, p1.Thumb = w.widget, w.extra, Array([w.note]), w.img
    p1.Resources.Evil = w.extra
    p1.Resources.Font.F1 = w.pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica,
                                                          Evil=w.widget, Foo=w.form))
    out = redact(w.data())
    assert out_secrets(out) == set()
    with pikepdf.open(io.BytesIO(out)) as pdf:
        pg = pdf.pages[1].obj
        assert "/Foo" not in pg and "/AA" not in pg and "/Evil" not in pg.Resources
        assert "/Evil" not in pg.Resources.Font.F1 and str(pg.Resources.Font.F1.BaseFont) == "/Helvetica"


def test_a_form_xobject_with_an_unknown_key_to_a_burned_object_is_cleaned():
    w = World()
    shared = w.pdf.make_stream(b"0 0 5 5 re f")
    shared.Type, shared.Subtype, shared.BBox = Name.XObject, Name.Form, Array([0, 0, 9, 9])
    shared.Evil, shared.Foo = w.widget, w.extra
    w.page1.Resources.XObject = Dictionary(Fx=shared)
    w.page1.Contents = w.pdf.make_stream(b"/Fx Do")
    out = redact(w.data())
    assert out_secrets(out) == set()
    with pikepdf.open(io.BytesIO(out)) as pdf:
        fx = pdf.pages[1].obj.Resources.XObject.Fx
        assert "/Evil" not in fx and "/Foo" not in fx and fx.read_bytes() == b"0 0 5 5 re f"


# --- vocabulary: what a kept page keeps ------------------------------------------------------

def test_whitelisted_annotations_survive_and_unknown_subtypes_go():
    w = World()
    uri = w.link(Dictionary(S=Name.URI, URI=String("http://kept.example/")))
    note = w.pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Text, Rect=[1, 1, 9, 9], Contents=String("KEEP-NOTE")))
    movie = w.pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Movie, Rect=[1, 1, 9, 9], Contents=String("KEEP-MOVIE")))
    fa = w.pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.FileAttachment, Rect=[1, 1, 9, 9], Contents=String("KEEP-FA")))
    w.keep_annots(uri, note, movie, fa)
    out = redact(w.data())
    with pikepdf.open(io.BytesIO(out)) as pdf:
        subs = sorted(str(a.Subtype) for a in pdf.pages[1].obj.Annots)
    assert subs == ["/Link", "/Text"]


def test_javascript_and_unknown_actions_are_removed_but_a_link_to_a_kept_page_is_remapped():
    w = World()
    js = w.link(Dictionary(S=Name.JavaScript, JS=String("app.alert(1)")))
    goto_kept = w.link(Dictionary(S=Name.GoTo, D=Array([w.page2, Name.Fit])))
    goto_burned = w.link(Dictionary(S=Name.GoTo, D=Array([w.page0, Name.Fit])))
    w.keep_annots(js, goto_kept, goto_burned)
    out = redact(w.data())
    assert b"app.alert" not in out and out_secrets(out) == set()
    with pikepdf.open(io.BytesIO(out)) as pdf:
        annots = list(pdf.pages[1].obj.Annots)
        assert len(annots) == 1
        dest = annots[0].A.D
        assert dest[0].objgen == pdf.pages[2].obj.objgen and str(dest[1]) == "/Fit"


def test_widget_of_a_kept_page_keeps_its_value_and_a_burned_widget_is_gone():
    w = World()
    kept = w.pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, FT=Name.Tx, T=String("kept"),
                                          V=String("KEEPVALUE"), Rect=[1, 1, 50, 20], F=4,
                                          A=Dictionary(S=Name.JavaScript, JS=String("x")), AA=Dictionary()))
    w.keep_annots(kept)
    w.pdf.Root.AcroForm.Fields = Array([w.widget, kept])
    out = redact(w.data())
    assert out_secrets(out) == set()
    with pikepdf.open(io.BytesIO(out)) as pdf:
        fields = list(pdf.Root.AcroForm.Fields)
        assert [str(f.T) for f in fields] == ["kept"] and str(fields[0].V) == "KEEPVALUE"
        assert "/A" not in fields[0] and "/AA" not in fields[0]


# --- F2: page tree --------------------------------------------------------------------------

def _incremental(data, pdf, objs):
    """``data`` plus an incremental update that rewrites ``objs`` of ``pdf``. A plain ``save`` cannot produce a broken
    page tree: qpdf 12.4 (pikepdf >= 10.18) repairs ``/Count`` and the tree while writing."""
    out = io.BytesIO()
    out.write(data + b"\n")
    offsets = {}
    for obj in objs:
        num = obj.objgen[0]
        offsets[num] = out.tell()
        out.write(b"%d 0 obj\n%s\nendobj\n" % (num, obj.unparse(resolved=True)))
    xref = out.tell()
    out.write(b"xref\n")
    for num in sorted(offsets):
        out.write(b"%d 1\n%010d 00000 n \n" % (num, offsets[num]))
    prev = int(data.rsplit(b"startxref", 1)[1].split()[0])
    size = max(int(pdf.trailer.Size), max(offsets) + 1)
    out.write(b"trailer\n<< /Size %d /Root %d 0 R /Prev %d >>\nstartxref\n%d\n%%%%EOF\n"
              % (size, pdf.Root.objgen[0], prev, xref))
    return out.getvalue()


def _tree_case(name):
    data = World().data()
    with pikepdf.open(io.BytesIO(data)) as pdf:
        pages = pdf.Root.Pages
        kids = pages.Kids
        added = []
        if name == "dup":
            kids.append(kids[0])
        elif name == "null":
            pages.Kids = Array([None] + list(kids))
        elif name == "count":
            pages.Count = 1
        elif name == "junk":
            added = [pdf.make_indirect(Dictionary(Foo=1))]
            pages.Kids = Array([kids[0], added[0], kids[1], kids[2]])
        elif name == "cycle":
            kids.append(pages)
        elif name == "inner_count":
            added = [pdf.make_indirect(Dictionary(Type=Name.Pages, Kids=Array([kids[0], kids[1]]), Count=99,
                                                  Parent=pages))]
            pages.Kids = Array([added[0], kids[2]])
        return _incremental(data, pdf, [pages] + added)


@pytest.mark.parametrize("name", ["dup", "null", "count", "junk", "cycle", "inner_count"])
def test_malformed_page_tree_is_refused_never_half_redacted(name):
    data = _tree_case(name)
    with pytest.raises(RedactionError):
        redact(data)


def test_duplicate_page_object_message_names_the_defect():
    with pytest.raises(RedactionError, match="Seitenbaum"):
        redact(_tree_case("dup"))


# --- fuzz -----------------------------------------------------------------------------------

_KEYS = ["A", "AA", "Dest", "Fields", "T", "D", "Next", "AN", "OC", "Thread", "TA", "Win", "F", "IRT", "Popup",
         "Parent", "Foo", "AP", "Kids", "P", "Pg", "Obj", "SD", "State", "B", "Evil", "Resources", "Contents",
         "Annots", "V", "DV", "Opt", "MK", "Group", "Thumb", "Metadata", "OCGs", "JS", "URI", "Rect"]
_ACTIONS = ["URI", "GoTo", "ResetForm", "Hide", "SetOCGState", "Rendition", "Thread", "JavaScript", "SubmitForm",
            "Named", "GoToE", "Launch", "ImportData", "Movie", "Sound", "GoTo3DView", "Evil"]
_SUBTYPES = ["Link", "Text", "FreeText", "Widget", "Popup", "Highlight", "Stamp", "FileAttachment", "Movie", "Screen",
             "Square", "Ink", "Redact", "Evil"]


def _val(rng, w, depth=0):
    r = rng.random()
    if r < 0.5 or depth > 2:
        return rng.choice(w.targets)
    if r < 0.65:
        return Array([_val(rng, w, depth + 1) for _ in range(rng.randint(1, 3))])
    if r < 0.8:
        return Array([rng.choice([w.page0, w.page2, w.page1]), Name.Fit])
    return _dict(rng, w, depth + 1)


def _dict(rng, w, depth=0):
    d = Dictionary(S=Name("/" + rng.choice(_ACTIONS)))
    for _ in range(rng.randint(1, 4)):
        d[Name("/" + rng.choice(_KEYS))] = _val(rng, w, depth)
    if rng.random() < 0.4:
        d.URI = String("http://fuzz.example/")
    return d


def _fuzz_world(seed):
    rng = random.Random(seed)
    w = World()
    for page in (1, 2):
        annots = []
        for _ in range(rng.randint(1, 4)):
            a = Dictionary(Type=Name.Annot, Subtype=Name("/" + rng.choice(_SUBTYPES)), Rect=[1, 1, 30, 10], F=4)
            for _ in range(rng.randint(0, 4)):
                a[Name("/" + rng.choice(_KEYS))] = _val(rng, w)
            if rng.random() < 0.7:
                a.A = _dict(rng, w)
            annots.append(w.pdf.make_indirect(a))
        (w.page1 if page == 1 else w.page2).Annots = Array(annots)
        pg = w.page1 if page == 1 else w.page2
        for _ in range(rng.randint(0, 3)):
            k = rng.choice([k for k in _KEYS if k not in ("Contents", "Resources", "Annots", "Parent", "Group", "Kids")])
            pg[Name("/" + k)] = _val(rng, w)
        if rng.random() < 0.5:
            pg.Resources[Name("/" + rng.choice(_KEYS))] = _val(rng, w)
        if rng.random() < 0.5:
            w.font[Name("/" + rng.choice(_KEYS))] = _val(rng, w)
    return w.data()


def test_fuzz_random_link_annotation_action_graphs_never_leak_a_burned_page_object():
    deadline = time.monotonic() + 70
    ran = refused = 0
    for seed in range(250):
        if time.monotonic() > deadline:
            break
        data = _fuzz_world(seed)
        try:
            out = redact(data)
        except RedactionError:
            refused += 1  # fail closed is acceptable, a leak is not
            ran += 1
            continue
        ran += 1
        assert out_secrets(out) == set(), f"seed {seed} leaked {out_secrets(out)}"
    assert ran >= 100, f"only {ran} fuzz cases ran in the time budget"
    assert refused <= ran // 4, f"{refused}/{ran} refused: the whitelist should cope instead of giving up"
