# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""What the engine keeps in memory: one evaluation per content, nothing pinned after its document is gone."""
import gc
import os
import threading
import tracemalloc

from core.engine import RealEngine


# --- core audit 2026-11
def test_all_methods_single_flight(monkeypatch):
    import formats.compress_pdf_bytes as cpb
    from core.engine import RealEngine
    calls = []
    gate = threading.Event()

    def fake(pdf, dpi=150, cancel=None, **kw):
        calls.append(1)
        gate.wait(30)
        return {"jpg": b"s"}
    monkeypatch.setattr(cpb, "compress_all_methods", fake)
    e = RealEngine()
    data = b"%PDF-fake-bytes"
    res = []
    ts = [threading.Thread(target=lambda: res.append(e.compress_methods(data, 150))) for _ in range(2)]
    for t in ts:
        t.start()
    import time; time.sleep(0.2)
    gate.set()
    for t in ts:
        t.join(30)
    assert len(calls) == 1 and res == [{"jpg": 1}, {"jpg": 1}]


# --- review round 10
def test_r10_4_digest_memo_does_not_pin_dead_bytes():
    eng = RealEngine()
    gc.collect()
    tracemalloc.start()
    base = tracemalloc.get_traced_memory()[0]
    for _ in range(400):
        b = os.urandom(5_000_000)
        eng._digest(b)
        del b
    gc.collect()
    cur = tracemalloc.get_traced_memory()[0] - base
    tracemalloc.stop()
    assert cur < 150 * 1024 * 1024, cur / 1e6


# --- mutation audit R20
# --------------------------------------------------------------------------- E12
def test_e12_release_all_drops_persisted_variants_and_their_index():
    eng = RealEngine()
    eng._persisted[("digest", 150)] = {"jpg": b"x"}
    eng._pidx["digest"] = {150: True}
    eng._mcache[("d2", 150)] = {"jpg": b"y"}
    eng.release_all()
    assert not eng._persisted and not eng._pidx and not eng._mcache
