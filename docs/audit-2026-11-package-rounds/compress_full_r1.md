# belegtool-compress full audit r1 (main, 136 tests pass; repro: audit/repro_c.py)

## C-1 (Medium, reproduced) failed methods are indistinguishable from "nothing smaller"
compress.py: _render_chunk swallows per-page exceptions (logs only), compress_all_methods drops the
candidate on page-count mismatch and `except Exception` logs only; unreadable/password source returns {}.
Repro: 2-page PDF, page 2 with /UserUnit 1e7 -> RasterError "Crop exceeds page dimensions" -> jpg/jpg_color/png
all discarded -> {} (same as incompressible). Password-protected PDF -> {} too. Host (core/api._mark_no_gain)
then persists compression_no_gain=True for a document that merely failed.
Fix: return/raise a result carrying per-method status (e.g. compress_all_methods(..., report=dict) or
raise CompressionFailed when ALL methods errored); host must not set no-gain on errors.

## C-2 (Low, reproduced) cpu.worker_count crashes on non-ASCII digit
BELEG_WORKERS="²" -> str.isdigit() True, int() ValueError, propagates from _get_compress_pool/_render_pdf_as_images.
Fix: try int() with except, or use isdecimal()+ascii check; ignore invalid values.

## C-3 (Low, by inspection) minor
- raster._UU_CACHE keeps strong refs to up to 4 whole PDF byte objects for process lifetime (memory retention).
- _render_pdf_as_images pool path: a non-cancel exception from one chunk (e.g. RasterError at open) does not cancel sibling futures.
- pdfium/pypdfium2 unpinned in pyproject (code relies on 5.x API); CI only Python 3.13 (requires-python >=3.10, host matrix 3.12-3.14).

## Checked, NOT bugs (dropped)
UserUnit vs capped_dpi double counting (consistent: px = page_w*dpi/72); standalone boundary (tested); PriorityLock
logic (no deadlock found, fg-session leak mitigated by __del__); host capped_dpi copy identical to pixels.py.
