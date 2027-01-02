# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""RenderCache + RenderService — deterministic, with a fake renderer and fake CPU."""

import threading
import zlib
from services.render_service import RenderCache, RenderService
from core.api import CoreApi
from core.model import Document, Node
from core.session import DocumentSession
from helpers import create_valid_pdf
import core.api as api_mod


class FakeRenderer:
    """Returns fixed-size bytes and records calls (data, page, dpi)."""

    def __init__(self, size: int = 1000):
        self.size = size
        self.calls = []

    def __call__(self, data, page, dpi):
        self.calls.append((data, page, dpi))
        return bytes(self.size)


# --- RenderCache -----------------------------------------------------------

def test_cache_get_put_roundtrip():
    c = RenderCache(budget_bytes=10_000)
    assert c.get(("a", 1, 0, 100)) is None
    c.put(("a", 1, 0, 100), b"xxx")
    assert c.get(("a", 1, 0, 100)) == b"xxx"
    assert len(c) == 1 and c.size == 3


def test_cache_lru_eviction_order():
    c = RenderCache(budget_bytes=2500)  # 2 x 1000-byte pages fit
    c.put(("n", 1, 0, 100), bytes(1000))
    c.put(("n", 1, 1, 100), bytes(1000))
    c.get(("n", 1, 0, 100))                 # touch page 0 → page 1 is now LRU
    c.put(("n", 1, 2, 100), bytes(1000))    # evicts the LRU (page 1)
    assert ("n", 1, 0, 100) in c
    assert ("n", 1, 2, 100) in c
    assert ("n", 1, 1, 100) not in c


def test_cache_rejects_item_larger_than_budget():
    c = RenderCache(budget_bytes=500)
    assert c.put(("a", 1, 0, 100), bytes(1000)) is False
    assert len(c) == 0


def test_cache_no_evict_refuses_when_full():
    c = RenderCache(budget_bytes=1000)
    assert c.put(("a", 1, 0, 100), bytes(1000)) is True
    # prefetch (evict=False) must NOT evict the warm page to fit
    assert c.put(("a", 1, 1, 100), bytes(1000), evict=False) is False
    assert ("a", 1, 0, 100) in c and ("a", 1, 1, 100) not in c


def test_cache_invalidate_node():
    c = RenderCache(budget_bytes=10_000)
    c.put(("a", 1, 0, 100), bytes(1000))
    c.put(("a", 1, 1, 100), bytes(1000))
    c.put(("b", 1, 0, 100), bytes(1000))
    c.invalidate_node("a")
    assert ("a", 1, 0, 100) not in c and ("a", 1, 1, 100) not in c
    assert ("b", 1, 0, 100) in c
    assert c.size == 1000


# Audit round 88: a wrong count of the bytes held let the cache grow without an end, or kept nothing any more.
def test_cache_counts_an_overwritten_page_once():
    c = RenderCache(budget_bytes=10_000)
    for size in (1000, 300, 700):
        c.put(("a", 1, 0, 100), bytes(size))
        assert (c.size, len(c)) == (size, 1)


def test_cache_that_shrinks_drops_the_least_used_pages_and_counts_on():
    c = RenderCache(budget_bytes=10_000)
    for page in range(4):
        c.put(("a", 1, page, 100), bytes(1000))
    c.get(("a", 1, 0, 100))
    c.set_budget(2500)
    assert [page for page in range(4) if ("a", 1, page, 100) in c] == [0, 3]
    assert (c.size, c.free()) == (2000, 500)


# --- RenderService foreground ---------------------------------------------

def test_a_full_cache_takes_the_page_the_user_looks_at():
    svc = RenderService(FakeRenderer(), budget_bytes=2500)
    svc.render_window("a", 1, b"x", 0, 5, 100)
    assert [page for page in range(5) if ("a", 1, page, 100) in svc.cache] == [3, 4]


def test_looking_at_a_page_ends_the_work_ahead_for_the_one_before():
    """Audit round 88."""
    def render(data, page, dpi):
        if data == b"ahead":
            svc.render_window("b", 1, b"now", 0, 1, 100)
        return b"page"
    svc = RenderService(render, budget_bytes=10**7, cpu_load=lambda: 0.0, max_workers=1)
    assert svc.fill_until_idle([("a", 1, 50)], "a", 0, lambda nid: b"ahead", 100) < 5
    assert svc.predicted("b", total=9)[0] == 0


