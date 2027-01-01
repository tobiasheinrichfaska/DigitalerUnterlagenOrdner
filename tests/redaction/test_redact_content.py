# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""The content-stream tokeniser: a name counts only as the operand of its operator, anything incomplete is
``Unparseable``; its cache holds digests, is safe across threads and does not outlive a redaction."""
import io
import random
import threading

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name

from core.redaction import RedactionError
from formats import redact_content as rcont, redact_copy as rc
from formats.redact_pdf import redact_pdf
from redact_pdf_parts import PAGE_2, random_image, save_pdf, text_doc, two_pages_with_text


# --- audit round 4
# --- F1: tokeniser ----------------------------------------------------------------------------
@pytest.mark.parametrize("content,expected", [
    (b"/Im0 Do", {"/XObject": {"/Im0"}}),
    (b"(path /Im0 here) Tj", {}),
    (b"% /Im0 Do\n/F1 12 Tf", {"/Font": {"/F1"}}),
    (b"<2f496d30> Tj /F1 12 Tf", {"/Font": {"/F1"}}),
    (b"(a (nested /Im0) \\) /Im1) Tj /Im2 Do", {"/XObject": {"/Im2"}}),
    (b"/GS1 gs /Sh1 sh /CS1 cs /CS2 CS", {"/ExtGState": {"/GS1"}, "/Shading": {"/Sh1"},
                                          "/ColorSpace": {"/CS1", "/CS2"}}),
    (b"/Pattern cs 0.1 0.2 /P1 scn /P2 SCN", {"/ColorSpace": {"/Pattern"}, "/Pattern": {"/P1", "/P2"}}),
    (b"/OC /MC0 BDC EMC /Span << /MCID 0 >> BDC EMC /Tag /MC1 DP", {"/Properties": {"/MC0", "/MC1"}}),
    (b"/Im#30 Do", {"/XObject": {"/Im0"}}),
    (b"[ (x /Im9) 5 ] TJ /F2 1 Tf", {"/Font": {"/F2"}}),
    (b"q BI /W 1 /H 1 /BPC 8 /CS /G ID \x00 /Im7 Do EI Q /Im1 Do", {"/XObject": {"/Im1"}}),
    (b"BI /W 1 /H 1 /BPC 8 /CS /CS3 ID \x00\x01 EI", {"/ColorSpace": {"/CS3"}}),
    (b"/Im0 /Im1 Do", {"/XObject": {"/Im1"}}),
])
def test_tokeniser_counts_names_only_as_operands_of_the_matching_operator(content, expected):
    got = {k: v for k, v in rcont.used_resources(content).items() if v}
    assert got == expected


@pytest.mark.parametrize("content", [b"(unterminated /Im0 Do", b"BI /W 1 ID \x00 no end", b"<< /A /Im0 Do",
                                     b"[ /Im0 Do", b"<41 /Im0 Do"])
def test_tokeniser_refuses_what_it_cannot_parse(content):
    with pytest.raises(rcont.Unparseable):
        rcont.used_resources(content)


# --- audit round 5
def test_inherit_usage_never_tokenises_an_image_or_other_non_content_stream():
    pdf = two_pages_with_text(1)
    im = random_image(pdf, "jpeg")
    shading = pdf.make_stream(b"\x00\x01\x02")
    shading.ShadingType = 4
    out = rc._inherit_usage("/XObject", im)
    assert all(not v for v in out.values())
    assert all(not v for v in rc._inherit_usage("/Pattern", shading).values())
    assert all(not v for v in rc._inherit_usage("/Shading", shading).values())


# --- Fuzz: inline images ------------------------------------------------------------------------------
_DECOYS = [b"EI", b"xEI", b"EIx", b" EI\x00", b" EI\xff\xfe", b"/Evil Do", b"/Evil gs", b"(", b")", b"<<", b">>", b"%",
           b"/Evil BDC", b"\nEI\x80", b"\tEI\x01 ", b"BI", b"ID", b"[", b"]", b"/F9 Tf"]


def _blob(rnd):
    parts = []
    for _ in range(rnd.randrange(0, 12)):
        parts.append(rnd.choice(_DECOYS) if rnd.random() < 0.6 else bytes(rnd.randrange(256) for _ in range(rnd.randrange(1, 9))))
    return b"".join(parts)


def _terminates_early(blob):
    """True if the scanner may end the image inside ``blob`` (a genuine ambiguity, not a bug)."""
    probe = b"ID " + blob + b" EI Q"
    first = rcont._find_ei(probe, 3)
    return first != len(probe) - 2


@pytest.mark.parametrize("seed", range(300))
def test_names_in_the_inline_image_data_block_never_count(seed):
    rnd = random.Random(seed)
    blob = _blob(rnd)
    stream = b"q BI /W 1 /H 1 /BPC 8 /CS /G ID " + blob + b"\nEI Q /Real Do /F1 12 Tf"
    try:
        early = _terminates_early(blob)
    except rcont.Unparseable:  # audit round 72: maybe the end, maybe not - nothing is concluded then
        with pytest.raises(rcont.Unparseable):
            rcont.used_resources(stream)
        return
    if early:
        pytest.skip("data legitimately contains a terminator")
    got = rcont.used_resources(stream)
    assert got["/XObject"] == {"/Real"}
    assert got["/Font"] == {"/F1"}
    assert all(not got[c] for c in ("/ExtGState", "/Properties", "/Shading", "/Pattern"))


@pytest.mark.parametrize("seed", range(300))
def test_random_content_with_inline_images_never_raises_anything_but_unparseable(seed):
    rnd = random.Random(1000 + seed)
    toks = [b"BI", b"ID", b"EI", b"/W 4", b"/CS /G", b"q", b"Q", b"(str)", b"(un", b"<41>", b"<<", b">>", b"[", b"]",
            b"%c\n", b"/N Do", b"/F Tf", b"12", b"\x00\xff", b"BDC", b"/OC", b"cs", b"sc", b"{", b"}"]
    data = b" ".join(rnd.choice(toks) if rnd.random() < 0.8 else _blob(rnd) for _ in range(rnd.randrange(1, 40)))
    try:
        out = rcont.used_resources(data)
    except rcont.Unparseable:
        return
    assert set(out) == set(rcont.CATS)


# --- audit round 7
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
    pdf = text_doc(4)
    form = pdf.make_stream(b"0 0 m 5 5 l S")
    form.Type, form.Subtype, form.BBox = Name.XObject, Name.Form, Array([0, 0, 10, 10])
    form.Resources = Dictionary()
    for p in pdf.pages:
        p.obj.Resources = Dictionary(XObject=Dictionary(Fm1=form))
        p.obj.Contents = pdf.make_stream(b"/Fm1 Do")
    src = pikepdf.open(io.BytesIO(save_pdf(pdf)))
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


# --- audit round 8
def test_tokeniser_cache_is_empty_after_a_redaction():
    pdf = text_doc()
    pdf.pages[1].obj.Contents = pdf.make_stream(b"0 0 m 5 5 l S")
    rc._tokenised_usage.cache_clear()
    redact_pdf(save_pdf(pdf), PAGE_2)
    assert rc._tokenised_usage.cache_info().currsize == 0


def test_tokeniser_cache_is_empty_after_a_failed_redaction():
    pdf = text_doc()
    pdf.pages[1].obj.Contents = pdf.make_stream(b"0 0 m 5 5 l S")
    rc._tokenised_usage.cache_clear()
    rc._content_usage(b"/F1 12 Tf (x) Tj")
    with pytest.raises(RedactionError):
        redact_pdf(save_pdf(pdf), [(99, 0.0, 0.0, 1.0, 1.0)])
    assert rc._tokenised_usage.cache_info().currsize == 0


# --- audit round 11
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


# --- audit 2026-12-21
class _ClearedMeanwhile(dict):
    """Lets another thread's ``cache_clear`` run right after the eviction looked at the size: without a
    lock it empties the dict at once; with the lock it has to wait until the eviction is done."""

    def __init__(self, cache, items):
        super().__init__(items)
        self.cache, self.other = cache, None

    def __len__(self):
        n = super().__len__()
        if self.other is None and n:
            self.other = threading.Thread(target=self.cache.cache_clear)
            self.other.start()
            self.other.join(0.5)
        return n


def test_eviction_survives_a_cache_clear_from_another_thread():
    cache = rc._UsageCache(maxsize=1)
    first = cache(b"q Q")
    cache._d = _ClearedMeanwhile(cache, cache._d)
    out = cache(b"0 0 m 1 1 l S")             # needs an eviction; raised StopIteration before
    assert isinstance(out, tuple)
    cache._d.other.join(30)
    assert not cache._d.other.is_alive()
    assert cache.keys() == []                 # the clear still happened, after the eviction
    assert first == cache(b"q Q")             # and the cache keeps working


def test_concurrent_use_and_clear_never_raise():
    cache = rc._UsageCache(maxsize=4)
    errors, stop = [], threading.Event()
    streams = [b"%d 0 m S" % i for i in range(40)]

    def use():
        try:
            while not stop.is_set():
                for s in streams:
                    cache(s)
        except BaseException as e:  # noqa: BLE001 - any failure is the finding
            errors.append(e)

    def clear():
        try:
            while not stop.is_set():
                cache.cache_clear()
                cache.keys()
                cache.cache_info()
        except BaseException as e:  # noqa: BLE001
            errors.append(e)

    workers = [threading.Thread(target=use) for _ in range(3)] + [threading.Thread(target=clear)]
    for t in workers:
        t.start()
    stop.wait(1.5)
    stop.set()
    for t in workers:
        t.join(10)
    assert errors == []
    assert len(cache.keys()) <= 4
