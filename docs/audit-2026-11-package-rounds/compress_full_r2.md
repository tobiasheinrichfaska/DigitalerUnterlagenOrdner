# belegtool-compress audit r2 (main ca81589 + PR #1 206dbfd). Repros: $S/r2/{b1,c1,d1,e1,h1,i1,j1}.py, mutation harness r2/mut.py
Python deps: pypdfium2 5.15.2, pikepdf 10.7.3, pypdf 6.21.4, Pillow 13.0.0. Baseline: 136 tests pass on main.

## R2-1 (Medium, PR #1, reproduced: r2/d1.py T1) strict=True throws away a valid structural candidate
When every render method fails (pdfium cannot open/render, e.g. all pages /UserUnit 1e7) compress_all_methods(strict=True)
raises CompressionFailed although `candidates["pikepdf"]` (42 489 B vs 91 664 B input) was already computed; main returns
{'pikepdf': 42489}. README says pikepdf "never counts as failed", yet its result is discarded. Also no `__cause__`/reason list:
the exception only says "alle N Render-Methoden ...", the per-method errors are only logged.
Fix: raise only `if strict and attempted and failed == attempted and not candidates`; otherwise return the candidates
(or attach `.errors` dict to the exception / return report).

## R2-2 (Medium, PR #1, reproduced: d1.py T3, c1.py tall) partial failure + "nothing smaller" still looks like no-gain
strict only raises if ALL render methods fail. Page 100x14400 pt at dpi 600 (host clamp max): dpi capped to 480 -> 96000 px
> JPEG limit 65500 -> jpg + jpg_color fail ("Maximum supported image dimension is 65500 pixels"), png works but is larger ->
returns {} with strict=True -> host persists compression_no_gain although two methods never ran. Same for any case where
the surviving methods are not smaller. Fix: strict should raise (or return a report) when any render method failed and no
candidate was produced; cap pixels per side (<=65500 for JPEG) in _render_one_page / capped_dpi_for_size.

## R2-3 (Low, reproduced: c1.py wide) dpi_rel can become 0
`dpi_rel = int(dpi * max_width_pt/page_w)` truncates; page_w >= ~64 000 pt (hostile MediaBox/UserUnit) -> dpi_rel 0 ->
"Crop exceeds page dimensions" -> page dropped (all methods, counted as failed; no-gain on main). Fix: max(1, ...).

## R2-4 (Low, design hazard, reproduced: e1.py, and my own first script deadlocked) foreground session = unbounded starvation
A foreground session that is not closed (stored in a reference cycle until gc.collect, or kept alive by a stored exception
traceback when not used via `with`) leaves PDFIUM_LOCK._fg_waiting=1, so every background acquire (compression, prefetch)
blocks with no timeout. Same on the SAME thread: `with raster.open_pdf(x): compress_all_methods(x)` hangs forever (compress
opens background=True). Fix: wait with timeout / detect same-thread foreground holder (thread id in PriorityLock) and
raise, or have background acquire ignore sessions held by the calling thread.

## R2-5 (Low) bytearray/memoryview input
open_pdf(bytearray) -> RasterError "PDF konnte nicht geöffnet werden: Invalid input type 'bytearray'" (TypeError mapped to
"unreadable"); compress_all_methods(bytearray) silently degrades to pikepdf-only (renders all fail). Fix: coerce `bytes(raw)`
in open_pdf (or reject with TypeError).

## R2-6 (Info) worker_count logs the BELEG_WORKERS warning on every call (3x per compress_all_methods, repro j1.py).

## Checked, NOT bugs (dropped)
- _assemble_pdf with L/1/LA/RGB/RGBA/CMYK/P/I;16/I/F in PNG/JPEG/TIFF/BMP: valid in pikepdf, pypdf(strict), pdfium; pixels
  match (r2/a1.py). Only L/RGB JPEG/PNG are reachable from the render step; CMYK/progressive/16-bit/interlace/tRNS go the
  generic path or are refused by _png_idat (16-bit PNG, tRNS: None).
- Page boxes: /Rotate 0/90/180/270/-90/450/45, CropBox, offset/negative/reversed MediaBox, CropBox>MediaBox, UserUnit 2,
  0.5x0.5pt, 14400x14400: output size = displayed size (or 595-wide), pixel diff vs source render <=1.1 (b1.py). Output carries no /Rotate by design.
- Identical-image sharing works (10 identical pages -> 1 image object; i1.py); sha1 collision irrelevant.
- 300 pages 595x842: 19 s, 218 MB maxrss (c1.py big300). 8-thread fg/bg stress, 5500 renders with annots+text: no crash/err.
- garbage / truncated / header-only / NUL / 0-page / wrong-password -> RasterError, lock state clean, nothing leaked
  (e1.py); 0-page PDF: pdfium refuses it (RasterError) while compress returns {} (fine). NaN/inf/0/negative dpi -> RasterError.
- _UU_CACHE: thread-safe (lock), at worst duplicate entries; fresh-bytes-object reparse costs ~24 ms/2000 pages (not worth fixing).
- PR #1: BaseException branch cancels queued siblings only; running siblings continue to completion (no cancel
  predicate) - practically unreachable because per-page errors are swallowed in _render_chunk.
- cpu.py: SystemCpuSampler/ram/is_remote fail safe on non-Windows (0.0 / 0 / SESSIONNAME); Windows ctypes paths unverified here.

## Mutation survivors (22+10 manual mutations in a copy of PR #1; killed = a test failed)
SURVIVED (tests cannot fail on these):
- compress._assemble_pdf identical-image sharing (key=len(shared)) - feature untested (use test above: 10 identical pages -> 1 object)
- _png_idat gate `depth != 8 or ctype not in (0,2) or interlace != 0` removed - 16-bit/interlaced PNG would be embedded as 8-bit garbage, untested
- _png_idat `tRNS` check removed - untested
- (equivalent) Predictor 15 -> 10: PNG decoders read the per-row tag; harmless
- raster MAX_BITMAP_PIXELS check removed - test passes because pdfium itself errors earlier (guard unverified)
- raster._UU_MAX eviction (`del _UU_CACHE[:-4]`) removed - unbounded retention untested (ties to r1 C-3)
- raster._unit_of `u if u>0 else 1.0` -> `u` - negative/zero UserUnit guard untested
- cpu.SystemCpuSampler: `d_total <= 0` -> `< 0` (division by zero when two samples share a tick) and clamp `min(1.0,..)/max(0,..)` untested
- (equivalent) bitmap.to_pil().convert('RGB').copy()
KILLED: truncation guard, keep-if-smaller, centering, aspect fit, per-page pixel cap, max_width clamp, sibling cancel, strict gate,
failed-count on page mismatch, attempted count, BaseException vs Cancelled, UserUnit size/scale, priority-lock fg rule, init_forms,
draw_annots, worker cores-1, CAP_REMOTE, below-normal TLS flag, ascii digit check, busy formula, fg session flag.
