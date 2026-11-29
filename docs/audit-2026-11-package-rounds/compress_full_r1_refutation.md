# Refutation of compress_full_r1
Repro re-run: C-1 and C-2 reproduce exactly (UserUnit 1e7 page2 -> {}; password PDF -> {}; BELEG_WORKERS="²" -> ValueError).

## C-1: CONFIRMED but narrower; severity Low-Medium (not Medium)
- Host chain: core/api.compress_options -> engine.compress_methods -> _all_methods -> compress_all_methods. api already treats a raised
  exception as failure (CP-4: ok:false, no no-gain), but the package never raises: it logs and returns {}, so the CP-4 guard is bypassed
  and `not options and not token.is_set()` -> _mark_no_gain persists compression_no_gain (also _bake_no_gain at save via evaluated()+empty variants;
  and engine memoises the {} in _mcache).
- Password-protected: effectively UNREACHABLE for host-accepted PDFs (import refuses encrypted/unreadable; empty-password PDFs open fine in pdfium+pikepdf).
  Only a .belegtool node embedding such bytes could reach it. Garbage: refused at import.
- Reachable: any host-accepted PDF where raster fails for one page (e.g. hostile/huge /UserUnit, pdfium crop error; also any per-page render exception, MemoryError-like
  budget errors caught by `except Exception` at compress.py:222) -> candidate dropped (page-count guard) -> {}.
- User sees: the red "undecided" dot silently clears, the node is persisted as "no gain" (survives save/reopen, skipped by sweep), compression dropdown empty
  ("nothing smaller"); the preview of that same page is likely also broken (RasterError banner), so the file is already visibly odd. No data loss; the
  document can be left uncompressed; recovery = none in UI (no re-evaluate), only Rotate clears the flag. Needs malformed PDF => Low-Medium.
- Minimal back-compat fix: package: add `class CompressionFailed(RuntimeError)` and an optional kwarg `strict: bool=False` (or `report: dict|None`) on
  compress_all_methods; when strict and (source unreadable OR every attempted raster method errored/was dropped for page-count/exception) raise CompressionFailed;
  default behaviour (return {}) unchanged. Better, no flag: record failures in `report["errors"]`. Tag + bump pin.
  Host: formats/compress_pdf_bytes shim re-exports; in engine._all_methods pass strict=True and let it propagate (do NOT memoise); api.compress_options already
  catches Exception -> ok:false "Komprimierung fehlgeschlagen." and skips _mark_no_gain. Check that App.jsx sweep tolerates ok:false without retry loop
  (and that _bake_no_gain never sees evaluated()=True for a failed run: evaluated() is memo-based, so not memoising suffices). Add regression test with the UserUnit repro.
  Keep pikepdf-only/partial success (some methods fine, some failed) as a normal result.

## C-2: CONFIRMED, Low (env var set by admin; crash only with exotic digit). Fix: `override.isascii() and override.isdigit()` or try/except int(); trivial.

## C-3 (inspection): 
- _UU_CACHE 4 strong PDF refs: ACCEPTED-RISK (bounded, 4 entries; could be cleared on close but low value).
- pool path not cancelling sibling futures on non-cancel error: worth fixing cheaply (cancel pending futures in a finally) - wastes CPU only after a failure; Low.
- pypdfium2 unpinned: worth fixing (`pypdfium2>=5,<6`), one line; host pins 5.15.2.
- CI only 3.13 while requires-python>=3.10 / host matrix 3.12-3.14: worth adding 3.12 + 3.14 matrix (or raise requires-python); cheap.
