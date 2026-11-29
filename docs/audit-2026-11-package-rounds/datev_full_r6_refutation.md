# datev-dokab round 6 - refutation pass

Method: every repro re-run against $SCRATCH/dd_r6 (py3.13 + 3.12/3.14 spot checks), host call chain read in core/api.py,
fix prototyped where cheap (r6x/fixcopy: R6-1 fix -> 550 passed, t1/t2 now DatevError / maybe_written).
Result: NOTHING refuted. One severity downgrade (R6-1 medium -> low), two "host already guards" (hardening only).

## Verdicts

| id | verdict | honest severity | note |
|---|---|---|---|
| R6-1 RecursionError in `_error_from_body` | CONFIRMED | low (was medium) | see below |
| R6-2 orphan upload on bad ids | CONFIRMED | low | host UI sends `Number(x)` (NaN->null) so practically unreachable; README sentence is wrong as written |
| R6-3 Location dropped when body unparseable | CONFIRMED | low | safe direction; DATEV answers 201 with EMPTY body (live-proven), not garbage |
| R6-4 non-atomic backup | CONFIRMED | low | see below |
| R6-5 trailers eat Location | CONFIRMED (curl 8.5) | very low | safe direction; DATEV sends no trailers |
| R6-6 `-X HEAD` | CONFIRMED (rc 18, 4 s) | very low | no endpoint uses HEAD; `-I` works but dumps headers into `-o` file (body must be forced to b"") |
| R6-7 mkstemp->tracking window | CONFIRMED (KeyboardInterrupt only) | very low | pywebview worker threads never get KeyboardInterrupt; fix is 2 lines anyway |
| R6-8a `DatevConfig.__repr__` shows password | CONFIRMED | low (security hygiene) | nothing in lib/host logs the config today (grep: only probe_gui builds one) |
| R6-8b `parse_write_out` superscripts | CONFIRMED | trivial | unreachable (ascii decode) |
| R6-8c `resolve_client_guid` AttributeError | CONFIRMED but host-wrapped | hardening | `_datev_resolve_guid` has `except Exception` -> `{"ok":False,"error"}`; no crash |
| R6-8d `build_url` `..` | CONFIRMED | low | host gates via `valid_provenance`; only probe `delete_document("..")` by an operator typing it |
| R6-8e writeback empty bytes | CONFIRMED but host-guarded | hardening | core/api.py:2027 `if not edited` aborts first |
| R6-8f `--`/-q on curl | ACCEPTED-RISK | - | URL validated by `validate_base_url`; curlrc = same-user threat model |
| R6-9 test hygiene | CONFIRMED, tests only | low | all ResourceWarnings are TEST code (unclosed `open().read()`, test servers `shutdown()` without `server_close()`); lib verified leak-free (rw.py: urllib 200/500/404 under `-X dev` + ResourceWarning=error, clean). posix_only Windows tests: ACCEPTED-RISK (cannot be exercised on Linux; Windows CI job runs them as skipped -> add a Windows-only assert) |
| R6-9 CI | CONFIRMED | low | no `permissions:` -> repo-default token (may be read/write on push); SHA pinning = ACCEPTED-RISK (tags v6, first-party actions) |
| R6-10 docs | CONFIRMED | doc | README l.48-49 contradicts l.35/41 (only `dms_base_url()` falls back); CONTRIBUTING l.3/5 stale (extraction done) |

### R6-1 detail (RecursionError)
- Only gap: `client.py:58-62` `_error_from_body` catches `(ValueError, TypeError)`. All other `json.loads` already catch RecursionError
  (client 108/131/265, config 72). transport/inapp/provenance have no json.loads. No other site.
- Threshold: 3.12/3.14 raise ValueError up to ~5000 nested `[`, RecursionError at 200000 (C-recursion limit, not the Python limit), so the body must be
  >=~10-200 KB of `[` - only a hostile/buggy server; real DATEV/IIS/proxy error bodies are HTML/small JSON. A deep host call stack lowers the margin only
  marginally for depth<10 bodies. `-W error` has no effect (RecursionError is not a warning). `sys.setrecursionlimit` is NOT a fix (does not govern the
  C scanner on 3.12+, risks a real stack overflow) - do not touch it. Depth-capping before parsing = more code than catching; catch is sufficient.
- Impact: 5xx PUT + deep body -> verdict `error` instead of `maybe_written` (misleading text, no data loss: a retry after an applied PUT is stopped by
  the change_date_time guard -> `conflict_changed`). create_document 400+deep body -> `DatevMaybeCreated` (extra "check in DATEV" nag, safe direction).
  Raw RecursionError on reads is caught by the host's `except Exception` (RecursionError is a RuntimeError).
- Extra finding found while verifying (R6-11, low): `_error_from_body` puts the WHOLE body in the message (`desc = text`); `writeback` copies `str(e)` into
  `detail` -> a 200 KB body travels into the host result/UI. Cap `desc` (e.g. `desc[:500]`) keeping `e.body` intact.
- Fix: `except (ValueError, TypeError, RecursionError)` + in writeback `isinstance(e, (DatevError, OSError, RecursionError))` (defence in depth; do NOT
  broaden to every Exception - a pre-send programming error would be mislabelled maybe_written). Verified in fixcopy.
  Tests: 4xx+5xx deep body on `get_info`/`upload` (client), writeback PUT 503 + `'['*200000` -> `maybe_written`, create_document 400 deep -> plain DatevError.

