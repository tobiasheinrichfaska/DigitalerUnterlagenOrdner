# Round-4 refutation (belegtool-compress PR #1 @05d326b, worktree wt_r4, read-only)

## R4-1 CONFIRMED (low). e.py: raises after 0.009 s, 3 siblings still running 1 s later.
Pools: the package's `_compress_pool` (compress.py, module-level, sized once by cpu.worker_count()) is NOT shared with the host.
services/render_service.py builds its own "render-pool" (thread_name_prefix) and core/engine.py has no pool (it calls
compress_all_methods synchronously on the caller's thread). The two pools only meet in raster's process-wide PriorityLock (both are
background priority), so stragglers delay prefetch a bit but never block the host pool. Impact stays: the next method's chunks queue
behind the stragglers inside the package pool (bounded by the remaining chunk time).
Fix (compress.py, parallel branch of _render_pdf_as_images):
    stop = threading.Event()
    cancel_all = (lambda: stop.is_set() or cancel()) if cancel is not None else stop.is_set
    ... pool.submit(_render_chunk, ..., cancel_all, page_errors) ...
    except BaseException:
        stop.set()
        for f in futures: f.cancel()
        concurrent.futures.wait(futures)      # optional, makes tests deterministic: siblings exit at the next page boundary
        raise
Siblings then raise CompressionCancelled (never retrieved from their future = silent). Per call event, so no cross-call leakage; the
serial path is unchanged. Test: patch _render_chunk/_render_one_page so chunk 0 raises and the others loop on `while not cancel(): sleep`;
after the exception assert all futures done / a counter of running chunks == 0 (no 1 s sleeps needed thanks to wait()).

## R4-2 CONFIRMED (low). Probed: copy()/dict(r)/{**r}/r|{} -> plain dict (errors lost); copy.copy, deepcopy, pickle keep CandidateSet+errors;
CandidateSet(r) and CandidateSet(sorted(r.items())) yield errors == {} (new object).
Fix: `def copy(self): c = CandidateSet(self); c.errors = dict(self.errors); return c`; in __init__ adopt errors when the first
positional arg is a CandidateSet (`self.errors = dict(args[0].errors) if args and isinstance(args[0], CandidateSet) else {}`) - note
compress_all_methods then must still assign ordered.errors (it does). dict(r)/{**r}/r|{} stay plain dicts (C-level/ABC protocol,
cannot be intercepted sensibly): README sentence "copy with .copy() or copy.copy(); dict(r) / {**r} / r | {} return a plain dict and
drop .errors - read .errors first". Tests: copy() keeps errors and is independent (mutating the copy's errors does not touch the
original); CandidateSet(r).errors == r.errors.

## R4-3 (host, not changed here) - exact list after the pin bump (requirements.txt + CI raster-parity -> v0.2.0, tag must exist):
1. Simplest: do NOT pass strict at all. strict=False is the default in 0.2.0 and does not exist in 0.1.0, so no signature probing is
   needed; read the signal with `errs = getattr(result, "errors", None) or {}` (works on a plain dict from an old package too).
   Only if the host wants strict=True would it need probing (inspect.signature(...).parameters; never try/except TypeError, it masks
   real errors) - not recommended; `.errors` is richer (it also reports failures next to valid candidates).
2. core/engine.py RealEngine._all_methods (l.~439-452): after compress_all_methods, `if errs and not result:` raise (e.g.
   RuntimeError/own EngineCompressFailed with "; ".join of errs) BEFORE the `_mcache[key] = result` memoisation. Reasons:
   (a) a failure must not be cached - `_bake_no_gain` uses engine.evaluated() = "has an _mcache entry for this digest with empty variants"
   and would persist a false no-gain at save; (b) `compress_methods` flattens to `{m: len}` so the signal is gone after this point.
   The `finally` already pops _inflight and sets the event; waiters take the "retry" branch (one recompute each, no loop).
   With non-empty result AND errs: either memoise (variants shown, failed method silently missing) or skip memoising so a later view
   retries - owner decision; no-gain is irrelevant there (result non-empty).
