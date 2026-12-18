# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit round 7: outline group titles, page-label prefixes, URI outline entries, non-numeric /Count."""

import io

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name, String

from core.redaction import RedactionError
from formats import redact_copy as rc
from formats.redact_pdf import redact_pdf
from tests.redact_support import leaks

SEC = "ZQSECRETZQ"
TOP = [(1, 0.0, 0.0, 1.0, 1.0)]  # burns page 1 of 5


def _save(pdf):
    b = io.BytesIO()
    pdf.save(b)
    return b.getvalue()


def _doc(n=5):
    pdf = pikepdf.Pdf.new()
    for _ in range(n):
        pdf.add_blank_page(page_size=(612, 792))
    return pdf


def _item(pdf, title, dest=None, **kw):
    d = Dictionary(Title=String(title))
    if dest is not None:
        d["/Dest"] = dest
    for k, v in kw.items():
        d["/" + k] = v
    return pdf.make_indirect(d)


def _link(pdf, parent, items):
    for i, it in enumerate(items):
        it.Parent = parent
        if i:
            it.Prev = items[i - 1]
        if i < len(items) - 1:
            it.Next = items[i + 1]
    parent.First, parent.Last = items[0], items[-1]


def _outline(pdf, top_items):
    root = pdf.make_indirect(Dictionary(Type=Name.Outlines))
    _link(pdf, root, top_items)
    root.Count = len(top_items)
    pdf.Root.Outlines = root


def _titles(out):
    pdf = pikepdf.open(io.BytesIO(out))
    res = []

    def walk(node):
        while node is not None:
            res.append(str(node.Title))
            walk(node.get("/First"))
            node = node.get("/Next")

    top = pdf.Root.get("/Outlines")
    if top is not None:
        walk(top.get("/First"))
    return res


def _group_doc(kept_child_first=True):
    pdf = _doc()
    P = [p.obj for p in pdf.pages]
    grp = _item(pdf, SEC + "-GROUP")
    burned = _item(pdf, "child-burned", Array([P[1], Name.Fit]))
    kept = _item(pdf, "child-kept", Array([P[3], Name.Fit]))
    _link(pdf, grp, [kept, burned] if kept_child_first else [burned, kept])
    grp.Count = 2
    tail = _item(pdf, "tail-kept", Array([P[2], Name.Fit]))
    _outline(pdf, [grp, tail])
    return _save(pdf)


@pytest.mark.parametrize("kept_first", [True, False])
def test_group_title_dissolves_when_a_descendant_pointed_at_a_burned_page(kept_first):
    out = redact_pdf(_group_doc(kept_first), TOP)
    assert leaks(out, [SEC]) == {}
    assert _titles(out) == ["child-kept", "tail-kept"]


def test_nested_group_above_a_burned_grandchild_dissolves_too():
    pdf = _doc()
    P = [p.obj for p in pdf.pages]
    outer, inner = _item(pdf, SEC + "-OUTER"), _item(pdf, "inner-clean")
    burned = _item(pdf, "b", Array([P[1], Name.Fit]))
    kept = _item(pdf, "k", Array([P[3], Name.Fit]))
    _link(pdf, inner, [burned])
    _link(pdf, outer, [inner, kept])
    _outline(pdf, [outer])
    out = redact_pdf(_save(pdf), TOP)
    assert leaks(out, [SEC]) == {}
    assert _titles(out) == ["k"]  # inner has nothing left, the outer group is tainted by its burned descendant


def test_group_of_only_kept_entries_stays():
    pdf = _doc()
    P = [p.obj for p in pdf.pages]
    grp = _item(pdf, "group-ok")
    _link(pdf, grp, [_item(pdf, "a", Array([P[2], Name.Fit])), _item(pdf, "b", Array([P[3], Name.Fit]))])
    _outline(pdf, [grp])
    assert _titles(redact_pdf(_save(pdf), TOP)) == ["group-ok", "a", "b"]


def test_prove_outline_refuses_a_group_title_of_a_dissolved_group():
    src = pikepdf.open(io.BytesIO(_group_doc()))
    kept = rc.KeptPages({src.pages[i].obj.objgen: i for i in (0, 2, 3, 4)})
    kept.named = {}
    dst = pikepdf.new()
    for _ in range(5):
        dst.add_blank_page()
    top = dst.make_indirect(Dictionary(Type=Name.Outlines))
    leak = dst.make_indirect(Dictionary(Title=String(SEC + "-GROUP"), Parent=top))
    top.First = top.Last = leak
    dst.Root.Outlines = top
    rc.prove_outline(dst, {1})  # old signature: only the targets are checked
    with pytest.raises(RedactionError):
        rc.prove_outline(dst, {1}, src, kept)


def test_prove_outline_accepts_a_correct_result():
    src_bytes = _group_doc()
    src = pikepdf.open(io.BytesIO(src_bytes))
    kept = rc.KeptPages({src.pages[i].obj.objgen: i for i in (0, 2, 3, 4)})
    kept.named = {}
    dst = pikepdf.open(io.BytesIO(redact_pdf(src_bytes, TOP)))
    rc.prove_outline(dst, {1}, src, kept)


# --- F2: page-label prefix ------------------------------------------------------------------