### R6-4 detail (backup)
Truncate-on-open is real (t8: `b'%PDF'` left, earlier backup gone). Real-world damage is small: a failed backup aborts (backup_failed, nothing uploaded, server
file untouched) and a file id's bytes are immutable, so the old backup duplicated what is still on the server; the true risk is a PARTIAL file under a valid
backup name after a crash/ENOSPC that someone later "restores". Name is fixed per (guid, file_id), after a successful write-back the file id advances, so
there is no overwrite of a still-needed backup in the normal flow. PR #1 semantics stay: any OSError -> `backup_failed`, nothing uploaded.
Fix: write `backup_path + ".tmp<pid>"`, flush + `os.fsync`, `os.replace`; on any exception remove the temp (`OSError` ignored) and re-raise into the existing
`except OSError` -> `backup_failed`; the previous good backup is never touched. Also kills mutant #79 ("ab").

## Minimal backward-compatible fix design (thematic commits for PR #2)
1. `fix(client): classify RecursionError in error bodies` - R6-1 (+ R6-11 desc cap) + tests above.
2. `fix(inapp): validate create payload before upload; keep Location when body is unparseable` - R6-2: call `build_create_payload(file_id=1, ...)` once before
   `upload_document_file` (discard), then rebuild with the real id; R6-3: in `create_document` on parse failure with 2xx, evaluate Location first, raise
   `DatevUnparseableResponse` only if no GUID found. README sentence stays true after commit.
3. `fix(inapp): atomic backup` - R6-4 (+ optional `if not edited_bytes: return {"ok":False,"verdict":"error","error":"Keine Daten"}` at the top of writeback, R6-8e).
4. `fix(transport): header dump, HEAD, temp tracking` - R6-5 (keep the last `HTTP/` block plus every following non-HTTP block = trailers), R6-6 (`-I` for HEAD,
   no `-X`, force `data=b""`; or drop HEAD from `with_get_retry`/rc check), R6-7 (`created.append` inside `_mk` before `os.close`; use a mutable list passed in),
   R6-8b (`first.isascii() and first.isdigit()`).
5. `fix(types,endpoints,client): hardening` - R6-8a `password: ... = field(default=None, repr=False)`; R6-8d `build_url` raises ValueError for `.`/`..`
   values; R6-8c `resolve_client_guid` skip non-dict rows (`isinstance(c, dict)`).
6. `test/ci/docs` - close test servers (`server_close()` in fixture finalizers), `with open(...)` in test_datev_inapp 305/462/479, add `-W error` job step (after
   the fix, 6 failed + 2 errors vanish), `permissions: contents: read`, README l.48-49 ("rejected; only the lenient `dms_base_url()` helper falls back") and
   document `datev._log.set_diag` + orphan upload after failed PUT/create, CONTRIBUTING l.3/5.

## Mutation survivors (39): classification + cheapest deterministic test
Equivalent (justified): #25 (0/"" hit `_ascii_id` -> same DatevError class, message differs only), #43 (docstring), #45 (a status line has no ":"; reason phrase
with ":" only adds a junk key), #64 (DEL is Cc, rejected by the category check 2 lines later), #92 (id is only ever absent or a GUID), #66
(`DEFAULT_HOST` is a lower-case literal; `.lower()` is dead - optionally assert `DEFAULT_HOST == DEFAULT_HOST.lower()` to turn it into a pinned invariant).
Test gaps (34), cheapest test each:
- #0 `_ascii_id("0"*20)` / 20-digit string -> DatevError.  #99/#100/#101/#113 `build_create_payload` with year=="" , folder_id=0, receipt_date="", provenance file_id 0 -> assert payload keys / decide_save_back result.
- #6 fake transport 400 -> DatevError (not success).  #11 error body "...63218..." -> DatevLicenseError.  #14/#15 `resolve_client_guid(" 123 ")` and client number " 123".
- #20/#116 `create_document` body id `GUID+"junk"` -> no id (falls to Location/unlinked); `parse_checkout_path` with `<GUID>junk` -> None. (security-relevant, 2 asserts)
- #23 body `{"id":GUID,"http_status":1}` -> result http_status == real status.  #24 body `{}` / `[]` with no Location -> result has `body`.
- #26 config with username only / password only -> no Authorization header.
- #30/#40/#54 assert `--max-time 30`, `--connect-timeout 15` in `build_curl_args`; `make_curl_sso_transport().__closure__`/default `timeout == 40` via signature inspection.
- #31 `build_curl_args(..., header_path="h")` contains `-D h`.  #42 header file with invalid UTF-8 byte -> still parsed (fake curl writing b"\xff").  #47 body `b""` -> `--data-binary` present.
- #57/#58 `build_curl_args` contains `-H Expect:`; `Popen` stub asserts `stdin is subprocess.DEVNULL`.
- #62 `is_loopback("https://[::1]:1")` True.  #77 doc_guid of 60 hex chars -> filename guid part len 36.  #78 backup_dir nested non-existent -> created.
- #79 pre-existing larger backup file is REPLACED (size == new bytes) - after atomic fix also assert it survives an injected write error.
- #103 payload `structure_items[0]["type"] == 1`.  #105/#107 `checkout_label` on `checked_out: False` -> None; computer-only -> computer string.
- #112 `decide_save_back(open_change_dt=None, remote_change_dt="")` -> not a conflict.  #120 `build_url(query={"a": ""})` keeps `a=`.
- #123 `diag` with a hook raising RuntimeError/OSError -> swallowed.  #124 `synthetic_pdf` text containing "(" and ")" -> output contains `\(`.