def test_an_entry_that_is_gone_leaves_no_failed_page_behind():
    """Audit round 88: undo brings it back, and its page is tried anew."""
    answers = [b"", b"", b"page"]
    svc = RenderService(lambda *_a: answers.pop(0), budget_bytes=10**7)
    for _ in range(2):
        assert svc.render_window("a", 1, b"x", 0, 1, 100) == [b""]
    svc.prune(["b"])
    assert svc.render_window("a", 1, b"x", 0, 1, 100) == [b"page"]


def test_render_window_caches_pages():
    fake = FakeRenderer()
    svc = RenderService(fake, budget_bytes=10**7)
    out = svc.render_window("a", 1, b"data", first=0, count=3, dpi=100)
    assert len(out) == 3 and all(len(p) == 1000 for p in out)
    assert len(fake.calls) == 3
    assert svc.render_window("a", 1, b"data", first=0, count=3, dpi=100) == out  # all cached
    assert len(fake.calls) == 3                                                  # no new renders


def test_render_window_version_bump_rerenders():
    fake = FakeRenderer()
    svc = RenderService(fake, budget_bytes=10**7)
    svc.render_window("a", 1, b"v1", 0, 2, 100)
    svc.render_window("a", 2, b"v2", 0, 2, 100)  # new version → fresh renders
    assert len(fake.calls) == 4


def test_note_access_bumps_generation_and_history():
    svc = RenderService(FakeRenderer(), budget_bytes=10**7)
    g0 = svc.generation
    svc.note_access("a", 5)
    assert svc.generation == g0 + 1
    svc.note_access("a", 6)
    assert svc.predicted("a", total=100)[0] == 6  # focus follows last access


def test_a_page_rendered_while_its_entry_is_invalidated_is_not_kept():
    """Audit round 85: after a redaction nothing of the old page stays in memory."""
    def render(data, page, dpi):
        svc.invalidate("a")
        return b"old"
    svc = RenderService(render, budget_bytes=10**7)
    assert svc.render_window("a", 1, b"x", 0, 1, 100) == [b"old"]
    assert svc.cache.get(("a", 1, 0, 100)) is None


def test_invalidate_clears_node_pages():
    fake = FakeRenderer()
    svc = RenderService(fake, budget_bytes=10**7)
    svc.render_window("a", 1, b"data", 0, 2, 100)
    svc.invalidate("a")
    svc.render_window("a", 1, b"data", 0, 2, 100)  # must re-render
    assert len(fake.calls) == 4


# --- RenderService background filler ---------------------------------------

SPECS = [("a", 1, 3), ("b", 1, 2)]  # (node_id, version, page_count), display order


def test_warm_step_throttles_on_high_cpu():
    fake = FakeRenderer()
    svc = RenderService(fake, budget_bytes=10**7, cpu_load=lambda: 0.95, cpu_ceiling=0.85)
    assert svc.warm_step(SPECS, "a", 0, lambda nid: nid.encode(), 100) is False
    assert fake.calls == []  # nothing rendered while CPU is busy


def test_fill_until_idle_warms_whole_document():
    fake = FakeRenderer()
    svc = RenderService(fake, budget_bytes=10**7, cpu_load=lambda: 0.0)
    warmed = svc.fill_until_idle(SPECS, "a", 0, lambda nid: nid.encode(), 100)
    assert warmed == 5                      # 3 (a) + 2 (b)
    assert len(svc.cache) == 5


def test_fill_until_idle_respects_budget():
    fake = FakeRenderer(size=1000)
    svc = RenderService(fake, budget_bytes=2500, cpu_load=lambda: 0.0)  # only 2 fit
    warmed = svc.fill_until_idle(SPECS, "a", 0, lambda nid: nid.encode(), 100)
    assert warmed == 2
    assert len(svc.cache) == 2


def test_stats_reports_cache_occupancy():
    fake = FakeRenderer(size=1000)
    svc = RenderService(fake, budget_bytes=4000, cpu_load=lambda: 0.0)
    s0 = svc.stats()
    assert s0["cache_used"] == 0 and s0["cache_budget"] == 4000 and s0["cache_free"] == 4000
    assert s0["prefetch_active"] is False and s0["cache_pages"] == 0
    svc.render_window("a", 1, b"data", first=0, count=2, dpi=100)  # caches 2 pages
    s1 = svc.stats()
    assert s1["cache_pages"] == 2 and s1["cache_used"] == 2000 and s1["cache_free"] == 2000


def test_fill_pauses_when_pause_if_true():
    fake = FakeRenderer()
    svc = RenderService(fake, budget_bytes=10**7, cpu_load=lambda: 0.0)
    warmed = svc.fill_until_idle([("a", 1, 50)], "a", 0, lambda nid: nid.encode(), 100,
                                 pause_if=lambda: True)  # e.g. a compression wants the CPU
    assert warmed == 0 and fake.calls == []  # warmed nothing while paused


