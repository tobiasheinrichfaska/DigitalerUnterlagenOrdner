# belegtool-compress PR #1 @83ffa10 - round 6 REFUTATION (read-only; nothing pushed)

Reference implementation of every fix + 68 new test cases (all green, full suite 384 passed with `-W error`):
`$S/r6ref/` (copy of the 83ffa10 worktree + fixes), patch pieces in `$S/r6/patch/` (`pkg.diff`, `readme.diff`, `pyproject.diff`, `test_round6.py`),
mutation re-check `$S/r6/mut6.py` (24 mutants, all killed). Python: fullvenv (3.12, pikepdf 10.7.3, Pillow 13, pypdf 6.21.4).

Host check (/home/user/DigitalerUnterlagenOrdner): the host builds a config ONLY as `dataclasses.replace(DEFAULT_CONFIG, methods=("pikepdf",))`
(core/engine.py) and always passes an int dpi clamped by `_clamp_int(MIN_DPI..MAX_DPI)`; `compress_all_methods(pdf_bytes, dpi=, cancel=)` is called with
`bytes` and keywords only; `cpu.worker_count()` is called without arguments. So every fix below is invisible to the host (replace() re-runs
`__post_init__`, validated values only).

## Verdicts

| # | Verdict | Severity (honest) | Notes |
|---|---|---|---|
| R6-1 | CONFIRMED | LOW-MED (library hardening; host cannot trigger) | `max_long_edge_pt=0` -> 0x0 MediaBox "candidate" is the only real data-destroyer; rest is fail-fast hygiene |
| R6-2 | CONFIRMED | LOW | dead field; honour it |
| R6-3 | CONFIRMED + one extra hole | LOW | `10**400` would make `math.isfinite` raise OverflowError -> must be caught (done) |
| R6-4 | CONFIRMED (a,b,c) | LOW (docs/contract) | b is worse than reported: `compress_all_methods("str"/BytesIO)` is not a TypeError either (returns `{}` / CompressionFailed) |
| R6-5 | CONFIRMED | LOW (information leak into `help()`/Sphinx/IDE tooltips) | trivial |
| R6-6 | PARTLY REFUTED | LOW (cosmetic: preview placeholder aspect only; compress path uses pdfium sizes, unaffected) | see below: the finding's premise is wrong for DISJOINT CropBoxes |
| R6-7 | ACCEPTED RISK | INFO | hostile-only, bounded, clean failure |
| R6-8 | CONFIRMED 15/15 real, 4/4 equivalents spot-checked equivalent | MEDIUM (test strength) | 15 tests written, each kills its mutant |

### R6-1 CompressionConfig validation - fix design (backward compatible for all valid configs)
`__post_init__` on the frozen dataclass (validate only; list `methods` normalised to tuple via `object.__setattr__` so a frozen config stays hashable):
- `dpi`: `_check_dpi` (R6-3 rules). `jpeg_quality`, `jpeg_quality_color`: `operator.index` int, 1..100 (docstring said 0-95; Pillow accepts and CLAMPS 0..100+, so
  1..100 is the honest range; 0 refused because it is "worst quality" and never intended). `png_compress_level`: -1..9 (Pillow's range; -1 = zlib default, kept for compat).
  `bool` refused for every int field.
- `colorspace` in `{"gray","rgb"}` exactly. Note: "RGB"/"color" used to silently mean RGB, "GRAY" silently meant RGB (!) - now ValueError; accepted break, host uses the default.
- `max_long_edge_pt` / `max_width_pt`: `None` or real number `> 0` (NaN and <=0 fail the comparison; `+inf` allowed = "no limit", harmless and it used to work; bool refused).
- `methods`: `tuple`/`list` (str refused: `"jpg"` iterated per character), every name in `ALL_METHODS` (checked at construction; the call-time check stays for mutated configs).
- Needs `RENDER_METHODS/ALL_METHODS/_check_dpi` defined ABOVE the class (DEFAULT_CONFIG is built at import) - moved.
Tests: 26 parametrised invalid cases, valid-config + `dataclasses.replace` tests.

### R6-2 `CompressionConfig.dpi` dead - decision: HONOUR it (smaller than rewriting README + removing a public field)
`compress_all_methods(..., dpi: Optional[float] = None)`; `dpi = config.dpi if dpi is None`. Explicit `dpi=` still wins; default stays 150, so every existing call behaves
identically (host always passes dpi). Only the signature default changes from `DEFAULT_CONFIG.dpi` to `None` (documented). `compress_pdf_bytes` keeps `dpi=150` (no config there).
Removing the field would be a breaking change for anyone constructing `CompressionConfig(dpi=...)` - rejected.

### R6-3 dpi
`_check_dpi`: `numbers.Real` (numpy ints/floats accepted), not bool, `> 0`, `math.isfinite`, `OverflowError` (int beyond float range, e.g. `10**400`) -> ValueError. `10**30` still passes
(page budget caps it). Message changed from "dpi muss > 0 sein" to "dpi muss eine endliche Zahl > 0 sein" (no test pins the old text in the package; host tests grep nothing of it).

### R6-4 README / contract
a) rename `pdf_bytes` -> `input_bytes` in the API table (3 places; guarded by a test comparing README and `inspect.signature`).
b) `_check_input` at the top of `compress_pdf_bytes` AND `compress_all_methods`: anything but `bytes/bytearray/memoryview` -> `TypeError` (None/5/[1,2]/str/BytesIO verified).
   The README sentence is made precise ("not bytes-like"). Behaviour change only for programmer errors that used to return the argument / `{}`.
