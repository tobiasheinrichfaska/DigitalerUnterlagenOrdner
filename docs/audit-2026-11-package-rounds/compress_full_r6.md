# belegtool-compress PR #1 @83ffa10 - FULL audit round 6 (read-only). Worktree $S/audit_wt/r6, scripts $S/r6/*.py, mutation harness $S/r6/mut.py + mut.out

VERDICT: OBJECTIONS (R6-1..R6-6, R6-8; R6-7 info). No crash/deadlock/leak/data-loss in the code paths; outputs valid.

## Evidence run
- 316 tests green with `-W error` on py3.12 / 3.13 / 3.14 (fresh venvs, latest pikepdf 10.x, pypdf 6/7, Pillow 13); without PyMuPDF/numpy: 150 passed, 10 skipped (README claim holds).
- Wheel built; installed into 3.12/3.13/3.14 venvs: `python -I -W error -c import` OK, every name in `__all__` resolves, `__file__` in site-packages. Standalone AST/isolated-import test green; SPDX header in all 24 .py files.
- Page-size matrix (shapes.py): 20 shapes (A4/A4L/rot90/rot270/rot180/A3/A3L/A2/UserUnit 2,3,0.5/CropBox/CropBox+rot/200x200/14400x100/100x14400/14400^2/10x10/1240/1241) x 3 configs (default, legacy max_width 595, no limit) x jpg/jpg_color/png = 180 outputs: MediaBox == expected in pikepdf, pypdf (strict=True) and pypdfium2, 1 page, no /Rotate, check_pdf_syntax clean, rendered pixel diff vs source mean 2.1 max. Scaled pages keep aspect, cap = 1240 pt long edge exactly.
- /Rotate 0/45/90/135/180/225/270/315/-90/-45/-100/450/360/540/89/91/-270/720/1/3.5/90.0/"90", own + inherited, x2 shapes = 88 cases: pdfinfo == pdfium get_size == rendered image size (0 mismatches).
- Pool path (77 mixed-shape pages, 3 workers) byte-identical to serial; 12 cancel cycles (cancel after 1..200 checks, strict on/off) + raising predicate: fg_waiting 0, lock free, pool queue 0, threads stable; foreground session closed -> background proceeds.
- README: the only code block is the pip install block; every API-table claim exercised (CandidateSet copy/pickle/deepcopy/| ; bytes/bytearray/memoryview inputs; 6 threads concurrent compress_pdf_bytes identical).
- Mutation run: 86 fresh mutants, all modules (compress 41, raster 19, pdfinfo 11, pixels 4, cpu 8, __init__ 3): 62 killed (1 by timeout), 24 survived = 15 real gaps + 9 equivalents (below). Round 1-5 fixes (CandidateSet copy, strict, sibling stop, RAM cap, 1-based pages, validation order, pinned r5 survivors) re-verified; the four adapted tests still guard page size (re-mutated: long-edge uses width only -> killed; scale/page_w -> killed; target height unscaled -> killed; width/height swapped -> killed), but see R6-8 #2/#4.

## R6-1 LOW-MEDIUM CompressionConfig is not validated: degenerate page boxes are offered as candidates
repro r6/cfg.py: `CompressionConfig(max_long_edge_pt=0)` or `max_width_pt=0` -> output MediaBox [0 0 0 0] (pdfinfo then reports Letter 612x792; page count equal, file tiny -> returned as a "smaller" candidate that destroys the document); negative -> MediaBox 3.5x5 pt / negative; `colorspace="cmyk"` silently RGB; `jpeg_quality=500` accepted; `png_compress_level=99` -> png method fails page "codec configuration error"; `methods="jpg"` (str) -> ValueError 'j'.
Fix: `__post_init__` (frozen dataclass: validate only): max_long_edge_pt/max_width_pt None or finite > 0; colorspace in {gray,rgb}; quality 1..95; level 0..9; methods tuple of str.

## R6-2 LOW `CompressionConfig.dpi` is dead
repro: `compress_all_methods(pdf, config=CompressionConfig(dpi=50, methods=("jpg",)))` -> 128334 bytes == dpi 150 (explicit `dpi=50` gives 25065). Only DEFAULT_CONFIG.dpi is used as the parameter default. README: "CompressionConfig centralises DPI". Fix: `dpi: Optional[int] = None` -> `config.dpi`, or drop the field / document.

## R6-3 LOW dpi validation holes (r6/dpi.py)
`dpi=float('inf')` passes `_check_dpi`; on a scaled page `int(dpi*scale)` -> OverflowError per page -> CompressionFailed "0 statt 1 Seiten (cannot convert float infinity to integer)" (unscaled pages: silently capped). `numpy.int64(150)` -> ValueError "dpi muss > 0 sein, nicht 150" (misleading). Fix: `numbers.Real` + `math.isfinite`, reject inf with the ValueError.