def test_prune_drops_vanished_nodes():
    fake = FakeRenderer(size=1000)
    svc = RenderService(fake, budget_bytes=10**7, cpu_load=lambda: 0.0)
    svc.render_window("a", 1, b"da", 0, 2, 100)  # cache 2 pages of 'a'
    svc.render_window("b", 1, b"db", 0, 1, 100)  # cache 1 page of 'b'
    assert len(svc.cache) == 3
    svc.prune({"a"})  # 'b' no longer exists
    assert len(svc.cache) == 2
    assert ("a", 1, 0, 100) in svc.cache and ("b", 1, 0, 100) not in svc.cache


def test_set_budget_changes_free_space():
    svc = RenderService(FakeRenderer(), budget_bytes=1000, cpu_load=lambda: 0.0)
    assert svc.stats()["cache_budget"] == 1000
    svc.set_budget(50_000)
    s = svc.stats()
    assert s["cache_budget"] == 50_000 and s["cache_free"] == 50_000


def test_seed_warms_around_focus_in_background():
    fake = FakeRenderer()
    svc = RenderService(fake, budget_bytes=10**7, cpu_load=lambda: 0.0, seed_steps=8)
    svc.seed([("a", 1, 100)], "a", 50, lambda nid: nid.encode(), 100)
    svc._exec().shutdown(wait=True)  # wait for the background seed job to finish
    assert len(svc.cache) == 8                 # seed_steps pages warmed
    assert ("a", 1, 50, 100) in svc.cache      # incl. the focus page


def test_fill_until_idle_renders_in_parallel_bounded_by_workers():
    """The background filler must actually use multiple cores (concurrent renders)
    yet never exceed max_workers in flight at once."""
    import threading
    import time

    svc = RenderService(FakeRenderer(), budget_bytes=10**7, cpu_load=lambda: 0.0,
                        max_workers=4)
    lock = threading.Lock()
    peak = {"cur": 0, "max": 0}

    def renderer(data, page, dpi):
        with lock:
            peak["cur"] += 1
            peak["max"] = max(peak["max"], peak["cur"])
        time.sleep(0.02)  # hold the "core" so overlap is observable
        with lock:
            peak["cur"] -= 1
        return bytes(100)

    svc._render_page = renderer
    warmed = svc.fill_until_idle([("a", 1, 20)], "a", 0, lambda nid: nid.encode(), 100)
    assert warmed == 20
    assert peak["max"] >= 2          # genuinely concurrent (would be 1 if serial)
    assert peak["max"] <= 4          # never more than the worker cap


def test_fill_until_idle_aborts_on_new_request():
    svc = RenderService(FakeRenderer(), budget_bytes=10**9, cpu_load=lambda: 0.0)
    specs = [("a", 1, 50)]
    state = {"n": 0}

    def renderer(data, page, dpi):
        state["n"] += 1
        if state["n"] == 2:
            svc.note_access("a", 40)  # a concurrent foreground request lands
        return bytes(1000)

    svc._render_page = renderer
    warmed = svc.fill_until_idle(specs, "a", 0, lambda nid: nid.encode(), 100)
    assert warmed < 50  # aborted early, did not warm all 50 pages


def test_failed_render_is_not_cached_audit_s1():
    """R1-07 / S-1: render_page returns b"" on any error; caching it pinned a blank page
    until the next version. An empty result must not be cached."""
    calls = []

    def flaky(data, page, dpi):
        calls.append(page)
        return b"" if len(calls) == 1 else b"png"

    svc = RenderService(flaky, budget_bytes=10**7)
    assert svc.render_window("a", 1, b"d", 0, 1, 100) == [b""]
    assert svc.render_window("a", 1, b"d", 0, 1, 100) == [b"png"]
    assert len(calls) == 2


# --- empty-render guards (NF-04) ---------------------------------------------

def _empty_renderer(data, page, dpi):
    return b""  # a page that cannot be rendered


def test_warm_step_does_not_cache_an_empty_render():
    svc = RenderService(_empty_renderer, budget_bytes=10**7, cpu_load=lambda: 0.0)
    assert svc.warm_step(SPECS, "a", 0, lambda nid: nid.encode(), 100) is False
    assert len(svc.cache) == 0


