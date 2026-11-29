# belegtool-compress PR #1 @d36447f - round-5 REFUTER verdicts (read-only; repros r5/ref1.py, r5/ref2.py)

## R5-1 CONFIRMED (owner item 3e already lists it) - fix = new field, old field neutral
Measured (synthetic noisy scan, 150 dpi): A4 portrait unchanged; A4 landscape and /Rotate 90 pages: 2.5x LARGER output without the clamp
(jpg 72 KB -> 180 KB, jpg_color 126 -> 298 KB, png 612 -> 1282 KB). That is the honest cost: the owner wants physical size AND the stated DPI, so landscape/rotated
variants get ~2-2.5x bigger and more of them lose the "smaller than original" test (user can lower the DPI slider; the host DPI slider semantics become correct at last).
Host: only core/engine.py `_all_methods` -> `compress_all_methods(dpi, cancel, config=replace(DEFAULT_CONFIG, methods=("pikepdf",)) for text-only)`; the host never sets max_width_pt
and has no landscape-size assertion (grep tests/ core/ services/: none). So the change is host-transparent.
Minimal design (compress.py):
 - add `max_long_edge_pt: Optional[float] = 1240.0` (A3 long edge 1191 + margin, ~17.5 in): pages whose DISPLAYED long edge exceeds it are scaled so the long edge == cap
   (aspect kept, physical size reduced only for truly oversized sheets); keep `max_width_pt` as a field for source compatibility but default it to `None`
   (documented "legacy width clamp, applied in addition if set"). Do not keep default 595: it is exactly the defect.
 - ONE helper `_page_scale(page_w, page_h, dpi, config) -> (dpi_rel, target_w, target_h)` used by BOTH `_page_pixels` and `_render_one_page` (today the clamp is duplicated -> drift risk;
   incidental fix: A4 595.276 pt no longer shrinks by 0.05 %).
 - tests to touch: test_assemble_images::test_render_pdf_as_images_keeps_pages_and_clamped_sizes (842x595 -> now expects 842x595 kept; add 2000x1000 -> 1240x620 oversize case, and a /Rotate-90 page),
   test_round4::test_page_pixels_width_clamp (DEFAULT_CONFIG now unclamped at 1190x842: update expected, add explicit clamped config case), add landscape + rotate tests. CHANGELOG/README line about size impact.
 - commit: "fix: keep physical page size; cap only oversized sheets (max_long_edge_pt)".

## R5-2 ACCEPTED-RISK + documentation
Empty-user-password sources lose encryption/owner restrictions in all outputs (rendered methods rebuild the file anyway; pikepdf method could pass `encryption=True` but would then differ in behaviour from the
other three and the host already warns at import: "Einschraenkungen des Eigentuemers gehen beim Bearbeiten verloren"). Fix = README line under Limitations only. Real-password sources already fail cleanly (RasterError/CompressionFailed).

## R5-3 CONFIRMED (docs/contract), host unaffected
The host never calls `compress_pdf_bytes` (only `compress_all_methods` through formats/compress_pdf_bytes.py re-export); strict/CompressionFailed already covers the compress_all_methods path.
Contract choice: keep the docstring promise "never worse than input": wrap the `_render_pdf_as_images` call, `except raster.RasterError: log warning; return input_bytes` (same fallback the existing
page-count `except Exception` branch already uses; 0-page already returns input). TypeError for non-bytes stays (programmer error). Test: 0-page, garbage, password PDF -> returns input unchanged; str -> TypeError.

## R5-4 CONFIRMED, cheap
Validate up front in `compress_all_methods` and `compress_pdf_bytes`: `method in {"jpg","jpg_color","png","pikepdf"}` (compress_pdf_bytes: render methods only) and `dpi > 0` -> `ValueError` BEFORE any page count/rendering
(programmer error, so not CompressionFailed; the host clamps dpi 30..600 so no behaviour change there). `compress_pdf_bytes(method="bogus")` stops silently returning the input. Tests: bogus method, dpi 0/-1, assert no raster.open_pdf call (monkeypatch spy).

## R5-5 CONFIRMED (a,b) / c ACCEPTED-RISK
a) module-level `pytest.importorskip("fitz")` + `importorskip("numpy")` in helpers.py users (or one `conftest.py` collect_ignore for modules needing them) so a plain `pip install .[dev]`-less checkout skips instead of ERRORing; add numpy to the `oracle` extra; README sentence then true.
b) tests/test_assemble_images.py:59 `sum(diff.getdata())` -> `diff.histogram()`-weighted mean (works on every Pillow, no deprecated API) ; `import pymupdf as fitz` with fallback to `import fitz`; goal `python -W error -m pytest` green.
c) renaming test_round2/3/4 by subject = churn that obscures history; do it only if cheap (git mv is rename-tracked) - optional.

