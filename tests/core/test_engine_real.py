# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Integration tests: RealEngine + commands on actual PDFs."""

from core.engine import RealEngine
from core.model import Document, Node
from core.commands import Compress, Rotate, apply
from helpers import create_valid_pdf

ENGINE = RealEngine()


def leaf_doc(data) -> Document:
    leaf = Node(name="a", id="a", pdf_length=1, original_data=data)
    return Document(Node(name="root", id="root", is_folder=True, children=(leaf,)))


def test_real_page_count():
    assert ENGINE.page_count(create_valid_pdf(pages=3)) == 3


def test_real_engine_caches_compression(monkeypatch):
    # re-selecting a node must not recompute its compressions: compress_all_methods
    # runs once per (content, dpi), then the cache serves compress + compress_methods.
    from formats import compress_pdf_bytes
    calls = []
    orig = compress_pdf_bytes.compress_all_methods
    monkeypatch.setattr(compress_pdf_bytes, "compress_all_methods",
                        lambda b, dpi, cancel=None, **kw: (calls.append(1), orig(b, dpi=dpi, cancel=cancel, **kw))[1])
    eng = RealEngine()
    data = create_valid_pdf(pages=2)
    eng.compress_methods(data, 150)
    eng.compress(data, 150, None)
    eng.compress_methods(data, 150)
    assert len(calls) == 1                       # computed once, then cached
    eng.compress_methods(data, 120)              # different DPI → recompute
    assert len(calls) == 2


def test_real_compress_reduces_size():
    data = create_valid_pdf(pages=1)  # the compressible sample fixture
    out = ENGINE.compress(data, dpi=150)
    assert out is not None and len(out) < len(data)


def test_real_rotate_preserves_page_count_and_changes_bytes():
    data = create_valid_pdf(pages=2)
    rotated = ENGINE.rotate(data, 90)
    assert ENGINE.page_count(rotated) == 2
    assert rotated != data


def test_real_split_and_merge_roundtrip_page_counts():
    data = create_valid_pdf(pages=3)
    parts = ENGINE.split(data)
    assert len(parts) == 3 and all(ENGINE.page_count(p) == 1 for p in parts)
    merged = ENGINE.merge(parts)
    assert ENGINE.page_count(merged) == 3


def test_compress_command_with_real_engine():
    d1 = apply(leaf_doc(create_valid_pdf(pages=1)), Compress("a", dpi=150), ENGINE)
    a = d1.find("a")
    assert a.is_compressed is True and a.dpi_current == 150
    assert a.current_data is not None and len(a.current_data) < len(a.original_data)


def test_compress_methods_and_explicit_method():
    data = create_valid_pdf(pages=1)
    sizes = ENGINE.compress_methods(data, 150)
    assert sizes and all(s < len(data) for s in sizes.values())
    method = min(sizes, key=sizes.get)  # smallest = best
    d1 = apply(leaf_doc(data), Compress("a", dpi=150, method=method), ENGINE)
    a = d1.find("a")
    assert a.is_compressed is True and a.dpi_current == 150 and a.current_data is not None


def test_rotate_command_with_real_engine():
    d1 = apply(leaf_doc(create_valid_pdf(pages=1)), Rotate("a", "right"), ENGINE)
    a = d1.find("a")
    assert ENGINE.page_count(a.original_data) == 1
    assert a.current_data is None  # compression invalidated


def test_digest_is_memoised_by_bytes_identity(monkeypatch):
    # _doc_response_locked hits variants_for/evaluated per leaf under the API lock
    # on every edit — the sha1 must run once per bytes OBJECT, not per call.
    import core.engine as engine_mod
    calls = []
    orig = engine_mod.hashlib.sha1
    monkeypatch.setattr(engine_mod.hashlib, "sha1",
                        lambda b: (calls.append(1), orig(b))[1])
    eng = RealEngine()
    data = create_valid_pdf(pages=1)
    eng.variants_for(data)
    eng.evaluated(data)
    eng.variants_for(data)
    assert len(calls) == 1                       # hashed once, then identity-memoised
    eng.variants_for(create_valid_pdf(pages=2))  # different bytes → new digest
    assert len(calls) == 2


def test_digest_cache_is_byte_budgeted():
    # the memo pins strong refs to full leaf byte-strings (that's what makes
    # id-keying safe) — eviction must be bounded by BYTES, not just entry count,
    # or 256 large leaves (incl. closed sessions') stay pinned indefinitely.
    import hashlib
    eng = RealEngine()
    eng._dcache_budget = 10_000
    blobs = [bytes([65 + i]) * 4_000 for i in range(5)]  # 5 × 4 KB, distinct content
    for b in blobs:
        eng._digest(b)
    assert eng._dcache_bytes <= 10_000           # never over the byte budget
    assert len(eng._dcache) == 2                  # oldest entries evicted
    # correctness: an evicted source simply re-hashes to the same digest
    assert eng._digest(blobs[0]) == hashlib.sha1(blobs[0]).digest()
    assert eng._dcache_bytes <= 10_000


def test_digest_memo_distinguishes_equal_lifetimes():
    # two distinct bytes objects with different content must never share a digest
    eng = RealEngine()
    a, b = b"%PDF-A" * 100, b"%PDF-B" * 100
    eng.seed_variants(a, {150: {"jpg": b"VA"}})
    assert eng.variants_for(a) == {150: {"jpg": b"VA"}}
    assert eng.variants_for(b) == {}


def test_persisted_layer_is_safe_under_concurrent_seed_and_read():
    # Regression: seed_variants wrote the persisted layer unlocked while variants_for iterated it on
    # another thread -> "dictionary changed size during iteration". Both threads use the SAME source:
    # since the digest index (PF-2) a reader only walks the entries of its own source.
    import sys
    import threading
    import time
    eng = RealEngine()
    src = b"%PDF-reader-source"
    eng.seed_variants(src, {150: {"jpg": b"V"}})
    errors = []
    done = threading.Event()

    def seeder():
        try:
            for i in range(10):  # one lock round per entry
                eng.seed_variants(src, {1000 * (i + 1) + n: {"jpg": b"x"} for n in range(1000)})
        finally:
            done.set()

    def reader():
        try:
            while not done.is_set():
                eng.variants_for(src)
                eng.evaluated(src)
                time.sleep(0)  # let the seeder in: a tight loop starved it for up to 5 minutes on Windows
        except RuntimeError as e:  # pragma: no cover - only on regression
            errors.append(e)

    t1, t2 = threading.Thread(target=seeder), threading.Thread(target=reader)
    interval = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)  # switch threads as often as possible, also inside the reader's loop
    try:
        t2.start(); t1.start()
        t1.join(); t2.join()
    finally:
        sys.setswitchinterval(interval)
    assert errors == []
    known = eng.variants_for(src)
    assert len(known) == 10_001 and known[150] == {"jpg": b"V"}
