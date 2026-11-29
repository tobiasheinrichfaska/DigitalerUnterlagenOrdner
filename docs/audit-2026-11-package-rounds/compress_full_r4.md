# belegtool-compress PR #1 @05d326b - audit round 4 (read-only)

Method: fresh worktree, 224 tests green; ctypes/meminfo/workers_for_ram edge probes; CandidateSet pickle(0-5)/copy/json/==; render old-vs-new
pixel hash on 44 PDFs (synth plain/annot+widget/rotate/transparency + corpus, gray and colour: IDENTICAL, mode RGB/L as before); cancel
experiments (pool mid-render, last method, serial, raising cancel): all futures cancelled, pool queue 0, PriorityLock state (0,False);
wheel install + `python -W error -I -c "import belegtool_compress"` + smoke on 3.11/3.12/3.13 OK (3.14 not available here);
34 manual mutations: 24 killed, 10 survived (below).

## No defects in
(a) MEMORYSTATUSEX layout (DWORD,DWORD + 7 x c_ulonglong = 64 B on Windows, dwLength set), failure -> 0 -> no cap; meminfo kB*1024 parse;
workers_for_ram never <1, handles avail<=0/None/negative/huge/bytes<=0; per-call cap vs once-sized pool is fine (fewer chunks than threads).
(b) CandidateSet: pickle all protocols, copy/deepcopy, json, == both ways keep .errors/equality. (c) render skip: pixel-identical.
(d) cancel + strict contract == README. (e) README names exist; pin v0.2.0 matches pyproject/__version__ (tag v0.2.0 must still be created).
(f) packaging OK.

## Findings (all low)
R4-1 LOW  Sibling chunks keep running after one chunk fails with a non-cancel error. `_render_pdf_as_images` only `f.cancel()`s
  not-yet-started futures; running chunks get no signal (cancel may be None), so after RasterError in chunk 0 the other chunks run to the
  end and occupy the 4 pool threads while the next method already starts (its chunks queue behind them).
  Repro: $SCRATCH/r4/e.py (patch _render_chunk so chunk 0 raises; 200 pages): call returns after 0.009 s, 3 sibling chunks still
  running 1 s later. Fix: shared threading.Event set in the except-branch and OR-ed into the `cancel` passed to _render_chunk.
R4-2 LOW  `CandidateSet.copy()` (and `dict(r)`, `{**r}`, `r | {}`) return a plain dict -> `.errors` silently lost although README says
  it "behaves like a plain dict" and tells hosts to look at .errors before persisting no-gain. Repro: python -I with
  `CandidateSet({'a':b''}).copy()` -> `type dict, no .errors`. Fix: override `copy()` to return a CandidateSet with a copy of errors,
  README sentence "copy via .copy(); dict(r) drops .errors".
R4-3 INFO (host, outside this PR) The host never uses the new signal: core/engine.py:447 calls compress_all_methods without strict,
  memoises the result in `_mcache` whatever `.errors` holds, and `compress_methods` turns it into a plain dict; `formats/compress_pdf_bytes.py`
  re-exports neither `CandidateSet` nor `CompressionFailed`. After the pin bump the "failed != no gain" fix has no effect until
  `_all_methods` passes strict/inspects `.errors` and skips `_mcache`/`_mark_no_gain` for failures.
R4-4 NIT  Page numbers in `.errors` reasons / "Fehler bei Seite N" are 0-based (index passed through RasterError), README example
  "1 statt 2 Seiten (Seite 1 ...)" names the second page "Seite 1". Repro: $SCRATCH/r4/f.py (3 pages, index 1 fails -> "Seite 1 kaputt").

## Mutation survivors (34 mutants: cpu.py/compress.py/raster.py round-3 code)
Equivalent: #16 (`available_ram() <= 0` -> `< 0`), #32 (`errors = candidates.errors` -> `{}`, copied back at the end).
Test gaps (no defect found): #3 `BELEG_WORKERS=1` (`n >= 1` -> `n > 1` survives: the value "1" is never tested); #4 dwLength (Windows-only);
#7 available_ram's linux branch unused by tests; #15/#17/#18/#19 `_ram_limited_workers` numerics (bytes/pixel 7, +1 MiB, max->min over
pages, width clamp inside _page_pixels) - only "caps at all" is asserted; #21 `min(page_errors)` -> `max` (which page is reported).
Fix: tests with fake available_ram/page_size asserting exact worker numbers (two page sizes, a wide page), a BELEG_WORKERS="1" case,
a two-failing-pages case asserting the lowest page.

Dropped (not reproducible here): cgroup-limited container (MemAvailable ignores cgroup memory.max, so the cap would not protect inside a
memory-limited container) - no cgroup fs in this sandbox; code-level only, document as limitation.