3. core/api.py compress_options already turns any exception from compress_methods into {"ok": False, "error": "Komprimierung
   fehlgeschlagen."} and skips _mark_no_gain (CP-4) -> no change needed there once (2) raises. CoreApi `_compress` / Engine.compress()
   (also via _all_methods) will now raise instead of returning None: check dispatch maps a non-CommandError exception to {ok:false}
   (not verified here) or wrap in CommandError with the reason. Optionally put the reason text into the ok:false error and add a
   messages.js template + en.js key (de+en, PENDING_TRANSLATIONS) if it is shown.
4. formats/compress_pdf_bytes.py shim: add `CandidateSet`, `CompressionFailed` to the re-export list (only valid together with the pin
   bump, so no ImportError guard needed) and extend tests/test_compress_reexports.py (its tuple at l.12 lists the names).
   scripts/smoke_no_pymupdf.py needs no change (dict-compatible). Update the Engine Protocol docstring (compress_methods) if it raises.
5. _mcache semantics: values become CandidateSet (dict subclass) - variants_for/.update/`if result` all still work; persisted layer
   (seed_variants) stays plain dicts; nothing is pickled/JSON'd from _mcache.
6. webui sweep (App.jsx l.146-166): for-of over a fixed id list, awaits compressOptions, `if (!cancelled && r?.ok)` -> an ok:false is
   skipped, NO retry, NO infinite loop; it re-runs only when session or state.tree.id changes (document reopen). The failed leaf keeps its
   red undecided dot (correct: failed != decided). PreviewControls (l.57-67, 85-94) is guarded the same way (dot untouched on !ok) but
   sets options=[] and shows no message -> the user sees an empty dropdown that looks like "no gain" while the dot stays red; consider
   showing r.error there (optional UX).
7. CLAUDE.md/docs: bump pins/version notes; tests: engine test with a fake compress_all_methods returning CandidateSet with errors
   and no candidates -> raises, `evaluated()` False, `_mark_no_gain` not called.

## R4-4 CONFIRMED (nit). 0-based indices in two places: compress.py l.298 `logger.warning("Fehler bei Seite %d", page_index)` and
raster.py l.226/238 (`RasterError(f"Seite {index} ...")`; l.181 IndexError is programmer-facing, leave). f.py: index 1 failed -> "Seite 1 kaputt"
(that text is the test's own patch; real RasterError says "Seite 1 nicht renderbar" for the SECOND page).
Fix: use `index + 1` in raster.py 226/238 and `page_index + 1` in the compress.py log; keep page_errors tuples 0-based for min()/sort;
non-Raster exceptions carry no page number in the reason - optionally store `f"Seite {i+1}: {text}"` only when text does not start
with "Seite" (cosmetic). README example "1 statt 2 Seiten (Seite 1 ...)" -> "(Seite 2 ...)". Existing tests only match "zu groß"
(test_round2:210, test_round3:200) so they stay green; add one asserting 1-based for a failing 2nd page.

## Test gaps - all CONFIRMED, cheapest deterministic form (no Windows, no real RAM):
- #3 BELEG_WORKERS=1: `worker_count(env={"BELEG_WORKERS":"1"}, cpu_count=8, remote=False) == 1` (default would be 4; "0" already tested).
- #4 dwLength: on any OS `monkeypatch.setattr(ctypes, "windll", fake, raising=False)`; fake.kernel32.GlobalMemoryStatusEx(ref) records
  `ref._obj.dwLength`, sets `ref._obj.ullAvailPhys = 123`, returns 1 -> assert recorded == ctypes.sizeof(struct)==64 and
  `_memstatus().ullAvailPhys == 123`; second case returning 0 -> `_memstatus() is None`. (ctypes.wintypes imports fine on Linux.)
- #7 linux branch: monkeypatch `cpu.IS_WINDOWS=False`, `sys.platform="linux"`, `cpu._meminfo_available = lambda: 42` -> available_ram()==42;
  `sys.platform="darwin"` -> 0; IS_WINDOWS=True + fake `_memstatus` returning obj(ullAvailPhys=7) -> 7. (Parse itself is covered by
  test_round3:149.)
- #15/#17/#18/#19 `_ram_limited_workers`: fake src (`page_size(i)` from a list; one raising entry for the `except: continue`),
  DEFAULT_CONFIG, dpi=72, monkeypatch `cpu.available_ram`. A4 595x842 -> px=500990, bpw=int(px*7)+(1<<20)=4555506.
  avail=2*bpw*3 -> 3 workers; avail=2*bpw*3-2 -> 2 (kills 7 B/px and +1 MiB since the boundary is exact);
  pages [small, A4, small] vs [A4, small] -> same result (kills max->min); `_page_pixels(1190, 842, 144, cfg)` == 1190*842 (clamped to
  72 dpi) and != the unclamped value (kills the width clamp); avail 0 -> workers unchanged.
- #21 min(page_errors): 3 pages, patch `_PdfiumSession.render` to raise for index 1 and 2 -> reason mentions page 2 (1-based after R4-4),
  never page 3; run with the pool path too if cheap (>=50 pages, indices 10 and 40, assert the lower one).
Equivalent mutants #16/#32 need no test.

## Cgroup note (dropped finding): only a documentation line is useful - "RAM cap uses MemAvailable, ignores cgroup limits".