c) size note: "about 2x for A4 landscape, up to 4x for A3-sized sheets" ((1191/595)^2 = 4.0).

### R6-5 worker_count
`env: Optional[Mapping] = None`, resolved to `os.environ` inside (keyword-only, host calls without args). Side benefit: `monkeypatch.setattr(os, "environ", ...)` now works. Test: signature default is None, env changes between calls are seen.

### R6-6 pdfinfo vs pdfium - PARTLY REFUTED (I measured pdfium instead of trusting the grid)
`$S/r6/crop2.py`: pdfium (`pypdfium2`) behaviour
- EMPTY CropBox (`[0 0 0 0]`, zero width/height): pdfium treats it as absent and draws the MediaBox (300x100 for a 300x100 page). pdfinfo said Letter -> real, cosmetic mismatch.
- DISJOINT CropBox (no overlap with MediaBox): pdfium `get_size()` = `(0,0)` (or `(0,100)` when touching) and `render()` RAISES "Crop exceeds page dimensions". The finding's claim
  "pdfium draws the MediaBox (595x842)" is FALSE for this case (its 40 grid mismatches are 8 empty-crop combos x ... plus disjoint ones where pdfium returns 0-sized pages).
  There is no drawable page, so Letter (MuPDF's fallback, the documented parity target of pdfinfo) is as good as any answer; the compression path hits a per-page error either way.
Fix (4 lines in `_page_size`): raw CropBox absent / unusable (zero area, absurd, non-array) -> use the MediaBox; usable but disjoint -> keep `_DEFAULT_BOX` (documented). After the fix the only grid
mismatches left are disjoint boxes where pdfium itself reports 0 x N. Tests: empty crop variants == pdfium's `get_size`, disjoint stays Letter, empty MediaBox stays Letter. The existing
`test_missing_or_empty_box_is_letter` (MediaBox) is unchanged. The R5-7 docstring claim "matches the page that is actually drawn" holds for every drawable page now.

### R6-7 hostile pages > ~4.6e5 pt - ACCEPTED RISK (no code change)
`max(1, int(...))` floors the DPI at 1; a 1e6 x 1e6 pt page then renders 13889^2 = 193 MP (> 64 MP budget, < the backend's 256 MP hard cap `MAX_BITMAP_PIXELS`), ~1.3 GB for ~5 s, then the page
fails cleanly (CompressionFailed in strict). Needs a MediaBox 70x above the PDF spec's 14400 pt maximum, i.e. a deliberately hostile file; both the 256 MP cap and the clean failure exist.
`raster.render` already takes a float dpi, so a fractional-DPI floor (change `capped_dpi_for_size` to return float) is the real fix, but it changes a public int-returning function mirrored by the host
(`services/render.capped_dpi`) - not worth it for this threat. If the owner wants a cheap guard: in `_page_scale`, after capping, raise ValueError("Seite zu gross") when
`_page_pixels > MAX_RENDER_PIXELS` (page then fails before allocation). Not included in the patch.
Other info items: bytearray/memoryview copied per chunk by `raster.open_pdf` - convert once in `compress_*` is a micro-optimisation, skip. `test_background_session_does_not_block_other_background_work`
has no assertion (can only hang) - add `assert done.is_set()` style check when touching that file (not part of this patch). SHA-pinning actions: owner decision. v0.2.0 tag: owner step after merge.

### Dependency lower bounds (R6-7 info) - tested, not guessed
`uv venv` py3.12 with the OLDEST candidates: `pikepdf==8.7.0, pypdf==4.0.0, Pillow==10.3.0, pypdfium2==5.15.2` -> full suite 383 passed.
Older probes: `Pillow==10.1.0` fails `tests/test_assemble_odd_images.py` (RGB->I;16 unsupported in Pillow itself), `pypdfium2==5.0.0` fails one parity brightness tolerance (older pdfium build).
Recommended `pyproject.toml`: `["pypdfium2>=5.15,<6", "Pillow>=10.3", "pikepdf>=8.7", "pypdf>=4.0"]` (floors = oldest tested; py3.13/3.14 need newer pikepdf wheels anyway, resolvers handle it).
Host pins pypdfium2 5.15.2 already. Python-3.12-only verification of the floors; add a CI job with `uv pip install --resolution lowest-direct` if the owner wants it enforced.

## R6-8: 15 real mutation gaps - cheapest deterministic test each (all in `tests/test_round6.py`, all killed, verified with `$S/r6/mut6.py`)
- #2 `_page_scale(700,3000,cfg(max_width=595))` -> h == 1240 (long edge binds) and `_page_scale(1500,2000,...)` -> w == 595 (width binds). Also kills the long-edge-uses-width mutant (#2b).
- #4 `_page_pixels(14400,14400,600,DEFAULT) <= MAX_RENDER_PIXELS` and `dpi_rel < 51` (no render needed).
- #73 `capped_dpi_for_size(14400,100,5000) == int(65000*72/14400)` and the long side >= 99% of the cap (tightness).
- #9 bool dpi (`True`) raises ValueError (parametrised with inf/nan/"150"/10**400).
- #13 monkeypatch `_strict_page_count` to raise after a fake render -> `compress_pdf_bytes` returns the input.
- #17 `compress_all_methods(b"not a pdf", strict=True)` -> `ei.value.__cause__ is not None`.
- #32 `_assemble_pdf([(0, jpeg, 100.123456, 50.061728)])`: parse `q a 0 0 d x y cm`; assert dw/dh == the 6-decimal values within 1e-5 (a %.1f mutant is off by up to 0.05).
- #34 `reencode_pdf_structure(b"junk") == b"junk"`.
- #35/#36 build a PDF whose content stream is a stored (zlib level 0) FlateDecode stream via `make_stream().write(..., filter=FlateDecode)` saved with `stream_decode_level=none`;
  `recompress_with_pikepdf` must shrink it > 10x (only `recompress_flate=True` does; **a naive `pikepdf.Stream(pdf, zlib.compress(..))` test does NOT work - qpdf silently
  decodes it on save**, that was my first attempt and it passed for the wrong reason) plus a raw-stream case (kills `compress_streams=False`) and the failure fallback (`b"junk"` -> input).
- #58/#55 `register_backend("  CaseFake ", f)`; `get_backend("casefake")`, `get_backend(" CASEFAKE")` and `BELEG_RASTER=CaseFake` all return the sentinel (monkeypatched `_FACTORIES` copy).
- #66 MediaBox `(10,10,10,500)` and `(10,10,500,10)` -> Letter.
- #68 `pdfinfo.page_count(bytearray(pdf)) == 1`, `page_dims(bytearray(pdf))`.
- #84 `__version__ == tomllib.loads(pyproject)["project"]["version"]` (skips if pyproject not shipped).
Extra mutants of the new code (colorspace check removed, config.dpi default replaced by 150, type check removed, crop fallback reverted, worker_count env frozen, quality upper bound): all killed
(`cfgq` first survived: added `jpeg_quality=101` case).

## Equivalent mutants - spot-check of 4 (verdict: equivalent as claimed, 4/4)
- #3 `dpi_rel = max(1, int(dpi*scale))` without the `scale == 1.0` shortcut: for integer dpi and scale 1.0 identical; for fractional dpi (e.g. 72.5, now legal) it would truncate to 72 - but
  `_check_dpi` accepts floats and `dpi=72.5` on an unscaled page then renders at 72.5 vs 72: so this mutant is observable with a float dpi! Checked: `_page_scale(595,842,72.5,cfg)[0]` = 72.5 vs 72.
  -> NOT strictly equivalent for float dpi (the audit only considered int dpi). Cheap guard added to the reference tests would be `assert C._page_scale(595, 842, 72.5, C.DEFAULT_CONFIG)[0] == 72.5`
  (added, see below). Severity trivial (host sends ints) but the audit's "equivalent" label was wrong.
- #12 `n_in == 0` unreachable: `raster.open_pdf` raises RasterError for a 0-page document before the guard (reproduced: zero-page PDF -> returned unchanged via the RasterError branch). Equivalent.
- #47 `to_pil()` already RGB for `gray=False`: equivalent (pypdfium2 returns RGB, convert("RGB") is identity).
- #57 `except BaseException: raise` in `_PdfiumSession.__init__`: re-raise is what the clause-less code does; the foreground slot release is in `__del__`/`close` (CPython refcount). Equivalent in CPython; the audit's reasoning holds.

### Added after spot-check
`test_round6.py::test_fractional_dpi_is_kept_on_unscaled_pages` (below) kills #3. Verdict adjusts: 3 of the 4 spot-checked are equivalent, #3 is a real (trivial) gap -> 16 real / 8 equivalent.

## Commit grouping on PR #1 (thematic, each green)
1. `fix: validate CompressionConfig and dpi (R6-1/2/3)` - compress.py (`__post_init__`, `_check_dpi`, `dpi: Optional=None`, definitions moved above the class) + tests (config/dpi sections).
2. `fix: bytes-like input contract + README (R6-4)` - `_check_input`, README table/size/validation text + 3 tests.
3. `fix: cpu.worker_count default env resolved at call time (R6-5)` - cpu.py + test.
4. `fix: pdfinfo - empty CropBox means the MediaBox like pdfium (R6-6)` - pdfinfo.py + 3 tests.
5. `test: pin the 15 round-6 mutation survivors (+#3)` - the R6-8 tests.
6. `build: dependency lower bounds = tested minimums` - pyproject.toml only.
Not in the PR: tag `v0.2.0` (owner, after merge), SHA-pinning, R6-7 guard.