def test_fill_until_idle_does_not_cache_or_count_empty_renders():
    svc = RenderService(_empty_renderer, budget_bytes=10**7, cpu_load=lambda: 0.0)
    warmed = svc.fill_until_idle(SPECS, "a", 0, lambda nid: nid.encode(), 100)
    assert warmed == 0
    assert len(svc.cache) == 0


# --- audit R10/R11
def test_r11_failing_page_is_not_rerendered_forever():
    calls = []

    def fail(data, page, dpi):
        calls.append(page)
        return b""
    svc = RenderService(fail, cpu_load=lambda: 0.0, max_workers=1)
    for _ in range(10):
        svc.render_window("n", 1, b"x", 0, 1, 100)
    assert len(calls) <= 3
    # background fill must not re-submit known failures either
    n = len(calls)
    svc.fill_until_idle([("n", 1, 3)], "n", 0, lambda nid: b"x", 100)
    svc.fill_until_idle([("n", 1, 3)], "n", 0, lambda nid: b"x", 100)
    assert calls.count(0) <= 3 and len(calls) - n <= 2
    svc.invalidate("n")
    svc.render_window("n", 1, b"x", 0, 1, 100)
    assert len(calls) > n


# --- audit R10/R11, follow-up
def test_q2_transient_failure_is_retried_after_ttl():
    state = {"fail": 2, "t": 1000.0}

    def render(data, page, dpi):
        if state["fail"] > 0:
            state["fail"] -= 1
            return b""
        return b"PNG"
    svc = RenderService(render, cpu_load=lambda: 0.0, max_workers=1)
    svc._clock = lambda: state["t"]
    assert [svc.render_window("n", 1, b"x", 0, 1, 100)[0] for _ in range(3)] == [b"", b"", b""]
    state["t"] += svc.FAILURE_TTL + 1
    assert svc.render_window("n", 1, b"x", 0, 1, 100) == [b"PNG"]


# --- audit R3
def _tagged_leaf(tag, extra=b""):
    return Node(name="d" + tag, is_folder=False, pdf_length=1,
                original_data=create_valid_pdf(pages=1) + b"\n%" + tag.encode() * 10 + extra)


def _doc(tag):
    n = _tagged_leaf(tag)
    return Document(Node(name="root" + tag, is_folder=True, children=(n,))), n


# --- R3-C4 -------------------------------------------------------------------
def test_r3_c4_render_window_hashes_the_bytes_once(monkeypatch):
    api = CoreApi()
    doc, n = _doc("W")
    api._sessions["s"] = DocumentSession(doc, engine=api._engine)
    api._renderer()._render_page = lambda d, p, dpi: b"png"
    data = n.original_data
    real = zlib.crc32
    seen = []

    def counting(d, *a):
        if d is data:
            seen.append(threading.current_thread().name)
        return real(d, *a)

    monkeypatch.setattr(api_mod.zlib, "crc32", counting)
    api.render_window("s", n.id, 0, 1, 100)
    api.render_window("s", n.id, 0, 1, 100)
    api._renderer()._exec().submit(lambda: None).result(timeout=10)  # drain the prefetch
    assert len(seen) == 1, seen


# --- R3-C1 -------------------------------------------------------------------
def test_r3_c1_stale_prefetch_jobs_do_not_rebuild(monkeypatch):
    N = 70  # > _vcache LRU size (64): a stale job that builds anyway thrashes it
    base = create_valid_pdf(pages=1)
    leaves = [Node(name=f"d{i}", is_folder=False, pdf_length=1,
                   original_data=base + b"\n%" + str(i).encode() + b"x" * 64) for i in range(N)]
    api = CoreApi()
    api._sessions["s"] = DocumentSession(
        Document(Node(name="r", is_folder=True, children=tuple(leaves))), engine=api._engine)
    svc = api._renderer()
    svc._render_page = lambda d, p, dpi: b"png"
    ids = {id(n.original_data) for n in leaves}
    real = zlib.crc32
    calls = [0]

    def counting(d, *a):
        if id(d) in ids:
            calls[0] += 1
        return real(d, *a)

    monkeypatch.setattr(api_mod.zlib, "crc32", counting)
    gate = threading.Event()
    ex = svc._exec()
    ex.submit(gate.wait)  # block the single seed worker so the jobs pile up
    for k in range(30):  # 30 scroll events, each one supersedes the previous prefetch
        api._seed_around("s", leaves[0].id, 0, 100)
        svc.note_access(leaves[0].id, k)
    api._seed_around("s", leaves[0].id, 0, 100)  # the one current job
    gate.set()
    ex.submit(lambda: None).result(timeout=60)
    assert calls[0] <= 2 * N, calls[0]
