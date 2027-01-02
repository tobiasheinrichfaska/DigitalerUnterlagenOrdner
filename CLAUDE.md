# CLAUDE.md — DigitalerUnterlagenOrdner (BelegTool)

> Workspace-wide conventions (language, git, build, collaboration): [`c:\skripte\private\general stuff\CLAUDE.md`](../../private/general%20stuff/CLAUDE.md)

> **Branch rule (workspace: own branch → `test` → `main`; the main branch here is `master`; introduced 2026-12-05):**
> 1. Every change is developed on its **own branch**, started from `test`.
> 2. It goes into **`test`** first (pull request); the checks must be green. A cloud session may merge into `test` on its own once they are.
> 3. **`test` has passed** when the checks on `test` are green **and** Tobias has tried that state and said so.
> 4. Only then **`test` → `master`**, only on Tobias' instruction or after asking him. Nothing else goes into `master`: no feature branch, no direct commit or push. Urgent fixes take the same way.
>
> Release tags `v*` are set on `master` only. Releases and the Store upload are manual; nothing deploys automatically from `master`. Read from the default branch only (effective after `test` → `master`): `.github/dependabot.yml`, the issue templates and the `blob/master/...` links (privacy policy, `BETA_TESTING.md`). Dependabot *security* updates ignore `target-branch` and may still open pull requests against `master`; rebuild those on `test`. CodeQL runs as the advanced setup `.github/workflows/codeql.yml` (master + test, weekly from the default branch; since 2026-12-21, Tobias' decision). The GitHub default setup is switched off for it (`gh api -X PATCH repos/tobiasheinrichfaska/DigitalerUnterlagenOrdner/code-scanning/default-setup -f state=not-configured`); both at once make the upload fail. `test` no longer needs its branch protection rule for the scan.

---

## Project overview

Desktop application for hierarchical management, preview, and export of PDF documents and receipts. Platform: Windows. UI: **React + Vite SPA inside a pywebview host** (Edge WebView2). Version: **3.11.4**.

Entry point: **`host.py`** — the single pywebview host. `python host.py` launches
the GUI; `python host.py <file.belegtool>` opens that file on startup.

> **v3.6.0 removed the legacy Tk GUI** and the dual `app.py` entry point. The only
> front end is now the React/pywebview GUI; `host.py` is the sole entry. Removed
> files: `app.py`, `launch_util.py`, `belegtool_main.py`, `panel_controls.py`,
> `view_tree.py`, `view_preview.py`, `status_display.py`, `test_mode.py` (and their
> tests). `tkinterdnd2` is gone from `requirements.txt`.

---

## Architecture

**Top-level layout (Python):** `core/` = pure data-driven domain (model, commands,
engine, bridge, session, api, render_policy) with `core/ipc/` for the named-pipe
transport; `services/` = stateful infra (render cache, CPU fairness, variants);
`formats/` = `.belegtool` I/O + conversion (pdf_node, pdf_storage, toc_export,
compress_pdf_bytes); `universal_importer/` = multi-format import package;
`datev` = the lazy DATEVconnect integration (installed from the repo `datev-dokab`, see below; DATEV-mode only; never imported when
off — `inapp`, `client`, `writeback`, `provenance`, `config`, `transport`, `types`,
`endpoints` (URL builder), `synthetic_pdf` (probe/test PDF); the research tool `probe_gui` lives in `tools/datev_probe/`);
`infra/` = ports + per-user state (tasks, log_config, tools, `limits.py` re-export, `settings.py`,
`file_lock.py`, `window_geometry.py`); `host.py`/`version_info.py` =
entry/config; `webui/` = React frontend (`src/lib/` holds its UI-free logic).

### Entry point & host

| File | Role |
|---|---|
| `host.py` | **The single entry point.** pywebview host: one shared `CoreApi`, one `HostApi` **per window** (bound to the window uid). Native dialogs, `new_window`, per-window close guard (`window.__belegDirty`), startup `_prewarm` of the heavy PDF libs. The **first** window **persists its geometry** (size/position/monitor) to `%APPDATA%\…\window.json` on close and restores it on next launch; a saved geometry whose monitor is gone falls back to the default; a maximized window opens maximized again, minimized saves nothing (validated by the pure [`infra/window_geometry.py`](infra/window_geometry.py), tested). |

### The three separable libraries live in their own public repos (since 2026-11-27)

⚠️ **`packages/` no longer exists in this repo.** `datev-dokab`, `belegtool-archives` and `belegtool-compress` were extracted with
their full history (`git filter-repo --subdirectory-filter`) into
[`tobiasheinrichfaska/datev-dokab`](https://github.com/tobiasheinrichfaska/datev-dokab),
[`…/belegtool-archives`](https://github.com/tobiasheinrichfaska/belegtool-archives) and
[`…/belegtool-compress`](https://github.com/tobiasheinrichfaska/belegtool-compress) (branch `main`; pinned states see *Package pins* below).
`requirements.txt` pins them as `name @ git+https://github.com/tobiasheinrichfaska/<name>.git@<40-hex-SHA>  # <tag or state>` (commit SHA, tag only in the comment; non-editable; build needs git + network; guard `tests/repo/test_requirements_pins.py`).
**Change flow:** edit + test in the package repo **as a PR there (never only host-side)** → **audit rounds with adversarial refutation on that PR (reviewer → independent refuter → fix commits → re-audit). A state is CLEAN only when a COMPLETE audit of the whole state (not a delta review, not a mutation re-run, not green CI) ran without any objection; every fix makes the next round a full round again (owner definition 2026-11-28)** → owner merges + tags → bump the SHA (`git ls-remote <repo> refs/tags/<tag>`) in `requirements.txt` (the CI job `raster-parity` reads it from there) → re-run the
full gate here. For a local dev loop: `pip install -e <clone>` into `.build_venv`, then reinstall the pinned SHA before committing.
Each package repo has its own CI (`.github/workflows/ci.yml`: ubuntu + windows, Python 3.13, pytest; green 2026-11-27). The host tests that
read package metadata (`tests/repo/test_no_agpl_pdf_deps.py`) now use the installed distribution's metadata; the CLA-copy test
(`test_package_cla.py`) is gone — **the CLA exists in four `CONTRIBUTING.md` copies (this repo + the three packages); change them together by hand.**
SPDX: `scripts/add_spdx_headers.py` only covers this repo now.

> **Current hand-over: [`docs/UEBERGABE_2026-12-26.md`](docs/UEBERGABE_2026-12-26.md)** (state, next steps, open decisions); plan for faster and
> better ordered tests: [`docs/TESTPLAN_2026-12-26.md`](docs/TESTPLAN_2026-12-26.md) (nothing of it built yet).
>
> Historisch: [`docs/PC_START_2026-11-29.md`](docs/PC_START_2026-11-29.md) und [`docs/UEBERGABE_2026-11-29.md`](docs/UEBERGABE_2026-11-29.md) (Statuszeile oben in der Datei; Audit-Berichte in `docs/audit-2026-11-package-rounds/`).

**Package pins (2026-12-21, belegtool-archives `v0.2.2` + belegtool-compress `v0.2.1`; datev-dokab 2026-12-04):** datev-dokab `v0.2.0` (`78f54e8eff73a8971c2953b45a37a493280547ba`), belegtool-compress `v0.2.1` (`f892021e7c16a8505701c6996397455bc49b5132`; Windows thread-priority fix), belegtool-archives `v0.2.2` (`2778644f1946b98ef55977a0d6b009965b037723`; mail charset labels via data table, BOM-prefixed .eml, text after an attachment becomes `namenloser Anhang <Zeit>.txt/.html` instead of the stub `kein Dateiname`, host guard `tests/importer/test_nameless_attachment_gate.py`; stricter TAR/MSG limits and more visible stubs, see its CHANGELOG; since `v0.2.0` includes #3: nameless mail attachments are named `namenloser Anhang <Zeit>.<ext>`, host guard `tests/importer/test_nameless_attachment_gate.py`). **Host side done with the pin bump:** `engine._all_methods` passes `strict=True` (a `CompressionFailed` is not memoised; `compress_options` and `render_compressed_window` answer `ok:false`, no no-gain verdict; guard `tests/render/test_compress_failed_not_cached.py`); the host-side `_zip_ratio_guard` is gone, the ZIP ratio guard is the package's and degrades the single member (`tests/importer/test_containers.py` S-5); `scripts/raster_compare.py` no longer uses the removed `raster.PDFIUM_LOCK` (guard `tests/repo/test_scripts_raster_api.py`). datev-dokab `v0.2.0` returns no baseline for empty bytes, so `_datev_complete_baseline` passes a placeholder (guard `tests/datev/test_datev_coreapi.py::test_open_checkout_does_not_block_on_connecting_service`; without it every deferred checkout write-back answered `conflict_changed`). A failed server read while completing or re-establishing a baseline is not kept: the next write-back asks again (guards `…_is_retried_after_a_transient_server_error`, `…_without_server_stamp_is_not_cached`). `PreviewControls` shows a failed evaluation and retries on the next dropdown open. Note: for a deferred or re-established baseline `open_change_dt` is read at write-back time, so only the content hash guards against foreign changes there.

### `datev-dokab` (import name `datev`, no dependencies)

The package must not import host modules (guarded there by `test_datev_standalone.py`); tests that need `core`
stay here (`tests/datev/test_datev_coreapi.py`, `test_datev_provenance_roundtrip.py`). `belegtool.spec` collects it as a hidden
import. A non-frozen `datev.config.json` is read from `DATEV_CONFIG_DIR` (never the CWD).

### `belegtool-archives` (import name `belegtool_archives`, no hard dependencies)

Container readers (ZIP/TAR/TGZ/EML/MSG, nesting limits, bomb guards) and the shared caps (`limits.py`). **Boundary:**
the package never imports the host (`infra`/`core`/`formats`/`universal_importer`, guarded by `test_standalone.py`);
logger `logging.getLogger("belegtool_archives")`; member conversion (image/Office/HTML → PDF) is **injected** as
`convert_member(content: bytes, name: str) -> bytes | BytesIO` (default: only `.pdf` passes through).
`universal_importer/archives.py` is a thin shim that injects `UniversalImporter.convert`; `infra/limits.py` is a re-export.
`.msg` is read by the package's OWN reader `msg_reader.py` (+ `rtf_deencap.py`) on `olefile` (BSD-2) + `compressed-rtf`
(MIT), extra `msg` (`extract-msg` GPLv3 + RTFDE LGPL were removed 2026-11-26, guard `tests/repo/test_no_gpl_msg_deps.py`);
without the extra `.msg` degrades to „nicht importierbar". Body order HTML > HTML unwrapped from encapsulated RTF > plain
text as minimal HTML > raw `.rtf` (an ordinary RTF is not converted); an attached Outlook message is recursed. Parity and
reader tests in the package repo use **synthetic fixtures only**. Host-side companions:
`tests/importer/test_zip_member_guard_host.py`, `tests/core/test_limits.py`.

### `belegtool-compress` (import name `belegtool_compress`: `compress`, `cpu`, `pixels`, `raster`, `pdfinfo`)

Render-based and pikepdf compression plus the CPU-fairness primitives; deps pypdfium2/Pillow/pikepdf/pypdf (PyMuPDF only as
`oracle`/`dev` extra). **Boundary:** never imports the host nor `belegtool_archives` (guarded by `test_standalone.py`);
logger `logging.getLogger("belegtool_compress")`. `formats/compress_pdf_bytes.py` and `services/cpu.py` are thin re-exports
(guarded by `tests/render/test_compress_reexports.py`; `core.engine` lazy-imports through the shim). `pixels.capped_dpi` is a
deliberate small copy of `services/render.capped_dpi` (keep both budgets in step). Stay in the host: `render.py`,
`render_service.py`, `variant_store`/`variant_blobs`, `infra/limits`, and the engine-bound tests
(`test_engine_compress_cancel.py`, `test_engine_jpg_color.py`).

**Non-raster work runs on pikepdf (2026-11-25, step 1 of [`docs/pymupdf-extract-msg-ersatz.md`](docs/pymupdf-extract-msg-ersatz.md)):** `belegtool_compress/pdfinfo.py` (`page_count`, `page_dims` = CropBox∩MediaBox, inherited attrs, /Rotate snapped to 90°, /UserUnit, MuPDF's
Letter default for a missing/empty box; `services/render.page_count/page_dims` delegate), `RealEngine.split_chunks` (pikepdf page copy; **internal
GoTo/Dest links are dropped** per part, URI links stay), the compressor's image→PDF assembly `_assemble_pdf` (JPEG as DCT, 8-bit PNG as its deflated
IDAT + predictor, identical page images shared; PNG variants are now genuinely small instead of raw samples, 16-bit grey PNG no longer renders black)
and the page-count guards. Parity tests (fitz as oracle): `tests/render/test_pdf_nonraster_parity.py`; `tests/test_assemble_*.py` in `belegtool-compress`.

**PyMuPDF is gone from the product (2026-11-26, step 3): rasterizing = pypdfium2 behind `belegtool_compress/raster.py`.**
`raster.open_pdf(bytes)` → `page_count` / `page_size(i)` (points as displayed, rotation/CropBox/UserUnit) / `render(i, dpi, gray)` (PIL, white
background, annotations + form fields drawn); `services/render.py` (`render_page`, `render_pdf_to_images/pngs`) and `compress.py`
(`_render_chunk`/`_render_one_page`) call ONLY this interface. Backend = `PdfiumBackend` (pypdfium2 5.16.1, BSD-3/Apache-2.0, bundled `pdfium.dll`);
`BELEG_RASTER` selects another registered backend (default `pdfium`; PyMuPDF is registered only by the test oracle `tests/fitz_backend.py` in `belegtool-compress`).
Behaviour worth knowing (all measured in [`docs/pdfium-spike.md`](docs/pdfium-spike.md), tool `scripts/raster_compare.py`):
- **pdfium is NOT thread safe → one process-wide simple lock plus a foreground counter** around every pdfium call (belegtool-compress `v0.2.0`, PR #6; `v0.1.0` had a `PriorityLock`). A *foreground* session (interactive preview page; default for
  a non-pool thread) raises the foreground counter for its lifetime; queued *background* work (threads marked by `cpu.set_current_thread_below_normal` = the prefetch and compression pools, or `background=True`) waits for it with a **cap of 0.5 s**, and `close` never blocks.
  An interactive page waits for at most one running render (≈ 1.7× the single-page time under 4 background threads with the old priority lock; a plain `Lock` gave 5× — re-measure with the new design). Consequence: **the pools give fairness, not throughput** (they were GIL-bound
  ~1.2× under PyMuPDF too). Never open a foreground session and then wait for background work on the same thread.
- **/UserUnit is applied by us** (pdfium ignores it); **grey = RGB render + Pillow `L`** (not pdfium's grayscale flag, not MuPDF's brightening `csGRAY`):
  colour stamps in the grey `jpg`/`png` variants are a bit darker than before. Pixel size = `ceil(pt·dpi/72)` like before; pixel budget `MAX_RENDER_PIXELS` unchanged
  (plus a 256 MP hard cap in the backend).
- A document is opened **per session and closed deterministically** (no leak over 1000 pages); a wrong password / garbage raises `RasterError` (→ empty preview / skipped candidate).
- Parity tests with PyMuPDF as optional oracle live in `belegtool-compress` (`tests/test_raster_parity.py`, `test_raster_pdfium.py`); licence guard here:
  `tests/repo/test_no_agpl_pdf_deps.py`; shipped-set smoke `scripts/smoke_no_pymupdf.py` (CI `no-pymupdf-runtime`); CI `raster-parity` (ubuntu + windows).
  PyMuPDF stays in `requirements-dev.txt` (+ numpy for the tool) as test oracle and fixture generator for `tests/`/`scripts/` only.
  **Windows-only unverified:** PyInstaller bundling of `pypdfium2_raw/pdfium.dll`, rendering under RDP, real scans.

### Data model

| File | Role |
|---|---|
| `formats/pdf_node.py` | `PDFNode`: serialization carrier for the `.belegtool` I/O path only (bytes + metadata, `to_dict`/`from_recursive_array`; `copy` removed 2026-11-04, I-2). **No rendering, no operations** — split/merge/rotate/compress live in `core/engine` |
| `formats/pdf_storage.py` | `PDFStorage`: JSON serialization, export with TOC, .belegtool format |

### Import & Export

| File | Role |
|---|---|
| `universal_importer/` | Multi-format import **package**: `importer.py` (the `UniversalImporter` detect+dispatch class), `converters.py` (per-format functions: images jpg/jfif/png/bmp/tif/gif/webp/heic (EXIF + alpha→white + 100-MP cap), Office via COM, txt/rtf/md/html/htm (BOM UTF-8/16, strict UTF-8, else cp1252; HTML honours `<meta charset>`) + the `data:`/`cid:` link guard), `html_fields.py` (pure: filled form fields, lists and ticks of an HTML page as text, because xhtml2pdf shows wrong or no values; accepted: a value whose field only a style sheet hides is shown, a lost answer would be worse), `archives.py` (thin shim over the separable package `belegtool_archives`, see below: ZIP/TAR/email extraction + bomb guards, with `UniversalImporter` injected as the member converter), `office_process.py` (Toolhelp process list of the own session + process handle: which Office process the watchdog may end, see Known Limitations). `__init__` re-exports the public surface. |
| `formats/toc_export.py` | PDF export with printed TOC, clickable annotations (pikepdf), sidebar bookmarks, auto-split >100 pages |
| `formats/pdf_forms.py` | Page copying that keeps form fields: `has_form` / `concat_pages` (see *Form fields* below) |
| `formats/own_resources.py` | `keep_own_resources`: every way that cuts pages out of a document (split, page-level export split) first leaves each page only the fonts, pictures, patterns and states it draws with (audit 84: programs like FPDF write ONE list for all pages, so each part carried the scans of all others, also of a page redacted later). An entry stays if its NAME stands anywhere in the contents, the looks of the fields, or the forms, patterns, masks and Type3 letters these name (audit 85: their own lists are cut down too; who has none is looked up in every list around it). Nothing is parsed, only names are searched, so opening stays quick. `.belegtool` files split by an older version are cleaned on opening (`without_foreign_resources`, pages with several pictures only); the file on disk keeps them until it is saved again. A page that cannot be read for certain stays as it is |
| `formats/compress_pdf_bytes.py` | Render-based compression (JPG/PNG), pikepdf structural compression, method comparison |
| `formats/redact_pdf.py` | Redaction engine (2026-12-18): affected pages (or all with `rasterize_all`) rendered by pdfium at fixed 200 DPI colour (pixel-capped), black boxes burned in with Pillow, page replaced by ONE image (JPEG or PNG, whichever is smaller; ~40 lines copied from `belegtool_compress`, the package is unchanged); result built in a NEW `pikepdf.Pdf` (no Info/XMP/outline/attachments/names); unaffected pages are rebuilt by `formats/redact_copy.py` (below); **fail-closed self-check** (`verify`: page count, burned pages image-only + no text, no output stream whose decoded bytes belong only to a burned page, none of the caller's `markers` — UTF-8/UTF-16/hex spellings — in the decompressed file) |
| `formats/redact_copy.py` | Copy of the unaffected pages as a **whitelist** (audit round 2, 2026-12-18): `KINDS` tables list the only keys/value kinds copied per object kind (page, annotation, widget/field, action, destination, appearance, resources, form XObject); everything else is dropped and never followed. Annotations only of whitelisted subtypes (Link with URI or GoTo to a KEPT page, Widget of kept pages, Text/FreeText/markup …), actions only URI and GoTo-to-kept-page (+ `/Next` chains; JavaScript, ResetForm, Hide, SetOCGState, Rendition, Thread, Launch, SubmitForm, Named … are dropped, also on widgets); GoTo targets are remapped to the new page objects. `plain()` never crosses an indirect dict or stream. `check_page_tree` refuses a malformed page tree up front (duplicate page/node, null kid, wrong `/Count`, cycle, pikepdf/pdfium disagreement) with a German reason — nothing is redacted then (refuse, not rasterize-all). It walks a SEPARATE open with `inherit_page_attributes=False` (2026-12-20): pikepdf's default open gives a page listed twice its own copy, so a duplicate with a matching `/Count` used to pass and only one occurrence was burned (the other kept text and stream); the redaction and the pattern search both use it (guard `tests/redaction/test_redact_page_tree.py`). `compute_cut` builds the objects owned by burned pages independently of the copier; `prove` fails closed if any cut object, or a stream with the same decoded digest, reached the output unless it is shared by design: the kept page's own geometry, `/Contents`, the resources its streams use (fonts, XObjects, shadings, patterns, colour spaces, ExtGState), its annotations' own `/AP` streams and the AcroForm `/DR` entries named by kept widgets. **Audit 4:** "used" is decided by `formats/redact_content.py` (below), never by a name hit; `prove` recomputes the used entries itself (`_proof_roots`) so a resource the planner took along without a lookup is refused; a kept page whose content cannot be tokenised is rasterised like a burned page; a widget on no page at all (left over by a split) does not taint its field, and without an `/AcroForm` in the source none is written (audit 72); OCMD `/VE` keeps its group references (`_k_ve`, an element that is no group refuses the redaction); a `/T`-less intermediate below a named top field is tainted up to the top and down to every `/T`-less kid. **Audit 96:** a kept page on which a form, mask or appearance draws something that stands only in the list of the PAGE (viewers look there last) is rasterised (`check_own_resources`); before, it lost the picture without a word. `/DefaultRGB` and its kin always go along |
| `formats/redact_content.py` | Pure content-stream tokeniser (audit 4): `used_resources(bytes)` → `{category: names}`; a name counts only as the operand of its operator (`Do` → XObject, `Tf` → Font, `gs`, `sh`, `cs`/`CS` + inline-image colour space → ColorSpace, `scn`/`SCN`/`sc`/`SC` → Pattern, `BDC`/`DP` → Properties); strings, comments, arrays, dictionaries and inline image data never count; `Unparseable` on anything incomplete or an inline image whose end is unclear (fail closed). Tests: `tests/redaction/test_redact_content.py`, `test_redact_kept_resources.py` |
| `formats/redact_budget.py` | Resource budget of one redaction (audit 11): `decode_limited` (bounded decode, `TooLarge`/`Doubt`), streamed `decoded_digest`/`raw_digest`, per-stream / per-operation decode limits, 120 s time budget (`start`, `check_time`). Tests: `tests/redaction/test_redact_budget.py` |
| `formats/redact_find.py` | Pattern search, pdfium side (2026-12-19): reads the TEXT LAYER page by page under `belegtool_compress.raster._pdfium_call` (the package has no text API; guard `test_pdfium_lock_api_of_the_raster_package_is_still_there`), runs `core/redaction_patterns`, maps each hit's character boxes (user space, CropBox + /Rotate applied by `core/redaction_geometry`) to padded rectangles in fractions of the VISIBLE page. Pages without text are reported (`pages_without_text`), never searched (no OCR). 60 s budget, ≤ 2000 rectangles, ≤ 400 000 characters per page; every refusal is a `RedactionError`. Tests: `tests/redaction/test_redact_find.py`, `test_redact_find_sources.py`, `test_redact_find_limits.py` |

### Utilities

| File | Role |
|---|---|
| `infra/tools.py` | `prepare_import`: the ONE check for a PDF that becomes an entry (file, archive, mail): `sanitize_pdf` repairs via pikepdf (no-op on readable files), then refused if it needs a password, has no page or cannot be copied; pages the file lists but no longer holds are counted for a warning (import, open → path unbound, repaired copy); a file in which pdfium and pikepdf see different pages (or another size, because a page names another parent than the one listing it) is written anew, so the preview shows what gets saved. Accepted: if the page list itself is destroyed (`/Kids` and what pdfium reads), a loss cannot be told. Never on the `.belegtool` load path. |
| `infra/pdf_pages.py` | The one way to copy pages with pypdf (merge, save, export, folder data): `open_reader` (links by name/number → by page, odd page tree rewritten so pypdf counts like pikepdf/pdfium) + `copy_pages` (never `writer.add_page`: it follows links recursively); whole documents go through `append_document`, which rewrites a file pypdf stumbles over and copies once more. The pikepdf path for forms calls `resolve_links`. On import it also makes pypdf keep the bytes of a name (`/B#E4r`, a lone `#`): pypdf respelled it, and the picture, font or switched-off layer was lost for the page (audit 86; accepted: a name with `#00`, forbidden by the standard, is still lost). Guards `tests/export/test_linked_pages.py`, `test_odd_names.py` |
| `version_info.py` | `APP_NAME`, `VERSION` (currently 3.11.4) |
| `infra/log_config.py` | Logging setup |

### Headless core layer & ports (GUI-decoupled)

The domain model and processing modules import **no `tkinter`**. With the legacy
Tk GUI removed (v3.6.0), the only UI is the React/pywebview host; the React
migration that this decoupling enabled is effectively complete.

| File | Role |
|---|---|
| `services/render.py` | **Headless** render: `render_pdf_to_images` (PIL), `render_pdf_to_pngs` (PNG bytes for the SPA), and the windowed-cache primitives `render_page` (single page), `page_count`, `page_dims`. |
| `core/render_policy.py` | **Pure** prefetch policy: `predict_window`, `next_fill_target`/`fill_order`. No rendering/threads/UI — the brain of the windowed render cache. |
| `services/render_service.py` | **Stateful** `RenderService` + `RenderCache`: global 200 MiB LRU keyed `(node, version, page, dpi)`, generation token, CPU-throttled background filler that warms **up to `max_workers` pages at once** on a below-normal-priority thread pool. Rendering + CPU reading are injected (testable with fakes). `CoreApi` owns one instance; `render_window`/`page_count`/`page_dims` use it (version = `crc32` of the effective bytes → auto-invalidates on edit). |
| `services/cpu.py` | **CPU-fairness primitives** for the background pools: `worker_count` (capped 4 local / 2 RDP, `BELEG_WORKERS` override), `set_current_thread_below_normal` (so background work yields to interactive/other sessions), `SystemCpuSampler` (`GetSystemTimes`, no extra dep → prefetch backs off under load), `is_remote_session`. Pure/injected → unit-tested headless. ⚠ pdfium rasterization is serialized by one process-wide lock in `belegtool_compress.raster` (simple lock + foreground counter since belegtool-compress `v0.2.0`, see *PyMuPDF is gone*), so the pool's value is fairness + foreground preemption, not throughput (true multicore would need processes — see Open items). |

### Data-driven core (`core/`)

A separate, immutable, fully data-driven model (no Tk, no threads) — the basis
for the core service + React UI. **Reference: [`docs/data-model.html`](docs/data-model.html)**
(entities, commands, ER map) and [`docs/DATA_CONTRACT.md`](docs/DATA_CONTRACT.md).

| File | Role |
|---|---|
| `core/sniff.py` | Pure content check before open/import/startup (kind + defects), see Known Limitations |
| `core/open_policy.py` | Pure: a directly opened plain PDF with more than one page opens in the organizer as a new unsaved document (command line routing + `CoreApi.open`) |
| `core/save_policy.py` | When a directly opened plain PDF may be overwritten: consent + backup (`OverwriteGuard`), DATEV checkout path test |
| `core/model.py` | Immutable `Node`/`Document` value types + pure tree transforms (structural sharing) + serialization |
| `core/commands.py` | Frozen command data + pure reducer `apply(doc, cmd, engine=None)` (structural + engine-backed) |
| `core/engine.py` | `Engine` port (compress/rotate/split/merge/page_count/**redact**) + `RealEngine` (incl. `forget(*sources)`: drops every variant/digest memo of given old bytes) |
| `core/redaction.py` | **Pure** redaction types (2026-12-18): `Region` (fractions 0..1 of the visible page, top-left origin), `normalize_regions` (clamp like Compress, corners ordered, slivers dropped, page range, NaN/inf refused, zero usable regions refused), `affected_pages`, `RedactionError`, data-driven `redaction_warnings(facts)` (static texts + `details`; incl. `backup_on_save`: the next save of a plain PDF creates `<file>.original.bak`, which holds the unredacted version) |
| `core/redaction_patterns.json` + `core/redaction_patterns.py` | **Pure, data-driven pattern search** (2026-12-19): the JSON holds the patterns (`iban`, `ustid`, `steuer_id`, `email`, `bic`, `steuernummer`, `geburtsdatum`, `telefon`: regex `forms` with optional `context` (text before must match, e.g. „geb.“ for dates, „BIC“ for BICs) `separators` (a regex character class: layout characters removed before checking, e.g. whitespace, `-`, `.` and `/` for the IBAN; soft hyphens and zero-width characters are already dropped and hyphen/space variants unified by `normalize` in `redaction_patterns.py` before any pattern runs), `validator`, `priority`) and the tables (IBAN lengths, BIC countries, phone digit range); the code holds only the validators (IBAN mod-97, Steuer-ID § 139b AO + ISO 7064, USt-IdNr DE, calendar date, …) and `PatternSet.find(text, pattern_ids, year_max, deadline)`. A regex with a group named `hit` is matched through a lookahead so candidates may start inside each other (IBAN, national phone). A validator may answer a SHADOW (`strong=None`): the candidate looks like an IBAN but fails the check; it is never reported but keeps its pieces from being offered as a phone number (a mistyped IBAN leaves nothing behind, a phone number AFTER an IBAN is still found). No regex may nest an unbounded repeat (audit: ReDoS); `deadline` is checked per candidate and per form (`PatternTimeout`); more than 5000 ACCEPTED hits of one form is `PatternLimit` (never a shortened list). A candidate that is longer than its validated length is trimmed (IBAN glued to „EUR“). Overlaps are resolved over ALL patterns before the user's selection filters (a Steuer-ID is never also offered as a phone number). Shared cases: `tests/redaction/redaction_cases.json` (positive + false-positive guards, also meant for a future JS twin); tests `tests/redaction/test_redact_patterns.py` |
| `core/redaction_geometry.py` | **Pure** geometry of the search: `visible_fractions` (user space → fractions of the visible page: CropBox origin, /Rotate 0/90/180/270), `group_lines` (one rectangle per line, in user space), `pad` (≥ 1.5 pt or 10 % of the glyph height). Tests: `tests/redaction/test_redact_geometry.py` |
| `core/session.py` | `DocumentSession`: undo/redo + event log (replay invariant); `apply_irreversible(Redact(in_place=True))` clears undo/redo/`initial`/saved marker/silent memo (`DocumentSession.dispatch` refuses an in-place `Redact`; `CoreApi.dispatch` refuses a wire `Redact` in both modes, so the only way in is `CoreApi.redact`) |
| `core/bridge.py` | Convert ↔ `PDFStorage`/`.belegtool` (load/save real files into the model) |
| `core/ipc/{server,pipe,protocol,client}.py` + `core/cli.py`, `core/__main__.py` | Per-user named-pipe **core service** (Step 0a): IPC transport (`core/ipc/`) + CLI entry points (`core/cli`, `python -m core`) |

Covered by `tests/core/test_model.py`, `test_commands.py`, `test_engine_commands.py`,
`test_split_merge.py`, `test_session.py`, `test_bridge.py`, `test_core_*.py`.

**Redaction ("Schwärzung") — backend (2026-12-18, `feat/redaction-core`) + UI P3 (2026-12-19, branch `feat/redaction-ui`).** `Redact(node_id, regions, rasterize_all, markers, in_place)` (wire: regions list ⇄ tuple; a wire `Redact` is refused in both modes, PR #81). **Bridge surface:** `CoreApi.redact(session, node_id, regions, mode="replace"|"copy", rasterize_all=False, confirmation=None)` — no `markers`, no `confirmed`. **Replace** is irreversible and needs a server-issued, single-use, 300 s confirmation token bound to exactly this operation (session, node, regions, rasterize_all, and the entry's content version = length + crc32 of its bytes; a token issued before the entry's bytes changed is spent and refused with „Der Eintrag hat sich seit der Rückfrage geändert …“, nothing redacted): the first call answers `{ok: False, code: "needs_confirmation", confirmation: <token>}`, the UI asks the user and repeats the call with the token. What stays UI-only: the user's actual click (a script in the page could replay the token — the bridge page is trusted code) and `forgo_original_backup(session, confirmed=True)`. `_redact_entry(…, markers, confirmation)` is internal (tests, no JS exposure). Runs `DocumentSession.apply_irreversible`, then `_purge_after_redaction` (engine `forget`, version memo `_vcache`, `_pcount`, `_last_seed`, render cache of the node, in-flight compression token); the purge epoch is captured BEFORE the work (`RealEngine.work_epoch()` thread-local + `@_epoch_scoped` on `render_compressed`, `render_compressed_window`, `compress_options`) so a result computed from the old bytes is never memoised again. The whole call holds the **session lock**, `open_node_in_pdftool` takes the same lock; **copy** = undoable sibling „<name> (geschwärzt)“. Refused while the PDF tool holds the node (`code: node_locked`). **Backup file of a plain PDF (F3):** after a replace + save of an opened plain PDF the save policy would create `<file>.original.bak` holding the unredacted original; the answer's `warnings` name that file (`backup_on_save`) and `CoreApi.forgo_original_backup(session, confirmed=True)` lets the user skip it (only after a redaction in this session; forgotten on reopen; the original is then unrecoverable). Owner decisions 2026-12-15: replace is the default, copy the second mode; only affected pages are rasterized (`rasterize_all` for the whole file); fixed 200 DPI colour. Tests: `tests/redaction/`, one file per topic (since 2026-12-31; the audit round stands only in the comment above a test; nothing here may be named after a round): `test_redact_core` (regions, session, fake engine), `test_redact_api`, `test_redact_confirmation` (token, warnings), `test_redact_races`, `test_redact_leftovers` (backup, view files, other windows), `test_redact_result` (marker PDF + negative control, second redaction), `test_redact_page_tree`, `test_redact_kept_resources`, `test_redact_content`, `test_redact_annotations` (whitelist + fuzz of random link/annotation/action graphs), `test_redact_fields`, `test_redact_symbol_looks`, `test_redact_layers`, `test_redact_document_level`, `test_redact_budget`, `test_redact_messages`; search: `test_redact_patterns`, `test_redact_geometry`, `test_redact_find`, `…_find_sources`, `…_find_limits`. Shared builders: `redact_support.py` (`rd` does the token round trip), `redact_pdf_parts.py`, `redact_api_support.py`, `redact_find_parts.py`, `redact_find_support.py`. Bridge facade: `tests/host/test_host_redact_bridge.py`. Manual cases: [`manual_tests/11_schwaerzen.md`](manual_tests/11_schwaerzen.md).

**Redaction UI (P3, 2026-12-19).** Draft lives only in the page: `webui/src/lib/redaction.js` (pure: fraction/pixel conversion, page-range parser, `draftReducer` with own undo/redo, `toWire`, `interpretResult`, `source: 'manual'|'pattern'`), `hooks/useRedaction.js` (mode + draft + the two-step confirm round trip; the mode ends when the selection changes, a changed page geometry drops the bars with a hint), `RedactionOverlay.jsx` (pointer draw/move in page fractions, focusable bars with keyboard operation), `RedactionPanel.jsx` (control strip), `RedactionDialog.jsx` (confirm dialog with all warnings + result/failure dialog, optional „Sicherungskopie beim Speichern weglassen…“). Entry: toolbar „Schwärzen“ and context menu „Schwärzen…“. Bridge: `HostApi.redact` / `forgo_original_backup` were missing from the facade and are added (guard `tests/host/test_host_redact_bridge.py`); the `needs_confirmation` answer now also carries `warnings` (`CoreApi._preview_redaction_warnings`, guard `tests/redaction/test_redact_confirmation.py`) so the dialog shows them BEFORE the user agrees. Tests: `lib/redaction.test.js`, `App.redaction.test.jsx`, `e2e/redaction.spec.js` (stub `redact` in `e2e/bridge.js`). **Audit 2026-12-21:** while the mode is on, Delete / arrow / Insert keys outside a bar never act on the tree (`useKeyboard` `redactionActive`; since audit 2026-12-23 Ctrl+Z / Ctrl+Y there undo/redo the BARS, never a document step); Ctrl-deselecting the entry itself and a context-menu „Löschen“ of it ask before the draft goes, deleting ANOTHER entry keeps the entry selected; while „Als Kopie schwärzen“ runs, selection changes, context-menu „Löschen“ and Strg+O / „Öffnen“ are refused with „Schwärzen läuft – bitte warten.“ (audit round 6: never silently) and „Schwärzen beenden“ and the toolbar „Schwärzen“ switch are greyed out; while bars are drawn the toolbar ↶/↷ of the document are disabled and the context menu of the entry offers no „Schwärzen…“, „Aufteilen“, „Im PDF-Tool öffnen“, merge or group (each would replace the entry or drop the bars); „Ganze Datei rastern“ is frozen while a call runs (the token is bound to it); the „Seitenform hat sich geändert – die Balken wurden verworfen“ hint appears only when bars were dropped (not after a replace, whose new bytes change the geometry with no bar left); a draft with bars is dropped only after asking (`window.confirm`: another entry selected, „Schwärzen…“ of another entry, „Schwärzen beenden“, toolbar toggle, Strg+O / „Öffnen“; after „Als Kopie schwärzen“ the draft is cleared before the copy is selected (`select(n, { draftSpent: true })`), so no question appears; `useRedaction.leaveAsking`, App `select` answers `false` when declined); „Unwiderruflich schwärzen“ after the bars were dropped under the open dialog reports `draft_gone` instead of doing nothing; „Als Kopie schwärzen“ shows in the panel and in the result that the unredacted original stays in the document and goes along with save/export/DATEV; the success text names only the structural self-check; the confirmation token key carries the entry content version (`_redact_key`: length + crc32) and is compared again under the session lock; a token for older content answers `content_changed` with its own text (not „abgelaufen“); `_refuse_open` runs inside the guarded open block (a MemoryError releases the file lock). Tests: `App.redaction.test.jsx` (audit 2026-12-21 block), `tests/redaction/test_redact_confirmation.py`. Accepted: `page_dims` carries a content `version`, so any byte change of the entry (also a 180° turn) drops the bars with a hint; drawing is refused on a page whose image has not loaded yet; if the notes (`warnings`) cannot be determined the core answers `warnings_unavailable` and no consent prompt appears.

**Pattern search UI (2026-12-19, branch `feat/redaction-search-ui`).** Inside the redaction panel: `PatternSearch.jsx` (pattern choice, notes, hit list with tick boxes and „Anzeigen“), `hooks/usePatternCatalog.js` (patterns come from `redaction_patterns()`, i.e. the core's JSON; nothing hard-coded in the UI), `lib/redactionSearch.js` (pure: matches → hits/proposal bars, every answer key → notes, combined reducer over draft + search). A result is applied only if its run is still the current one; a changed page geometry, a selection change or leaving the mode discards it (`stale`). Proposals are ticked by default, look different from hand-drawn bars, and are redacted only through the existing actions (replace asks in the confirmation dialog, which counts the pattern bars; „Als Kopie schwärzen“ has no dialog, as before, and leaves the original untouched). A range copy turns a proposal into a manual bar. **Searching again only adds:** earlier hits stay as the user left them (unticked, moved, of a pattern not searched now), notes of earlier searches are united, until the pages change or the mode ends; more than 2000 bars is reported (`limited`); the confirmation dialog repeats the search notes („Als Kopie schwärzen“ has no dialog and therefore no repetition). Hit texts live only in React state: never stored, never logged. Tests: `lib/redactionSearch.test.js`, `App.redactionSearch.test.jsx`, `e2e/redaction.spec.js`, `e2e-host/redaction-search.spec.js`.

**Pattern search backend (P4, 2026-12-19).** `CoreApi.find_redaction_matches(session, node_id, pattern_ids=None)` (on the bridge as `HostApi.find_redaction_matches`; read-only, changes nothing, no undo step) → `{ok, matches, pages_without_text, page_count, warnings}`. A `matches` entry is one RECTANGLE: `{match, page (0-based), pattern, label, text, confidence: "validated"|"format", region: {page, x0, y0, x1, y1}}`; `region` goes unchanged into `redact` (fractions of the visible page); a hit that wraps over lines has several entries with the same `match` number. `pattern_ids=None` = all; an unknown id or a non-list is `ok: false` „Unbekanntes Suchmuster.“. **No OCR:** pages without a text layer are NOT searched and are named in `pages_without_text` plus the warning `pages_without_text` (static text, `details` = 1-based page numbers) — a scan with a visible IBAN gives no hit. Failures are `ok: false` + reason (unreadable file, 60 s limit, > 2000 rectangles, document replaced meanwhile); there are deliberately no partial results. The hit text is returned to the UI as it stands in the document. Tests (`tests/redaction/`): `test_redact_patterns.py` (check digits incl. single-digit-change sweep, shared cases, selection, data validation, hostile-text runtime), `test_redact_geometry.py`, `test_redact_find.py` (rotation 0/90/180/270, CropBox, UserUnit, rotation+CropBox: the rectangle must enclose the independently measured ink of the rendered page and not exceed it by more than ~2 %; redact exactly the answered regions → search and text layer find nothing and the bar is black; negative controls: a bar beside the hit / a bar on another page leaves the hit findable; wrapped IBAN = two rectangles; scan page; failures; bridge exposure; every static text is in `en.js`). Mutation-checked: a wrong 90° mapping or ignoring the CropBox fails the coordinate tests. 17 new i18n keys (de + en, PENDING batch). Manual cases MT-S10 … MT-S16. **Audit fixes (PR #65):** `find_matches` runs a budget pre-check with pikepdf BEFORE pdfium touches a page (a page content / form stream that decodes to more than 32 MiB is refused with „zu viel entpackten Inhalt“, so a decompression bomb never holds the pdfium lock; `redact_budget.fits`); a hit with no rectangle on the visible page (outside the CropBox, or text without glyph boxes) is NOT in `matches` but in `outside_visible` (`{page, pattern, label, text, confidence}`) plus the warning `outside_visible` (static text, `details` = 1-based pages); `CoreApi.redaction_patterns()` (also on `HostApi`) lists `{id, label}` for the UI; pages with glyphs that have no Unicode mapping (`FPDFText_HasUnicodeMapError`) are named in `unmapped_pages` + warning `unreadable_text` (guard `tests/redaction/test_redact_find_sources.py`); telephone `union_forms` (data) are united with the released rules, so two numbers joined by „/“ or „-“ are covered completely (one hit if the released rules overlap both) and no spelling is covered less than before (differential guard in `tests/redaction/test_redact_find.py`); rectangles are clipped to 0..1; a bad `pattern_ids` is `ok: false` „Ungültige Musterliste.“ on every path. **Review round 2 (2026-12-19):** form values and annotation texts are searched (each page with annotations is flattened in the in-memory pdfium copy; annotation strings without appearance text are answered with the annotation rectangle); extra answer keys `image_pages` (pictures covering ≥ 40 % of a page), `unsearched_annotations`, `outside_pages`, `outside_visible_truncated` (list capped at 200), `partial` per match, each with a warning. The pre-check now **fails closed** and computes the EXPANDED cost before pdfium parses a page (all content streams plus every repetition of nested forms: ≤ 32 MiB and ≤ 50 000 form calls per page, ≤ 256 MiB per document; broken page tree, self-calling forms, multiplied form-field `/Kids` refused). **Review round 3:** the cost also covers Link appearances (their text is searched like other annotations), Type3 glyphs of fonts inside forms, XObjects with non-UTF-8 names and the fonts' streams (`ToUnicode`, encoding, CID map counted; font programs bounded); `redact_budget` answers "unbounded" for a filter chain it cannot measure exactly (predictor or damage before the last filter, or more than 32 MiB there), so the redaction rasterises such a page instead of copying it. `redact_budget` measures filter chains stage by stage (an `[ASCII85, Flate]` page was refused by the search and rasterised by the redaction). Text is normalised before matching (invisible characters, hyphen and space variants). ⚠ **Bomb tests:** `tests/redaction/test_redact_find_limits.py` replaces the pdfium page parse by a trap for every bomb input; without the pre-check these files take more than 10 GB. **Review round 4:** the page text is always read from the untouched page; flattening happens in a SECOND in-memory copy and only ADDS what shows there (`FPDFPage_Flatten` gives a page with inherited `/Resources` a new dictionary and thereby loses its text; the redaction core never flattens). IBAN shadows end at a line break or free-standing slash (digit-only countries, `tables.iban_numeric`: also at the first letter), never lie over a checked hit, and a digit-only IBAN with letters is not validated. Patterns with `ends_at_hits` (phone) are searched a second time with the taken hits cut out, so a greedy candidate cannot vanish into the next value. A phone hit that the length limit of its form ends inside a number (usually the second one of a line) grows group by group to the end of that number (`PatternSet._grow`, audit 97; before, its rest stood readable beside the bar). A number written like the tax number of a Land (`07243/57845`) behind a phone label is a phone number (`unless` of a form), and the area code as DIN 5008 had it until 2001, `(0 72 43) 57 95-0`, is found (audit 98; without label or bracket only with a slash behind it). Tests: `tests/redaction/test_redact_find.py`, `test_redact_find_sources.py`.

### React UI + pywebview host (the new front end)

A **single warm Python process** ([`host.py`](host.py)) embeds the data-driven core
in-process and exposes it to a **React + Vite SPA** (`webui/`) over the pywebview
JS bridge (`window.pywebview.api.*`). No pipe/server in the active path; npm is
build-time only (the prod build is static assets under `webui/dist/`).

| File | Role |
|---|---|
| `host.py` | pywebview host: one shared `CoreApi`, one `HostApi` **per window** (bound to the window uid; stores the uid, never the window object — that recurses). The bridge accepts only session ids of its own window (`HostApi._owned_sessions`, `_SESSION_PARAMS`), otherwise `code: foreign_session` (guard `tests/host/test_host_session_binding.py`). Native dialogs, `new_window`, per-window close guard (`window.__belegDirty` via `evaluate_js`), startup `_prewarm` of the heavy PDF libs. |
| `core/api.py` | `CoreApi` façade (JSON in/out, one `DocumentSession` per window): `open/save/dispatch/undo/redo/render_window/render_compressed_window/page_count/page_dims/compress_options/import_paths/import_bytes/export/config`. (The whole-doc `render` is IPC/test-only — the pipe server still dispatches it; `render_compressed` is test-only; neither is on the JS bridge since 2026-06-12.) Per-session `dirty` tracking. `dispatch`/`undo`/`redo` share one post-mutate hook (`_after_mutate`): revive stale cancel tokens of ids back in the doc (delete→undo regression), prune the render cache, re-kick the prefetch. **`close_session`** frees a closed window's session (bytes, undo log, page-count cache, lock, materialized-view temp dir) and prunes the render cache — called from `host._bind_close`; `sweep_stale_view_dirs` clears crashed-session `beleg_view_*` temp dirs at startup (>1 day old); a live view dir's mtime is also refreshed via render traffic (rate-limited), so an unsaved view window open >24 h stays sweep-safe. |
| `webui/src/App.jsx` | Main component: toolbar (open/import/save/export/new-window/undo/redo), tree + preview panes, OS file-drop, keyboard shortcuts, dirty/notice state |
| `webui/src/Tree.jsx` | Tree view + all drag-drop: internal move (into/before/after, slide-to-level ghost) **and** OS file import sharing the same zones |
| `webui/src/PreviewControls.jsx` | Lazy working-preview compression (method dropdown loads on open → "Kompression läuft", apply via "Lesbarkeit geprüft"), rotate |
| `webui/src/ContextMenu.jsx`, `lib/core.js` | Right-click ops (incl. Merge→1 PDF / In neuen Ordner / Status incl. "Kein Status" + folder cascade); thin `window.pywebview.api` wrapper. Pure frontend logic lives in `webui/src/lib/` (`core.js`, `selection.js` incl. `mergeableIds`, `treeNav.js`, `status.js`, `messages.js`, `tags.js`, `tree.js`, `datev.js`, `datevFiling.js`, `zoomAnchor.js`, `dropGuard.js` (window-level guard against drop navigation), `displayName.js` (display-time localisation of archive-package names), `redaction.js` + `redactionSearch.js` (redaction draft and pattern search, see *Redaction UI*), `redactionFocus.js` (focus target after a redaction dialog closes)). |
| `webui/src/Toolbar.jsx` | Icon-only toolbar (open/new-window/import/save/export, ＋ new folder, undo/redo, ▮ redaction toggle, 🏷️ tags toggle, language select, ❓ help); labels in `title`/`aria-label`, export count badge. The DATEV toggle is in `DatevBar.jsx`. |
| `webui/src/SaveSplitButton.jsx` | Save split-button: main part saves in place (dirty „•"), caret opens „Speichern unter…" via `hooks/useMenu.js`. |
| `webui/src/DatevBar.jsx` | **The v3.10 in-app DATEV UI** — header „DATEV" toggle (`set_datev_mode`), „von DATEV" badge, write-back / „nach DATEV ablegen" actions. |
| `webui/src/Preview.jsx`, `PreviewPane.jsx` | Virtualized windowed preview (IntersectionObserver + aspect placeholders + ±5 prefetch + per-node scroll memory + zoom anchor via `lib/zoomAnchor.js`); `PreviewPane` is its container. |
| `webui/src/StatusBar.jsx` | Bottom status bar: background activity (compression / preview / cache prefetch) and the render-cache size with −/＋ buttons. Errors and notices stand in its middle (`Messages.jsx`, two always-mounted live regions, each with ✕): one line covers and moves nothing (activity and cache shrink to their symbols meanwhile), more lines reach up over tree and preview (≤ 22vh in all; `--message-cover` keeps the chosen row clear, both lists end with `--message-room`; guard `e2e/header-layout.spec.js`); the unsaved „•“ sits in the title. |
| `webui/src/OverwriteDialog.jsx` | Asks before an opened plain PDF is replaced (which files, and the backup, are decided in `core/save_policy.py`). |
| `webui/src/DatevFileDialog.jsx` | The organizer's DATEV filing dialog (Mandant search, folder/register, Belegdatum, Veranlagungszeitraum); prop-driven, logic in `lib/datevFiling.js`. |
| `webui/src/ExportDialog.jsx`, `SaveDialog.jsx` | Export-options dialog (TOC / tag index / bookmarks / split + „Nach DATEV ablegen"); save/embed-variants prompt. |
| `webui/src/TagEditor.jsx`, `TagViewBar.jsx` | Tag editor (favourites, multi-select union via `TagMany`) + the search/group view bar. |
| `webui/src/hooks/` | UI hooks: `useKeyboard`, `useSelection`, `useOsFileDrop`, `useDialogs`, `useTagView`, `useResizablePane`, `useModal`, `useMenu` (shared roving-focus/dismiss menu), `useRedaction` (redaction mode + draft), `usePatternCatalog` (search patterns, switch-offs remembered per window). |
| `webui/src/lib/status.js` | **Pure** status-dot aggregation (leaf/folder, red→yellow→green + black) + `hasUndecided` for the front compression dot; `aggregateStatus` computes ALL rows in one bottom-up pass (Tree `useMemo`, I-5). Tested in `status.test.js`. |
| `webui/src/lib/datev.js` | **Pure** DATEV-mode helpers: `isDatevConnected`, `datevVerdictKey` (verdict→localized message), `datevSavedNotice`, `localBaseName`. Shared by `App.jsx` (organizer) + `pdftool/main.js`. |
| `webui/src/lib/datevFiling.js` | **Pure** DATEV filing-dialog logic shared by organizer + PDF-Tool: `filterClients`, `registersFor`, `yearChoices`, `validateFiling`, `buildFileOpts`, `soleClientGuid`. Tested in `datevFiling.test.js`. |
| `webui/src/pdftool/fileDialog.js` | Vanilla-DOM DATEV **filing dialog** of the PDF-Tool surface (the organizer uses the React `DatevFileDialog`); `openFileDialog(…)` resolves to the `datev_file` opts or null on cancel. Tested in `fileDialog.test.js`. |
| `webui/src/HelpModal.jsx`, `help/content.js` | How-to Help modal (separate from the main UI language switcher): 🇩🇪/🇬🇧 flags toggle the two authoritative versions; help text authored best-effort for all UI languages, unknown → EN fallback; GitHub/mailto correction links. |
| `webui/pdf-tool.html`, `webui/src/pdftool/` (`main.js`, `source.js`) | **PDF-Tool surface** (2nd Vite entry, PDF.js): the host routes a `.pdf`/node binding here (`host._entry_for_kind` / `startup_kind`), it fetches the bound bytes over the bridge (`CoreApi.get_pdf_bytes` / `open_node_in_pdftool` / `close_pdftool`) and renders a **selectable text layer + interactive AcroForm**, plus an **„✎ Text" tool** (PDF.js FreeText editor) and **„💾 Speichern"** (also Ctrl+S) → `saveDocument()` → `save_node_back(session, b64)` → `SetNodeBytes` (new source on the node, undoable in the organizer). Added text round-trips as editable FreeText on reopen. External link annotations open `target="_blank"` → pywebview routes them to the **system browser**, never the bridged window (H2 fix 2026-11-04; e2e-guarded, fixture `webui/public/spike-link.pdf` from `scripts/make_pdftool_fixtures.py`). `source.js` (`chooseSource` / `base64ToUint8` / `uint8ToBase64`) is the pure, unit-tested logic. A page with `/UserUnit` is shown in its own units (`showInPageUnits`): the note layer of PDF.js ignores the unit, a note landed beside the place clicked (audit 85). An opened note of several lines, or one on a cropped sheet turned by 270°, moved at every edit: `notePosition.js` corrects the place PDF.js names for it (audit 97). Zooming does not end the writing of a note (`keepNoteOpen`, audit 100), nor do the zoom buttons or „💾 Speichern“, and the keys stay in a form field while its page is drawn anew (audit 101). Design + roadmap: [`docs/pdf-tool.md`](docs/pdf-tool.md). |
| `requirements-dev.txt` | Test/dev deps on top of `requirements.txt` (pytest) — `build.ps1` recreates `.build_venv` WITHOUT it; reinstall after a release build. |

**Run:** dev — `cd webui && npm run dev`, then in a second PowerShell `$env:BELEG_DEV = "1" ; python host.py`;
prod — `cd webui && npm run build` then `python host.py`. **Unit tests:** `cd webui
&& npm test` (Vitest + jsdom; `src/lib/core.test.js` smoke-tests the `core.js` bridge —
method-name mapping and the `pywebviewready` wait/fail-fast). **Manual tests:**
[`manual_tests/05_react_ui.md`](manual_tests/05_react_ui.md).

**Two test layers (frontend):**
- **jsdom unit/component** (`npm test`, Vitest, fast; files by component or flow, never named after an audit round; bridge stub for App tests: [`src/test-bridge.js`](webui/src/test-bridge.js)) — covers logic (`src/lib/`), and
  components/integration by rendering against a **mocked `window.pywebview.api`** (a Proxy
  recording calls). Includes selection/multi-select + the keyboard multi-node `MoveMany`
  carry and its partial-folder resolver parity with drag (`App.select.test.jsx`,
  `App.moveresolver.test.jsx`), the dialogs (`ExportDialog`/`SaveDialog`/`HelpModal`), and
  `StatusBar`/`PreviewPane`/`TagEditor`/`TagViewBar`. Vitest's `include` is pinned to
  `src/**` so it never picks up the e2e specs.
  - ⚠️ **No `vi.mock()` in this project's tests.** The `forks`/`threads` pools crash on this
    toolchain (vitest 4.1.8 + Node 24 + Vite 8 → *"failed to find the current suite"*), so
    `vite.config.js` forces `pool: 'vmThreads'` (kept after the bumps to vitest 4.1.12 and, 2026-12-20, 5.1.2,
    which reportedly fixes the pools — dropping it is untested) — and **`vi.mock()` does not take effect under
    `vmThreads`** (the real module loads instead, silently). Mock the **`window.pywebview.api`
    bridge** (the Proxy pattern in `test-setup.js`) and pass real child components / props
    instead. History: `StatusBar.test.jsx` + `PreviewPane.test.jsx` were added on 2026-06-15
    using `vi.mock` and **never passed** under `vmThreads` (7 red), yet were reported green by
    inheriting the count — rewritten `vi.mock`-free on 2026-06-16. See the workspace
    **Test-result integrity** rule.
- **Playwright e2e** ([`e2e/`](webui/e2e), `npm run test:e2e`, real Chromium) — covers the
  two layout-dependent things jsdom can't: **scroll virtualization** in [`Preview.jsx`](webui/src/Preview.jsx)
  (binary-search on real `offsetTop`/`scrollTop`) and the **HTML5 drag-and-drop** handshake
  in [`Tree.jsx`](webui/src/Tree.jsx). A browser has no Python host, so each spec injects a
  stub bridge before load ([`e2e/bridge.js`](webui/e2e/bridge.js)). First run needs
  `npx playwright install chromium`. `webServer` runs `npm run dev` on port 5178.

Performance notes worth keeping: `.belegtool` is parsed **once** on load (was
re-parsed per node); `universal_importer` (win32com/COM, ~2.6 s) is imported lazily
only when an Office/archive/email import needs it; `host._prewarm` warms the
render/compress path at startup.

---

## Project Directory

Complete overview of the tracked tree (checked against `git ls-files` on 2026-12-22); the sections above describe the files in detail.

| File/Folder | Purpose |
|---|---|
| `host.py`, `version_info.py`, `datev_probe.py` | Entry point (pywebview host), version string, entry of the DATEV research probe |
| `core/` | Pure data-driven domain: `model`, `commands`, `engine`, `session`, `bridge`, `api` (`CoreApi`), `render_policy`, `sniff`, `open_policy`, `save_policy`, redaction (`redaction`, `redaction_geometry`, `redaction_patterns.py` + `.json`), CLI (`cli`, `__main__`) and the named-pipe transport `core/ipc/` |
| `formats/` | `.belegtool`/PDF I/O and conversion: `pdf_node`, `pdf_storage`, `pdf_forms`, `own_resources`, `toc_export`, `compress_pdf_bytes`, redaction engine (`redact_pdf`, `redact_copy`, `redact_content`, `redact_budget`, `redact_find`) |
| `services/` | Stateful infrastructure: `render`, `render_service` (LRU cache), `cpu`, `variant_store`, `variant_blobs` |
| `infra/` | Ports and per-user state: `settings`, `file_lock`, `window_geometry`, `log_config`, `limits`, `tools`, `dialog_text` |
| `universal_importer/` | Multi-format import (`importer`, `converters`, `html_fields`, `html_styles` (applicable `@media` rules, colour notation), `archives` shim, `office_process`) |
| `tools/datev_probe/` | Maintained research tool for live DATEVconnect (not shipped) |
| `webui/` | React/Vite SPA: `src/` (components, `hooks/`, `lib/` UI-free logic, `i18n/` one file per language, `help/`, `pdftool/` second surface), `e2e/` (Playwright, stub bridge), `e2e-host/` (Playwright against the real host), `public/`, `index.html`, `pdf-tool.html`, Vite/ESLint/Playwright configs |
| `tests/` | pytest suite, in topic folders: `core/`, `importer/`, `storage/`, `export/`, `render/`, `redaction/`, `datev/`, `host/`, `repo/` (file names must be unique over all folders; a new test goes into the file of its topic, never into one named after an audit round: the round stands in a comment above it; shared builders: `helpers.py`, `doc_support.py` (documents, sessions), `pdf_support.py` (PDFs, mails, archives); only `test_acceptance_features.py`, which crosses all topics, lies directly under `tests/`); `data/input` + `data/expected` fixtures, `e2e_host/` shim, `make_fixtures.py`, `conftest.py` |
| `manual_tests/` | Human-tester instructions `00_installation` … `11_schwaerzen`, `README.md`, generated kit `testpakete/` + `testpakete.manifest.json` |
| `scripts/` | Build/maintenance scripts (`build_testkit.py` + `testkit/`, `gen_third_party_notices.py`, `add_spdx_headers.py`, `raster_compare.py`, `smoke_no_pymupdf.py`, fixture makers, `windows_testlauf.ps1`, `build_datev_probe.ps1`, `diagnose_msg.py`, `cloud/` = helpers of a cloud session (`gate.sh` whole local gate, `pr.sh` checks + merge into `test`, `testpaket.sh` tester kit from CI), `zweigregel.mjs` + `zweigregel.test.mjs` = check „Zweigregel“ (own workflow `.github/workflows/zweigregel.yml`, also runs when a pull request's target is changed): `master` only from `test`, judged by the target branch's copy of the SCRIPT (a pull request can still edit the workflow file itself; no branch protection on this plan) — until `master` has the script (first `test` → `master`), the pull request's own copy decides) |
| `docs/` | `data-model.html` (generated reference), `DATA_CONTRACT.md`, design notes (`pdf-tool.md`, `datev-*.md`, `pdfium-spike.md`, `terminal-server-readiness.md`, `licence-audit.md`, `cross-platform-port.md`, …), audit and hand-over reports (`AUDIT_*`, `UEBERGABE_*`, `PC_START_*`, `audit-2026-11-package-rounds/`), `installation-microsoft-store.md` + `Installation_Microsoft_Store.pdf` |
| `packaging/` | MSIX build (`build_msix.ps1`, `AppxManifest.xml`, `generate-assets.ps1`), `install-machinewide.ps1`, `store-listing.md`, `screenshots/` |
| `assets/` | App icon (`icon.svg`, `icon.ico`, `icon-256.png`) |
| `.github/` | `workflows/ci.yml`, `workflows/zweigregel.yml`, `workflows/codeql.yml`, `dependabot.yml`, `ISSUE_TEMPLATE/` |
| `build.ps1`, `belegtool.spec` | Release build (clean venv, PyInstaller onedir) — never call `pyinstaller` directly |
| `requirements.txt`, `requirements-dev.txt`, `pytest.ini` | Pinned dependencies (the three packages by commit SHA), test-only dependencies, pytest config |
| `datev.config.example.json` | Example host config for DATEV mode (the real `datev.config.json` is local) |
| `CLAUDE.md`, `FEATURES_REQUIRED.md`, `README.md`, `PRIVACY.md`, `BETA_TESTING.md`, `THIRD_PARTY_NOTICES.md` | Project docs |
| `LICENSE`, `LICENSE_COMMERCIAL.md`, `COPYING`, `CONTRIBUTING.md` | AGPLv3 + commercial licence, CLA |
| `.gitattributes`, `.gitignore` | LF line endings, ignore rules |

## Dependencies (`requirements.txt` maintained in repo)

| Package | Purpose |
|---|---|
| `pypdfium2` 5.16.1 (BSD-3/Apache-2.0, bundles `pdfium.dll`) | PDF **rasterizing** only, via `belegtool_compress/raster.py` (`services/render.py`, `compress.py`); replaced PyMuPDF (AGPL/Artifex) 2026-11-26 — PyMuPDF is dev/test-only now (`requirements-dev.txt`: oracle + fixture generators) |
| `Pillow` | Image processing; HEIC support via `pi-heif` |
| `pikepdf` | Advanced PDF manipulation (annotations, outline/bookmarks) |
| `pypdf` | PDF read/write (base) |
| `reportlab` | Render TOC pages (Canvas) |
| `xhtml2pdf` | HTML-to-PDF (0.2.29: no longer pulls `pyHanko` or `python-bidi`) |
| `cryptography` | AES decryption in `pypdf` (e.g. empty-password PDFs); direct pin since 2026-12-05, guard `tests/repo/test_requirements_pins.py` |
| `olefile` 0.47 (BSD-2) + `compressed-rtf` 1.0.7 (MIT) | Own Outlook `.msg` reader in `belegtool_archives/msg_reader.py` (replaced extract-msg GPLv3 + RTFDE LGPL on 2026-11-26) |
| `pywin32` | Word/Excel/PPT conversion via COM |
| `pyinstaller` | Build tool |

---

## Features

### Import pipeline
- **PDF / .belegtool** → loaded directly as nodes
- **Images** (jpg/jpeg/jfif, png, bmp, tif/tiff, gif, webp, heic) → converted to PDF: placed on **A4 pages** (portrait/landscape by image orientation, fit, aspect kept); lossless sources stay lossless (owner decision 2026-11-28); EXIF orientation applied; transparency flattened onto WHITE; pixel cap 100 MP incl. every `data:` image in HTML (`MAX_IMAGE_PIXELS`)
- **Office** (Word/Excel/PPT **+ OpenDocument .odt/.ods/.odp**) → Win32-COM → PDF
  (ODF opens through the matching app — Word/Excel/PowerPoint; **verified end-to-end on a
  real Office machine** by the golden round-trip test, [`tests/importer/test_office_golden.py`](tests/importer/test_office_golden.py))
- **Archives** (ZIP, TAR) → structure preserved, loaded recursively
- **Email** (eml, msg) → body + attachments extracted as tree structure

**Import-routing fix (2026-06-13, audit M-1/L-1/L-2):** `UniversalImporter.get_supported_extensions()`
now **always** lists Office/ODF — the old runtime COM probe (`_has_word/_excel/_powerpoint`,
`_detect_office_support`, `initialize`/`initialize_async`) was never wired in (it would have
launched Word/Excel/PowerPoint just to detect them) so it stayed False forever, which made the
**bytes path reject every Office/ODF member inside a zip/email**. That dead probe is removed;
conversion still degrades to "nicht importierbar" if Office isn't installed (same as the path
branch). The import dialog filter (`host._import_file_types()`) is now derived from
`get_supported_extensions()` (lazily, to keep the heavy COM import off startup), so newly
supported formats — incl. ODF — appear instead of the old hand-maintained subset.

**Import hardening (2026-06-12; audit R1 2026-11-29: text/HTML import has its own 20 MB cap `TEXT_CAP_BYTES` + 2000-page cap; Office conversion starts a private `DispatchEx` instance instead of attaching to the user's running app):** the EXE/script signature + magic-byte gate
(`verify_content_matches_extension`) runs on **both** branches — archive/email
members (bytes) *and* single-file imports (path: import dialog / OS drag). OOXML
Office files are pre-scanned (`converters.scan_ooxml_external_targets`) for
`TargetMode="External"` non-hyperlink `.rels` targets (http/https/ftp/ftps/file:/UNC —
attached template, linked content) and **refused** before any COM open (NTLM-hash
leak / SSRF mitigation). The scan **fails closed** for ZIPs: a file that
`is_zipfile` accepts but whose `.rels` can't be scanned (corrupt header, exotic
method, > entry cap, or an oversized `.rels` that **truncates** at the 4 MB read cap
— a legit `.rels` is tiny, so an oversized one hiding a target past the cap is itself
suspicious) returns `SCAN_UNREADABLE` → same refusal (Word's lenient OPC
parser could otherwise resolve a target our `zipfile` couldn't read). Genuine
non-zip legacy OLE `.doc/.xls/.ppt` stays fail-open — no `.rels` exists, there only
the COM guards apply; **ODF (`.odt/.ods/.odp`) is a ZIP but has no `.rels` either, so
the scan returns `None` (fail-open) and the COM guards are likewise the active
protection for it.** In `finally` the Office app is `Quit()` only when it holds no other file (a
user's file may have landed in our hidden instance) and never a PowerPoint that was already running,
so a hidden WINWORD/EXCEL/POWERPNT can be left on purpose (see Known Limitations, Office conversion). Rendering clamps DPI to
a per-page pixel budget (`services/render.MAX_RENDER_PIXELS`) against oversized-
MediaBox allocation bombs — on the preview paths **and** the compression raster
path (`compress_pdf_bytes._render_one_page`, which alone only clamped width).

**Nothing is lost silently on import (audit 2, 2026-12-13;** guards `tests/importer/test_containers.py`, `test_text_and_charset.py`):
- *HTML charset:* non-ASCII bytes that are valid UTF-8 win over `<meta charset>` (the package hands the mail body over
  re-encoded as UTF-8, old `<meta>` included). Text and HTML (audit 79): single damaged bytes of a UTF-8 file are read as
  cp1252 and the rest stays UTF-8; UTF-16 is recognised without its mark too, an 8-bit text padded with zeros is not taken for it (audit 80).
- *File names of the save dialogs* (audit 79): Windows adds the ending only to a name without a dot, so
  `HostApi._with_ending` adds it („Belege 31.12.2026“) and asks if that hits an existing file.
- *HTML that cannot be laid out* (e.g. a huge font) is imported as **plain text** with a **warning**
  naming the reason; without any text it is refused (file) or a „nicht importierbar“ entry (mail/archive) plus warning.
  Members report through `universal_importer/archives.collect_warnings` → `PDFStorage.content_warnings`.
- *`.belegtool` inside an archive or mail* keeps folders, names, status and tags
  (`formats/pdf_storage._expand_belegtool_members`, after the package's extraction). The container limits (entries,
  bytes, folder depth) apply across all members; over a limit or damaged → one leaf with its pages, plus warning.
- *Decomposed (NFD) umlauts* are composed (NFC) where the base-14 fonts draw them; other characters get a readable
  stand-in (− → -, Ş → S), what is left becomes „?“ with a warning if it was a letter, digit or sign
  (`infra/latin_text.py`, used by text, HTML and the table of contents).
- *HTML layout* (audit rounds 37/38, `tests/importer/test_html_layout.py`): lines that cannot be broken (`<pre>`, `nowrap`,
  long links) are broken instead of leaving the page; a table cell taller than a page goes on over pages instead of
  being shrunk (`converters._Table` cuts only a row that fits no page and leaves the other rows' alignment alone); a page break inside a cell is dropped (it removed the whole cell; also beside a table in the cell, `_table_in_cell`, audit 101); a picture is at most 700 pt high.
  Names inside the pinned xhtml2pdf are replaced for this (the list stands below `converters._draw_background`; audit 75 added
  the last part of a page that is to stay with the next one, which was laid out for ever, percent heights, `<hr width="600px">`,
  columns no wider than their padding and small ground pictures, now repeated as a bigger tile of at most 4 MP). A row
  height the page names is the LEAST height (audit 76, `_Table._calc`; Word and Outlook name one in every cell, and taken as
  exact the text ran over the rows below); only a row with nothing to see in it keeps it exactly; a page refused with such heights is
  laid out once more without them (audit 77). A row
  held by a `rowspan` is still shrunk, and if that does not fit either, only the text is taken (with a warning). `_text_state` checks every result (beyond the right/lower edge, shrunk below
  4 pt, more than half of the letters missing, printed over other text); if flowing cells caused it, the shrunk layout
  is taken (`_better_layout`), otherwise there is a warning. Signs of the two symbol fonts (≤, Ω, →, ✓) are drawn as
  they are, only the rest gets the stand-ins of `infra/latin_text.py`.
- *HTML surfaces* (audit 72): xhtml2pdf left out the ground behind white text. `html_styles.printed_styles` turns a
  gradient into one colour (the first; the middle where dark runs into light; over a picture its thickest veil). One that
  draws a line or a pattern, or whose text it is, is left out, and a colour named before it stays. Text on a ground of its
  own colour (a picture as ground, `var()` in a gradient) gets the notice „nicht lesbar“ (`converters._ground_missing`).
  It also turns `<body bgcolor text>` into a rule and `hsl()` into `rgb()`, and drops `!important` in a tag; `converters._HTML_CSS`
  names `[bgcolor][type]` so that brothers do not share one cached style. Accepted: `<li value>` does not count.
- *Newer pages* (audit 81): `<header>`, `<section>` … are blocks (they lost their ground), what has `hidden` stays hidden, a
  `min-height` of a `position:relative` box counts (its foot was printed over the text), letter sizes in `vw`/`vh` become points.
  What a tag hides by `visibility` is left out (a table cell stays, empty: the amounts behind it changed column), unless the page
  makes anything visible again (audit 82), a script included (audit 83; the mere word in a sentence does not count, audit 84). A page that hides ALL of its text (`hidden`, `template`,
  `display:none` on the body) is imported as plain text with a warning instead of as an empty sheet. 16-bit and turned pictures inside a page are redrawn upright (`_picture_to_show`).
  *Placed boxes, colspan, lists* (audit 87): a `position:absolute` box below the end of the text gets its page (`_end_build`, at
  most 50 more, beyond that the notice „nicht lesbar“), and one inside flex / inline-block / another placed box is drawn at all
  (`_stack_flowables`); a `colspan` beyond the table takes no room (`_TableTag`); `<li>` in a row count their marker
  (`_paragraph_widths`), so no amount breaks. Accepted: a box whose parent is `position:relative` over several pages is only announced.
  *Tables in boxes* (audit 88): xhtml2pdf and reportlab keep the column places of the FIRST layout, often a trial "without an end" (also those of spanned cells, `_spanRects`). So a table
  starts from the widths of the page again at every new width (`_Table._wrapInside`), and a box is measured by reading, never by laying it out
  (`_content_widths`); before, the amount of a table in a padded box in a table cell lay beside the sheet. A box is laid out on trial only at the
  width it is painted at (`_shows_something`); `width:%` in a box without a width counts as `auto` (`_inline_box_wrap`); places taken by a span are kept in
  column order (`_add_empty`, an amount was lost without a word); `page-break-inside:avoid` is unpacked in flex items and inline blocks too.
  No column is narrower than its longest word if there is room for all (`_Table._widen_narrow_columns`, since audit 88 also in tables
  without any named width); a table with more than about 13 columns of amounts still breaks them.
  *Boxes and pictures in a line* (audit 89): xhtml2pdf broke a line only behind a word of text, so columns of a newsletter (`inline-block`)
  and pictures went on beside the sheet, in a centred block also to the left (`_line_words`); text cut off at the left edge is announced too. A ground in `oklch()`/`hwb()`/`color-mix()` is not drawn, only announced.
  `letter-spacing` and `word-spacing` are set to 0 (audit 90): xhtml2pdf draws them but does not measure them, so the text ran over the amount beside it.
  *Pictures, faded boxes* (audit 101): a picture gives way to the longest words of the columns beside it (`_make_room_beside_pictures`; a table in a cell does not,
  `_has_table`); a heading in a faded box gets its bookmark on the page (`_bookmark_page`, before the whole page came as plain text); text shrunk to nothing is announced.

### Tree operations
Split, merge (with DPI conflict check), create folder, delete, rename, drag-and-drop. (A copy command does not exist yet — see Planned changes.)

**Keyboard structuring** (`webui/src/lib/treeNav.js` pure helpers + `App.jsx` `onKey`):
↑/↓ navigate the visible rows; ←/→ collapse/expand a folder (or step out/in).
**Insert** grabs the selected node (dashed outline); while grabbed, arrows move it
**optically** (↑/↓ reorder, → nest into the folder above, ← out a level) — nothing is
committed until **Insert** drops it (a single undoable `Move`); **Esc** cancels and
reverts. (Ctrl is multi-select, so it can't be the move modifier.)
**Multi-node carry:** when more than one node is selected, Insert locks in the whole
selection — the **primary** moves optically while the rest stay visibly selected, and
the block follows on drop as **one undoable `MoveMany`**. The drop slot is computed by
[`moveManyDrop`](webui/src/lib/treeNav.js) (pure, tested) in the core's pre-removal frame
— the original index of the first non-carried node after the primary, or append — so the
block lands exactly where the primary was dropped (the core discounts the moved-out
siblings). Wired in [`useKeyboard.js`](webui/src/hooks/useKeyboard.js) → `App.onMoveMany`.

**Folder collapse** is a **persisted** `Node.collapsed` field (set via `SetCollapsed`
/ `SetAllCollapsed` commands — undoable, marks dirty, round-trips in `.belegtool`).
Chevron in the tree, ←/→ keys, and context-menu **Aufklappen/Zuklappen** + **Alle
auf-/zuklappen**. Cuts scrolling on large trees.

### Tags & tag views (v3.8.0)
Per-node free-form labels (**persisted** `Node.tags`, set via `SetTags`; the editor sends `TagMany`, one tag per edit;
round-trips in `.belegtool`). Tagging is **off by default** (toolbar 🏷️ toggle) and
**auto-enables** when a loaded file already has tags. Editor + favourites (localStorage)
in [`TagEditor.jsx`](webui/src/TagEditor.jsx); row chips in the tree. All view logic is
UI-free and tested in [`webui/src/lib/tags.js`](webui/src/lib/tags.js):
- **Search filter** ([`filterTree`](webui/src/lib/tags.js)) — by **tag only** (never node
  name). A tag match keeps the node's **whole subtree** (downward inheritance); ancestors
  of a match are kept as containers, non-matching siblings hidden.
- **Group by tag** ([`groupByTag`](webui/src/lib/tags.js)) — one synthetic folder per OWN
  tag; a tagged **folder** is kept whole, a tagged leaf keeps its **ancestor path**; nodes
  may appear under several tags (duplication intended); fully-untagged paths → „Ohne Tags".
- **View = read-only structure.** While a search/group view is active the displayed
  positions are virtual, so reorder / import / add-folder / **delete** / group / merge /
  split are disabled (Tree `reorderDisabled`, `useKeyboard` `reorderEnabled`, Toolbar
  `editLocked`, ContextMenu `editLocked`). Content edits (rename, status, compression)
  stay available. Bar UI in [`TagViewBar.jsx`](webui/src/TagViewBar.jsx).
- **Open view in new window** ([`CoreApi.materialize_subset`](core/api.py) →
  `HostApi.open_view_in_new_window`) — writes a temp `.belegtool` of just the **displayed**
  nodes ([`displayedNodeIds`](webui/src/lib/tags.js)) in **normal tree order** (grouping not
  applied), named `<tag> - <old name>`, and opens it as a fresh editable window. Offered
  only when a **tag search** is active (not gated by group-by).

### Preview & compression
- Lazy-generated, cached; DPI slider 50–300 DPI
- Multi-method: test JPG (grayscale), **JPG color (`jpg_color`)**, PNG (grayscale),
  pikepdf (structural, color preserved) in parallel → pick smallest; methods larger
  than original are hidden from the dropdown. `jpg_color` keeps color so color
  documents aren't silently desaturated; readable labels live in `PreviewControls.jsx`
  (`METHOD_DE`).
- Original file size shown in labels for comparison — incl. the size of the
  "unkomprimierte Fassung" entry itself (from `compress_options.original_size`)
- Commit button (replace original), reset button
- The preview zoom bar shows the windowed viewport's page position (**"Seite n / m"**,
  reported up from `Preview.jsx`), falling back to the node's total page count
- **Split parts are compressible:** `Split`/`SplitInto` parts carry the *uncompressed
  source* pages, so they are no longer flagged `no_compression`. ⚠ Parts in
  already-saved `.belegtool` files keep the old flag until re-split.

### Status system (per node) — dots (v3.9.0)
Status values: `""` (**no status — the new default**, no dot), `zu erfassen` (yellow),
`erfasst` (green), `vorjahreswert` (red). Shown as **trailing dots** on the row
(pure logic in [`webui/src/lib/status.js`](webui/src/lib/status.js), tested):
- **Leaf:** its own status dot (or none).
- **Folder:** one dot per distinct descendant status (red→yellow→green) **+ a black dot**
  when descendants are mixed with/without status; all-no-status or empty folder → no dots.
  Deep aggregation (children + grandchildren).
- **Set status** via right-click. On a **folder** it **cascades to every descendant
  document** (`SetStatus` handler). "Kein Status" clears.
- **Merge:** all inputs same status → kept; any difference → no status. **Split:** parts
  inherit the original's status.

### Compression "undecided" marker + persisted no-gain (v3.9.0)
- A **red dot at the front** of a leaf row = compression **not yet decided**
  (`compression_undecided` overlay in [`core/api.py`](core/api.py)): true unless the node is
  applied (`is_compressed` = "Lesbarkeit geprüft"), `no_compression`, or auto-confirmed
  no-gain. Folder rows show it if any descendant leaf is undecided.
- **Persisted no-gain:** `Node.compression_no_gain` — when evaluation finds nothing smaller,
  the decision is written **live into the document** the moment `compress_options` returns no
  options, via the silent `SetNoGain` command (`CoreApi._mark_no_gain` →
  `DocumentSession.apply_silent`: **no undo/redo, no dirty, not in the event log** — it is a
  derived verdict, not a human edit). It round-trips in the `.belegtool` and is **cleared on
  rotate**. So a "nothing smaller" node is not re-evaluated on load and shows no red dot.
  Auto-compute on view skips these. `CoreApi._bake_no_gain` still runs at save as a fallback.
  ⚠ **Fixed 2026-06-25:** before this, the verdict lived only in the engine's **bounded
  16-entry variant cache** (`evaluated()`), so on a document with >16 incompressible leaves the
  earliest verdicts were evicted → the red dot **reappeared on move / reopen**. The live
  `SetNoGain` write makes it durable. Cancelled evaluations (token set) are **not** flagged.
- **Proactive sweep:** after a document loads, [`App.jsx`](webui/src/App.jsx) evaluates the
  **cheap (≤5-page) undecided leaves** in the background — sequential + cancellable, reusing the
  same `compressOptions` call as auto-compute — so their front dot resolves **without needing a
  view**. As each resolves, `setUndecided` updates the dot (no-gain → cleared); the viewed node
  and manual/large-node checks update instantly via `PreviewControls onResolved`. Large nodes
  stay lazy. The verdict persists at save (the sweep warms the memo `_bake_no_gain` reads).

### Rename & Help (v3.9.0)
- **F2** renames the selected node inline ([`Tree.jsx`](webui/src/Tree.jsx)).
- **Ctrl+S in a text field** (name, tag, search) takes over what is typed, then saves (audit 82); every other key stays with the field.
- **❓ Hilfe** opens a how-to modal ([`HelpModal.jsx`](webui/src/HelpModal.jsx),
  content [`help/content.js`](webui/src/help/content.js)): DE + EN are the two authoritative
  versions (🇩🇪/🇬🇧 flags), help text authored best-effort for the other UI languages, unknown
  → EN fallback; footer reports translation corrections via a pre-filled GitHub issue or `mailto`.

### Export
- Single PDF with table of contents (TOC), clickable links, sidebar bookmarks
- **Export-options dialog (v3.9.0)** ([`ExportDialog.jsx`](webui/src/ExportDialog.jsx), asked
  before the native save dialog): toggle **TOC** (+clickable links), **tag index** (+links —
  offered only when the document has tags), and **PDF bookmarks**. Options flow
  `exportPdf → export_dialog → CoreApi.export(options) → toc_export.export_pdf`.
- **Tag index (v3.9.0)** ([`toc_export._build_index_items`](formats/toc_export.py)): a
  „Stichwortverzeichnis" of tags → documents (effective tags = own ∪ ancestor-folder tags),
  alphabetical, with content page numbers and clickable links — rendered like the TOC, in the
  front matter after it. `export_pdf(nodes, path, options)` builds `[TOC][index]` before the
  content; page numbers/links/bookmarks account for the front-matter offset.
- Export default filename = the **document name + `.pdf`** (was "Export.pdf").
- Auto-split at >100 pages with cross-references
- `.belegtool` format: a single PDF whose pages are the nodes' **effective bytes**
  (`current_pdf_data`), with the tree serialized into the `/JSONStructure` metadata
  key. Import gates the (expensive) structure parse on a cheap `b"/JSONStructure"`
  byte check.

### Form fields survive page copying (2026-12-13)

A page copy (`pypdf add_page`, `pikepdf pages.extend`) takes the widgets but never the catalog `/AcroForm`; pdfium
then draws the fields empty and compression rasterises the blanks for good. **Rule: every new page-copying path asks
[`formats/pdf_forms.has_form`](formats/pdf_forms.py) / `any_form` and builds form documents with `concat_pages`** (paths
without a form keep their old code). Used by `core/engine` split / split_chunks / merge (rotate already kept the
catalog), folder data incl. DATEV bytes (`pdf_node._concat_children_data`, a lone sheet passes through byte for byte
unless it has encryption, document-level actions or a `/JSONStructure`), export / split export / page slices
(`toc_export`), `.belegtool` save and the tolerant repair copy (`infra/tools`). Across documents, colliding top-level
field names get `_2`, `_3`…; `/DR` resources of the same name but another meaning are renamed with their `/DA`.
A page selection carries only the fields it shows. Splitting goes through `split_every` / `Splitter` (also the page-level export split): the source is opened and
analysed once for all parts (guard `tests/export/test_split_form_cost.py`, counts operations). Nothing is flattened.
A font of `/DR` that brings its letters along goes only with fields whose `/DA` name it (`font_needed`, also on loading), and the same
font of several sources is kept once: before (audit 84) every save multiplied them until a file with a few forms no longer opened completely. Guard (renders with pdfium, with and without
appearance streams): `tests/export/test_form_fields_survive_copies.py`.

**Layers go the same way (audit 47, 2026-12-25):** which layers are switched off stands only in the catalog
(`/OCProperties`). `has_form` answers for both, `concat_pages` carries the state of the layers its pages use, the loader
does it in `pdf_storage._carry_layers`. Without it a hidden watermark or draft showed after saving. Guard `tests/export/test_layers.py`.

### File lock — single-writer (v3.9.0, off by default)

For a shared (SMB / client-server) store: when enabled, opening a `.belegtool` holds an
**exclusive Win32 handle** ([`infra/file_lock.py`](infra/file_lock.py)) for the window's
lifetime, so only one person edits at a time. Share mode `FILE_SHARE_READ` (deny write +
delete, allow read) — Acrobat-like (but later openers must allow FILE_SHARE_WRITE, so an Explorer copy during editing fails with a sharing violation); the OS frees it on process death (no stale lock).

- **Enable:** environment variable `BELEG_FILE_LOCK=1` (any of `1/true/yes`). **Off by default**
  (a graphical setting is deferred). Windows-only; non-Windows / errors fall back to no lock.
- **Lifecycle** ([`CoreApi`](core/api.py)): `open` acquires (→ `{ok:false, code:"in_use"}` with a
  German message if already locked); each window's session keeps its lock in `_locks[sid]`;
  the window-close guard ([`host.py`](host.py) `_bind_close`) calls `CoreApi.release`; save-as
  re-locks the new file.
- **Saving under the lock:** the handle denies our own `open('wb')`, so the locked save goes
  **through the handle** in a single write — `PDFStorage.to_bytes()` + `embed_variants_bytes()`
  built in memory, then `FileLock.overwrite`. In-place overwrite isn't atomic, so a sibling
  **`.lock.bak`** of the previous bytes is written first and removed only after a successful flush
  (called `.bak` until audit 76, which overwrote and deleted a user's own `<file>.bak`; an old one counts as ours
  only with the old `.wip` beside it and is otherwise never read, written or deleted, audit 78; the marker is
  `.lock.wip` since audit 77, so that a marker left behind never points at the user's `.bak`). The copy gets its name
  only once it is complete, and every finished save, also without the lock, retires the pairs of both versions;
  `open` **restores from it** if it finds the file truncated (interrupted save). Hardened
  2026-11-04 (QS N-2/Neben-1): an incomplete `WriteFile` raises (no silent short write), a
  sibling **`.lock.wip` marker** brackets the in-place write — `restore_from_bak` treats a leftover
  marker as authoritative (the old head+tail heuristic alone accepted a half-new/half-old file),
  and a retry after a failed save keeps the GOOD `.bak` instead of refreshing it from the
  broken on-disk state. Lock-off saving is **atomic** since 2026-11-04 (temp file +
  `os.replace`; legacy in-place fallback only when the target is held open elsewhere).
- **Tests:** [`tests/storage/test_file_lock.py`](tests/storage/test_file_lock.py) (14, primitive incl. OS
  auto-release + thread race), [`test_save_bytes_pipeline.py`](tests/storage/test_save_bytes_pipeline.py)
  (bytes-pipeline parity with the path-based save/embed),
  [`test_file_lock_integration.py`](tests/storage/test_file_lock_integration.py) (in-use, locked
  in-place save, save-as re-lock, `.bak` restore). Windows-only suites skip elsewhere.
- **Deferred:** graphical on/off setting; Office-style autosave/recover of *unsaved* changes;
  read-only fallback when a file is in use.

### In-app DATEV integration (v3.10.0, DATEV-mode only, lazy-loaded)

Files / writes documents back into the local **DATEV Dokumentenablage** (DokAb) via
DATEVconnect. **Off by default** behind a per-user setting; when off, the heavy `datev`
package is **never imported** (normal launch stays lean; exception since 2026-12-25: opening a file from a
DATEV checkout path records its link also with the mode off, otherwise switching on later offered a second filing). Authoritative design:
[`docs/datev-integration-design.md`](docs/datev-integration-design.md); the live-verified
mechanics: [`docs/datev-dokumentenablage-recipe.md`](docs/datev-dokumentenablage-recipe.md)
and [`docs/datev-provenance.md`](docs/datev-provenance.md).

- **Setting + toggle** ([`infra/settings.py`](infra/settings.py)) — `datev_mode` (+ optional
  `dms_base_url`) persisted to `%APPDATA%\DigitalerUnterlagenOrdner\settings.json`, the sibling
  of `window.json`. ⚠️ **Terminal-server safe: strictly per-user** (`%APPDATA%` Roaming is the
  user's own profile, never machine-wide) — required because DATEV authenticates via **Windows
  SSO as the logged-in user**. The header **„DATEV"** button ([`DatevBar.jsx`](webui/src/DatevBar.jsx))
  flips it via `HostApi.set_datev_mode` → `CoreApi.set_datev_mode`.
- **Lazy service** ([`datev/inapp.py`](https://github.com/tobiasheinrichfaska/datev-dokab/blob/main/datev/inapp.py) `DatevService`) — built on first use over
  the reusable, injected-transport [`datev/client.py`](https://github.com/tobiasheinrichfaska/datev-dokab/blob/main/datev/client.py) (SSO curl). Imports the
  `datev` package only when mode is on. `CoreApi._datev_get_service()` is the gate.
- **Provenance** — the DATEV origin `{doc_guid, file_id, structure_item_id,
  correspondence_partner_guid, source_name}` lives on the **root** `Node.datev` field and
  **round-trips in `.belegtool`** (threaded through `model`/`pdf_node`/`bridge`/`pdf_storage`;
  set/cleared by the in-process **`SetDatev`** command, applied silently — origin metadata, no
  undo/dirty). The write-back **baseline** (opened sha256 + `change_date_time` + checked_out)
  is per-session runtime state in `CoreApi._datev_baseline`, **not** persisted.
- **On open** (`CoreApi._datev_capture_on_open`) — a DATEV **checkout path**
  (`…\<doc-guid>\<file-id>`, via `parse_checkout_path`) captures provenance + baseline, shows a
  „from DATEV" badge, and warns up front if the document was already checked out. ⚠️ The content
  baseline hashes the **RAW checkout file on disk** (== the server file), **not** the
  re-serialised effective bytes — `_datev_effective_bytes` runs the doc through `PdfWriter`
  (normalises xref/streams → never byte-identical to the raw file), so hashing *that* made every
  first write-back of an unedited checkout falsely report `conflict_content` (fixed; regression
  `test_open_unedited_checkout_writeback_is_ok_not_false_conflict`).
- **Two surfaces (`unterscheide`) — the host routes by file TYPE.** ⚠️ **DATEV stores, checks out,
  and returns a document as the exact file type it was handed** (confirmed live from use, 2026-07-01):
  a document filed as a **`.belegtool`** is checked out again as a **`.belegtool`** → the
  **organizer** (full tree — the `/JSONStructure` is preserved end-to-end, never flattened); a genuine
  **`.pdf`** document is checked out as a **`.pdf`** → the **PDF-Tool** surface
  ([`webui/src/pdftool/main.js`](webui/pdf-tool.html)). A structure-bearing document therefore never
  returns on the single-PDF surface, so the two never cross (an audit that assumed "a checkout is
  always a `.pdf`" was a false positive on exactly this point). **Both** run through `CoreApi.open`, so provenance
  is captured either way, and **both** offer DATEV write-back: the organizer via `DatevBar`, the
  PDF-Tool via a „🔗 Nach DATEV zurückschreiben" / „📤 Nach DATEV ablegen" toolbar button
  (revealed by the pure `datevAction({datevMode, connected})` only for a `.pdf` in DATEV mode).
  The PDF-Tool bakes its edits before a DATEV op via **`CoreApi.update_pdf_bytes`** — a
  **session-only** write of the first leaf (NO disk write), so a refused/declined write-back
  **never clobbers the on-disk checkout `.pdf`**; the file is written only AFTER a successful
  verdict by `_datev_local_persist`. The plain „💾 Speichern" instead uses `save_pdf_bytes`
  (session + disk) for a bridge `.pdf`, or `save_node_back` for a node binding (`save_node_back`
  rejects a bridge session — no binding — which is why the dedicated bridge path exists).
- **What goes to DATEV** (`_datev_effective_bytes`, owner rule 2026-12-13): a **BelegTool working document**
  (`DocumentSession.belegtool_file`: opened from a `.belegtool` or a PDF with `/JSONStructure`, or saved once)
  is sent by „ablegen“ AND „zurückschreiben“ as the **complete file** a save writes (tree + variant attachments,
  unsaved changes included); a new filing is named `<name>.belegtool`. Anything else is the plain combined PDF
  (`<name>.pdf`). `datev_export` stays flat PDFs on purpose. Guard: `tests/datev/test_datev_belegtool_filing.py`.
  Bounds (all in `datev-dokab`, not changed): a write-back cannot rename an existing structure item (a `.pdf`
  item keeps its name); curl `--max-time` 30 s applies to the now larger uploads (timeout → „maybe
  created/written“); downloads are capped at 256 MiB while variants may add up to 300 MiB.
- **Format-aware local save** (`_datev_local_persist`): the parallel local save writes the
  bound path's **own format** — a `.belegtool` keeps the full structure + provenance (so the
  link round-trips); any other checkout file is overwritten with the bytes DATEV received (plain PDF,
  or the complete BelegTool file for a BelegTool working document). The result carries
  `local_kind` ('belegtool' | 'pdf') and the UI shows the **saved file name** in the success
  notice (`datevSavedNotice`) so the user can always tell which format landed on disk. Document
  names that become a real temp/disk path (the `datev_export` part files, the `materialize_subset`
  view title) are run through the shared **`CoreApi._safe_filename`** (strips path separators,
  illegal chars, trailing dots/spaces, and Windows reserved device names like `NUL`/`COM1`).
- **On save** — the guarded write-back: `HostApi.save_to_datev` asks „nach DATEV zurückschreiben?",
  then `CoreApi.datev_save_back` re-reads the server NOW and runs the **pure**
  [`datev/writeback.py`](https://github.com/tobiasheinrichfaska/datev-dokab/blob/main/datev/writeback.py) `decide_save_back` (not checked out · `change_date_time`
  unchanged vs baseline · server bytes == opened original). `ok` → backup the fetched server
  bytes to `%LOCALAPPDATA%\…\datev_backups\` (since R6; swept after 30 days at startup, legacy Roaming dir too), then `upload_document_file` → `update_structure_item`
  (the **stable** structure-item id; DokAb overwrites, no revision). **Any non-ok verdict
  (`declined`/`locked`/`conflict_changed`/`conflict_content`/`no_structure_item`) writes
  NOTHING** and the UI falls back to a filesystem save.
- **Save As clears provenance** (Save As breaks the DATEV link). A not-connected file offers
  **„nach DATEV ablegen"** = the create flow (`CoreApi.datev_file` → upload + `create_document`,
  Mandant via `resolve_client_guid`, user via SID match, no state for class 1), then adopts the
  new provenance.
- **Export → DATEV (same client)** — the export dialog gains „Nach DATEV ablegen (gleicher
  Mandant)" when connected; `CoreApi.datev_export` exports (single **or split**, honouring the
  options) and files **every produced PDF** as its own new DATEV document under the source's
  Mandant.
- **Tests:** the pure logic + orchestration are covered headless (`tests/host/test_settings.py`,
  `test_datev_provenance_roundtrip.py`, `test_datev_coreapi.py` with a fake service; client, inapp and write-back
  tests live in the `datev-dokab` repo). Frontend: `webui/src/DatevBar.test.jsx`, `lib/datev.test.js`, the
  export-option cases in `ExportDialog.test.jsx`. Live end-to-end is the
  [`manual_tests/10_datev.md`](manual_tests/10_datev.md) checklist (needs a DATEVconnect box).
- The standalone probe (`tools/datev_probe/probe_gui.py` + entry `datev_probe.py` → `DATEV-Probe.exe`) is **maintained research
  tooling**, not shipped in the BelegTool release. It is the live-DATEVconnect investigation
  vehicle and is used for manual housekeeping (e.g. `delete_document` of test docs). It is the
  **sole** caller of the `datev/client.py` read surface (`list_domains`/`list_documents`/
  `get_document_raw`/`list_document_states`/`delete_document`), the `provenance.py` scorers
  (`provenance_stats`/`match_entries`), and the file-config/urllib-transport path
  (`config.load_config`/`resolve_auth_mode`, `transport.make_urllib_transport`). **These are NOT
  dead code** — they are the probe's API; an audit that treats "probe = unshipped" will keep
  flagging them. Keep them while the probe is maintained; only remove them if the probe is retired.
- `DatevService.status()` returns `feature` + `keeps_revisions` (DokAb keeps no revision). The
  in-app flow targets **DokAb only**, so the hard-coded "no revision — overwrite" warning in
  `HostApi.save_to_datev`'s confirm dialog is always correct; `keeps_revisions` is a deliberate
  backend status field (a future DMS/DokAbRev-aware conditional warning would consume it), not an
  unused value to strip.

### Another document or an edit during a slow operation (the UI is not locked)

`CoreApi.open` reuses the session id, so every slow operation captures the **document object** first
(`CoreApi.session_token`, host: before its native dialog): „Speichern unter“, PDF export (incl. its overwrite
questions), DATEV write-back / filing / export, `import_paths`
/ `import_bytes`. If the window shows another one meanwhile, nothing is sent / nothing is inserted, saved or
linked there, and the message names what did not happen (`stale: true`; the UI also checks `docEpoch` and waits
for a running open, `openingRef`). Answers that overtake each other (one thread per bridge call): every document state carries a rising `rev`, and
`App.jsx` `newest` keeps the newer document. `save` / write-back responses carry `dirty` with such a number (`save` the whole state), and the UI mirrors it unless it shows a newer one (`noteSaved`); a flat
write-back does not mark folder/name/tag/status changes as saved. Guards: `tests/core/test_session_races.py`,
`webui/src/App.races.test.jsx`. Opening is deliberately not blocked (owner decision still open).

### Persistence / save policy (v3.6.0)
**Root node metadata is intentionally NOT persisted** (owner decision 2026-11-28): the ROOT node's own
name/tags/status are not stored in the `.belegtool`; the document name comes from the file name and only
descendants carry name/tags/status. Don't "fix" this as a round-trip gap. What the code does today: only the NAME is dropped;
tags, status and period of the root are written and read back (R6-I-3, `test_root_status_tags_period_roundtrip`). The UI neither
shows nor sets them, so nobody notices; whether text or code is to follow is an open owner question (audit 91).

The file stores **only `current_pdf_data` per node** — never a separate original.
So a **committed** node ("Lesbarkeit geprüft" = a `Compress` was applied) saves only
its compressed result; its source is **dropped on save** (the file is never 2×).
On reload (headless/core path) a committed node comes back **coherently**:
`current_data = bytes, original_data = None, is_compressed = True`. Consequences,
enforced in the logic layer and surfaced to the UI via `has_source` in `Node.to_dict`:
- **Re-compress is blocked** — `Compress` guards on `original_data` (no double compression).
- **Reset is blocked** — nothing to revert to (`_reset` raises `CommandError`).
- The compression dropdown shows **"bereits komprimiert (keine Quelle)"**, disabled.
- ⚠ **Irreversible:** the source is gone for committed nodes — see `manual_tests` MT-17.
Uncommitted nodes keep their source and stay fully editable.

**Persisted compression variants (Option A).** Computed-but-not-applied variants are
embedded in the `.belegtool` so reopening doesn't recompute (the 6–9 s sweep). Each
node's variants are a **PDF attachment keyed by node id** (`variant_<id>`) — not pages,
not tree nodes; ignored by plain viewers. `CoreApi.save` calls
[`services/variant_store.embed_variants`](services/variant_store.py) (packs
`{dpi:{method:bytes}}` via [`variant_blobs`](services/variant_blobs.py) ↔ a stored ZIP,
no pickle); `open` calls `seed_variants_from_file` → `RealEngine.seed_variants` (an
unbounded **persisted** layer next to the LRU memo, guarded by the memo lock).
**Bomb-guarded at BOTH layers (2026-06-12):** `variant_blobs.unpack` enforces an
actual-read per-blob total cap (500 MB, plus a running decoded-bytes budget across all blobs of one file since 2026-11-29) + entry-count cap (500); `seed_variants_from_file`
caps the `variant_*` attachments processed (500) **and** — one layer up, where the
bomb actually detonates — never uses pikepdf's uncapped `read_bytes()`: it reads the
attachment's RAW stream and inflates the `/FlateDecode` incrementally
(`_read_attachment_capped`) with a per-attachment decoded cap + a running-total cap
across all attachments (both 500 MB, mirroring `unpack`). A hostile `.belegtool`
can't OOM the app on open; an over-cap blob/attachment is skipped whole (variants
just recompute). Legit blobs are stored ZIPs of already-compressed PDFs (raw ≈
decoded), so the caps never bite them. For id-keyed blocks to match on
reload, the node **`uid` is now persisted** in `/JSONStructure` (`to_dict`/`_parse_node`).
This does **not** reverse drop-source-on-save: only nodes that *still have a source*
(uncommitted) store variants; a committed node has none. Per-file variant budget caps
the bloat. ⚠ Variants live in the file → it grows; not a separate sidecar.
**Seal (audit 78):** a file with variants carries a checksum of itself (`/BelegToolSeal` in the catalog). If another
program changed the file (a stamp, a note), its variants are not read but computed anew; before, applying one dropped
the stamp without a word. Files saved by older versions have no seal: their variants are computed once more.

---

## Build

### Prerequisites
- Python 3.13 in PATH — the build pins it via the `py -3.13` launcher (`$PyVer` in `build.ps1`); running from source is CI-tested on 3.12, 3.13 and 3.14 (pytest matrix; the build pins 3.13)
- Node.js (the build runs `npm run build` in `webui/` first)
- **Edge WebView2 Runtime** on the *target* machine (Win11 has it in-box; Win10 / minimal
  images / Windows Sandbox may not). Missing → the React UI renders **blank**. `host.py`
  checks at startup (`_webview2_installed`) and shows a message + download link instead of a
  blank window (`BELEG_SKIP_WEBVIEW2_CHECK=1` bypasses). Distribution should ensure it: MSIX
  declares it as a dependency; the zip should bundle the Evergreen bootstrapper. See
  [`docs/microsoft-store-plan.md`](docs/microsoft-store-plan.md).
- App icon: source `assets/icon.svg`; the exe icon is `assets/icon.ico` (multi-size,
  generated from the SVG; `belegtool.spec` sets `EXE(icon=…)`). The same artwork is
  the web favicon (`webui/public/favicon.svg`). Regenerate the `.ico` from the SVG if
  the artwork changes.

### Build (clean venv, onedir) — single React/pywebview exe
```powershell
powershell -ExecutionPolicy Bypass -File build.ps1
```
Output: `dist\BelegTool\BelegTool.exe` + all DLLs/data in the same directory.
`build.ps1` builds `webui/dist` (Vite) before PyInstaller; the spec
([`belegtool.spec`](belegtool.spec)) has **`host.py`** as its single Analysis
entry and bundles the React assets plus the pywebview + pythonnet/clr (Edge
WebView2) stack. onedir is intentional — faster startup, no temp extraction.

| Command | GUI |
|---|---|
| `BelegTool.exe` | React/pywebview GUI |
| `BelegTool.exe <file.belegtool>` | React/pywebview GUI, opening that file |

### Run for development
```powershell
cd webui && npm run build   # build the SPA once (or `npm run dev` + BELEG_DEV=1)
python host.py              # launch the GUI
python host.py file.belegtool   # …opening a file
```

---

## Tests

### Full preflight / audit gate — run ALL FIVE layers

⚠️ A complete check (an `/audit` preflight, a pre-release gate, "run all tests") is **all
five** layers below — not just `pytest` + `npm test`. The Playwright **Chromium** e2e suite
is a **separate** npm script (`test:e2e`, NOT part of `npm test`), so it is easy to skip and
the drag-drop + preview-virtualization layer can regress unseen. Run every one:

```powershell
.build_venv\Scripts\python.exe -m pytest          # Python suite (incl. office golden; Linux-Lauf 2026-11-29 nach Merge von PR #12: 1778 passed, 33 skipped, 1 xfailed — Windows-Zahl weicht ab)
cd webui ; npm run lint                            # eslint — 0 errors
cd webui ; npm run test:all                        # vitest jsdom (721, Stand 2026-11-29) + Playwright REAL Chromium e2e (39; im Sandbox-Lauf ohne LFS-Objekte nur 31 lauffaehig, die 8 PDF-Tool-Specs brauchen die LFS-Fixtures — CI mit lfs:true) + CSP-Spec (4)
cd webui ; npm run build                           # vite build must succeed
```

(`npm run test:all` = `vitest run && playwright test && npm run test:csp` — runs all frontend layers so the
e2e layer can't be skipped. First run on a fresh machine: `npx playwright install chromium`.
You can still run them apart with `npm test` / `npm run test:e2e`.)

Do **not** report a clean test run unless `test:e2e` was among them. Chromium is already
installed in this workspace's playwright cache; if a fresh machine lacks it, run
`npx playwright install chromium` first.

**Host end-to-end (separate, needs Python and Node):** `npm run test:host` in `webui/` (builds, then Playwright
against the real `HostApi`/`CoreApi`, 4 tests at a time; `BELEG_PYTHON` picks the interpreter, default `.build_venv`; `PW_CHANNEL=msedge` uses the installed Edge, as the CI does on Windows). The TEST-ONLY shim
[`tests/e2e_host/server.py`](tests/e2e_host/server.py) replaces only the pywebview window and its dialogs: 127.0.0.1,
random token, temp directories, DATEV refused; guard `tests/host/test_e2e_host.py` (product and build never include it).
Specs: [`webui/e2e-host/`](webui/e2e-host); CI job `host-e2e` (Windows + Ubuntu). The CI check **„Gate“** is green only when every test job is; a new job goes into its `needs` (guard `tests/repo/test_ci_workflow.py`).

### Cloud session (Linux) — what runs there and what does not (checked 2026-12-25)

```bash
python3 -m venv /opt/belegvenv && sed '/^pywin32/d' requirements.txt > /tmp/req.txt
/opt/belegvenv/bin/pip install -r /tmp/req.txt -r requirements-dev.txt && git lfs pull
/opt/belegvenv/bin/python -m pytest                     # whole suite; `scripts/cloud/gate.sh` runs all layers (pytest with `-n auto --dist loadfile`, ~2.5 min)
cd webui && npm ci && npm run lint && npm test && npm run build
export PW_CHROMIUM=/opt/pw-browsers/chromium BELEG_PYTHON=/opt/belegvenv/bin/python
npm run test:e2e -- --trace off && npm run test:csp && npm run test:host -- --trace off
```

`tests/conftest.py` installs placeholders for the COM modules when pywin32 is missing. Tests that need Windows (file
lock, named pipe, Office, backslash paths) skip with a reason: **a green Linux run is no Windows run** — the pull
request's CI (windows-latest) decides.

| Step | Where |
|---|---|
| Development, audits, Dependabot bundles, pull request → `test` | cloud session |
| Tester kit after a `manual_tests/*.md` change | CI job „Testpaket bauen (manuell)“ (windows-latest has Edge): start the workflow CI by hand on the branch with the choice `testpaket` (`scripts/cloud/testpaket.sh start <branch>`; only that job runs), download the artifact `testpaket`, copy its `manual_tests/` and `docs/` over the checkout, delete the files marked ` D` in `aenderungen.txt` (do not commit that list), commit |
| Exe to try the state of `test` | workflow CI by hand with the choice `exe`, artifact `BelegTool-exe` (14 days) |
| Office conversion with real Office, DATEVconnect, look and feel in WebView2/RDP, printing, Store upload | Tobias' PC |

### What each layer covers

Framework: `pytest`. Tests in `tests/` cover the `.belegtool` carrier (`pdf_storage`, the `pdf_node` round-trip), import and the host side of compression (the compressor and the CPU-fairness primitives are tested in `belegtool-compress`), the data-driven `core/` (model, commands, engine, session, bridge, api, ipc, **render_policy**), the render helpers and the pywebview host glue (`test_host.py`). A real-Office COM round-trip is in `test_office_golden.py` (marked `office`; runs by default, auto-skips without Office; fixtures from `make_office_fixtures.py`). The legacy PDFNode-operation/eager-preview unit tests were removed — those operations now live in and are tested through `core/engine`/`core/commands` (`test_split_merge`, `test_engine_commands`, …). Run `pytest` for the current pass count.

```powershell
pytest
```

Test environment (R9): `pytest.ini` sets `pythonpath = .` (a bare `pytest` works); `tests/conftest.py` points HOME/USERPROFILE/APPDATA/LOCALAPPDATA **and the temp dir** at a folder of its own per process, at module level (before `infra.log_config` is imported), removed at the end: the suite never writes into the real profile, and parallel processes (`pytest-xdist`, `--dist loadfile`; CI `-n logical`, `gate.sh` `-n auto`) cannot delete each other's `beleg_*` folders (`tmp_path` stays in the system temp dir); the settings file is removed after every test (DATEV mode left on connected in a later one, audit 87); a limit on duration counts CPU time, a wait on another thread gets a generous limit (the `office` golden tests need only the installed Office app, not the profile); `tests/helpers.create_valid_pdf` reads `sample.pdf` relative to its own file and **fails loudly with a `git lfs pull` hint** on a missing file / LFS pointer (no blank-PDF fallback). Tag-index order (`toc_export._tag_sort_key` ↔ `webui/src/lib/tags.js` `tagSortCompare`, NFKD(casefold) minus marks, then code point) is locale-independent and pinned by the shared fixture `tests/tag_sort_cases.json`.

PDF test fixtures live in `tests/data/input/` and are generated by
`python tests/make_fixtures.py` (deterministic, compressible). Golden-master
references are in `tests/data/expected/`.

### Manual tests (human tester)

> Redaction cases (incl. the pattern search MT-S10…S23) live in `manual_tests/11_schwaerzen.md` (renamed from `vorab_schwaerzen.md` 2026-12-22, now part of the numbered structure). Their sample files are the synthetic `Schwaerzen_*.pdf` of `scripts/testkit/samples.py` (audit round 5, 2026-12-23; the well-known example IBAN DE89 3704 0044 0532 0130 00, every other value invented); `tests/repo/test_testkit.py` runs the app's own pattern search and redaction over them and checks what the cases expect. MT-S16 and MT-S22 have no sample file (very large / deliberately hostile files, a font without ToUnicode).

Step-by-step manual test instructions for a non-developer live in
[`manual_tests/`](manual_tests/README.md) — **German since 2026-10-10** (workspace rule:
product text incl. `manual_tests` is German). 12 areas (`00_installation` … `11_schwaerzen`),
125 test cases (`build_testkit.py --check`, 2026-12-23). Keep them current when user-facing flows change (workspace convention).

**Tester kit (generated).** The Markdown files are the single source; from them
`scripts/build_testkit.py` builds [`manual_tests/testpakete/`](manual_tests/testpakete/):
one folder per test case with the instruction **PDF** and a `Beispieldateien/` folder
holding exactly the sample files that case needs, plus `00_Start_hier.pdf` (overview +
index) and the Store installation guide
([`docs/installation-microsoft-store.md`](docs/installation-microsoft-store.md) →
`docs/Installation_Microsoft_Store.pdf`, copied into the kit).

```powershell
.build_venv\Scripts\python.exe scripts\build_testkit.py            # samples + PDFs whose source changed
.build_venv\Scripts\python.exe scripts\build_testkit.py --all      # every PDF (after a change to scripts/testkit/pdf.py)
.build_venv\Scripts\python.exe scripts\build_testkit.py --check    # validate sources only
```

| File | Role |
|---|---|
| `scripts/build_testkit.py` | CLI + orchestration; owns `manual_tests/testpakete/` (prunes what it did not write); writes `manual_tests/testpakete.manifest.json` (sha256 of the HTML each PDF was printed from) |
| `scripts/testkit/cases.py` | **Pure** model: parse `NN_<area>.md` → `Area`/`Case`/`Section`, `validate`, `slugify`. Case format documented in `manual_tests/README.md` |
| `scripts/testkit/markdown.py` | **Pure** Markdown-subset → HTML (no Markdown lib in the build venv) |
| `scripts/testkit/page.py` | HTML/CSS page templates (presentation only) |
| `scripts/testkit/pdf.py` | Headless **Edge** print (`--print-to-pdf`, own profile dir) + metadata normalisation → byte-reproducible PDFs |
| `scripts/testkit/samples.py` | Sample catalog (name → description + builder): text PDFs, colour "scans", images, mails, archives, `.belegtool` trees declared as data. All synthetic, all reproducible |
| `tests/repo/test_testkit.py` | Parser/renderer tests, the real sources, and each sample run through the app's own code (compressible vs. no-gain, refusals, nesting limit) |

- **Definition of done:** edit a test → rerun the build in the same session.
  `test_kit_on_disk_matches_the_sources` fails on a stale kit (it recomputes the manifest —
  no browser needed). A **version bump changes every PDF** (the footer states the version),
  so regenerate on release.
- PDFs are printed through Edge on purpose: the app's toolbar is emoji rendered by
  WebView2, so the instructions show the identical glyphs. Needs Microsoft Edge.
- Kit PDFs/JPG/PNG/HEIC go to **Git LFS** (existing `.gitattributes` rules); the synthetic
  sample `.belegtool` files are exempted from the `*.belegtool` ignore rule. ⚠ GitHub's
  "Download ZIP" contains LFS **pointers**, not the PDFs — hand testers a zip of the folder
  (or attach it to a Release).
- **Test ids are unique only within an area** (MT-50 exists in 07, 08 and 09 — historical).
  PDF names carry the area number; renumbering is open (it would invalidate ids already
  cited in issues).

---

## Versioning

Tags follow **semantic versioning** `vMAJOR.MINOR.PATCH` — see workspace CLAUDE.md for the full convention.
`VERSION` in `version_info.py` always matches the latest tag. Legacy tags `v3.02`–`v3.05` predate this convention.

Workflow for each stable milestone:
```powershell
# 1. bump version_info.py: VERSION = "X.Y.Z"
# 2. git commit -m "chore: bump version to X.Y.Z"
# 3. PR -> test; after Tobias' OK: test -> master (see Branch rule)
# 4. on master: git tag vX.Y.Z ; git push origin vX.Y.Z
```

Push to GitHub regularly — at the end of every meaningful session, not just on version bumps. Remote: `https://github.com/tobiasheinrichfaska/DigitalerUnterlagenOrdner.git`

Fall back to a previous version: `git checkout v3.05`
List all versions: `git tag`

Current version: **v3.11.4** — audit-fix release on top of v3.11.3 (2026-11-04, 31-finding
audit + adversarial agent review): (1) *Compression can no longer silently lose pages* — a
candidate whose page count differs from the source is dropped (the old guard lived in dead
code; a truncated variant shifted every FOLLOWING node's pages on reload). (2) *A link in an
untrusted PDF opens the system browser*, never the bridged app window (pywebview re-injects
the JS API into whatever loads there; e2e-guarded, new MT-54). (3) *Archive-import hardening*:
bzip2/LZMA zip members refused (CPython inflates them unbounded), tar streams (gz/bz2/xz,
multi-stream) inflated bounded by the remaining budget and charged, double-compression blocked
(plain-tar parse), oversized reads charged, exhausted budget degrades members visibly instead
of aborting, total folder depth capped at 120 (< loader limit 200), per-member failures show
their reason. (4) *Forwarded `.msg` keeps its attachments* (CFB-signature routing; the strict
xfail turned red as designed). (5) OOXML `.rels` scan now a real XML parse (single quotes /
char-refs / prefixed elements no longer bypass it; attributes read by their EXACT unqualified
OPC name, a namespaced/case-variant duplicate like `x:TargetMode` fails closed — QS counter-
review 2026-11-04); `curl.exe`/`whoami` called by absolute
System32 path; malformed wire commands return `{ok:false}`; close-guard keeps a dirty window
open when the confirm dialog breaks; engine variant layer freed on close; prefetch/close race
on `_pcount` fixed. (6) Docs: DATA_CONTRACT `uid` corrected, data-model Werkseinstellungen,
deep-copy claims removed, `requirements-dev.txt` (pytest), `testpaths = tests`, vitest
`testTimeout`. Deferred: shared rasterization (L2), Split→fitz (L5), FreeText/JBIG2 e2e,
import-router + CoreApi split (architecture). Drop-Handler: erledigt 2026-11-25; host-seitiger
WebView2-`AllowExternalDrop=false` bleibt offen (nur unter Windows prüfbar).

**v3.11.4 — second QS round (2026-11-04, Fable review of the UNCHANGED core + Opus
verification of every finding, all fixed test-first):** (H-1) *a corrupt `.belegtool` can no
longer destroy itself* — load degradations (unreadable page tree after a `sanitize_pdf` repair
attempt, structure fallback, skipped/truncated nodes, hostile `pdf_length`) are collected in
`PDFStorage.load_warnings`, surfaced by `CoreApi.open` as `warning`, and a degraded open does
NOT bind the path (Ctrl+S → Save-As; import of a degraded file is refused with the reason);
(M-1) *unlocked save is atomic* (temp + `os.replace`, in-place fallback when the target is held
open); (M-2) *Split/Merge carry tags + Veranlagungszeitraum + dpi_original* (folder variant:
tags on the folder; merge: union/span); (N-1) *split-export TOC* — "In anderen Dateien:" header
also before leading cross-refs, cross-ref page numbers use the TARGET part's TOC offset (two-pass
render); (N-2/Neben-1) *file lock* — a short `WriteFile` is an error, a `.wip` in-flight marker
makes `restore_from_bak` reliable (head+tail heuristic alone accepted hybrid files) and a retry
never overwrites the good `.bak`; (N-3) *failed export page-slices* carry their REAL page count
and reach the user via `warning`; (N-5) *preview render/geometry failures show an error banner*
instead of vanishing in empty catches; (I-1) `insert_child`/`move_node` raise `KeyError` on a
missing target (never silently lose a node); (I-2) dead `export_selection`/`PDFNode.copy`
removed; (I-3) `SetNodeBytes` recomputes `pdf_length`; (I-4) prefetch docstring corrected;
(I-5) tree status dots via ONE bottom-up `aggregateStatus` pass (`useMemo` on the tree) instead
of a `leaves()` walk per folder row; (I-6) undo back to the saved state clears dirty (identity
marker in `DocumentSession`, `dirty` in `_doc_response_locked`, UI mirrors it). 12 new i18n keys
(de+en, PENDING batch), new manual tests MT-15d (corrupt file) + notes in MT-06/07/14/15.

**v3.11.4 — Auflagen aus der Opus-Bewertung der Fixes (2026-11-04, alle umgesetzt):**
(H-1a) the repair attempt is REAL now — a full pikepdf rewrite (sanitize_pdf returned unchanged
bytes whenever PdfReader constructed), also triggered when pypdf tolerantly reports 0 pages
although the structure has leaves; a successful repair stays degraded ("Seitenbaum repariert –
bitte als neue Datei speichern"); (H-1b) a `.belegtool` whose `/JSONStructure` marker moved into
a compressed object stream (qpdf/Acrobat rewrite) now loads its structure — the app's own
extension always does the full metadata read, and a `.belegtool` WITHOUT a structure degrades
loudly ("Dokumentstruktur fehlt"); (the H-1b test is red as soon as pikepdf changes the vector, no longer skipped); (H-1c) pages beyond what the structure describes warn
("… Seiten mehr als die Struktur beschreibt") instead of being dropped on the next save;
(H-1d) Save-As of a degraded session suggests `<name> (wiederhergestellt)`
(`CoreApi.session_degraded`, cleared on save/healthy reopen/close) so Enter+Ersetzen cannot hit
the corrupt original; (N-2) `write_through_lock` removes `.bak` BEFORE `.wip` and both guarded
(a raced `restore_from_bak` no longer fails a COMPLETED save), plus a test exercising the REAL
`FileLock.overwrite` short-write path; (M-2-Rest) `vz_start`/`vz_end` coerce to int-or-None on
load (mixed types crashed Merge's min/max span); the N-1 test now uses 43 docs/15 per part so
the parts' TOC page counts really differ (the 45-doc variant was offset-blind); MT-15d ships a
prepared `Defekte_Mappe.belegtool` sample (hand-made random corruption triggered the warning in
only 5 of 30 tries) with a kit test asserting it reliably degrades.

**v3.11.4 — Delta-Review-Runde (2026-11-04, Fable-Review der beiden zuvor ungeprüften
Fix-Deltas, alle Auflagen umgesetzt):** the `.rels` scan closes three further fail-open gaps —
(A-1) duplicate ZIP entry names refuse (`zipfile` reads the LAST entry, Word's OPC reader may
read another; no legitimate tool produces duplicates), (A-2) a `TargetMode` VALUE that is not
exactly `Internal`/`External` refuses (whitespace variants were treated as internal), (A-3) a
case-variant `<relationship>` element refuses like attribute look-alikes. Load integrity: (B-1)
float vz values coerce consistently (2024.0 → 2024, 2024.5 drops like the string), (B-4) a
folder-only `.belegtool` with an unreadable wrapper warns + stays unbound (the failed-repair
branch had reassigned `reader`, slipping it through), (B-3) dead `data = repaired` assignment
removed. B-2 (locked-save micro-window) + A-4 (absolute URL without TargetMode) documented as
accepted residuals.

v3.11.3 — security + nesting release on top of v3.11.2 (2026-11-03):
(1) *Dependency security updates* closing every open Dependabot alert — shipped: **Pillow 13.0.0**
(was 12.2.0, incl. 5 critical), **pypdf 6.21.4**, **pdfjs-dist 6.5.438** (a malicious PDF could run
JavaScript in the PDF-Tool); dev toolchain: vite 8.3.5, vitest 4.1.12, undici 7.30.1, minimatch 11
(override) and refreshed transitive deps (`npm audit`: 0). (2) *Nested containers open up to
**10** levels* (was 3) — the shared byte/member budget still bounds the total work. (3) *The
webui build fails loudly* when a PDF.js asset folder (`cmaps`/`standard_fonts`/`wasm`/`iccs`) is
missing instead of silently shipping blank scan pages. (4) Tester kit + German manual tests, the
synthetic `.msg` fixture, `import/` emptied into `import-archiv/`, DATEV specs moved to `vendor/`.

v3.11.2 built on **v3.11.1** — terminal-server / DATEV-checkout hardening on top of v3.11.0:
**scanned PDFs render** in the PDF-Tool (bundled PDF.js JBIG2/JPEG2000 wasm + cmaps), the DATEV
checkout write-back is **fixed end-to-end** (server returns `structure_item_id` as a numeric string;
the checkout-path number can be a DokOrg working-copy id, so the real `document_file_id` +
`structure_item_id` are resolved from the server via the doc GUID), **checkout ownership** is matched
by the Windows session user (the machine label / Nutzer-GUID / SID are unreliable on the TS — DATEV
ticket), and a **checked-out document is saved the native way** (💾 Speichern → local working copy →
check in via DATEV; the „🔗 Nach DATEV zurückschreiben" button is hidden while checked out). The DATEV
write-back is now **structure-preserving** — a `.belegtool` is uploaded as its own bytes (pages **+**
embedded `/JSONStructure`), so DATEV shows a normal PDF *and* the tree round-trips on re-open instead
of being flattened (a checkout `.pdf` still uploads its plain PDF). Startup is instrumented
(`belegtool_startup.log`) and the install-to-local-disk rule is documented. A lean always-on
`belegtool_diag.log` trail remains for field diagnosis.

**v3.11.2 changelog:** (1) *DATEV type-preservation clarified.* DATEV
stores/checks out a document **as the file type it was given**, so a `.belegtool` filed to DATEV is
checked out again as a `.belegtool` (→ organizer, `/JSONStructure` preserved end-to-end) and only a
genuine `.pdf` rides the PDF-Tool — the two never cross. An audit that assumed "a checkout is always a
`.pdf`" (and inferred a structure-flattening / leaf-0 data-loss bug) was a **false positive** and is
retracted. (2) *Stale DATEV connect-worker race fixed* via a `_datev_connect_epoch` token: a connect
worker from a superseded epoch (an off→on toggle mid-connect) now discards its result instead of
adopting a stale service (regression test in `test_datev_coreapi.py`). (3) *Checkout-ownership
diagnostic enriched* — the `[datev] checkout ownership:` breadcrumb now logs both sides (checkout
computer / session-user / user id+is_deleted vs. this session's computername / username / SID /
connection-user + `same_session_user`/`same_dms_user`/`sid_match`), so the match can be hardened to a
computer+owner match once a field rerun confirms the deleted-Nutzer is resolved.

v3.11.0 extended the v3.10.0 beta (icon-only toolbar, Save split-button, multi-select tagging,
„Neuer Ordner" at selection, zoom-keeps-position, nested archive/mail + subfolders, configurable
export split, PDF-Tool text editor, in-app DATEV integration) with the **DATEV filing dialog**
(searchable Mandant + folder/register + Belegdatum + Veranlagungsjahr/-monat), a **non-blocking
background DATEV connect**, `datev.config.json` host config, and the **no-connection /
no-client-list ⇒ no DATEV write** guard.

---

## Known Limitations

- **Redaction (UI: draft only in the page, see below) — what is NOT proven (2026-12-18).** The result is checked fail-closed (page count, burned pages image-only/no text, caller-supplied marker strings absent from the decompressed file), but: (1) **text inside a scanned image is not recognised** (no OCR) — only the boxes the user draws remove it; (2) the self-check can only look for markers it is given, it proves nothing about unknown secrets; (3) **unaffected pages keep their text and what their content streams use; a form field with a widget on a burned page AND one on a kept page loses `/V /DV /TU /TM /Opt /Contents /RV` on every kept node (audit 3; the self-check refuses otherwise, even without markers); hidden layers (`/OCProperties` `/D` `/OFF` `/BaseState`, `/AS`) stay hidden for the layers kept pages use, layer order/groups are not carried**; form values of fields only on kept pages are kept (unused shared resources, back references, page-level metadata/struct links are NOT carried; only whitelisted annotation/action kinds survive — JavaScript, form-reset/hide/submit, Launch, Rendition, Named … and all actions of widgets are dropped; a link to a burned page loses its target); a kept annotation's own `/AP` streams and a kept page's used resources count as shared by design; a malformed page tree (duplicate page, null kid, wrong `/Count`, cycle, viewers disagreeing) is REFUSED, not rasterized; unless `rasterize_all` is used; **shared fonts stay as they are** — a document-wide font subset used by a kept page may still hold glyph shapes or a `/ToUnicode` map of characters that only a burned page showed (we do not re-subset); a form XObject / pattern / Type3 font with its own `/Resources` keeps only the entries ITS content looks up (audit 6; `prove` recomputes that with `_reach_used`; content that cannot be tokenised rasterises the kept page); the object/digest proof only knows what is reachable from the pages, not what a font file contains; (4) **RAM, swap, the OS clipboard, thumbnails/search indexes and copies outside the app** cannot be purged — Python `bytes` are immutable and not wiped, only unreferenced; the purge covers session, undo/redo, engine memos, version memo, page counts and render cache, but a background thread that still holds a reference (in-flight render/compression) is only cancelled/ignored; (5) **other copies** are only *warned about* (the `.original.bak` that the next save of a plain PDF creates can be skipped explicitly via `forgo_original_backup`, the older ones must be deleted by the user): `.original.bak`/`.bak`, the saved file until saved again, DATEV server history and local `datev_backups`, another window with the same source (it keeps its old bytes), name and tags of the entry; (6) a burned page loses its text layer, links, form fields and annotations (document-level names, attachments, metadata, struct tree and XMP are dropped for the whole file; the outline is cut down to entries of kept pages, see 12); (7) file size grows (≈150–400 KB per burned text page at 200 DPI); on an oversized page the 64 MP budget lowers the DPI below 200 (logged, not shown); (8) a document that pdfium cannot render is refused, never half-redacted; (9) dynamic backend messages (e.g. „Seite 5 liegt außerhalb des Dokuments“) are not yet localised (German fallback); (10) Farbraum nur in Inline-Bild-Array `[/Indexed /Name …]` wird nicht mitkopiert (nur Darstellung); (11, audit 5) a layer only a burned page uses but a kept OCMD lists is replaced by a nameless „Ebene“ stand-in with the same on/off state; resource chains nested deeper than 120 levels are refused, never dropped. **(12, audit 6)** a page redacted a second time is accepted: the proof forbids the original streams of the burned pages, not the streams of the new raster result (`Forbidden.own`); on kept pages the outline (only entries that lead to a kept page; entries to burned pages are dropped WITH their title, their kept children move up; a destination-less group keeps its title only if NOTHING below it was dropped for pointing at a burned page — otherwise it dissolves; URI entries are NOT carried (audit 8: a title may describe redacted content with no page involved; dropped like any other action, kids move up; `prove_outline` independently refuses any outline entry with an action); a non-numeric `/Count` is ignored; audit 7; the content-tokeniser cache `_tokenised_usage` is cleared at the end of every redaction, also on failure, and in the purge, audit 8), named destinations / named GoTo links to kept pages (resolved to explicit destinations), `/Lang`, `/MarkInfo /Marked`, a positive list of `/ViewerPreferences` and `/PageLabels` (per page runs; the PREFIX of a burned page, and of a whole range that BEGINS on a burned page, is dropped) are carried; **struct tree, `/OutputIntents`, XMP and everything else stay out on purpose (safety before PDF/A / tagged-PDF accessibility)**; colour-space parameter dictionaries (CalRGB/Lab/DeviceN `/Attributes`) are copied whole, never nulled; a page with `/UserUnit` is written as a MediaBox in points (same size on screen, the unit factor is gone); **replace redacts the SHOWN version** (the compressed one after a compression) and makes it the new source: the uncompressed quality of the kept pages is gone (announced by the warning `compressed_source`); an unbound multi-page plain PDF (opened as a new document) gets the same backup warning / `forgo_original_backup` as a bound one (the overwrite guard knows the opened file), and the unredacted file in the window's own `beleg_view_*` folder (tag view, repair copy) is deleted after a replace; a view cut from this window and not yet opened counts as „other window“, the same file in two windows is recognised by the opened path. **(13, audit 9)** the field self-check decides by object identity (a widget object / field chain shared with a burned page loses its value or the redaction is refused with the kind of object, never its value), no longer by equal text: stamps and same-named fields on kept pages keep their own text; a plain annotation object shared by a kept and a burned page stays on the kept page with its text; an empty `/AcroForm` is kept when the source had one and a kept page has annotations without `/AP`; `/Lang` is carried only as a short language tag; a lowered resolution on an oversized page is announced by the warning `reduced_resolution` (`formats/redact_pdf.take_notes`). **(14, audit 10)** every recursive walk/clone in `formats/redact_copy.py` is linear: `_taint`, `_direct_ocgs`, `_reach*` and the clones keep a visited set / memo by objgen; a shared INDIRECT array with nested containers is copied once and written as an indirect array (`Walker._arr`), so output size stays bounded; a global work budget (`_WORK_LIMIT` = 2 Mio visited nodes, reset per `redact_pdf`) refuses an over-complex file with „Datei zu komplex …“ instead of hanging; indirect scalars (name/string/number) are copied as direct values (`_direct`); `redact_pdf` turns any unexpected library error into a German `RedactionError` without raw text; **decision:** the `/AP` of every kept node of a field that also has a widget on a burned page is NOT carried (the field shows empty; `/NeedAppearances` is no longer set for it since audit 76, because it made viewers redraw every OTHER field of the file from its raw value, never the old value through its appearance; the proof refuses an `/AP` on such a node); `/Lang` only as `ll[-Ssss][-CC|-999]`; the same widget object on a burned and a kept page is refused with an explicit text naming „Ganze Datei rastern“ (`rasterize_all`) (no value in the message). Accepted: an indirect string object shared by a burned widget's `/V` and an independent kept annotation's `/Contents` is copied as that annotation's own text (equal-text policy of audit 9). **(15, audit 11)** resource budget in `formats/redact_budget.py`: no stream is decoded without a known upper bound (first Flate filter measured by incremental inflation, other filters by worst-case factors); a content stream over 64 MiB decoded (or > 16 MiB for the pure-Python tokeniser, > 64 MiB tokenised per operation) makes the kept page be rasterised like a burned one (`TooLarge` is a `Doubt`), 512 MiB decoded per operation and 120 s per redaction refuse with „zu komplex“ / „Zeitlimit“ (the session lock is released by `with`); digests of streams are streamed (SHA-256 in chunks), the tokeniser cache holds results keyed by digest, not bytes. More than 20 000 pages or 50 000 annotations on kept pages are refused up front; the work budget (2 Mio nodes) is ~20 % used by 500 pages × 20 annotations with a structure tree (measured 406 k, 6 s), i.e. ~50 000 annotations is the practical limit. Parent chains, resource dictionaries and one OCGs array shared by many OCMDs are walked once. Refusals name a category („Datei nicht unterstützt“, „zu komplex“, „zu groß“, „Zeitlimit“, Sichtbarkeitsbedingung), library text only goes to the log. `/MK`, `/RC` and `/AS` are value keys (dropped on every kept node of a field shared with a burned widget). Layers: which OCGs a kept page uses itself is decided by a dry run of the real copier (`direct_ocgs_of_copy`), and `prove` additionally checks the RESULT (a layer with its own name that no kept page of the result uses directly refuses). A `/Parent` is followed only if it can be a field node (`/T`, `/FT` or `/Kids`). Accepted: pdfium itself still inflates a decompression-bomb page when it renders it for rasterising (peak RAM ≈ the decoded size). **(16, audit 12)** burned pages are rendered ONE AT A TIME while the result is built (`_burn_into_page`: render, burn, encode as JPEG/PNG into the result, free the bitmap; peak ≈ one page + the output, 60 pages measured 82 MB instead of 960 MB; output pixel-identical), the clock is checked per page, and a job is refused up front above `_MAX_BURNED_PAGES` = 1000 pages or `_MAX_BURN_PIXELS` = 2 Gpx („Zu viele Seiten für eine Schwärzung … in Teilen“); a timeout or error discards everything half-built (the session stays unchanged, the lock is released). Radio buttons / check boxes of a field shared with a burned widget keep their state names, appearance streams and symbol caption (`/MK /CA`); only the selection goes (`/V`, `/AS` becomes `/Off`; `/RC`, `/AC` dropped); text/choice fields and push buttons still lose look, caption and value. Confirmation tokens: regions are validated before a token exists (at most `MAX_REGIONS`), the key holds a SHA-256 digest of the regions, at most 8 open tokens per session (oldest dropped), expired tokens are swept on every call. The 50 000-annotation limit (`_MAX_ANNOTS`) names the number and the way out (rasterize the whole file / redact in parts). Accepted: a script on the page can call `forgo_original_backup` directly (UI-only consent is not enforceable against page script; same bridge trust as the confirmation token). **(17, audit 12b)** The look of a radio / check box that shares a burned widget is kept only if PROVABLY a symbol (`symbol_look_ok`, checked by the planner on the source and independently by `_prove_fields` on the result, whatever the declared `/FT`): `/AP` only `/N /D /R`, state names `Off|Yes|On|True|False|0-99|A-Z{1,2}`, every stream (also nested `Do` forms, budgeted) tokenised with only path/colour/state operators (no text, image, shading, pattern, ExtGState); `/MK` only numbers plus a one-character caption. **Radio/check box appearance is lost (field shows empty, `/AS` gone) when its AP stream contains images, other text or anything outside the grammar of (18).** Only pure path drawings (`re m l f`) stay. **(18, audit 12c)** A kept symbol look is no longer copied but REBUILT (`formats/redact_copy.look_plan` / `build_look`): content parsed with a strict grammar (numbers, path/colour/state operators, `/Name Do` renamed to `/X<n>`, `/Tx BMC … EMC`, and exactly `BT /ZaDb <n> Tf <n> <n> Td (<one of lnu48ChcsqFfx>) Tj ET`) and re-serialised; comments, strings, hex strings, dictionaries, other names/operators make the look not provable (dropped); the stream dictionary is rebuilt (only `/BBox`, `/Matrix` as numbers, own `/Resources` with `/X<n>` forms and a fresh ZapfDingbats font); the proof re-checks the result strictly (no foreign key, no string). State names: `Off|Yes|On|True|False|Choice0-99|0-99|A-Z{1,2}` (no free text). Adobe ZapfDingbats ticks and `/Tx BMC` boxes therefore survive on shared fields. Nodes that share a field with a burned widget keep a WHITELIST only (`/Type /Subtype /Rect /F /Ff /FT /T /Parent /Kids`, look keys per symbol rules, `/DA` only as `/<std font> <size> Tf [colour]`, `/Q`, `/Border`, `/BS` (`/W`,`/S`), `/H`, `/MaxLen` with typed values); everything else (`/Subj /NM /Name /State /CreationDate /TI /Cap /Contents …`) goes, and the proof refuses any other key or value type. **Known bound:** the field name `/T` of a shared node (and a parent's) is kept — it is the field's identity and also visible on the kept page; a secret used as a field name stays.
- **PDF tool: a note another program wrote TURNED in itself (`/Rotate` 90/180/270 with the turn in the `/Matrix` of its look,
  or without a look) may jump when „✎ Text“ is switched on** (PDF.js, audit 98; only seen with files built for it; notes of PyMuPDF stay).
- **Several tree entries can be chosen with the mouse only (audit 93, open owner decision).** Shift+arrow, Ctrl+Space,
  Ctrl+A, Home and End do nothing in the tree, although it is announced as `aria-multiselectable`; merging and editing
  several entries at once cannot be reached from the keyboard. Moving single entries can (Insert).
- **Redaction draft and closing the window:** closing the window (or the app) drops unapplied redaction bars without a question of their own — the close guard only asks about unsaved document changes. The draft never reaches the core, so nothing is redacted or lost in the file; only the drawn bars are gone.
- **Redaction pattern search (2026-12-19) — a helper, not a guarantee.** Unmapped-font detection only sees what pdfium flags: a font with a wrong (not missing) mapping, outlines or images give no warning. Two phone numbers in one line are often ONE hit over both (with the separator), so they cannot be ticked separately; long digit rows may be covered generously; a second number without area code is not recognised as a number of its own. The list after several searches counts all listed hits, not only those of the last search; an earlier hit is never removed by a later search (untick it). (1) **No OCR:** only the text layer is searched; scanned pages (and text drawn as images or outlines) are reported in `pages_without_text` and must be redacted by hand. (2) A hit is a suggestion: `format` hits (Steuernummer, phone, e-mail, BIC, non-German VAT IDs) were only checked for their shape, `validated` ones also for check digit / calendar; look-alikes are possible (e.g. an 11-digit number starting with 0 reads as a phone number, a 4-4-4 digit group after an IBAN-like head is not offered as a phone number) and unusual spellings are missed (IBAN with other separators, a date without „geb.“ / „geboren“ / „Geburtsdatum“ / „*“ before it, a Steuernummer of 10–13 digits without „Steuernummer“ / „St.-Nr.“ before it, a BIC without „BIC“ / „SWIFT“ before it, phone numbers with a trailing number glued on; a number of the next column, parted by a blank, is cut off if both together have too many digits, audit 95, otherwise covered too). (3a) Scans with a little text are named in `image_pages`, not searched; stamps, drawings, signatures, attachments and XFA forms are named in `unsearched_annotations`; a `RunLengthDecode` content stream is refused („kann nicht geprüft werden“). (3) Reading order = the order pdfium reconstructs; text in several columns or split into separate objects with other text in between may not be recognised as one hit; text that runs vertically in user space gets one rectangle per character. (4) Characters with no box (generated line breaks) are skipped; hyphenated words are not joined. (5) The time limit (60 s), the 2000-rectangle limit and more than 5000 accepted hits of one pattern form refuse the whole search (no partial list); the search is also refused when a page holds more than 32 MiB of unpacked content (bomb guard), so a very large legitimate content stream cannot be searched either. (6) The search uses `belegtool_compress.raster._pdfium_call` (a private helper of the pinned package, guarded by a test) because the package has no text API. (7) IBAN: spaces, hyphens, dots, slashes and invisible characters between any two characters (up to 8 in a row), lower case and a glued „IBAN“ prefix are recognised; full-width letters/digits, another glued word and an IBAN split over table cells with other text in between are not. An e-mail address wrapped after a word without „.“, „_“ or „-“ cannot be told from a normal line break: the hit is marked `partial`. IBAN lengths (all 89 entries, incl. BI, DJ, FK, HN, LY, MN, NI, OM, RU, SD, SO, ST, SV, TL, YE) were compared on 2026-12-19 with the list on iban.com/structure and are identical; that is a secondary source, not the SWIFT registry itself (which is not freely readable), so a newly added country can still be missing; a country missing from the table is not validated (its IBAN is not offered). (8) USt-IdNr: shape only outside Germany (no check digits, written without blanks or dots), Romania and Ireland are not offered. Birth dates need a label before them (geb., geboren am, Geburtsdatum, date of birth, DOB, born, *); `dd.mm.yy(yy)` with spaces, `dd/mm/yyyy`, `dd-mm-yyyy`, ISO `yyyy-mm-dd` and „1. Februar 1980“ are read, `mm/dd/yyyy`, dates in running text without a label are not. Steuernummer: the slashed formats of the Länder (also `93815/08152`, `133/8150/8159`, spaces around „/“) always, 10–13 digits or other groupings („133-8150-8159“, „21/81508150“) only after „Steuernummer“ / „St.-Nr.“, also „… (FA Ulm):“; a number like `013/815/08153` keeps its name below the headline „Telefon“ (audit 99). Values with one sign to a box (printed forms) are found for every pattern; birth date, BIC and Steuernummer only behind their label. (9) A mistyped IBAN (wrong check digits) is not reported (and its digits are not offered as phone number) — such a number must be found by eye; letters before digits that are no IBAN country ("Nr 2866…") never block a tax or phone number. Hits in invisible text or outside the visible page area are listed in `outside_visible` and are not coverable. (10) **Form fields:** birth date, BIC and Steuernummer need a label; for a filled field it is taken from the field name or the page text up to 220 pt left of / 18 pt above the field (PDF user space, so on rotated pages this usually finds nothing). Pages with filled fields or annotations are named in `context_unsure_pages` (warning). (10a) A value that is wrapped between its groups over a line end is found too (audit 90; not a number written in one piece, nor an ISO date; pdfium gives `\r\n`, LibreOffice pages ` \r\n`: a pattern must never allow just one `\s` there), a wrapped phone number only with a label (`Telefonnummer`, `Mobilnr.`, `Rufnummer` …). (10b) Text that lies askew to the page as shown (a sheet upside down in a pile of scans) is read once more with the page turned upright (`_every_way_up`, audit 91): pdfium sorts words by the page as displayed, so the groups of an IBAN came backwards and were not offered. Each reading answers only for the text that stands upright in it (audit 92: read backwards, parts of an IBAN look like a phone number); only a number with right check digits counts in any of them (audit 93: two layers of text a little apart). (10c) A leader of four or more dots, strokes or hyphens between label and value counts as one „:“ (`_LEADER`, audit 93; before, most values behind one were missed; strokes inside a mail address are none, `_in_address`); behind fewer the value may still be missed. (10d) Where every letter is a text object of its own, pdfium may end the line behind each letter (a narrow page is taken for vertical text); nothing was found and nothing said so. Such a page is read a second time with these line ends taken out (`_rejoined`, audit 95; it can only add hits). (11) Known misses: „0721.123456“ without a label, a phone number with fewer than eight digits („0 69 / 7 94-0“) or with „|“ or „·“ in it, an IBAN with „|“ or „_“ between its groups or the boxes, a BIC behind an IBAN without „BIC“, an Austrian Steuernummer with „-“ and „/“ (`12-345/6789`), a Steuernummer without the number of the office (`123/4567`), „max (at) example.de“, text inside tiling patterns.
- **„Als Kopie schwärzen“ leaves the unredacted original in the document (2026-12-22).** The copy is a sibling entry; the original stays and travels with every save, export of the whole document and DATEV filing until the user deletes it. The panel and the result dialog say so (`CopyKeepsOriginal`, from PR #78); the data-model, `PRIVACY.md` and `manual_tests/11_schwaerzen.md` (MT-S2, MT-S24, MT-S25) repeat it.
- **The redaction self-check proves structure only (2026-12-22).** „Selbstprüfung bestanden“ means: page count right, burned pages are images without text, caller markers absent. It does not say that every confidential spot is under a bar; the result dialog says so since PR #78 (before it read „Die Selbstprüfung hat bestanden“); MT-S26 shows it by hand.
- **Office conversion: password files, time limit, PowerPoint (2026-12-23, PR #81).** Encrypted Word/PowerPoint files and every encrypted ODF package (`.ods` too, audit round 4; by content, also when renamed to `.xlsx`, round 5) are refused before Office starts (`converters.office_password_protected`); an encrypted OOXML package (an OLE container with `EncryptionInfo` + `EncryptedPackage`, what Office writes for a `.docx`/`.xlsx`/`.pptx` with a password to open) is refused at the magic gate with the same reason under every Office name, `.xls` included (audit 2026-12-23: renamed to `.xls` it reached Excel) (no `.rels` scan is possible and the dummy password is public; `converters.encrypted_ooxml_container`); other Excel files are not, because Excel 97-2003 also encrypts workbooks without a password to open (built-in default password) — Word and Excel open with a dummy password instead, so a real password fails without a dialog. A watchdog (`converters.OFFICE_TIMEOUT_S` = 300 s) refuses a conversion that does not return and ends only a Word/Excel process this call provably started (`universal_importer/office_process.py`: session process list before/after `DispatchEx`, handle held against pid reuse); if that process cannot be identified it keeps running and the message names it for the Task Manager. Word and Excel are quit at the end only when `Documents`/`Workbooks.Count` is 0 (a file the user opens from Explorer can land in our hidden instance; `Quit` without saving would discard it), if our own `Close()` failed, the instance is still quit when the only file left in it is ours (`FullName`, audit round 4), and on a hang a Word/Excel whose main window became visible is not ended (`office_process.main_window_visible`, no COM call; message „… wurde nicht beendet, weil darin inzwischen ein Fenster offen ist …“; an unreadable window list ends nothing either and names the process for the Task Manager) — that a user's file really lands there and shows that window is unverified on real Office. **PowerPoint is never ended by force** (single instance: a presentation the user opens meanwhile lands in our hidden instance) and is quit only when `Presentations.Count` is 0 (or, if our own `Close()` failed, only our own file is left — the same rule as for Word/Excel); PowerPoint conversions run one after another (`_PPT_SERIAL`; a second waits up to the limit, then „Eine andere PowerPoint-Umwandlung läuft noch …“); once a PowerPoint conversion ran into the limit and has not returned, every further PowerPoint file is refused at once (`PPT_HUNG`, names POWERPNT.EXE) until that worker returns or the user ends POWERPNT.EXE (that ending POWERPNT.EXE really releases the blocked COM call is tested with fakes only). Excel's refusal of the dummy password (a `com_error` naming the password) is reported as „Datei ist passwortgeschützt“, not as missing Office. Accepted: an encryption the pre-check misses (and an Excel that still shows a dialog) is refused only after 5 minutes; a hung PowerPoint stays open (hidden) until the user closes it; the dummy write password next to `ReadOnly` and a `.ppt` with only a modify password are unverified on real Office (MT-03d). The new German messages are not in `en.js` yet. Guard: `tests/importer/test_office_watchdog.py`.
- **Tester kit: Edge print can hang.** Headless Edge now and then never exits (or crashes) on a random page; `scripts/testkit/pdf.py` retries both (3 attempts, 90 s each, fresh profile). Regenerating the kit needs Windows + Edge.

Current accepted shortcomings and non-obvious behaviours (lift into release notes as needed).
Deferred *features* and the full rationale live under **Open / deferred items** below.

- **Windows-only.** PyInstaller `win64`, Edge WebView2 GUI, hard `pywin32`/`pythonnet` deps,
  COM-based Office import. The PDF core is cross-platform but no port is maintained
  (community RFC: [`docs/cross-platform-port.md`](docs/cross-platform-port.md)).
- **Install to LOCAL disk — never a roaming/redirected profile (terminal-server startup).**
  *(Diagnosed 2026-06-29.)* The onedir bootloader loads hundreds of `_internal/` DLLs **before**
  any app code runs. Launched from a **network-backed/redirected user-profile path** (e.g.
  `C:\Users\<user>\Downloads`) on a terminal server, that load is over the network → **~13 s**
  startup vs **~3 s** on local disk. **Not** Mark-of-the-Web (unblock didn't change it) and **not**
  Defender (an exclusion didn't change it). Fix: install to a **local machine path**
  (`C:\Program Files\BelegTool` / `C:\BelegTool`). Startup is instrumented — `belegtool_startup.log`
  next to the exe times each phase (process→main is the bootloader; main→first-paint is our code),
  and on RDP WebView2 is forced to software rendering. The connect is non-blocking, so DATEV mode
  never delays startup.
- **A checked-out DATEV document is NEVER written back via the API — save the local working copy +
  check in via DATEV (mechanism A).** *(Confirmed live 2026-06-30.)* The DATEVconnect server refuses
  `update_structure_item` on a checked-out document with **"The document can't be changed because it
  is checked out"**. So BelegTool does not API-write-back a checkout: the PDF-Tool **hides the
  „🔗 Nach DATEV zurückschreiben" button when the doc is checked out** ([source.js](webui/src/pdftool/source.js)
  `datevAction` returns `null`), and **💾 Speichern** writes the local working copy (the user checks
  it in via DATEV). The backend keeps a safety net: if the write-back is invoked anyway (e.g. the
  non-blocking connect wasn't ready at open, so the button showed), `writeback()` returns verdict
  `checked_out_self` and `datev_save_back` saves the local working copy instead of pushing to DATEV.
  The in-place API write-back still applies to a connected doc that is **not** checked out.
- **DATEV checkout ownership is matched by the Windows *session user*, not the Nutzer GUID — DATEV
  data problem (internal DATEV support-ticket note, kept locally).**
  *(Diagnosed 2026-06-29/30 on the live terminal server.)* Deciding whether a checkout is **yours**
  (to allow it / to know it's not someone else's) can't rely on either signal we'd expect: (1)
  `checkout_computer` is `"WTS (USER1)"` — `WTS` is a DATEV/terminal-server **session label**, not the
  Windows `COMPUTERNAME` (`TSHOST`), so the machine string never matches; (2) the checkout was
  stamped by a **now-deleted Nutzer** (`id 11111111…, is_deleted=true`) whose GUID differs from the
  live connection's (`22222222…`), and **zero IAM records are linked to the running Windows SID**
  (`records_sharing_my_sid=0`, `checkout_user_sid=None`) — so neither the Nutzer-GUID nor the SID can
  map "current Windows user ↔ Nutzer". **Accepted behaviour:** ownership is decided by the **Windows
  session user** in the label (`USER1 == user1`), which uniquely identifies the person on the
  single-TS setup; the DMS-id remains an *additional* accept signal. **The root cause — a deleted
  Nutzer holding a live checkout / no SID linkage — is a DATEV-side issue (support ticket drafted).**
  Evidence: `belegtool_diag.log` `[datev] checkout ownership:` lines. Consequence: two *different* Windows
  users with checkouts are still correctly distinguished; the machine label is intentionally ignored.
- **Form fields after page copies (accepted bounds).** A renamed field (`Name_2`) no longer matches document
  JavaScript / calculation order (`/CO`); `/CO`, `/XFA` and `/SigFlags` are not carried (a copied signature is invalid
  anyway). A field spread over several pages becomes one field per part when split (merging the parts gives `name` and
  `name_2` with the same value). Compression still rasterises: values stay visible but are no longer editable.
  Files already saved or exported without `/AcroForm` by an older version are not repaired.
- **Split export uses its own TOC, not the front-matter toggles.** Splitting into several files
  (Open items #13, shipped) always renders a per-file TOC with cross-references to the other parts,
  and **ignores the tag-index / PDF-bookmarks / TOC-links checkboxes** (those apply to single-file
  export only). Unifying the split path with the full front-matter options is a follow-up. The
  page-level („mitten im Dokument") cut copies pages via `PdfWriter`, so it inherits the same
  text-PDF limitation as the normal export (named destinations / link annotations dropped).
- **Compression is irreversible after save.** A committed node ("Lesbarkeit geprüft") drops its
  source on save → re-compress/reset blocked, dropdown shows „bereits komprimiert (keine Quelle)".
- **File lock has no graphical toggle** — single-writer locking is env-gated (`BELEG_FILE_LOCK=1`),
  off by default; no autosave/recover of unsaved changes, no read-only fallback when in use.
- **PDF-Tool handles ONE sheet only (audit r4, R4-PT1).** `get_pdf_bytes`/`save_pdf_bytes`/`update_pdf_bytes` refuse a session with more than one leaf or any folder besides the root (German message, en.js key) so a save can never reduce a structured document to sheet 1; `host._startup_target_from_argv` routes a `.pdf`/DATEV checkout that carries `/JSONStructure` to the organizer. A save-back (`save_node_back`) refreshes the organizer window (`window.__belegRefresh` → `CoreApi.doc_state`), undo/redo refuse to touch a PDF-Tool-locked node, and the PDF-Tool save payload is not content-validated beyond base64 (R4-PT6, defence-in-depth only).
- **PDF-Tool edits add to the PDF; they don't rewrite its original text.** The second surface (a
  `.pdf` or a node binding opens it) can now **add text (FreeText / typewriter) and fill AcroForms**,
  saved back into the node via `saveDocument()` → `save_node_back` → `SetNodeBytes`. Self-authored
  text **round-trips** — reopening the node reloads it as editable FreeText. Limits: it can't edit/reflow
  the *original* body text of a PDF (a PDF stores positioned glyphs, not paragraphs — overlay only);
  **OCR / page-rearrange / compression from this surface, and signing, are not wired yet**. ⚠ **Compression
  flattens annotations** — compressing a node rasterizes the page, so any added text/forms become pixels
  and stop being editable (acceptable: compression is an explicit, deliberate flatten). See
  [`docs/pdf-tool.md`](docs/pdf-tool.md) for the roadmap.
- **Nested containers are recursed, but bounded** *(since 2026-06-26, Open items #12)* — a
  `.zip`/`.tar`/`.tgz`/`.eml`/`.msg` inside another container is extracted into a sub-folder.
  Accepted bounds: recursion stops at **`_ARCHIVE_MAX_DEPTH = 10`** (raised from 3 in v3.11.3; a
  deeper container shows „… zu tief verschachtelt"); the bomb budget is **shared across levels**.
  Hardened 2026-11-04 (v3.11.4): an oversized read is **charged** to the budget before it fails
  (nested retries can't redo budget-sized work for free) and once the budget is spent every
  following member degrades visibly as „… – nicht importierbar (Limit überschritten)" — one bad
  inner container never aborts the import. Zip members are limited to **stored/deflate**
  (bzip2/LZMA inflate unbounded inside CPython's zipfile → refused with their reason); a
  gz/bz2/xz tar STREAM is inflated bounded by the REMAINING budget and charged, multi-stream
  (pigz/pbzip2) included, and the result is parsed as PLAIN tar only (no auto-detect →
  double-compression can't reopen the unbounded path). The TOTAL folder depth one import can
  build is capped at **`_MAX_TOTAL_FOLDER_DEPTH = 120`** (nesting × member-path folders
  combined; overflow folds into names) so a crafted archive can never produce a tree the
  `.belegtool` loader (`_MAX_TREE_DEPTH = 200`) refuses to REOPEN — all guarded by
  `tests/test_zip_member_guard.py` + `tests/test_archive_total_depth.py` in `belegtool-archives`.
- **Moving an entry while a split is still running (audit 71, accepted).** `Move` carries a position in the tree the user saw; if the split of an earlier
  sibling finishes first, the entry lands that many places too early. The window is under a second for a 1000-page file, undo restores it.
- **Damaged pages in a `.belegtool` (audit 69).** A page tree entry that holds no page any more keeps its place
  (`infra/pdf_pages.page_slots`), so the documents behind it keep their own pages; damage pypdf stops at is repaired by
  writing the file anew once, then only the page itself is lost (`PDFStorage._leaf_pages`); a page that comes out of it
  empty is named. Damage inside the compressed data of a page content is not noticed (the page then shows empty). If fewer pages are left than the
  tree claims and their place cannot be told, the load warns „Zuordnung ist unsicher“. Always degraded (path unbound). No
  command builds more than `core/model.MAX_NODES` (50 000) entries, the limit of the loader.
- **Embedded files are named, not carried (audit 47).** A file inside a PDF (the XML of a ZUGFeRD/Factur-X e-invoice, the
  documents of a PDF portfolio) does not go into the `.belegtool`, the export or DATEV; import and open show a notice with the
  names and say to keep the original. Carrying them along or importing them as entries is an owner decision. The PDF-Tool
  keeps them (it saves the file itself).
- **Mail body picked HTML first (package `belegtool-archives`).** A mail whose HTML part is blank (`<body>&nbsp;</body>`)
  shows an empty page although its text part has content, and a plain text in front of an attachment is dropped when an HTML
  part follows it (package README, „Known limit“). Both without a notice; a change belongs into the package.
- **Package stub reasons stay German.** The UI translates the stub label but only the reasons „zu groß“, „Limit
  überschritten“ and „zu tief verschachtelt“; all others from `belegtool-archives` (e.g. „Rechenaufwand zu hoch“, the
  extra „… (Formatierung)“ entry of a `.msg` body imported without formatting) are shown as the package writes them.
  `v0.2.1` also refuses a TAR with more than 256 KiB of header data for one member.
- **Depth cap is per IMPORT, not per TREE** *(QS-Gegenprüfung 2026-11-04, N-1 — accepted)*: there is
  no depth check at the insertion target or on save, so importing a ~120-deep archive INTO the
  deepest folder of a previously imported ~120-deep archive can build >200 levels — save succeeds,
  reopen is refused by the loader. Needs stacked crafted archives plus a deliberate user action;
  follow-up idea: save-side depth warning or insert clamping.
- **Accepted residuals from the 2026-11-04 QS assessment round** (documented, not fixed):
  (1) whole (unsliced) leaves whose bytes fail in `_export_nodes_to_bytes` still only log —
  TOC offsets then shift within that export; made unlikely by the H-1/N-4/I-3 load guards.
  (2) Preview: after a geometry failure a same-id tree change clears the error banner and shows
  „Keine Vorschau" until the node is re-selected (the failed `{count: 0}` sits in `geomCache`).
  (3) `mark_saved` races a concurrent same-session edit between serialize and flag (pre-existing;
  unreachable via the modal single-window UI). (4) M-1 hints: an `fsync` error on exotic SMB/NAS
  shares now fails a save that silently "succeeded" before (intended — the bytes were not durable);
  a crash can leave a `.tmp-<pid>` sibling (harmless, overwritten/removed next save). (5) With the
  env-gated file lock ON, a SECOND user's `acquire_lock` runs `restore_from_bak` BEFORE its lock
  attempt — a concurrent restore during an in-flight save is mitigated (guarded removes), but
  reordering restore-after-lock is a deferred follow-up. (6) The open-warning banner shows the
  full joined warning list (very many damaged nodes → long message). (7) Locked save: between a
  completed `overwrite` and the `.bak`/`.wip` removal there is a micro-window in which a crash
  rolls the (never acknowledged) save back to the previous state on next open — real loss only
  if BOTH removes fail with the save already reported ok (exotic, e.g. AV holding both files).
  (8) A Relationship with an absolute URL but NO TargetMode is accepted (OPC default Internal;
  conformant parsers reject absolute internal URIs — relies on Word being conformant).
- **Two narrow close-time races, no data loss** *(QS-Gegenprüfung 2026-11-04, N-2/N-3 — accepted)*:
  (1) `_count_for` without a `session` arg (`_seed_single`, `page_count`) can re-insert a
  `(node_id, version)→int` page count into `_pcount` after a parallel `close_session` (tiny, no
  byte payload; the long prefetch path IS guarded). (2) `open()` seeds variants before the session
  is registered, so a close of the SAME source in another window during that window can prune the
  fresh seeds (`prune_persisted` sees them as orphaned) — cost is a recompute, never corruption.
- **No direct Outlook drag-and-drop** — Outlook hands items over as OLE virtual files; import a
  `.msg`/`.eml` instead. No automatic DATEV check-in on document close (manual re-import in DATEV).
- **Multicore rasterization is GIL-limited (~1.2× on 4 threads)** — thread parallelism buys
  fairness/preemption, not throughput; true multicore would need a process pool (deferred).
- **Variants grow the file** — computed compression variants are embedded in the `.belegtool`
  (no sidecar). Split parts in **already-saved** files keep the old `no_compression` flag until
  re-split.
- **DATEV mode (v3.10.0, extended v3.11.0) — accepted bounds.** Off by default; **write-back only
  succeeds when the document was opened from a DATEV checkout path, or filed from this window, and the
  server file still is byte for byte what was opened or filed** — a reopened `.belegtool` (or any structural transform) safely reports `conflict_content`
  and falls back to a local save (never a blind overwrite). DokAb keeps **no revision**, so the write
  is a permanent overwrite (guarded; a local backup is written first). **v3.11.0 — file-to-DATEV now
  uses a filing dialog** (a required **Bezeichnung** = the DATEV document **name**, prefilled from the
  document name; searchable Mandant dropdown + folder/register pickers + Belegdatum +
  Veranlagungsjahr/-monat → DocumentCreate `description`/`receipt_date`/`year`/`month`) in BOTH the
  organizer and the PDF-Tool; **filing is refused without a Bezeichnung** (so a filed document is never
  nameless — the "pdf lacks Name" fix) and **without a client list** (master-data unreachable → no safe
  target). The **PDF-Tool offers DATEV for BOTH a directly-opened `.pdf` (bridge) and a node opened
  "in PDF-Tool" (session binding)** — a node binding is never "connected" (the organizer owns any DATEV
  link), so it always offers **file-anew**: filing it creates a new DATEV document AND pushes the baked
  bytes back to the **owner node** (`local_kind: "node"`) so the organizer reflects the edit.
  The connect runs on a **background thread** (the SSO handshake is slow), so the UI never freezes and
  reports `connecting` while it settles; **DATEV writes are refused without a live connection**;
  `datev.config.json` next to the exe drives the host (default **`your-datev-server:58452`** placeholder,
  self-signed trusted). ⚠️ **Opening a DATEV checkout `.pdf` is NON-BLOCKING** (api `_datev_capture_on_open`): it
  no longer waits on the SSO handshake (the v3.10.0 "checkout open takes 12-20 s" freeze). When the
  service is already up it does the full capture as before; while it is still connecting it captures
  only the cheap content baseline (`opened_sha256` from the local file) + marks the server half
  `pending_server`, and `datev_save_back` completes it (`_datev_complete_baseline`) when it runs.
  Trade-off: the up-front "already checked out by someone else" hint then surfaces as a `LOCKED`
  verdict at write-back instead of on open — still safe, just later. The DATEV DocumentCreate fields
  `year`/`month`/`receipt_date` are mapped per the DMS spec but **not yet round-trip-verified on the
  live box** (do this before relying on Veranlagung filing). Live behaviour is verified only by the
  human `manual_tests/10_datev.md` (no DATEVconnect in CI). A failed connect does **not auto-retry**
  (no SSO storm) — toggle DATEV off/on or trigger a write to retry. The DATEVconnect OpenAPI specs in
  `vendor/` are **vendor IP — gitignored, never committed**. `import/` is an inbox: empty after
  processing, processed files go to the gitignored `import-archiv/<timestamp>/`.

- **Security review 2026-11-25 – fixed (4 High):**
  (H-1) HTML/e-mail import: `block_remote_link` returned `None`, xhtml2pdf then falls back to the original
  URI → remote fetch + embedding of local images; now an inert `data:` placeholder, guard
  `tests/importer/test_html_import_e2e.py` (local HTTP server).
  (H-2) `datev/config.py`: `datev.config.json` is never read from the CWD again (only next to the exe /
  source root), `base_url` https-only without userinfo, curl with `--proto =https --proto-redir =https`;
  tests im datev-dokab-Repo (hier nicht vorhanden; Repo-Pfad nicht in diesem Repo verifiziert).
  (H-3) Bridge: `HostApi.open` accepts only the host-assigned `startup_path`; `webui/src/lib/dropGuard.js`
  blocks navigation by drop/link in organizer and PDF-Tool; `?file=` only in the dev build.
  (H-4) `UniversalImporter._EXPECTED_MAGIC` pins .docx/.xlsx/.pptx/.odt/.ods/.odp to ZIP magic and
  .doc/.xls/.ppt to OLE magic (RTF/MHT named „.docx" bypassed the `.rels` scan); `tests/importer/test_import_security.py`.
  CSP: erledigt (`vite.config.js` Plugin `csp-meta`, nur Production-Build, `<meta http-equiv>` in `index.html` + `pdf-tool.html`: default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; worker-src 'self' blob:; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self' blob: data:; object-src/base-uri/form-action none). Guard: `webui/e2e/csp.spec.js` via `npm run test:csp` (vite preview, Port 5179; in `test:all`). Nicht verifiziert: WebView2 unter Windows.
  Offen aus dem Review (Medium/Low, nicht behoben): PIL ohne `formats=`-Allowlist, DATEV-Backup nicht zwingend vor Write-back, mkstemp-Handles in `datev/transport.py`, Named-Pipe ohne FIRST_PIPE_INSTANCE, COM-Härtung (TOCTOU/DDE).

- **Licence hygiene (2026-11-26):** `scripts/gen_third_party_notices.py` (stdlib only, offline, reproducible) collects name/version/licence/licence files of every `requirements.txt` distribution + recursive installed deps (pdfium/Skia `BUILD_LICENSES` from the pypdfium2 wheel) + npm runtime packages into `licenses/<dist>/` (**generated, git-ignored, bundled by `belegtool.spec`**, copied next to the exe by `build_msix.ps1`, run by `build.ps1` before PyInstaller) and refreshes the generated table in `THIRD_PARTY_NOTICES.md`; a distribution without licence text is an ERROR (exception list with reason: only `proxy_tools`). `tests/repo/test_third_party_notices.py` (distributions missing in the test venv are SKIPPED with a message, not green). svglib is collected as `.py` via `module_collection_mode` (LGPL exchangeability, `docs/licence-audit.md` 5a; Windows unverified). SPDX headers (`# SPDX-License-Identifier: AGPL-3.0-or-later` + copyright line from `/LICENSE`) in the main repo's Python sources (the packages' headers are checked in their own repos) (`core/ services/ formats/ infra/ universal_importer/ tools/ scripts/ tests/ host.py version_info.py datev_probe.py`, released by the owner and done 2026-11-26): `python scripts/add_spdx_headers.py [--check]`, guard `tests/repo/test_spdx_headers.py` (also checks that every git-tracked `.py` is inside that scope). JS/JSX in `webui/src/` has **no** SPDX headers yet (separate script needed). Each package has its own `CONTRIBUTING.md` with the CLA copied **verbatim** from the main one (seit 2026-11-27 vergleicht kein Test die Kopien; change all four together). Help modal has „Lizenz & Quelltext“ (AGPL §13 source offer); DATEV non-affiliation sentence in README, store listing and help.

- **Audit-branch behaviour changes (2026-11-28) a maintainer must know:**
  *Import:* images become ONE A4 page each (portrait/landscape by shape, fitted + centred, never cropped), lossless (JPEG keeps its DCT bytes, others Flate); a plain-PDF import refuses unreadable / 0-page / encrypted files with a reason. *Open:* transactional with field validation — invalid fields give the warning „Ungültige Felder…“ and the path stays UNBOUND (Save-As only). *JS bridge:* a facade exposed via `win.expose` (no attribute path to `CoreApi`; the page cannot set the export `overwrite` flag). *Clamps:* page count 0..64, dpi 30..600, render budget 16..4096 MB. *Sessions:* undo/redo are refused while a PDF-Tool lock is held on a node; Save As clears DATEV provenance; `datev_export` refuses when the export produced warnings. *DoS caps:* HTML/text import — 2 MB markup after stripping `data:` payloads, 50k tags, depth 200, text 1M chars; variants — a total decoded cap across blobs; seeded variants are dropped when their page count differs from the node. *a11y:* the tree has ARIA roles with a single tab stop (roving focus); status dots carry a ring and survive forced-colors mode.
  *Later rounds (2026-11-28):* **Atomic writers** — `formats/pdf_storage.swap_file_in`/`write_file_atomic`: unique temp name per call + `os.replace`, target resolved via `realpath`; in a read-only dir the in-place fallback is guarded by a `<target>.<uuid>.bak` + `.swapwip` pair (or `<guard_dir>/<uuid>.*` in the private per-user `infra/settings.guard_dir()` when the sibling dir is not writable); the marker is JSON `{uuid, sha256, target}` and a restore happens ONLY when it parses, the uuid matches the file name, the `.bak` is a regular file (no symlink/FIFO) and its sha256 matches (restore on any failure incl. `KeyboardInterrupt`; only verified guard pairs are cleaned after success, a user's own `<target>.bak` is never touched). Temp/backup/guard files are created `O_EXCL|O_NOFOLLOW`, mode 0600 (`make_private_tmp`), and `apply_original_attrs` copies the original's mode (and best-effort uid/gid) before the replace; Windows copies the mode only (ACL not preserved — open item). `DocumentSession.mark_saved(snapshot)` marks the snapshot that was actually written (an edit during a save stays dirty); a save that finds its session replaced by `open()` keeps the written file, does not re-bind the new session and returns `stale: true`. `toc_export` split export stages ALL parts, then replaces them (rollback on failure); `infra/settings` + `variant_store` write atomically. **Save** is serialised per target path in `CoreApi` (UI in-flight guard, key-repeat of Ctrl+S ignored). **PDF-Tool:** dirty = own edit version vs a baseline snapshot (`onResetModified` ignored; user-touch only from real edit targets); marked clean only after a successful bridge write; no-op Save sends nothing; the dialog for an encrypted PDF is never reached in the product (the core refuses such a file first; open owner decision); closing the organizer closes/asks for its tool windows. **Backend guards:** `AddFolder` with empty name rejected; export with zero pages refused; DATEV file/export need a readable client list; `set_datev_mode` returns `ok:false` if settings can't be persisted. **Memory:** digest memo `_dlive` = LRU by last use, cap `max(64 MiB, 2× live-bytes hint)` (`RealEngine.set_live_bytes` ← `CoreApi._refresh_live_bytes`; no `sys.getrefcount`, CPython 3.14 safe). Batch tree ops (`update_nodes`/`remove_nodes`/`insert_children`) are one pass; webui uses `buildIndex` + memoised selection derivations. **messages.js** templates are literal matchers (no regex backtracking), `localizeMessage`/display names capped (2000/600 chars), importer-generated labels localised at display time. **HTML import:** raw-tag complexity pre-pass + `html.parser` stack with implied end tags (50k tags, depth 200). **Windows names:** `_safe_filename` strips control/bidi-override/ZWSP (ZWJ/ZWNJ/LRM/RLM kept), reserved names incl. superscript digits, 120 per component + total path < 240; `_safe_import_name` handles drive/colon; scandir sweep. Rotate via pikepdf with `/Parent` cycle guard; `sanitize_pdf` rewrites when junk before `%PDF-` > 1024 bytes; page-level split export drops dead cross-part links. **a11y/layout:** single tab stop incl. collapsed ancestor, arrow keys not hijacked inside regions/dialogs, `<html lang>` maps vie→`de-AT-x-vie`; header/toolbar wrap, tooltips. **CI:** Windows pytest job exists (green), Dependabot config, `engines.node >=22.13.0`.

- **Open owner decisions (2026-11-28):** *Decided:* Y-1/Y-2 (images = A4, lossless), V-1 (root not persisted); manual-test patch + kit rebuild done 2026-11-28 (Windows PC). *Decided + implemented (2026-11-28, own branch step):* **German terminology** — tree entry = „Eintrag“ (never Knoten/Element), leaf PDF = „Beleg“, whole `.belegtool` = „Dokument“, „Komprimierung“ (never Kompression), „Aufteilen“ (never Splitten/Teilen); renamed keys in `en.js` + all language files + backend German strings + help; **PDF-Tool + native dialogs localised** (PDF-Tool: `pdftool/lang.js` `toolT`/`applyStaticText`, static markup via `data-i18n*`, same `beleg.lang` as the organizer; native host dialogs: `infra/dialog_text.py` (de source + en), language pushed by the page via `HostApi.set_language`, guarded against `en.js` by `tests/host/test_dialog_text.py`; other languages fall back to German until the batch pass; the WebView2-missing startup message is not localised); **Yiddish RTL** = text only (`html[data-text-dir="rtl"]` + `unicode-bidi: plaintext`, `dir="auto"` on row names/messages; `<html dir>` is never set → no layout mirroring); **PDF-Tool zoom + page navigation** (`pdftool/zoom.js` pure + tests; buttons, Ctrl+wheel about the pointer, Ctrl +/−/0, fit-width, PgUp/PgDn, jump box; PDFViewer scales canvas/text/form layers together, dirty model untouched; e2e `pdftool-zoom.spec.js`). *Decided + implemented (2026-11-28, later):* CP-6 → import/open of an empty-password-encrypted PDF shows a non-error `notice` (also for archive/mail members); CP-4 → `core/engine.is_text_only_pdf` (deduped, 4 MB/stream + 64 MB/doc decode caps) short-circuits `compress_options` for text-only PDFs, a failure is logged and never marks no-gain; R12-6 → `list_clients` cached 60 s per service/epoch; SK-1 → `release_all` frees the engine/api caches when the last session closes; AC-3 → first Save-As of an untitled document adopts the file stem (silent, undo-safe); DP-2 → CI pytest matrix Python 3.12/3.13/3.14 (actions are SHA-pinned); IO-4 → host handles the new `backup_failed` verdict; the package fix is [datev-dokab#1](https://github.com/tobiasheinrichfaska/datev-dokab/pull/1) — the pin bump to datev-dokab `v0.2.0` (2026-12-04) brings the package side. *Hardening 2026-11-28 (r20, hostile inputs):* `.belegtool` load caps the summed page-slice bytes (max(128 MiB, 4× file), ≤ 1 GiB) and the node count (50000) with a load warning (degraded/unbound open); image import refuses > 100 MP before decoding; wire commands type-check names (≤ 1000 chars) and `new_id` (str, unique, never the root id); a zip member > 100 MiB with ratio > 200 is not imported (since 2026-12-04 the guard of `belegtool-archives`, member-wise); the diag log writes basenames only. *Tester kit:* rebuilt on Windows by the owner (PR #13). The audit's manual-test patch [`docs/MT_VORSCHLAEGE_2026-11-29.md`](docs/MT_VORSCHLAEGE_2026-11-29.md) is NOT applied yet. *Still undecided/open:* FreeText appearance streams (PT-3); Windows ACL preservation on atomic replace. Windows PC run 2026-11-28: [`docs/windows-pc-testlauf-ergebnis-2026-11-28.md`](docs/windows-pc-testlauf-ergebnis-2026-11-28.md).

- **Content check before open/import — owner decision: ambiguous or damaged files are never
  opened silently.** [`core/sniff.py`](core/sniff.py) (pure, stdlib; pikepdf only for object
  streams) decides by content: pdf / belegtool / zip / mail / dangerous / empty / other.
  Executables and empty files are refused; PDF+ZIP polyglots, a missing PDF end and data before
  `%PDF-` are refused with an **offer to repair** (`CoreApi.repair` → unsaved copy in a temp
  view dir, the original is never written). A `.belegtool` (or any PDF with a structure) is
  repaired through the tolerant loader, so a truncated one stays rescuable as far as before; what
  is lost is shown as a load warning. The same check applies to `.dbeleg` and to PDFs inside
  archives/mails (`universal_importer/archives._check_pdf_member`: refused member „… – nicht
  importierbar (Grund)“, no repair offer there). Tests: `tests/storage/test_sniff.py`, `tests/storage/test_sniff_app.py`,
  `tests/storage/test_damaged_pdf.py`, `tests/storage/test_save_policy.py`,
  `webui/src/App.repair.test.jsx`. Accepted edges: BOM/blank lines before the header are
  tolerated; junk after `%%EOF` without PDF objects is tolerated; a cut that leaves an intact
  earlier `%%EOF` and no opened object behind it is not noticed; an Office file renamed to
  `.pdf` is treated as a ZIP archive; repair drops appended archives and invalidates signatures;
  only the last 8 refused files (600 MB) stay repairable; blank-space/Windows-specific checks
  of the dialog are manual (MT-05c).

- **Plain PDFs: overwrite only with consent (owner decision 2026-12-13).** A directly opened `.pdf`
  (no `/JSONStructure`, no DATEV checkout path) is replaced only after „Originaldatei überschreiben?"
  (once per session + file), with a `<file>.original.bak` / `.original-N.bak` written first
  (exclusive create; `<file>.lock.bak` is the file lock's). Failed backup = nothing written. The rule is
  [`core/save_policy.py`](core/save_policy.py); `CoreApi.save` / `save_pdf_bytes` / `save_pdf_as` /
  the DATEV local persist / `export` (every target, incl. split parts; native dialog in
  `HostApi.export_dialog`) all go through it, the UI only shows the dialog. Every (re)open in a window
  forgets consent and backup; `backed_up` counts only a backup really made (a file that cannot be
  proven absent blocks the write). The damaged original of a repaired copy is refused by save, „Speichern
  unter“ of the PDF-Tool and export. Not covered: a plain original opened only in ANOTHER window, and
  external changes between two saves of one session. The backups are never cleaned up.
- **Multi-page plain PDFs open as a new document (owner decision 2026-12-13).** More than one page,
  no `/JSONStructure`, no DATEV checkout path ([`core/open_policy.py`](core/open_policy.py)): the
  command line routes to the organizer and `CoreApi.open` leaves the path UNBOUND, marks the session
  unsaved and holds no file lock; Speichern asks for a name, and picking the original there goes
  through the consent + backup above. Accepted: closing it unchanged still asks to discard; PDF
  bookmarks do not become tree entries (the file is one entry); a signed PDF keeps its bytes until
  saved, the new file does not keep a valid signature; password-protected PDFs (page count unknown)
  and one-page PDFs behave as before (📂 Öffnen always used the organizer, also for one page). The
  PDF-Tool is still reachable per entry („Im PDF-Tool öffnen"), but writes into the entry, not the file.
- **„Open with" for `.pdf` only (owner decision 2026-12-13):** not the default program, no
  single-instance forwarding (each „Open with" starts a new process).

- **Open findings from 2026-10-10 (tester-kit build ran every sample through `CoreApi`; open unless marked FIXED):**
  - **Single-file `.pdf` import bypassed the content gate. — FIXED** by the content check
    [`core/sniff.py`](core/sniff.py), see *Content check before open/import* above.
  - **Password-protected PDF imports silently. — FIXED:** the plain-PDF import refuses it („Datei ist
    passwortgeschützt“, `formats/pdf_storage.py`); an empty-password file imports with a notice.
  - **Multi-page TIFF: only the first page is imported**, silently (`standard_image`).
  - **`.rtf` is imported as plain text** — the PDF shows raw RTF control words.
  - **Saving over an opened plain `.pdf` without asking — FIXED 2026-12-13**, see *Plain PDFs:
    overwrite only with consent* above.
  - **Store version lags the repo.** The listing is live (Store ID `9PL4D25N00XD`, last
    updated 2026-06-25 ⇒ the 3.9.5 package); no MSIX of 3.10–3.11.3 was submitted. A **3.11.4
    MSIX** was built 2026-11-04 (`packaging/out/BelegTool-3.11.4.0-x64.msix`, package-hygiene
    scan clean) and supersedes the unsubmitted 3.11.3 one (Tobias submits in Partner Center;
    update this entry once certified). Test cases that need newer features carry `**Ab Version:**`.
  - Compression/DPI defects: see *Planned changes — requested 2026-10-10* item 3.

- **Findings from 2026-10-18 — Outlook `.msg` import** (found while adding `.msg` support to the
  sibling box tool):
  - **A forwarded `.msg` loses all its attachments, silently. — FIXED 2026-11-04** (audit fix
    round): routing now checks the OLE/CFB signature (`D0 CF 11 E0 A1 B1 1A E1`) FIRST, so a
    `.msg` whose raw bytes contain `b"From:"`/`b"Content-Type:"` (attached mail, HTML body of an
    English reply) no longer lands in the EML parser. The former strict-xfail guard
    [`belegtool-archives`: `tests/test_msg_import.py`](https://github.com/tobiasheinrichfaska/belegtool-archives/blob/main/tests/test_msg_import.py) `test_a_forwarded_msg_keeps_its_attachments`
    went red on the fix and is now a normal passing test (marker dropped).
  - **Synthetic `.msg` files for tests:** [`belegtool-archives`: `tests/msg_fixture.py`](https://github.com/tobiasheinrichfaska/belegtool-archives/blob/main/tests/msg_fixture.py) writes real
    CFB/MSG files (stdlib only: subject, plain/HTML/compressed-RTF body, Unicode or ANSI strings + code page, attachments with long/8.3 names,
    content id, embedded messages, sent date) — so `.msg` paths are tested without real mail (Outlook is never touched).
  - **Licence — RESOLVED 2026-11-26:** `extract-msg` (GPLv3) and its dependency RTFDE (LGPLv3) are **gone** from `requirements.txt`, the
    package metadata, the code and the bundle (`belegtool.spec` excludes them; guard `tests/repo/test_no_gpl_msg_deps.py`: requirements, pyproject,
    AST import scan, spec). Replacement: the own reader `belegtool_archives/msg_reader.py` on **olefile 0.47 (BSD-2-Clause)** and
    **compressed-rtf 1.0.7 (MIT)** (licences verified on PyPI + in the wheels 2026-11-26; `docs/licence-audit.md`). Done test-first: the parity suite
    `belegtool-archives`-Repo `tests/test_msg_parity.py` (42 cases) was written and green against extract-msg 0.58.3 on the synthetic files, then the reader replaced it
    with the suite unchanged. **Deliberate deviations** (`test_msg_reader.py`): an embedded `.msg` attachment is recursed into a folder (extract-msg
    degraded it to „nicht importierbar"); an attachment without data / a by-reference attachment is marked and no longer fails the whole mail;
    unreadable strings/RTF degrade instead of raising; the other string type (…001E/…001F) is a fallback; HTML unwrapped from `\fromhtml1` RTF
    is a SIMPLIFIED de-encapsulation (`rtf_deencap.py`, no RTFDE) — equal on the simple synthetic cases, untested on real RTF-wrapped HTML.
    ⚠ **Not verified against real Outlook mails** (none available): Windows test run Phase 4 has the checklist (`docs/windows-pc-testlauf.md`).
  - **History (2026-10-18):** `extract-msg` pulled 16 packages and was GPLv3 — the commercial licence could not cover a build containing it; the
    options researched then (`olefile` own reader, `msg-parser` (2019), `convert-outlook-msg-file`, `msgconvert`) led to the olefile reader above.

> *Fixed 2026-06-29 (PDF-Tool renders scanned PDFs — was BLANK):* PDF.js **v6** keeps its image
> decoders + font/cmap data out of the main bundle — JBIG2 / JPEG2000 (the encodings DATEV scans use)
> decode via `wasm/jbig2.wasm` + `wasm/openjpeg.wasm`, and missing/CJK fonts need `cmaps` +
> `standard_fonts`. `pdftool/main.js` previously set only `workerSrc`, so a scanned PDF **parsed (page
> count correct) but every page rendered blank** (vector/text PDFs were fine — hence the e2e spike-form
> test passed and missed it). Fix: a Vite plugin ([`vite.config.js`](webui/vite.config.js) `pdfjsAssets`)
> copies `cmaps`/`standard_fonts`/`wasm`/`iccs` into `dist/pdfjs/` (and dev-serves them from
> node_modules), and `getDocument` is given `cMapUrl`/`cMapPacked`/`standardFontDataUrl`/`wasmUrl`/`iccUrl`
> (absolute, via `baseURI`, so the worker resolves them). Verified the wasm lands in the PyInstaller
> bundle (`_internal/webui/dist/pdfjs/wasm/`). ⚠️ **Live-verify with a real scanned DATEV checkout** —
> the e2e only covers a vector form.
>
> *Fixed 2026-06-29 (DATEV filing dialog):* (1) a **sole matching client now auto-selects** so „Ablegen"
> enables without a click — a one-option `<select size>` listbox doesn't fire `change` on click in
> WebView2 (pure `soleClientGuid`; the React dialog *derives* the effective selection rather than
> setState-in-effect, and also drops a pick that the search narrows out of view). (2) The dialog no
> longer **jumps** when a long client name appears — `.datev-file-dialog` CSS caps every control to the
> modal width (`min-width:0`, `box-sizing:border-box`).
>
> *Fixed 2026-06-18:* the keyboard-only context-menu bug (keyboard selection didn't arm the ▤ Menu /
> Shift+F10 key) — the primary row now takes DOM focus on selection ([`Tree.jsx`](webui/src/Tree.jsx)),
> and `onContextMenu` anchors at the row rect when the key supplies no pointer coords. Covered by
> `Tree.test.jsx` (focus moves to primary; input focus not stolen; coordless contextmenu still opens).

---

## Open / deferred items

### Planned changes — requested 2026-10-10 (recorded, NOT built)

Requested by Tobias while the tester kit was built. Each item changes a user-facing flow:
when it ships, update the named `manual_tests` cases and rebuild the kit in the same session.

1. **Decide "do not compress" — keep the original as a deliberate choice.** A document must be
   markable as *not to be compressed* even though smaller variants exist: the same act as
   „Lesbarkeit geprüft", but for the **original** data. Today that is impossible — with
   „unkomprimierte Fassung" selected the button is disabled (`applied` is true for an
   uncompressed node in [`PreviewControls.jsx`](webui/src/PreviewControls.jsx)), so the red
   "undecided" dot of a compressible document can never be cleared without compressing.
   The model already has `Node.no_compression` (excluded from `compression_undecided`, blocks
   `Compress`); decide whether to reuse it or add a separate "decided: original" flag —
   `no_compression` is also set by merge on a DPI conflict, and the decision must stay
   reversible (undoable, and re-openable to compress later). Tests: 03 MT-12, 06 MT-44/MT-47,
   08 MT-55.
2. **Rename the apply button: „Lesbarkeit geprüft" → „Nur diese Version behalten".** With
   item 1 it becomes one action for whichever version is shown (a compressed variant *or* the
   original). i18n: key change in `en.js` + every full-coverage language; the label is quoted
   16× in `manual_tests/*.md` and in the help texts of `help/content.js` (20 lines).
3. **DPI handling is defective — verified 2026-10-10** (repro with
   `Farbscan_Rechnung_3_Seiten.pdf` from the kit; options at 50–150 DPI = jpg + jpg_color
   (plus png at 50), 200/250 = jpg only, **300 = none**):
   - a. **[FIXED 2026-11-29, audit R2-C1 + R2N-2: the verdict is only set for dpi <= DEFAULT_COMPRESSION_DPI (also in `_bake_no_gain`), and a later evaluation at ANY dpi that finds a variant withdraws it silently (`CoreApi._clear_no_gain`); a verdict set at <=150 for a document that only compresses at a lower dpi is thus corrected only once that lower dpi is evaluated]** **A "nothing smaller" result at ONE dpi marks the document no-gain for ALL.**
     `CoreApi.compress_options` calls `_mark_no_gain` whenever the evaluated DPI yields no
     option. Evaluating 300 sets `compression_no_gain=True` (persisted) although 50–250 offer
     variants; a later evaluation at 150 returns options but the flag stays, the red dot stays
     cleared, and auto-evaluation skips the node. Fix: derive the verdict only from the
     reference DPI (or the lowest), or keep it per DPI, and clear it when any DPI finds a variant.
   - b. **[FIXED 2026-11-29, audit R2-C2: `_compress` raises a CommandError; the dropdown falls back to a listed version since 2026-12-25]** **Applying a method that is not offered at the current DPI is a silent no-op.**
     `_compress` returns the document unchanged when `engine.compress` yields `None` → `ok: true`,
     no undo step, no message. In the UI the slider reloads the list, the selected method can
     drop out of it, the `<select>` then *shows* „unkomprimierte Fassung" while its state still
     holds the old method, and the apply button stays clickable. Fix: on reload fall back to
     the best/original and say so; make `_compress` raise a `CommandError`.
   - c. **[FIXED 2026-12-25, audit 53: keyboard too, and the list follows the slider in every state]** **The slider only takes effect on mouse-up/touch-end.** Keyboard changes move the
     number but neither reload the list nor the preview; with „unkomprimierte Fassung" selected
     the slider does nothing, so the list keeps the previous DPI's sizes. The apply button then
     uses the slider value even if that DPI was never previewed.
   - d. **The DPI is not remembered per document** (the method is, via `methodMemory`); after
     re-selecting an uncommitted node the slider is back at 150 next to the remembered method.
   - e. **[FIXED in belegtool-compress v0.2.0: the width clamp `max_width_pt` is off by default, only oversized pages shrink; the landscape manual case is still missing]** **Compression shrinks landscape/rotated pages physically.** `CompressionConfig.max_width_pt
     = 595` scales every page wider than 595 pt: A4 landscape 842×595 pt → **595×420 pt**, image
     1228 px wide instead of 1754 (effective ~106 DPI at "150"). A portrait scan rotated with ↻
     and then compressed shrinks the same way. Fix: cap relative to the page (long edge /
     oversized MediaBoxes only) and keep the physical page size.
   - f. The upper slider range rarely helps (re-rendering above the source resolution cannot
     shrink) and an empty list is shown without explanation — add a hint instead.
   Tests: 03 MT-11, 05 MT-33, 06 MT-43; add a case for landscape pages once (e) is fixed.
4. **Auto-status on import.** As soon as **any** node of the document carries a status
   (Erfassungskennzeichen), newly imported documents get **„Zu erfassen"** automatically;
   in a document without any status, imports stay status-less (today's behaviour). Clarify
   when building: does it cover every import path (dialog, drop, archive/e-mail members) and
   what happens to statuses carried by an imported `.belegtool`. Tests: 08 MT-50 (new nodes
   have no status — becomes conditional), 01 MT-01b.
5. **Exporting a single document: no table of contents by default.** When exactly one
   **document** (leaf) is exported, „Inhaltsverzeichnis" and „PDF-Lesezeichen" (and the tag
   index) start **unchecked**; the user can still tick them. Tests: 04 MT-14 step 5,
   05 MT-36, 08 MT-58.
6. **Default file name of an export = the exported node, with its path.** Rule as stated:
   when **one node** is exported (no sibling selected at the top level of the selection — also
   for a single leaf), the suggested name is the node name, prefixed by its ancestors from the
   root down, joined with underscores: `<root>_<folder>_…_<node>.pdf` (e.g.
   `Beispielmappe_02 Bank_Darlehen_Tilgungsplan.pdf`). Whole-document export keeps the
   document name. To settle when building: whether a node directly under the root is
   `<root>_<node>` or just `<node>`; strip a trailing `.pdf` from node names before appending
   the extension; run the result through `CoreApi._safe_filename`. Today the suggestion is
   always the document name (`host.export_dialog`). Tests: 04 MT-14, 08 MT-58.
7. **Copy nodes within a document** (not only move) — e.g. **Strg + drag**, Explorer-style.
   Today a drag always moves ([`Tree.jsx`](webui/src/Tree.jsx) sets `effectAllowed = 'move'`;
   there is no copy command). Strg+click stays multi-select; the drag ghost must show the copy
   intent; the copy is a deep copy with **new node ids** (variants are keyed by id). The
   stale "deep copy" claims in README/FEATURES_REQUIRED/CLAUDE.md were removed 2026-11-04. Related, still
   deferred: cross-window copy (item 5 of the 2026-06-08 list below). Tests: 02 MT-09/MT-09b.
8. **The "external template/source" refusal must be bypassable** *(requested 2026-10-11 after a
   real document was refused: „…docx: Dokument verweist auf eine externe Vorlage/Quelle und wird
   aus Sicherheitsgründen nicht importiert")*. Today `office_via_com` refuses **every** OOXML
   file for which `converters.scan_ooxml_external_targets` finds a non-hyperlink
   `TargetMode="External"` relationship to an http(s)/ftp/`file:`/UNC target — with no override.
   That also hits ordinary documents: Word stores the **attached template** of a document
   created from a template on a local or network path exactly this way
   (`word/_rels/settings.xml.rels` → `attachedTemplate` → `file:///…` or `\\server\…`), so a
   harmless report cannot be imported at all. The guard itself stays justified (Word resolves a
   UNC/HTTP template on open → NTLM-hash leak / SSRF before the COM guards apply). Options, in
   order of preference:
   - a. **Neutralise instead of refuse:** convert a temp copy with the offending relationship
     removed (for `attachedTemplate` also the `<w:attachedTemplate>` element in `settings.xml`;
     Word falls back to Normal.dotm, the document keeps its own styles). No network access, no
     prompt. For linked *content* (linked images/OLE) the linked part is then missing → say so
     in a notice.
   - b. **Explicit override:** offer „Trotzdem importieren" per file, showing the target; keep
     the hard refusal (or a much stronger warning) for http/UNC targets, where the risk is real.
   - c. In either case **name the target in the message** (today it is only written to the log),
     so the user can see what the document points at.
   Workaround until then: open the file in Word and save it as PDF, then import the PDF.
   Tests when built: 01 MT-05 (its note says such files are refused), 01 MT-03c; add a sample
   `.docx` with an attached-template relationship to `scripts/testkit/samples.py`.
   **Also the chosen way to duplicate a folder with its sub-structure** (decided 2026-10-10 for
   the ESt filing structure: a second rental property = a copy of the „Objekt" folder, empty
   sub-folders included) — so copying a folder that holds no pages must work.
8. **„Neu aus Vorlage" (document templates) — deferred 2026-10-10.** A folder-only `.belegtool`
   already saves and opens (probed through `PDFStorage` and `CoreApi.open`, not in the UI), so
   a template file is possible today; what is missing is opening it as a NEW unsaved document,
   so that „Speichern" cannot overwrite the template. Not planned yet.

### Next version — planned features (2026-06-08)
Captured from a planning pass. **Still open: 5 (cross-window drag), 6 (text editor page), 11 (error codes)**; the others are done.
Original note: items 2–6 are real UI features (→ a MINOR
bump, **v3.10.0**), distinct from the already-staged **v3.9.4** work (committed-node
split/rotate/merge fixes, Elvish languages, Office unit tests, dep bumps, the Python-3.13
build, the MotW/UPX hardening — all on `master`, validated; **3.13 build + smoke-launch
passed 2026-06-08**). Suggested sequencing: **ship v3.9.4 first** (ready), then build these
as **v3.10.0**.

1. **Golden Office conversion test — DONE:** [`tests/importer/test_office_golden.py`](tests/importer/test_office_golden.py) (runs by default,
   auto-skips without Office; structural asserts; fixtures from `tests/make_office_fixtures.py`).
2. **Icon-only toolbar — DONE** (`.tb-btn`; tests query buttons by role+name).
3. **„Speichern" split-button — DONE** ([`SaveSplitButton.jsx`](webui/src/SaveSplitButton.jsx)).
4. **Rotate buttons ↺ before ↻ — DONE.**
5. **Cross-window drag-and-drop (copy by default).** Drag a node out of one BelegTool window
   into **another** → **copy** by default (source keeps its node). Distinct from the Outlook
   drag-in (still won't-do; OLE virtual files).
   Both windows share **one in-process `CoreApi`**, so the **data** transfer is trivial
   in-engine; the only hard part is the cross-window **gesture**.
   A web drag can't cross two separate WebView2 windows (window B gets no events from A's drag),
   so we avoid a cross-window drag entirely.
   All three candidate designs keep the drag **intra-window** (so the WebView2 cross-window limit
   never applies); shared/source contents come from the shared `CoreApi`.
   **Decision (2026-06-09): build (A) in v3.10.0; (B) and (C) are logged for later versions.**
   **Revised (2026-06-27): (A) is CUT from v3.10.0 — not built; the in-app DATEV integration was
   prioritised for v3.10.0 instead. (A)/(B)/(C) are all deferred to a later version.**
   - **(A) „Austausch-Pad" (interchange tray) — deferred (was: NOW).** A small shared tray in every window. Drag a
     node *onto the pad* (same-window drag) → `CoreApi` stages the subtree; the pad shows in every
     window (shared `CoreApi`); drag the item *from the pad onto a tree* (same-window drag) → copy
     inserted (`materialize_subset` → insert). Simple; **copy-only**; doubles as a within-window
     clipboard. Needs a focus/poll refresh of the pad (no cross-window event bus).
   - **(B) Second tree-pane (dual-pane) — later.** A second tree view in the same window loading
     another open document; drag between panes → move or copy. Richer "merge two documents" UX;
     costs cross-document `CopyAcross`/`MoveAcross` + source-window refresh on move.
   - **(C) „Super-Tree" view — later.** A toggle that morphs the current window into a synthetic
     tree whose first-order folder-nodes are **all open documents**, each document's tree as its
     children (toggle back to the normal single-doc view). **MVP: only the current document is
     editable; the others are read-only sources** — drag a foreign node into the current doc →
     copy. *Feasibility (checked):* builds naturally on the existing **virtual-view machinery**
     (the filtered/group views are already read-only synthetic trees with an edit-lock). Needs:
     assemble the super-tree from all open sessions; **namespaced node ids** (which doc a node
     belongs to); the cross-doc copy op (shared with B); and the read-only gate on foreign
     subtrees. Cleanest UX (one unified tree of everything open) and most ambitious; a later step
     could allow full cross-doc move/edit (with multi-document save semantics).
   A true OS-drag drop directly between windows remains an optional native upgrade in any case.
6. **Insert + edit a page (text editor) — via node attributes, NOT a new node kind.** Add two
   persisted fields to the node / PDFNode (round-trip in `.belegtool`):
   - **`editor_based`** (bool) — this node was built from text and can be switched back to editing;
   - **`editor_text`** (str) — its source text.
   "Insert blank page" = a node with `editor_based=True`, `editor_text=""`. The UI shows an editor
   pane **only when `editor_based`**; on commit, **rebuild the PDF page(s) from `editor_text`**
   (text→PDF, e.g. reportlab) and replace the node's bytes.
   ⚠ **The page count can change on rebuild** (more text → more pages): recompute `pdf_length`
   and propagate it — TOC page numbers, folder aggregate counts, the windowed render-cache
   version token, and export offsets all depend on it. **Decided (2026-06-08):** **compress is
   disabled** on an editor node (the text is the source of truth, the rendered PDF is tiny);
   **rotate/split/merge drop editor mode** — the result becomes a plain rebuilt PDF
   (`editor_based=False`), avoiding "rebuild un-rotates the page" surprises. Plain-text first;
   rich text later if wanted.
7. **Multi-select tagging — DONE:** `TagMany(node_ids, tag, add)`, one undo step; partial tags shown hollow.
8. **„Neuer Ordner" at the selection with naming dialog — DONE** (`newFolderTarget` in [`lib/tree.js`](webui/src/lib/tree.js)).
9. **Zoom keeps the document position — DONE** ([`lib/zoomAnchor.js`](webui/src/lib/zoomAnchor.js); visual check MT-10).
10. **Accessible menu — DONE:** shared [`hooks/useMenu.js`](webui/src/hooks/useMenu.js).
11. **Error-code contract (architectural, optional).** *(Deferred audit High — the pragmatic
    `lib/messages.js` reverse-template localizer already covers it functionally.)* Optionally
    replace backend German error strings with stable **`{ code, params }`** so the UI owns all
    wording (kills the reverse-template matching). If not done, **new error paths from #1/#5/#6
    must follow the established convention**: raise the static German text as an `en.js` key (+
    full-coverage langs, bump the key-lock), and add a `messages.js` template for any dynamic parts.
12. **Nested archive and mail extraction, archive subfolders as folder nodes — DONE** (bounds see Known Limitations;
    code and tests in `belegtool-archives`).
13. **Configurable export split — DONE:** `split_pages` / `split_level` (`top` / `folder` / `page`), grouping engine in
    [`toc_export.py`](formats/toc_export.py); `tests/export/test_export_split.py`.

### Build hygiene — embed the version resource in BelegTool.exe (noted 2026-06-25)

The PyInstaller onedir **`BelegTool.exe` carries no Windows version resource** — Properties →
Details shows blank ProductVersion/FileVersion, and fleet recon / `Get-Item …VersionInfo`
reads nothing; the version is only tracked via `version_info.py` and the machine-wide
installer's Programs & Features entry. **Future builds should embed it:** generate a
PyInstaller `version_info.txt` (`VSVersionInfo`) from `version_info.VERSION` and reference it
in `belegtool.spec` via `EXE(…, version='version_info.txt')`, so the exe self-reports its
version (helps support, fleet inventory, and RDS deploys that key on the file version).
Surfaced 2026-06-25 verifying the RDS install (read v3.9.4 from P&F, but the exe reported no
embedded version). Low effort; do it on the next build bump.

### Planned work — sequenced (decided 2026-06-07)
**Order: (1) update-checker, then (2) file lock.** Both deferred for now; recorded so the design survives the gap.

1. **Update-checker ("Update available") — deferred, design fixed.** Inform the user when a
   newer release exists; do **not** auto-install.
   - **Privacy rule (hard): never check for updates without asking.** No silent phone-home.
   - **First approach: the user must *request* a check** — a manual "Nach Updates suchen"
     button/menu item. An automatic startup check, if ever added, is **opt-in only** behind a
     first-run consent toggle (DSGVO: the check discloses IP/usage to the update host).
   - Mechanism: `GET …/releases/latest` (GitHub API) → compare `tag_name` vs
     `version_info.VERSION` (semver); newer → show a badge linking to the release page
     (browser download + manual unzip-replace, matching today's install flow).
   - Architecture (logic/UI split): pure `services/updates.py` (`is_newer`, `parse_release`,
     UI-free, unit-tested with canned JSON) + an injectable fetch port in `infra` (stdlib
     `urllib`, offline fails silently) + `HostApi.check_for_update()` + a React badge/button.
   - Later: move the source to a self-hosted `latest.json` on the GitHub Pages homepage
     (no rate limit; phased rollout; `mandatory`/yanked flags). Production auto-download/
     install (WinSparkle/Inno/MSIX) is **gated on code signing** — not before.

2. **Exclusive file lock (single-writer) — SHIPPED in v3.9.0 (off by default).** See the
   **File lock** section below. (Built ahead of the updater after all.) Still deferred within
   it: a graphical on/off setting (currently env-gated), the Office-style autosave/recover
   sidecar, and the read-only fallback.

- **Accepted audit-info residuals (2026-06-12, deliberately not fixed):**
  `save()` reads `_locks`/`_paths` outside the lock (unreachable via the modal UI);
  the **DATEV write-back parallel local save** (`datev_save_back`) snapshots `edited` before the
  network round-trip but the in-sync local `.belegtool` save re-reads the *current* session
  document afterwards — a concurrent same-session edit between the two would diverge DATEV (old
  bytes) from the local file (new bytes); unreachable because the write-back runs under the
  modal busy-state that disables edits (single-window UI), annotated at the call site;
  `_safe_change_dt`/reopened-baseline use an extra `get_document` round-trip whose failure is
  fail-safe (the next write-back re-establishes the baseline from the server);
  `SetPeriod` does no value validation; `office_via_com`'s
  CoInitialize/CoUninitialize balance on js threads is best-effort;
  `_friendly_import_error`'s raw-text fallback tail stays untranslated (known);
  the OOXML `.rels` pre-scan does not cover legacy OLE `.doc/.xls/.ppt` (no ZIP —
  COM guards only; fail-open is deliberate there);
  `_last_seed` is written unlocked (atomic tuple swap, annotated in code);
  a `_count_for` insert racing `close_session` can re-add a just-pruned `_pcount`
  key (one int); `render_compressed_window`/`page_count` don't touch the view dir
  (any visible page goes through `render_window`); `CoreApi.render` is kept for the
  named-pipe IPC server and `CoreApi.render_compressed` for tests (both annotated;
  their dead JS-bridge wrappers in `host.py` were removed 2026-06-12).
- **Manual tests 01–04 rewritten against the React UI (2026-06-15)** — the legacy
  Tk menu/toolbar wording was removed; 01–08 now all describe the React/pywebview UI.
- **`PDFNode` is now a pure `.belegtool` I/O carrier — DONE.** The dead preview/
  operation machinery was removed: `pdf_node.py` no longer carries `preview_lazy`/
  `preview_folder`/`update_preview`/`_create_previews`/`compress*`/`select_compression_method`/
  `rotate`/`split`/`merge`/`from_pdf`/`commit_changes`/`reset_compression`/`move` or the
  `_*_preview_pages` + background-compress threads; `preview_page.py` is deleted and the
  `generate_previews` flag is gone from `PDFStorage` (load is always bytes-only). What
  remains is the carrier surface (constructor, `set_original_and_current_data`, `to_dict`,
  `from_recursive_array`, the data properties, `_concat_children_data`, `is_valid`;
  `copy` removed 2026-11-04 with its only caller `export_selection`, I-2).
  The redundant PDFNode-op unit tests were dropped (the operations live in and are tested
  through `core/engine`/`core/commands` — `test_split_merge`, `test_engine_commands`, …);
  [`test_belegtool_roundtrip`](tests/storage/test_belegtool_roundtrip.py) guards the carrier.
- **Headless import is bytes-only end to end** — plain-PDF *and* archive/email
  paths store bytes only (the carrier never renders); page count uses pikepdf (`len(pdf.pages)`);
  the `/JSONStructure` metadata
  parse is gated on a cheap `b"/JSONStructure" in data` byte check (the marker
  survives pikepdf's compress+linearize, so `.belegtool`/structured-PDF imports are
  still honored — locked by `test_structured_pdf_import_honors_json`). Warm import is
  ~1 ms; the remaining cold-open cost is Windows Defender scanning the file, outside
  our control.
- **Windowed render cache — wired into the UI; background filler active (thread-pooled).**
  Done: pure `predict_window`/`next_fill_target` ([`core/render_policy.py`](core/render_policy.py)),
  `RenderService`/`RenderCache` ([`services/render_service.py`](services/render_service.py)),
  `CoreApi.render_window`/`page_count`/`page_dims` (+ HostApi + `core.js`), and the
  virtualized [`Preview.jsx`](webui/src/Preview.jsx) (IntersectionObserver +
  aspect-ratio placeholders + ±5 prefetch + per-node scroll memory). **Every leaf
  preview uses it — both the plain stored bytes and the compression working-preview**
  (`render_compressed_window` renders the variant through the same cache, keyed by the
  variant's `crc32`, so the service stays compression-agnostic). Only folders use the
  all-pages path. On each request the service **seeds** the surrounding window in the
  background (`RenderService.seed` → parallel `fill_until_idle`) on a capped,
  below-normal-priority pool that yields to foreground (generation token) and to a busy
  box (real `SystemCpuSampler`, terminal-server fair). ⚠ **Needs on-screen QA** (MT-39).
  ⚠ **Multicore caveat:** every pdfium call is serialized by one process-wide lock (and it was GIL-limited ~1.2× under PyMuPDF), so this
  overlaps prefetch with idle rather than saturating cores; **true multicore would need a
  process pool** (~2.4× measured, warm+chunked) plus `multiprocessing.freeze_support()` in
  `host.py` and testing inside the packaged exe — deliberately deferred (2026-06-03).
- **Compression speed for large nodes — partially addressed.** The rasterize loop in
  `compress_pdf_bytes._render_pdf_as_images` runs across the below-normal pool only for
  large docs (`_PARALLEL_MIN_PAGES`, default **50**; smaller render inline). Same GIL
  caveat (~1.2× via threads), so the floor is high on purpose — the pool overhead isn't
  worth it below that. The **bigger**
  remaining win is *work-avoidance*: the compression dropdown (`compress_options` →
  `compress_all_methods`) still renders **all pages × every image method** just to size
  them — a sample-based estimate + persisting committed variants (Phase 4) would cut the
  felt wait far more than threads do. Deferred per user decision (2026-06-03).
- **Zammad integration** — deferred, not started yet

### Probably won't be done (accepted limitations)
- **Automatic DATEV check-in on close** — *not feasible* and won't be pursued. With the file
  lock, DATEV now *detects* the file changed, but it does not auto re-import (check in) when
  the document closes. Acrobat is single-instance, so DATEV keys on a **document-level** signal
  (file-handle release and/or Acrobat's legacy **DDE** server) that a generic editor can't
  reliably reproduce; `.belegtool` is also not a DATEV-configured editable type. Workaround:
  check the document back in **manually** in DATEV after editing. Re-import via the
  **DATEVconnect DMS API** would be a separate, heavyweight integration (not planned).
- **macOS / Linux** — Windows-only (PyInstaller `win64`; Edge WebView2 GUI; hard `pywin32`/
  `pythonnet` deps; COM Office import). The PDF core is cross-platform, so a port is feasible
  but not maintainer-planned — opened up as a **community contribution** via the draft RFC
  [`docs/cross-platform-port.md`](docs/cross-platform-port.md) (linked from `CONTRIBUTING.md`).
- **Direct drag-and-drop from Outlook** — dragging a mail/attachment straight out of Outlook
  into the window does **not** work and likely won't. Outlook hands items over as OLE
  *virtual files* (`CF_FILEGROUPDESCRIPTOR` + `CF_FILECONTENTS`); the WebView2/HTML drop layer
  only sees real files (`dataTransfer.files` is empty for Outlook drags), so
  [`useOsFileDrop`](webui/src/hooks/useOsFileDrop.js) ignores them. Supported instead:
  **Import (📥) a `.msg`/`.eml`**, or drag the Outlook item to a folder/desktop first (which
  creates a `.msg`) and drag/import that. True support would need a native Win32 `IDropTarget`
  reading the OLE formats and feeding `import_bytes` — Windows-only, fiddly to bolt onto the
  WebView2-hosted window; not planned.

---

## UI conventions
- React + Vite SPA in `webui/`; rendered inside the pywebview host
- Toolbar: open/import/save/export/new-window/undo/redo ([`App.jsx`](webui/src/App.jsx))
- Tree + drag-and-drop in [`Tree.jsx`](webui/src/Tree.jsx); right-click ops in [`ContextMenu.jsx`](webui/src/ContextMenu.jsx)
- Compression controls (method dropdown incl. `jpg_color`, DPI, apply/reset) in [`PreviewControls.jsx`](webui/src/PreviewControls.jsx)

### Internationalization (i18n)

Source-string i18n in [`webui/src/i18n/`](webui/src/i18n/): German is the source (the literal
`t('…')` key), [`en.js`](webui/src/i18n/en.js) is the **canonical full key set** (**641 keys** —
the v3.9 base of 163 strings plus the DATEV v3.10/v3.11 additions: mode toggle, no-connection guard,
filing dialog, Bezeichnung, checked-out-self notice, the 12 load/export integrity warnings, the 2
AGPL §13 licence/source-offer strings of the Help modal, and the audit r4–r8 / PR #12 backend-message, PDF-Tool and native-dialog strings (union after the 2026-11-29 merge), and the redaction audit strings of 2026-12-21…24 (copy keeps the original, the discard question, `content_changed`, `draft_gone`, the two PR #81 bridge refusals, „Schwärzen läuft – bitte warten.“, the two overwrite questions without a backup, the redaction answer after a document change, the bar limit) and the questions about entries a tag view hides and about bars drawn but not applied when saving / exporting / filing, the refusal to send an incomplete document to DATEV, the two audit-42 strings (repair of a cut-off PDF, export over the open document) and the three notes about text an import could not show and the three about damaged PDFs in an import and the question about PDF-Tool edits before another file is opened and the reasons why a file could not be written, one of them another window, and the notice that a file is open in two windows and the reason of a DATEV export that filed nothing and the notice about pictures of an HTML page that are files of their own and the one about a dropped folder (2026-12-25) and the 35 refusals of the redaction and a failed restore (2027-01-01); the exact count is asserted by `i18n.test.js`
(`Object.keys(en).length === 641`), which also asserts every full-coverage language's
key set == `en`'s), every other
language maps German→target and **falls back to the German source** for any missing key.
`translate()`/`resolveInitialLang()` in [`index.js`](webui/src/i18n/index.js); the picker
renders `LANGUAGE_NAMES`.

- **Batch-translate policy (2026-06-26):** to keep UI feature work from being blocked on ~18
  language files per string, **new UI strings ship in de (source) + en only**; the other
  full-coverage languages are translated **later, in one batch**. The mechanism is a
  **`PENDING_TRANSLATIONS`** set in [`i18n.test.js`](webui/src/i18n/i18n.test.js): a key listed
  there must exist in `en.js` (still enforced — never ship an untranslated `t()`), but is
  **exempt from the full-coverage assertion** until translated. Workflow: (1) add the German
  `t()` literal, (2) add the `en.js` entry **and bump the en key-count**, (3) add the key to
  `PENDING_TRANSLATIONS`. The batch pass translates them into every language and **empties the
  pending set**. Until a key falls back to German in the untranslated languages, which is
  acceptable in the interim.

- **Localized errors (2026-06-08):** core `CommandError` messages are raised in **German**
  (the source language) and surfaced via `t(error)` in [`App.jsx`](webui/src/App.jsx), so they
  localize like any other string. The 13 user-facing command errors are translated in all
  full-coverage languages; internal/developer errors (`unknown session`, `node not found: …`,
  invalid direction/status, …) deliberately stay English diagnostics.
- **Localized host-level errors (2026-06-10):** `CoreApi`'s static error/warning strings
  (lock "in use", "nichts zu exportieren/angezeigt/importiert", …) and `host.py`'s
  "Fenster nicht gefunden" are en.js keys too;
  messages with **dynamic parts** (`_friendly_import_error` per-file errors, "ungültige
  Daten: …", the export skip warning, App's "Teilweise importiert — …" composite) are
  reverse-matched against German templates in
  [`webui/src/lib/messages.js`](webui/src/lib/messages.js) (`localizeMessage`) so the static
  wording translates while filenames/exception text survive. `messages.test.js` locks the
  templates against `core/api.py`/`App.jsx` — changing those backend strings requires
  updating the templates + all full-coverage language files.

- **Regional English (2026-06-07):** the generic `en` code was split into **`en-US`
  ("English (US)")** and **`en-GB` ("English (UK)")**, each a thin spelling-override of the
  `en` base ([`en-US.js`](webui/src/i18n/en-US.js) overrides favorite/favourite trio only —
  the `en` base already uses `color`/`grayscale`; [`en-GB.js`](webui/src/i18n/en-GB.js)
  overrides favourite/colour/greyscale). `resolveInitialLang`
  maps a legacy/generic `en` (stored or `navigator.language`) → `en-US`, and matches an exact
  browser locale (`en-GB`) before the 2-letter fallback. **`en.js` stays as the base/coverage
  reference — don't register it as a selectable language.**
- **Completeness (2026-06-08):** **19 languages are 100% (all pre-2026-11-04 keys, incl. error messages; the 12 QS load/export-integrity keys and the other `PENDING_TRANSLATIONS` entries of `i18n.test.js` are de+en pending batch)** — de (source),
  en-US, en-GB, fr, es, ca, ru, uk, hr, ko (professional), la (scholarly Latin), mnn (Minionese
  joke), the German dialects bar/nds/vie, and the Celtic + Yiddish best-effort cy/ga/gd/yi
  (**native review still welcome** — see each file's header). Intentional **partials** (only
  terms with a real attested word; the rest falls back to German rather than inventing nonsense):
  **tlh** (Klingon) and the Elvish **qya** (Quenya) / **sjn** (Sindarin). For the Store listing,
  advertise **de + en-US/en-GB** (verifiable as native-professional) — the rest ship as a
  best-effort bonus that falls back gracefully.
- The **Help modal** content ([`help/content.js`](webui/src/help/content.js)) is separate from
  UI strings: DE + EN authored (🇩🇪/🇬🇧 flag toggle), others best-effort, unknown → EN fallback
  (`helpFor()`), so `en-US`/`en-GB` UIs correctly show the English help.

---

## Beta-tester feedback infrastructure

GitHub issue forms + docs onboard beta testers and route feedback. **Treat this as
part of *definition of done*:** when any of the baked-in facts below change, update
the matching files in the **same session** — stale tester docs cause noise (people
report known gaps, give the wrong version, etc.).

| File | What it is |
|---|---|
| [`.github/ISSUE_TEMPLATE/bug_report.yml`](.github/ISSUE_TEMPLATE/bug_report.yml) | Bug form: version, install method, Windows ver, Office y/n + apps, workflow/manual-test, repro, expected/actual, evidence, **required "not a known gap" checkbox** |
| [`.github/ISSUE_TEMPLATE/feature_request.yml`](.github/ISSUE_TEMPLATE/feature_request.yml) | Problem → solution → workflow → alternatives |
| [`.github/ISSUE_TEMPLATE/beta_feedback.yml`](.github/ISSUE_TEMPLATE/beta_feedback.yml) | Soft UX form: impressions, confusion, would-you-use (yes/maybe/no), one change |
| [`.github/ISSUE_TEMPLATE/config.yml`](.github/ISSUE_TEMPLATE/config.yml) | Disables blank issues; routes questions to Discussions + links `BETA_TESTING.md` |
| [`BETA_TESTING.md`](BETA_TESTING.md) | One-page tester onboarding (get/run both paths, test path, known gaps, feedback routing) |
| [`CONTRIBUTING.md`](CONTRIBUTING.md) | Build/run from source, fixtures, manual-test pointer, how to file each feedback type |

**Facts baked into these files — keep them in sync with the source of truth:**
- **Version `3.11.4`** (bug form default + BETA_TESTING heading) → keep in sync with `version_info.py`.
- **Windows 10/11 only**; **Office-via-COM** caveat for Word/Excel/PPT import.
- **One known gap that must NOT be reported as a bug** (the bug form's required
  checkbox enforces this): compression irreversible after save ("bereits komprimiert
  (keine Quelle)"). The former auto-split gap was removed when #13 (configurable
  export split) shipped on the v3.10 branch. **If this gap is fixed, remove it from
  the checkbox, BETA_TESTING.md §4, and CONTRIBUTING.md** — otherwise testers are
  told a working feature is broken.
- **Manual tests `00`–`11` are German and describe the current UI** (rewritten 2026-10-10
  against the source; UI labels checked against `en.js` and the components). Testers get the
  generated kit `manual_tests/testpakete/` (one PDF + sample files per case) — BETA_TESTING.md
  §2/§3 point there.
- **Three install paths**: Microsoft Store (live since 2026-06-08, Store ID `9PL4D25N00XD`,
  guide `docs/Installation_Microsoft_Store.pdf` — **may lag the repo version**), prebuilt
  onedir zip from GitHub Releases, and from source (Python 3.13 + Node, `pip install -r
  requirements.txt`, `cd webui && npm install && npm run build`, `python host.py`).
- **Fixtures in `tests/data/input/`** (regen `python tests/make_fixtures.py`).
- The `config.yml` and template links hardcode the repo URL
  `tobiasheinrichfaska/DigitalerUnterlagenOrdner` and the `master` branch.

⚠️ **Manual GitHub steps (not in the repo):** Discussions must be enabled in repo
**Settings → Features**, and a Release published (or the build folder zipped) for
the prebuilt download path to work.
