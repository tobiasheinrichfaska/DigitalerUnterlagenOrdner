# Refutation of compress_full_r2 (PR #1 206dbfd). Re-ran r2/d1.py, c1.py; read host chain.

Host chain: core/engine.py _all_methods calls compress_all_methods WITHOUT strict (host not yet wired); compress_options treats {} (no exception, token unset) as no-gain -> _mark_no_gain persists. Host clamps only dpi (MIN_DPI..MAX_DPI, 600 max) and a 64 MP pixel budget (capped_dpi_for_size); NO page-size clamp at import -> huge MediaBox reachable. is_text_only_pdf restricts methods to ("pikepdf",) => attempted==0 => strict can never raise there (correct).

## R2-1 CONFIRMED (re-run: "T1 RAISED CompressionFailed alle 3 ... cause=None"). Real discard of a valid smaller pikepdf candidate; no per-method reasons.
## R2-2 CONFIRMED (re-run T3: partial {} for 100x14400 pt @600 dpi; JPEG 65500 px limit). Reachable from an accepted PDF (long receipt roll, dpi slider up to 600; at 300 dpi 60000 px still fits, >=~327 dpi fails). Host would persist no-gain (once strict is wired, today it does already since {}).
## Semantic proposal (minimal, backward compatible; strict=False untouched)
 strict means "a method that could not run must not be reported as nothing smaller". Track errors: dict method->reason (render methods only; truncation drop counts as error).
 - candidates non-empty -> RETURN them (never raise; pikepdf win counts). Attach errors for logging: expose via new optional `report: dict|None` out-param, or CompressionFailed.errors only on raise.
 - candidates empty and errors non-empty (ANY render method errored, not only all) -> raise CompressionFailed(errors=...), message lists "jpg: <reason>; ...". 
 - candidates empty and no errors -> {} (true nothing smaller).
 Trade-off: raising on partial failure with empty result means a user whose png legitimately ran (larger) but jpg hit a limit sees "Komprimierung fehlgeschlagen" instead of no-gain: no persistent verdict, re-evaluated each time (cost: repeated 6-9 s sweep for such pages; host should cap sweep retries / not mark). That is the safe direction (no wrongly persisted no-gain). Alternative (only-ALL-failed, current) keeps false no-gain. Also candidates non-empty + partial failure: returning is fine (a smaller one exists, so undecided dot is resolved correctly).
 Orthogonal fix for R2-2 root cause: cap each pixel side to 65000 in capped_dpi_for_size/_render_one_page (jpg only; png/tiff no limit) -> turns most such cases into success instead of error.
## R2-3 CONFIRMED but hostile-only (re-run wide: "Crop exceeds page dimensions", 1 of 2 pages dropped, all render methods discarded). Needs page width >=~64000 pt (valid PDFs <=14400; only via hostile MediaBox/UserUnit; no host clamp). Result is safe (truncation guard drops candidate); with strict it becomes CompressionFailed. Fix trivial: max(1, int(...)). Low.
## R2-4 ACCEPTED-RISK / caller contract. Same-thread `with open_pdf(x): compress_all_methods(x)` is exactly the CLAUDE.md-documented forbidden pattern (not a library bug) but is a real trap. Mitigation already present: raster.py has __del__ safety net on a leaked session (lines ~254); host callers (render.py:82/140, pdf_storage:640) all close in finally. Unclosed-via-stored-traceback is only until GC. Optional hardening: PriorityLock records fg owner thread ids; background acquire from a thread that owns a fg session raises RasterError instead of hanging (cheap, ~10 lines + test). Not needed for the PR.
## R2-5 CONFIRMED, trivial: coerce `raw = bytes(raw)` in open_pdf (host passes bytes; bytearray only from direct API users). Low.
## R2-6 CONFIRMED, Info: log once (module flag / lru_cache on the override string). Low.

## Mutation survivors - need tests
 YES (cheap, real behaviour): identical-image sharing (10 identical pages -> 1 image obj); _png_idat depth/interlace gate (16-bit + interlaced PNG must fall to generic path, pixels equal); tRNS gate; UserUnit<=0 guard (UserUnit -1/0 -> size = 1x, no crash); SystemCpuSampler d_total<=0 (two identical ticks -> 0.0, no ZeroDivisionError) and clamp [0,1].
 YES (unit-level): _UU_CACHE eviction (>4 distinct raws -> len<=4).
 MAYBE: MAX_BITMAP_PIXELS check - test must monkeypatch pdfium bypass (pdfium errors first today); add test calling backend with patched constant to 1 and asserting RasterError.
 NO: Predictor 15->10 (equivalent), to_pil().convert copy (equivalent).
