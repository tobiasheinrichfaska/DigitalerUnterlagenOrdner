# belegtool-compress PR #1 @d36447f - FULL audit round 5 (read-only). Worktree $S/wt5, scripts $S/r5/*.py, mutation harness $S/r5/mut.py + mut.out

Evidence run: 242 tests green on py3.13 (fullvenv), py3.12 (venv with LATEST pikepdf 10.18/pypdf 7.2/Pillow 13) and py3.11 (throwaway venvs from the built wheel);
wheel builds, `python -W error -I -c import` OK on 3.11/3.12/3.13 (3.14 and 3.10 not available here = unverified); suite stable under 6 busy loops (no flake);
odd-input matrix (r5/odd.py, 18 case groups: rot 0/90/180/270/-90/450/45, CropBox, CropBox+rot, UserUnit 2/0.5, offset/swapped MediaBox, tiny, 14400x14400, 200x14400, mixed doc)
x jpg/jpg_color/png: every output opens with pikepdf + pypdf + pypdfium2, page count equal, rendered pixels vs input mean abs diff 0.9-1.3 (tiny 10pt page 7, 14400pt roll 3);
edge inputs (0-page, garbage, empty, str, None, encrypted empty-pw / real pw, broken xref, 120 pages): contract lax/strict as README; 15 cancel-mid-run cycles: threads 4, pool queue 0, lock (False,0);
3 concurrent 70-page calls fine; 95 fresh mutations: 60 killed (2 by deadlock timeout), 35 survived (17 equivalent, 18 real gaps below).
Round 1-4 fixes verified to hold (CandidateSet copy/pickle/deepcopy, strict, sibling stop, RAM cap, 1-based pages, UU cache, PriorityLock liveness). The two adapted tests are still meaningful
(re-mutated: stop.set() removed -> killed by test_cancellation_propagates...; f.cancel() removed / except-continue removed -> killed by test_pool_path_cancels_siblings...; wait() removed -> killed by test_round4). NOT weakened, but see R5-8 #30.

## R5-1 LOW-MEDIUM (reproduced r5/odd.py) physical page size is changed for every page wider than 595 pt
`max_width_pt=595` clamps the DISPLAYED width: A4 landscape / any /Rotate 90|270 page 842x595 -> 595x420.5, UserUnit 2 page 1190x1684 -> 595x842, 14400pt page -> 595.
Effective DPI at "150" is ~106. README never mentions it (only the CompressionConfig docstring); host CLAUDE.md lists it as defect 3e (unfixed).
Fix: cap only oversize pages (e.g. long edge > A3/ 1000 pt) keeping the aspect, or document it prominently + default `max_width_pt=None`; add a landscape test.

## R5-2 LOW (reproduced r5/enc.py) encryption / permission restrictions silently removed
Source encrypted with empty user password + owner restrictions (no print/extract): all four outputs `is_encrypted == False`, incl. the structural `pikepdf` method (`recompress_with_pikepdf` saves without `encryption=`). README silent.
Fix: document, or let the pikepdf method return the input for encrypted sources / preserve `encryption=True`.

## R5-3 LOW (reproduced r5/edge.py) `compress_pdf_bytes` raises where its docstring promises "at most the same size back"
0-page, garbage, empty, real-password PDF -> `RasterError` (str input -> TypeError); the try/except page-count guard after the render is therefore only reached for readable files. Not documented, not tested (compress_all_methods returns {}/CompressionFailed for the same inputs).
Fix: catch RasterError -> return input_bytes (or document "raises RasterError"), add test.

## R5-4 LOW (reproduced r5/misc.py) unknown method name rasterizes the whole document first
`CompressionConfig(methods=("bogus",))` (or compress_pdf_bytes(method="bogus")): 40 pages = 2.4 s of rendering, then reason "0 statt 40 Seiten (Unbekannte Komprimierungsmethode: bogus)"; compress_pdf_bytes(method="bogus") silently returns the input.
Same for dpi<=0: cryptic "Seite 1 nicht renderbar: Crop exceeds page dimensions". Fix: validate method in {jpg,jpg_color,png,pikepdf} / dpi>0 up front (ValueError).