def _labels(out):
    pdf = pikepdf.open(io.BytesIO(out))
    nums = pdf.Root.PageLabels.Nums
    flat = {int(nums[i]): {str(k): v for k, v in nums[i + 1].items()} for i in range(0, len(nums), 2)}
    pdf.close()
    return flat


def test_label_prefix_of_a_range_that_begins_on_a_burned_page_is_dropped_for_the_whole_range():
    pdf = _doc()
    pdf.Root.PageLabels = Dictionary(Nums=Array([0, Dictionary(S=Name.r), 1, Dictionary(S=Name.D, P=String(SEC + "-"), St=1)]))
    out = redact_pdf(_save(pdf), TOP)
    assert leaks(out, [SEC]) == {}
    flat = _labels(out)
    assert all("/P" not in v for v in flat.values())
    assert flat[1]["/S"] == Name.D and int(flat[1].get("/St", 1)) == 1


def test_label_prefix_of_a_range_beginning_on_a_kept_page_stays_and_numbering_continues():
    pdf = _doc()
    pdf.Root.PageLabels = Dictionary(Nums=Array([0, Dictionary(S=Name.D, P=String("Anh-"))]))
    out = redact_pdf(_save(pdf), TOP)
    flat = _labels(out)
    assert str(flat[0]["/P"]) == "Anh-"
    assert str(flat[2]["/P"]) == "Anh-" and int(flat[2]["/St"]) == 3


def test_label_range_after_a_burned_start_counts_from_st():
    pdf = _doc()
    pdf.Root.PageLabels = Dictionary(Nums=Array([1, Dictionary(S=Name.D, P=String(SEC + "-"), St=7)]))
    out = redact_pdf(_save(pdf), TOP)
    assert leaks(out, [SEC]) == {}
    flat = _labels(out)
    assert flat[1]["/S"] == Name.D and int(flat[1]["/St"]) == 7
    assert "/P" not in flat[1]


# --- F3: URI entries, /Count ----------------------------------------------------------------

def test_uri_outline_entry_keeps_its_title_and_action():
    pdf = _doc()
    P = [p.obj for p in pdf.pages]
    uri = _item(pdf, "web", A=Dictionary(S=Name.URI, URI=String("http://example.org/x"), Evil=String(SEC)))
    gt = _item(pdf, "goto-burned", A=Dictionary(S=Name.GoTo, D=Array([P[1], Name.Fit])))
    launch = _item(pdf, "launch", A=Dictionary(S=Name.Launch, F=String("cmd.exe")))
    _outline(pdf, [uri, gt, launch, _item(pdf, "k", Array([P[2], Name.Fit]))])
    out = redact_pdf(_save(pdf), TOP)
    assert _titles(out) == ["web", "k"]
    doc = pikepdf.open(io.BytesIO(out))
    first = doc.Root.Outlines.First
    assert str(first.A.URI) == "http://example.org/x" and "/Evil" not in first.A
    assert leaks(out, [SEC, "cmd.exe"]) == {}


@pytest.mark.parametrize("count", [String("abc"), Name.Foo, Array([1])])
def test_non_numeric_count_is_ignored_not_refused(count):
    pdf = _doc()
    P = [p.obj for p in pdf.pages]
    grp = _item(pdf, "grp")
    grp.Count = count
    _link(pdf, grp, [_item(pdf, "k", Array([P[2], Name.Fit]))])
    _outline(pdf, [grp])
    out = redact_pdf(_save(pdf), TOP)
    assert _titles(out) == ["grp", "k"]
    o = pikepdf.open(io.BytesIO(out))
    assert int(o.Root.Outlines.First.Count) == -1  # closed, recomputed


# --- speed: the same stream is tokenised once, a shared resource is dry-run once ----------------

def test_content_usage_is_cached_but_never_shared_between_callers(monkeypatch):
    calls = []
    real = rc.rcont.used_resources
    monkeypatch.setattr(rc.rcont, "used_resources", lambda d: calls.append(d) or real(d))
    rc._tokenised_usage.cache_clear()
    data = b"/F1 12 Tf (x) Tj /Im1 Do"
    a = rc._content_usage(data)
    a["/Font"].add("/Evil")  # callers mutate their result (usage() does)
    b = rc._content_usage(data)
    assert len(calls) == 1 and "/Evil" not in b["/Font"] and b["/XObject"] == {"/Im1"}


def test_shared_resources_are_dry_run_once_per_document(monkeypatch):
    pdf = _doc(4)
    form = pdf.make_stream(b"0 0 m 5 5 l S")
    form.Type, form.Subtype, form.BBox = Name.XObject, Name.Form, Array([0, 0, 10, 10])
    form.Resources = Dictionary()
    for p in pdf.pages:
        p.obj.Resources = Dictionary(XObject=Dictionary(Fm1=form))
        p.obj.Contents = pdf.make_stream(b"/Fm1 Do")
    src = pikepdf.open(io.BytesIO(_save(pdf)))
    seen = []
    real = rc.Walker.clone

    def spy(self, spec, obj):
        if self.dry and spec == "xobject":
            seen.append(obj.objgen)
        return real(self, spec, obj)

    monkeypatch.setattr(rc.Walker, "clone", spy)
    verified = set()
    for i in range(4):
        rc.plan_page(src, i, verified)
    assert len(seen) == 1