## R6-4 LOW README contract errors (r6/claims.py, signature check)
a) Public API table names the first parameter `pdf_bytes` for compress_all_methods/compress_pdf_bytes; the code says `input_bytes` -> `compress_all_methods(pdf_bytes=...)` is a TypeError (reproduced).
b) "a non-bytes argument is still a TypeError": true only for str/BytesIO. compress_pdf_bytes(None) -> None, (5) -> 5, ([1,2]) -> [1,2] (RasterError path returns the argument); bytearray/memoryview work. Fix: type-check up front (`bytes|bytearray|memoryview`, else TypeError).
c) README size note "variants about 2-2.5x larger": pixel ratio is (1191/595)^2 = 4.0 for A3/UserUnit-2 sheets (only A4 landscape is 2.0).

## R6-5 LOW `cpu.worker_count(env=os.environ)` leaks the environment into introspection
`inspect.signature(worker_count)` / `help()` / Sphinx print the WHOLE process environment (incl. tokens) as the default value (reproduced). Fix: `env: Optional[Mapping]=None` -> `os.environ` inside.

## R6-6 LOW pdfinfo vs pdfium for degenerate CropBox (r6/fz.py, 448 box/rot/UserUnit combos)
40 mismatches, all with an EMPTY or DISJOINT CropBox (e.g. CropBox [0 0 0 0], or [200 200 900 900] vs MediaBox [-100 -100 200 300]): pdfinfo -> US Letter (MuPDF fallback), pdfium draws/reports the MediaBox (595x842). The R5-7 fix says the aspect "matches the page that is actually drawn"; for this case it does not (preview placeholders vs render). Fix: crop empty/disjoint -> use media, not _DEFAULT_BOX (keep Letter only for an unusable MediaBox), or document.

## R6-7 INFO
- Hostile only: page >~4.6e5 pt (e.g. 1e6 x 1e6 pt) -> dpi floor `max(1,...)` renders 192 MP (> MAX_RENDER_PIXELS 64 MP; ~1.3 GB alloc, 5 s) before PIL's bomb error -> CompressionFailed; clean failure but the "64 MP budget" is not a hard bound (fractional dpi would fix).
- bytearray/memoryview input: `raster.open_pdf` copies to bytes per chunk (per pool worker) and the UU cache holds the copies; convert once in compress.
- README documents only part of `cpu` (host uses is_remote_session, default_budget_for_ram, total_physical_ram, default_sampler, CAP_*); dependencies have no lower bounds (untested minimums); GitHub actions not SHA-pinned; tag v0.2.0 (README/pin) does not exist yet (ls-remote: only v0.1.0) - create after merge; tests/test_raster_pdfium.py::test_background_session_does_not_block_other_background_work has no assertion (can only hang).
- Host side contract: every name the host shims import (formats/compress_pdf_bytes.py, services/cpu.py, services/render.py) exists in the package; no host import in the package.

## R6-8 MEDIUM(test strength) 24 survivors of 86 (mut.out, indices = mutants in r6/mut.py)
Real gaps (a one-assert test each):
#2 `scale = max_width_pt/page_w` instead of `min(scale, ..)`: combined legacy width + default long-edge on a 700x3000 page is uncapped (wrong output, untested);
#4 `capped_dpi_for_size(page_w*scale, page_h*scale, dpi_rel)`: pixel budget evaluated on the scaled instead of the rendered page: 14400x14400 at dpi 600 would render 104 MP > 64 MP (bud.py shows the code is right today; no test with scale<1 AND budget);
#73 side cap computed at half the dpi (`/(2*longest)`) still passes (tests only assert "<= limit", not tightness);
#9 bool dpi check; #13 `except Exception: raise` in compress_pdf_bytes page-count guard (monkeypatch _strict_page_count to raise -> input); #17 `from None` (`__cause__` of CompressionFailed);
#32 content-stream precision (%.6f -> %.1f); #34 reencode_pdf_structure failure returns b"" instead of the input (README: "return their input on error");
#35/#36 recompress_with_pikepdf flags (recompress_flate / compress_streams) - the structural method's effect is untested; #58 register_backend name normalisation; #55 BELEG_RASTER case-folding (only the pdfium fallback hides it);
#66 `_usable` zero-width box -> Letter; #68 pdfinfo `_raw` bytearray branch; #84 `__version__` vs pyproject version (no sync test).
Equivalents (justified): #3 `max(1,int(dpi*scale))` for scale==1 = identity for int dpi; #12 `n_in == 0` unreachable (pdfium raises RasterError for 0 pages, repro); #27 `_render_one_page` never raises CompressionCancelled; #39 mutant guard is artificial (no ValueError source in _strict_page_count); #47 to_pil() is already RGB for gray=False; #57 `__del__` releases the fg slot when the failed session is collected (CPython refcount); #78 Windows SESSIONNAME is always upper-case "RDP-"; #79 #82 Windows-only code (priority constant, GetSystemTimes failure branch) unreachable on Linux, not asserted by the Windows CI either.