## R5-5 LOW test/packaging hygiene (reproduced)
a) README: "PyMuPDF ... only the optional parity oracle (tests skip without it)" is false: without PyMuPDF+numpy 9 of 14 test modules ERROR at collection (helpers.py, 5 modules `import fitz` unguarded; test_compress_strict needs numpy) - only test_raster_parity uses importorskip. `pip install .[oracle]` is not enough (numpy is in `dev` only).
b) `python -W error -m pytest`: 12 failures (tests/test_assemble_images.py:59 `Image.getdata`, removed in Pillow 14 = 2027-10-15); `import fitz` raises FutureWarning on PyMuPDF 1.27 (shim deprecated). Use `get_flattened_data`/ImageChops stat and `import pymupdf as fitz`.
c) test files named by audit round (test_round2/3/4) instead of subject.

## R5-6 INFO docs / release
- README does not document `pdfinfo` (page_count/page_dims, used by the host), `compress_pdf_bytes`, `reencode_pdf_structure`, `recompress_with_pikepdf`, `RasterError`; `__init__` docstring "helpers live in compress, cpu and pixels" omits raster/pdfinfo and the two exported helpers; no `__all__`.
- README + pyproject pin/refer to tag v0.2.0; `git ls-remote --tags` has only v0.1.0 (create the tag after merge).
- `requires-python>=3.10` but CI matrix is 3.12-3.14 only (I verified 3.11: 242 pass; 3.10/3.14 unverified); pikepdf/pypdf/Pillow have no lower bounds (untested).
- CI: no wheel-build/-W error step; actions not SHA-pinned.

## R5-7 INFO
- Unknown `BELEG_RASTER` logs a WARNING on every `open_pdf` (5 opens -> 5 lines; one compress call opens 5 sessions) - warn once.
- pdfinfo vs rasterizer disagree for /Rotate 45 (pdfinfo snaps to 90 -> 842x595, pdfium ignores -> 595x842; r5/odd.py rot45) - pdfinfo promises "MuPDF parity", the library's own render differs.
- cancel() raising: at the method boundary it propagates, inside a page loop it is recorded as a method failure and the next method runs (inconsistent, harmless).

## R5-8 MEDIUM(test strength) real mutation survivors (35 survived of 95; mutants #N in r5/mut.py; all would be killed by one assert each)
18 real gaps: #1 `len(reencoded) <= len(input)` (equal size), #2 `n_pages == 0` -> `<0` (0-page + strict must return {}, not CompressionFailed: untested), #6 `or type(e).__name__` (empty exception text),
#11 cancel check between methods removed (only visible for methods=("pikepdf",)+cancel True), #12/#13 `>=50` boundary (49/50/51 pages), #14 `_contiguous_chunks` chunk count <= k,
#18 PNG `compress_level` ignored (config knob has no test), #26 `"transparency" in im.info` (L + tRNS flatten), #30 `cancel_all` without `stop` when a `cancel` predicate is given (the R4-1 fix is only tested with cancel=None - production passes a predicate),
#35 `_render_chunk` background=True (serial path would silently become a foreground session), #40 CAP_REMOTE=2 (RDP cap, the one fairness number of the lib, untested), #55 `workers_for_ram(avail=None)` default,
#64 `PriorityLock.foreground_leave` notify_all removed: deterministic unit test hangs (r5/live3.py: bg acquirer never wakes), full-stack path is racy so no test catches it, #78 `__del__` leak guard, #92 /Parent depth > 1 and #94 inherited /Rotate (code is correct: r5/inh.py, but unpinned).
Equivalent (justified): #5 pikepdf cannot change page count, #15 sort (ordered futures, contiguous chunks), #25 Predictor 12 == 15 (all PNG predictors 10-15 decode per row tag), #37 PLTE already returns None, #38 log level, #50/#61 `<=0` guards subsumed, #56 Windows-only branch on Linux,
#58 round vs int (<=1 dpi, still < 65500), #66 all-1.0 collapse (memory only), #69 constant (guard tested via monkeypatch), #76/#79/#80/#81 redundant defence (pdfium fails on empty anyway, GC `__del__` covers), #82 test uses `_UU_MAX` symbolically, #83 `is` vs `==` same result.

Accepted earlier, unchanged: _UU_CACHE retains up to 4 PDFs (r1/r2).

VERDICT: OBJECTIONS (R5-1..R5-5 + R5-8); no data-loss/crash/deadlock defect found in the code paths; outputs valid and pixel-faithful.
