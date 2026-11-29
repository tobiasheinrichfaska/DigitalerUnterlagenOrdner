# Refutation of round-7 findings, belegtool-compress PR #1 @5934544 (REFUTER, read-only on the repo)
Scratch implementation: $S/r7ref/w (copy of the PR worktree), patch $S/audit/compress_r7_scratch.patch (+ new tests $S/audit/test_round7_survivors.py).
Result with the patch: 410 passed (`-X dev -W error`), was 389; all new tests fail on the old code (mutation-checked, see end).
Host check (/home/user/DigitalerUnterlagenOrdner core/engine.py): passes `bytes`, int dpi, `cancel=` lambda, `config=dataclasses.replace(DEFAULT_CONFIG, methods=("pikepdf",))`. No bytearray/memoryview/numpy anywhere, so R7-1/R7-2 are API-hygiene for other callers, not host bugs.

## Verdicts (all 7 confirmed by repro; severities adjusted)
| id | verdict | severity |
|---|---|---|
| R7-1 | CONFIRMED (repro: result `type is bytearray/memoryview`, 'H' memoryview len = bytes/2) | LOW (host passes bytes) |
| R7-2 | CONFIRMED (np.int64 quality -> Pillow "Invalid quality setting" on every page; Pillow needs a real `int`: np.int64 and 50.0 fail, PNG level accepts np ints) | LOW-MED (library promise "numpy ok" broken; host unaffected) |
| R7-3 | CONFIRMED, doc is wrong, validation is right | LOW |
| R7-4 | CONFIRMED (strict-mode suite was skipped without numpy; numpy only generated noise) | LOW |
| R7-5 | CONFIRMED | LOW (needs a hostile/odd producer) |
| R7-6 | CONFIRMED numbers wrong; explained below; accepted risk, NO guard | INFO |
| R7-7 | 9 gaps confirmed real; 1 of 4 spot-checked "equivalents" (#18) is only equivalent-in-practice | test strength |

## R7-1 fix (commit "fix: bytes-like inputs become bytes once")
`_check_input` returns `bytes(data)` (no copy for exact bytes; bytearray/memoryview of any itemsize or stride copy once, `bytes(mv)` already yields the raw bytes so no `.cast("B")` needed, `tobytes` semantics); callers do `input_bytes = _check_input(input_bytes)` in `compress_pdf_bytes` and `compress_all_methods`. `recompress_with_pikepdf` / `reencode_pdf_structure` return `bytes(x)` on their error fallback (they are public re-exports that return the input). Backward compatible (bytes in -> same object out). Pool chunks no longer re-copy (raster.open_pdf `isinstance(bytes)` is then always true). Tests: type is exactly `bytes` for all three entry points x 3 input types; 'H' memoryview results equal the bytes results.

## R7-2 fix (commit "fix: integer-likes in CompressionConfig become int")
In the validation loop add `object.__setattr__(self, name, operator.index(value))` (frozen dataclass; field stays hashable). Do NOT touch dpi/max_*_pt: floats are valid there and numpy floats work (verified earlier rounds; `_check_dpi` uses numbers.Real). Test without numpy: a class with `__index__` (numpy ints behave identically for operator.index), then `compress_all_methods(strict=True)` must not raise and `type(cfg.jpeg_quality) is int`.

## R7-3 decision
Pillow: JPEG `quality` accepts any int (0 and 101 do not even raise; libjpeg clamps; Pillow docs "0..95, >95 avoid"); PNG `compress_level` -1..9 (10 and -2 raise "codec configuration error", checked on Pillow 13.0.0). Keep validation 1..100 / -1..9 (README already says so, host uses 60/75/6; loosening to 0 would add a value libjpeg treats as 1). Fix = docstring only: "jpeg_quality 1-100 (Pillow advises against >95)", "png_compress_level -1-9 (-1 = zlib default)". Test: 10/-2/0/101 refused, 100/1/-1/9 accepted (also kills gap #6).

## R7-4 decision
Drop numpy from `tests/test_compress_strict.py` (noise via `random.Random(i).randbytes(...)` + `Image.frombytes`; bit-identical determinism not needed, only incompressibility). README sentence is then true at module level; only `test_numpy_dpi_is_accepted` still skips (function-level importorskip, intended). Verified: file runs in the env without numpy changes nothing else.

## R7-5 fix (commit "fix: raster UserUnit pre-filter honours escaped names")
Replace nothing, widen: `_ESCAPED_NAME = re.compile(rb"/(?:[A-Za-z]|#[0-9A-Fa-f]{2}){0,7}#[0-9A-Fa-f]{2}")`; parse when `b"UserUnit" in raw or b"ObjStm" in raw or _ESCAPED_NAME.search(raw)`. Why not "always parse" or plain `b"#"`: measured parse cost 0.1 ms/1 page, 13 ms/500, 57 ms/2000 pages, but the cache is keyed by bytes *identity*, so a host that re-creates the effective bytes per call would pay it on every page render; plain `#` is in virtually every PDF with compressed streams (random bytes). The regex scans 20 MB in 8 ms (faster than `b"UserUnit" in`), false-positive rate ~10% per 700 KB of random data (cost = one parse, same as today for ObjStm files). Catches `/User#55nit`, `/#55serUnit`, `/Us#65r#55nit` and `/Obj#53tm` (a hidden ObjStm). Test: three escapes, `raster.page_size == pdfinfo.page_dims == (1190, 1684)`.

## R7-6 explanation and decision
Numbers: 1 DPI render of an L x L pt page = (L/72)^2 px: 4.6e5 pt = 40.8 MP (in budget), 5.76e5 = 64 MP (budget), 1e6 = 192.9 MP, 1.15e6 = 255 MP (backend 256 MP cap raises RasterError; a UserUnit multiplies L). Why does the DEFAULT config (max_long_edge_pt=1240) not prevent it? `max_long_edge_pt` only fixes the OUTPUT page size and the render dpi `dpi_rel = max(1, int(dpi*scale))`; for L=1e6, 150*1.24e-3 = 0.19 -> int 0 -> floor 1. The bitmap is rendered at 1 dpi (13889 px side) and only afterwards placed at 1240 pt. The floor is integer because `capped_dpi_for_size` returns int and the host mirrors it. Decision: accepted risk stays, no guard (>14400 pt is outside the PDF spec; Acrobat refuses; `_ram_limited_workers` already counts these pixels so a single worker needs ~1.3 GB at worst; pdfium or the 256 MP cap then fail one page cleanly; strict mode reports it). README fix: "above ~5.8e5 pt per side (square page) the 64 MP budget is exceeded, at 1e6 pt ~190 MP, hard cap ~1.15e6 pt; the long-edge cap does not help because the render dpi floor is 1". Alternative if ever wanted (not recommended now): float dpi floor in `_page_scale` + `capped_dpi_for_size` (raster.render already takes float dpi; pixels budget returns int). Also document in README/`compress_all_methods`: `cancel` is called from pool worker threads and must be thread-safe (host's token lambda is).

## R7-7 deterministic tests (all in tests/test_round7_survivors.py; each verified to FAIL under its mutant)
- #6 level 10 / -2 refused (parametrised with R7-3). #9 `methods={"jpg","png"}` raises ValueError.
- #25 `_page_scale(1600, 1000, 100, DEFAULT)[0] == 77` (100*0.775 = 77.5: int -> 77, round -> 78).
- #29 colour/grey: render a red 300 pt square with `colorspace="rgb"` vs "gray" for jpg AND png, re-render the result with pdfium, assert pixel r>200,g<60 (rgb) vs r~g~b (gray).
- #44 `open_pdf(...).page_count == 0` after `close()`.
- #47 `MAX_BITMAP_PIXELS`: 14400x14400 pt page at 90 dpi = 324 MP -> `RasterError` immediately (mutant would allocate 1.3 GB; test only asserts the raise).
- #50 `pdfinfo.page_dims(io.BytesIO(data)) == page_dims(data)`.
- #58 CAUTION: a non-numeric MediaBox entry is repaired by qpdf before pdfinfo sees it, `_num`'s fallback is also equivalent for UserUnit (0 vs 1 both = x1) and Rotate (0 vs int 1 -> quarter 0). The ONLY reachable path is `/CropBox [0 0 /Foo 400]`: with 0.0 it is empty -> MediaBox size; with 1.0 a 1-pt-wide page. Test via pikepdf-set CropBox, expect (300, 400).
- #73 `cpu._filetime(SimpleNamespace(dwHighDateTime=3, dwLowDateTime=5)) == (3<<32)|5` (pure, runs on Linux).
- Missing assertion (`test_background_session_does_not_block_other_background_work`): replace by a version that runs open + the second `PDFIUM_LOCK.acquire(background=True)` on helper daemon threads with `Event.wait(5)` so the failure is an assertion, not a hang, and assert `PDFIUM_LOCK._fg_waiting == 0` while the session is open. Mutant `self._fg = True` for a background session (previously only caught by the harness timeout) now FAILS in 10 s (opened.wait times out because open waits for itself).
Equivalent spot-check (4 of 9): #19 holds (pikepdf recompress keeps the count even for duplicate/non-page Kids: 4 -> 4); #31 holds (futures consumed in contiguous chunk order); #38 holds (only `Predictor=15` is in the source, 10-15 decode identically per earlier check); #18 (`!=` -> `<`) is equivalent only in practice: pikepdf vs pdfium counts diverge (wrong /Count 7 or 1, duplicate Kids, non-page Kid) but in every probed case pdfium yields FEWER or equal loadable pages than pikepdf counts, never more; unfalsified, cheap to keep `!=`; document it as such, no test needed.

## Mutation check of the patch (13 scratch mutants over the new tests)
9 gap mutants + 4 fix reverts (bytes() removed, operator.index setattr removed, escaped-name search removed, bg session registering foreground): all killed.

## Commit grouping on PR #1
1. `fix: input/config contracts` = R7-1 + R7-2 (+ tests; compress.py only).
2. `fix: raster UserUnit pre-filter honours escaped names` = R7-5 (raster.py + test).
3. `docs: config ranges, README (numpy statement, hostile-box numbers, cancel thread-safety)` = R7-3/R7-4/R7-6 (docstring + README + test_compress_strict numpy removal).
4. `test: pin the real round-7 mutation survivors` = R7-7 (tests only; bg-session test rewritten).
All backward compatible; no public signature or validation range changes; CI floors unaffected (`random.randbytes` needs py>=3.9, floor is 3.12).