## R5-6 CONFIRMED (docs) / release step is the owner's
README: add a "Public API" section (compress_all_methods, CandidateSet, CompressionConfig, CompressionFailed/Cancelled, compress_pdf_bytes, reencode_pdf_structure, recompress_with_pikepdf, raster.open_pdf/RasterError, pdfinfo.page_count/page_dims, cpu helpers),
fix the `__init__` docstring, add `__all__`. Tag v0.2.0 ONLY after merge (owner step; README/pyproject already reference it, so PR must not be consumed by pin before the tag).
requires-python: either raise to >=3.11 (verified) or add 3.10/3.11 to the CI matrix - recommend CI matrix 3.11-3.14 and keep >=3.11 (3.10 unverified). Wheel-build + `-W error -I -c import` step in CI: cheap, accept. SHA-pinning actions: ACCEPTED-RISK (repo-wide, host open item DP-2).

## R5-7
- BELEG_RASTER unknown: CONFIRMED trivial - warn once (module-level `_WARNED` set). 
- pdfinfo /Rotate non-multiple of 90: CONFIRMED, align with the renderer actually used. Measured pdfium: it TRUNCATES `int(rot/90) % 4` (45->0, 89->0, 100->1, 135->1, 179->1, -45->0, -100->3);
  pdfinfo snaps to nearest (45 -> 90) so placeholder aspect (page_dims) disagrees with the real render. Change pdfinfo to `q = int(rot / 90) % 4` and update tests/test_pdfinfo.py parametrization
  ((44,False),(45,False),(85,False),(135,True),(179,True)); drop the "MuPDF parity" wording for that corner. Spec-invalid input, so LOW, but it is a 3-line change.
- cancel() raising inconsistency: ACCEPTED-RISK (harmless, as audited).

## R5-8 test gaps: all 18 CONFIRMED as real; cheapest deterministic form
#1 equal-size: monkeypatch reencode to return input-size bytes -> returns input. #2 0-page + strict=True -> `{}` not CompressionFailed (pikepdf-made empty PDF). #6 monkeypatch `_render_one_page` to raise `RuntimeError()` -> errors text == "RuntimeError".
#11 methods=("pikepdf",), cancel=lambda: True -> CompressionCancelled. #12/#13 monkeypatch `_get_compress_pool` + `cpu.worker_count`=3 and count pool.submit calls for 49/50/51 pages (no rendering needed: stub `_render_chunk`).
#14 `_contiguous_chunks(n,k)` pure: assert len==k for (10,3),(7,4),(100,4) and cover range once. #18 png_compress_level 0 vs 9 -> different byte length on a render. #26 L-mode PIL image with info["transparency"] through `_image_xobject` -> output has no SMask/mask and equals flattened pixels.
#30 cancel predicate given + one chunk fails -> sibling sees stop (stub chunk that polls cancel_all; assert it exits) - the production path. #35 spy on raster.open_pdf kwargs: serial `_render_chunk` passes background=True.
#40 `cpu.worker_count()` with remote-session monkeypatch == 2 and BELEG_WORKERS override. #55 `workers_for_ram(w, need, avail=default)` no-RAM-info -> unchanged (call with documented default).
#64 deterministic: thread acquires background lock while a foreground holds it, foreground_leave -> background thread joins within 2 s (r5/live3.py as the test, with timeout so a regression fails not hangs; use `join(5)` + assert not alive).
#78 `__del__`: open session, `del`, gc.collect, assert backend doc closed flag. #92 /Parent chain depth 2 inherits MediaBox/Rotate. #94 inherited /Rotate from the Pages node swaps dims (r5/inh.py).
Equivalence spot-check (mut indexes 0-based in r5/mut.py M): #5 (`method != "pikepdf"` -> True): pikepdf cannot change page count so branch unreachable = equivalent; #15 (sort removed): futures consumed in submit order over contiguous chunks and the serial path is ordered = equivalent;
#25 Predictor 12 vs 15: PDF/PNG predictors >=10 all read the per-row tag = equivalent; #37 (`ctype_ in (0,2,3)`): type 3 always has PLTE which returns None earlier = equivalent; #66 (all-1.0 UserUnit collapse) only a memory optimisation = equivalent;
#83 (`is` vs `==` on bytes cache key) same hit result = equivalent. Caveat: #76 (empty-bytes guard) is equivalent only modulo the error TEXT (RasterError either way) - pin the text if wanted; #38 (log level) is equivalent for behaviour, killable with caplog if desired.

## Suggested commit order in PR #1
1 fix(compress): keep physical page size (R5-1) 2 fix(compress): validate method/dpi first; compress_pdf_bytes never raises RasterError (R5-3/4) 3 fix(raster,pdfinfo): warn once; pdfium-aligned /Rotate (R5-7)
4 test: skip without oracle, Pillow-14/-W error proof, 18 mutation-gap tests (R5-5/8) 5 docs: README API section, limitations (encryption, size impact), __init__/__all__, CI matrix + wheel step (R5-2/6). Tag v0.2.0 after merge.

VERDICT: R5-1,3,4,5,6,7(pdfinfo, warn-once),8 CONFIRMED; R5-2 and SHA-pinning/cancel-inconsistency ACCEPTED-RISK; none REFUTED. 6/6 spot-checked equivalents truly equivalent.
