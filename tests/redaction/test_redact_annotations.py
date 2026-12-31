# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Annotations and actions of the kept pages are a whitelist: links to kept pages are remapped, everything that could
reach a burned page is dropped, independent stamps keep their own text."""
import io
import random
import time

import pikepdf
import pypdfium2 as pdfium
import pytest
from pikepdf import Array, Dictionary, Name, String
from PIL import ImageChops

from core.redaction import RedactionError
from formats.redact_pdf import redact_pdf
from helpers import pdfium_locked
from redact_pdf_parts import (
    assert_clean, blank_pages, BOX, build_annots, ENGINE, out_secrets, PAGE_1, redact, save_pdf, SEC_D,
    three_blank_pages, TOP_STRIP, World,
)


# --- structural audit 2026-12-18
def _annots(out, page):
    with pikepdf.open(io.BytesIO(out)) as pdf:
        return {str(a.get("/Contents", "")): {k: (a[k].get("/Contents") if isinstance(a[k], Dictionary) else a[k])
                                              for k in ("/IRT", "/Popup", "/Parent") if k in a}
                for a in pdf.pages[page].obj.get("/Annots", [])}


def test_annotation_chains_never_reach_a_burned_page():
    out = ENGINE.redact(build_annots(), BOX, False, ())
    assert_clean(out)
    one = _annots(out, 1)
    assert "/IRT" not in one["KEEP-REPLY"]
    assert str(one["KEEP-NOTE2"]["/Popup"]) == "KEEP-POPUP2" and str(one["KEEP-POPUP2"]["/Parent"]) == "KEEP-NOTE2"
    assert "/Parent" not in one["KEEP-STRAY"]
    assert str(_annots(out, 2)["KEEP-REPLY2"]["/IRT"]) == "KEEP-REPLY"  # among kept pages it stays


# --- audit round 2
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


# --- audit round 9
@pdfium_locked
def _render(data, i):
    d = pdfium.PdfDocument(data)
    try:
        return d[i].render(scale=1, may_draw_forms=True).to_pil().convert("RGB")
    finally:
        d.close()


def test_equal_stamp_text_on_two_pages_is_not_refused():
    pdf = three_blank_pages()
    for i in (0, 1):
        a = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Stamp, Rect=Array([10, 10, 60, 60]),
                                         Contents=String("Bezahlt")))
        pdf.pages[i].obj.Annots = Array([a])
    out = redact_pdf(save_pdf(pdf), TOP_STRIP)
    with pikepdf.open(io.BytesIO(out)) as p:
        assert len(p.pages) == 3
        assert str(p.pages[1].obj.Annots[0].Contents) == "Bezahlt"


def test_one_stamp_object_on_a_kept_and_a_burned_page_stays_on_the_kept_page():
    pdf = three_blank_pages()
    a = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Stamp, Rect=Array([10, 10, 60, 60]),
                                     Contents=String("Bezahlt")))
    for i in (0, 1):
        pdf.pages[i].obj.Annots = Array([a])
    out = redact_pdf(save_pdf(pdf), TOP_STRIP)
    with pikepdf.open(io.BytesIO(out)) as p:
        assert str(p.pages[1].obj.Annots[0].Contents) == "Bezahlt"
        assert "/Annots" not in p.pages[0].obj


def test_annots_without_ap_keep_their_look_when_the_document_had_an_acroform():
    pdf = three_blank_pages()
    for i in (0, 1):
        a = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Square, Rect=Array([20, 20, 120, 120]),
                                         C=Array([1, 0, 0]), IC=Array([0, 1, 0]), F=4))
        pdf.pages[i].obj.Annots = Array([a])
    pdf.Root.AcroForm = Dictionary(Fields=Array([]), NeedAppearances=True)
    data = save_pdf(pdf)
    out = redact_pdf(data, TOP_STRIP)
    assert ImageChops.difference(_render(data, 1), _render(out, 1)).getbbox() is None
    with pikepdf.open(io.BytesIO(out)) as p:
        assert "/AcroForm" in p.Root


def test_no_acroform_is_invented_when_the_original_had_none():
    pdf = three_blank_pages()
    a = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Square, Rect=Array([20, 20, 120, 120])))
    pdf.pages[1].obj.Annots = Array([a])
    out = redact_pdf(save_pdf(pdf), TOP_STRIP)
    with pikepdf.open(io.BytesIO(out)) as p:
        assert "/AcroForm" not in p.Root


# --- audit round 10
def test_indirect_uri_string_in_link():
    pdf = blank_pages()
    act = pdf.make_indirect(Dictionary(S=Name.URI, URI=pdf.make_indirect(String("http://example.org/x"))))
    a = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Link, Rect=Array([1, 1, 50, 50]), A=act))
    pdf.pages[1].obj.Annots = Array([a])
    out = redact_pdf(save_pdf(pdf), PAGE_1)
    with pikepdf.open(io.BytesIO(out)) as p:
        assert str(p.pages[1].obj.Annots[0].A.URI) == "http://example.org/x"


def test_indirect_contents_string_in_annotation():
    pdf = blank_pages()
    a = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Text, Rect=Array([1, 1, 50, 50]),
                                     Contents=pdf.make_indirect(String("hallo"))))
    pdf.pages[1].obj.Annots = Array([a])
    out = redact_pdf(save_pdf(pdf), PAGE_1)
    with pikepdf.open(io.BytesIO(out)) as p:
        assert str(p.pages[1].obj.Annots[0].Contents) == "hallo"
