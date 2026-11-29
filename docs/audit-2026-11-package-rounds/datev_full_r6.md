# datev-dokab audit round 6 (FULL) - OBJECTIONS FOUND (not clean)

State audited: origin/fix/hardening-audit-r1 @5f714bd + PR#1 (19d943c) merged (README conflict: both paragraphs kept)
worktree $SCRATCH/dd_r6 (commit 5ba930f local merge). Repro scripts: $SCRATCH/r6x/t1..t12.py, mutation harness r6x/mut6.py (+ mut6.out).

## What was run
- pytest: 550 passed on 3.12.3, 3.13.18, 3.14.6 (default warnings). Under `-W error` the lib itself is clean (all submodules import
  on 3.12/3.13/3.14; DeprecationWarning/SyntaxWarning/FutureWarning-as-error full suite passes); `-W error` incl. ResourceWarning fails
  6 tests + 2 teardown errors = test-code leaks only (see R6-9).
- wheel: `python -m build --wheel`, installed into a throwaway venv, `python -I -W error -c "import datev.*"` OK; metadata
  License-Expression AGPL-3.0-or-later, Requires-Python >=3.12, LICENSE+COPYING in wheel; no py.typed (known, r5).
- all 11 modules + 15 test files + README/CHANGELOG/pyproject/CI read in full; SPDX header present in every .py; CLA text identical to host.
- fuzz: 250k random strings through validate_base_url/dms_base_url/is_loopback/self_signed_allowed: no non-DatevError exception.
- real curl 8.5 + local TLS server (srv6.py): HEAD, chunked trailers.
- 125 NEW mutations in copies (r6x/mut6.out): 1 inapplicable (#108), 85 killed, 39 survived (list below).
- host consumers (core/api.py datev_file/datev_export/datev_save_back, datev.js, pdftool/main.js, probe_gui.py): result keys
  created/maybe_created/created_unlinked/backup_failed/maybe_written/linked consistent with the package; no contract mismatch found
  except where R6-1 breaks the maybe_written promise.

## Findings

### R6-1 (medium) RecursionError escapes `_error_from_body`; a 5xx PUT answer is reported as `error`, not `maybe_written`
client.py `_error_from_body` catches `(ValueError, TypeError)` only; json.loads of a deeply nested 4xx/5xx body raises RecursionError
(r2 fixed this for `_as_json`/`_check_envelope`, not here). Repro r6x/t1.py (3.12/3.13/3.14): HTTP 500 and 404 with body `'['*200000` ->
get_info/delete_document/upload_document_file raise raw RecursionError (200/401 are fine). Consequences (r6x/t2.py, r6x/t5.py):
- writeback: PUT answered 503 + deep JSON -> verdict `error` ("maximum recursion depth exceeded"), NO `maybe_written`, no `new_file_id`
  although the PUT left and a 5xx may have been applied -> contract of README/host ("5xx PUT = maybe_written, never blind retry") broken.
- create_document: a 400 + deep JSON is classified `DatevMaybeCreated` (file_document -> maybe_created) instead of a plain DatevError.
Fix: `except (ValueError, TypeError, RecursionError)` in `_error_from_body`; additionally in writeback treat any non-Datev exception from
`update_structure_item` that is not DatevNotSent/Auth/License/4xx as `maybe_written`. Add tests for 4xx/5xx deep bodies on client + writeback.

### R6-2 (low) orphan uploaded file on caller-supplied bad ids; README claim too broad
`file_document` uploads first, then `build_create_payload` does `int(domain_id/folder_id/register_id)`. Repro r6x/t5.py: folder_id="abc"
-> ValueError, domain_id=None -> TypeError, register_id="x" -> ValueError, each AFTER `POST /document-files` (orphan file on a revision-less
server). README states "DATEV ids ... validated before the upload so a bad id leaves no orphan file". Fix: build/validate the payload (with a
dummy file id) before the upload, or narrow the README sentence to server-returned ids.

### R6-3 (low) `create_document` discards a valid Location when the body is unparseable
Repro r6x/t7.py: 201 + `Location: .../documents/<GUID>` + body `<html>` or truncated `{"id":"0a0a` -> DatevUnparseableResponse ->
file_document "created, unlinked", although the id is known. Safe direction but contradicts the docstring ("fall back to Location").
Fix: on parse failure still evaluate Location; raise only when no GUID is found.

### R6-4 (low) backup written non-atomically; a failed backup destroys the previous good backup
`open(backup_path,"wb")` truncates the existing `datev_backup_<guid>_<fid>.pdf` first. Repro r6x/t8.py (ENOSPC after 4 bytes): verdict
`backup_failed` (correct, nothing uploaded) but the file now holds `b'%PDF'`, the earlier complete backup is gone and the partial file has the
name of a valid backup. Fix: write `<name>.tmp` + flush/fsync + os.replace; remove the temp on error.

### R6-5 (low) response headers: Location lost when the answer carries chunked trailers
Repro r6x/t4.py (curl 8.5, 201 + chunked + `Trailer:`): `parse_header_dump` uses only the LAST blank-line block = the trailer block;
result headers `{'x-t':'1'}`, Location gone -> created_unlinked. Safe direction, exotic (DATEV sends no trailers). Fix: take the last block that
starts with `HTTP/` plus the trailing non-HTTP blocks.

### R6-6 (low) `-X HEAD` makes HEAD unusable
Repro r6x/t4.py: transport("HEAD") against a server that answers with Content-Length and no body -> curl waits for a body, rc 18 ->
"unvollstaendige Antwort", retried, fails (4 s). `with_get_retry`/the rc check advertise HEAD. No endpoint uses HEAD. Fix: `-I` for HEAD or drop HEAD.

### R6-7 (low) temp file leaks in the window between `mkstemp` and tracking
`_mk()` returns the path after `os.close`; the path is appended to `created` only afterwards. Repro r6x/t12.py (KeyboardInterrupt right after
mkstemp): `/tmp/datevprobe_out_*` left behind (for the body file this is a client document). Fix: register the path inside `_mk` before closing.
(Windows AV-lock on `os.remove` leaving the body file behind is plausible but NOT reproduced here - dropped.)

### R6-8 (low) misc contract / hardening
- `DatevConfig.__repr__` prints the password (`DatevConfig(... password='S3cret!')`); use `field(repr=False)`.
- `parse_write_out("²³⁴ 0 0")` raises ValueError (`isdigit()` true for superscripts, `int()` fails); unreachable via the transport
  (ascii decode) but the pure function documents "garbage => 0". Use `first.isascii() and first.isdigit()`.
- `resolve_client_guid` raises raw AttributeError on a malformed client list (`["x"]`, `{"a":1}`) instead of DatevError (r6x/t1.py).
- `build_url` leaves `.`/`..` ids unencoded (`/documents/..`, curl normalises it); `writeback`/`capture_provenance` rely on the host's
  `valid_provenance` (service does not call it). `delete_document("..")` from the probe would DELETE the API root path.
- `DatevService.writeback` has no empty-bytes guard: `edited_bytes=b""` uploads an empty file and PUTs it (r6x/t9.py); only the host guards.
- `args.append(url)` without `--`/`--url` (defence in depth vs. a URL starting with `-`; base_url is validated in-app, not for direct client users).
- curl is started without `-q`: `%APPDATA%\_curlrc`/`~/.curlrc` can add proxy/-k/-o (same-user threat model only; not reproduced as a bug).

### R6-9 (low) tests
- `test_datev_transport_hardening.py` server fixture never `server_close()`s (ResourceWarning), and tests do `open(p).read()` unclosed
  (test_datev_inapp.py:305/462/479) -> `-W error` fails 6 tests + 2 errors; the fd/temp-file leak tests are `posix_only`, i.e. the Windows
  semantics (the stated reason for the fd fix) are not exercised on the Windows CI job.
- CI has no `permissions:` block, actions not SHA-pinned, no `-W error`/wheel-smoke step.

### R6-10 (doc) README/CHANGELOG/CONTRIBUTING
- README "Security notes": "other schemes are rejected and fall back to the placeholder" is only true for the lenient `dms_base_url()`;
  `DatevService.connect` raises (as the Configuration section says). Contradictory.
- README does not document the orphan upload after a failed PUT/create, nor `datev._log.set_diag` (the only way to receive diag lines).
- CONTRIBUTING.md line 3/5 still say the package "is developed in the DigitalerUnterlagenOrdner repository" / "when it is extracted" (stale
  since the 2026-11-27 extraction). pyproject version 0.1.0 vs CHANGELOG 0.2.0 is documented ("bumped with the tag") - OK.

## Verified OK (no objection)
exactly-once POST (only GET/HEAD retried; no curl --retry; Negotiate replay is inside curl, first probe unauthenticated), PUT idempotent/never
auto-retried, ordering get->backup->upload->PUT, `backup_failed` path writes nothing to DATEV, base_url policy (fuzz), config policy
(BOM/UTF-16/empty/dir/dangling symlink/non-object), ids int64/ASCII, GUID-only Location/body ids, 3xx never followed, urllib transport no
ResourceWarning, no secrets in diag lines (PII documented), standalone boundary test, host key contract.

## Mutation survivors (39 of 124 applied; #108 was a no-op placeholder)
Test gaps that need a test (not equivalents): #0 (20-char zero-padded id accepted), #6 (HTTP 400 untested), #11 (license hint 63218),
#14/#15 (mandant number whitespace), #20 (`match` instead of `fullmatch` on body id: "<GUID>junk" accepted - security-relevant),
#116 (same for checkout-path GUID), #23 (server `http_status` key overrides), #24 (`{}`/`[]` body dropped), #26 (Basic needs both user and password),
#30/#40/#54 (curl --max-time/--connect-timeout/proc timeout constants), #31 (`-D` flag not asserted), #42 (strict decode of header dump),
#47 (empty body not sent as body), #57 (stdin=DEVNULL), #58 (`Expect:` disabled), #62 (`::1` loopback), #66 (DEFAULT_HOST case),
#77 (backup name `[:36]`), #78 (`makedirs`), #79 (`"ab"`: PR1 promises the backup is REPLACED - untested), #99/#100/#101 (""/0 optional payload fields),
#103 (`"type": 1`), #105/#107 (checkout_label non-checked-out / computer-only), #112 (None vs "" change_dt), #113 (file_id 0), #120 (empty query value),
#123 (`diag` must swallow every Exception - untested), #124 (PDF paren escaping).
Justified equivalents: #25 (`not file_id` vs `is None`: 0/"" fail in `_ascii_id` with the same DatevError), #43 (docstring only),
#45 (a status line contains no ":"; only a reason phrase with a colon differs, harmless), #64 (DEL is also rejected by the category check
`Cc` two lines later), #92 (`not new_guid` vs `is None`: id is only ever absent or a GUID).
