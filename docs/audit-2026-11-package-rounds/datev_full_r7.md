# datev-dokab audit round 7 (FULL) - OBJECTIONS (all low; no high/medium)

State: origin/fix/hardening-audit-r1 @5ace5edc4548237fc0052e253d6a67f70728191c (verified via ls-remote + fetch; 26 commits in log incl. PR#1 merge 9bc31c5).
NOTE (clone problem): `git fetch origin` in $SCRATCH/datev-dokab succeeds but the clone's refspec is only `+refs/heads/main`, so
`origin/fix/hardening-audit-r1` stayed at 6e92386 (stale). Fixed with an explicit refspec fetch; audit worktree $SCRATCH/r7wt. Repro scripts: $SCRATCH/r7x/t1..t4.py, mutation harness r7x/mut.py (+ mut.out).

## What was run
- pytest 665 passed on 3.12.3, 3.13.18, 3.14.6 with `-X dev -W error -W error::ResourceWarning` (datev imported from the worktree). GitHub CI on 5ace5ed: 6/6 green (ubuntu+windows x 3.12-3.14).
- wheel built, installed in a throwaway venv, `python -I -W error -X dev -c "import <all 11 modules>"` OK; metadata AGPL-3.0-or-later, LICENSE+COPYING shipped; SPDX in every .py (datev/ + tests/); stdlib-only imports; CLA text identical to host CONTRIBUTING.
- all 11 modules, README, CHANGELOG, pyproject, CI read in full; host consumers (core/api.py datev_save_back/datev_file/datev_export, lib/datev.js, App.jsx, pdftool/main.js) checked: verdict/result keys backup_failed, maybe_written, created+linked, maybe_created, created_unlinked, DatevNotSent/MaybeCreated/Unparseable are consistent; host wraps every service call in `except Exception`, so the raw exceptions below never cross the bridge.
- hostile responses (t3.py): 9 statuses x 8 hostile bodies (200k-deep `[`/`{"a":`, 6000-digit int, NaN, invalid UTF-8, 5 MB string, null) x 15 client methods: 0 non-DatevError exceptions; deep config file -> DatevError. Real curl 8.5 + local TLS server (t2.py): HEAD via -I (0.1 s, empty body, headers kept), chunked trailers keep Location, 302 not followed, 300 KB header -> DatevError, invalid-UTF-8 Location tolerated, no temp leaks.
- Writeback order verified (guard -> sid check -> backup -> _ascii_id(sid) -> upload -> PUT), atomic backup (fd closed before replace/remove, tmp removed on every failure, previous backup untouched), empty-bytes guard, maybe_written only for status None/5xx DatevError/OSError/RecursionError, never retried.
- 123 FRESH mutations across all 11 modules (r7x/mut.out): 122 applicable, 109 killed, 13 survived (1 of them my own no-op, #42 inapplicable): 9 real gaps (R7-7), 4 equivalent (justified there).

## Findings

### R7-1 (low) README/CHANGELOG claim "caller-supplied domain_id/folder_id/register_id validated 1..2**63-1 before the upload" is false; other create inputs unvalidated
`build_create_payload` uses plain `int()`. t1.py (A): folder_id=0, -3, 2**70, 1.9 (truncated to 1), "١٢" (Arabic-Indic -> 12), domain_id=True, register_id=" 5 " all pass the pre-validation, upload runs, payload carries the value. client_guid="zzz", user_guid, receipt_date="not-a-date" are never validated -> server 400 AFTER the upload = orphan file (README itself says no rollback). `_apply_fiscal_period` silently DROPS an invalid fiscal_year ("abc") and files without it.
Fix: `_ascii_id(x, name)` for domain/folder/register ids, `_GUID_RE.fullmatch` for client_guid/user_guid, ISO-date check for receipt_date, reject (not drop) a non-numeric year/month; or narrow README/CHANGELOG ("server-returned ids only").

### R7-2 (low) docstring contract broken: shape surprises raise raw TypeError
`list_placements` ("any shape surprise yields an empty list"), `_parse_folders`, `DatevService.list_clients`, `pick_connection_user`: `list_domains()->5`, `folders:5`, `registers:5`, `list_clients()->5/{"clients":5}`, `list_users()->5/{"resources":7}` -> TypeError 'int' object is not iterable (t1.py B). `writeback` calls `_is_my_checkout` (-> pick_connection_user) OUTSIDE its try, so a hostile /users answer on a checked-out document makes writeback raise instead of returning a verdict (host catches). Fix: `isinstance(x, list)` guards (same pattern as resolve_client_guid) + try around `_is_my_checkout`.

### R7-3 (low) `build_url` accepts an empty id
R6-8d rejected `.`/`..` but `{"id": ""}` -> `.../documents/` (and `/documents/a/structure-items/`): `delete_document("")` (probe) issues DELETE on the collection URL, `get_document("")` lists documents. t1.py D. Fix: also reject "" (and None).

### R7-4 (low) `parse_checkout_path` raises ValueError for a >4300-digit numeric segment; file_id 0 / >int64 accepted
t1.py E (needs a >4300-char path segment, Windows long paths only); `...\<guid>\0` returns file_id 0, 25 digits returned unchanged (valid_provenance rejects later; host wraps in try). Fix: `re.fullmatch(r"[0-9]{1,19}")` + 1..2**63-1 range.

### R7-5 (low/doc) `with_get_retry` does not retry a raw OSError from the urllib transport
Docstring/README/CHANGELOG: "retried ONCE ... on a transient status or a transport failure"; only `DatevError` is caught, urllib raises URLError/ConnectionResetError (OSError) -> 1 call, no retry (t1.py C). Probe-only. Fix: catch `(DatevError, OSError)` or narrow the wording to the curl transport.

### R7-6 (low/doc) backup_dir edge cases and backup accumulation
a) backup_dir with NUL / non-str / bytes -> raw ValueError/TypeError out of `writeback` (t4.py), not verdict `backup_failed` (README only promises OSError; "backup_failed on every failure branch" does not hold for caller bugs). Fix: `except (OSError, ValueError, TypeError)`.
b) Docstring/README: "an existing backup of the same document is replaced by the next successful write-back" - the file name contains `file_id`, which changes after every write-back, so every write-back adds one full-PDF backup (t4.py: `_1000.pdf`, `_1001.pdf`, `_1002.pdf`), never pruned. Reword (or prune).

### R7-7 (tests) 9 real mutation survivors (tests that cannot fail)
1. #3 inapp: remove `os.close(fd)` in the fdopen-failure branch (the fix of the HEAD commit 5ace5ed) - no test fails without it. Add a test patching `os.fdopen` to raise and asserting the fd is closed (os.fstat -> EBADF) and no tmp left.
2. #38 `active` string "" no longer inactive (drop `""` from the tuple).
3. #40 `list_placements` domain-id filter removed (`if False`): no test selects the second domain.
4. #63 provenance_stats `worst_title_collision` uses the wrong counter.
5. #89 `resolve_client_guid` returns `number: None`.
6. #94 `update_structure_item` drops `revision_comment` (the host passes APP_NAME).
7. #108 urllib transport: `HTTPError.close()` removal (the CHANGELOG fix has no regression test).
8. #119 `system32_exe` ignores `%SystemRoot%`.
9. #121 urllib transport `CERT_NONE` -> `CERT_OPTIONAL` (self-signed opt-in untested).
Equivalents (justified): #27 my mutation `file_id if False else 1` is a no-op; #32 `year in (None,"")` -> `(None,)`: `int("")` raises ValueError and the same `return` follows; #54 `_NUM_ID_RE {1,25}`: the `<= _MAX_ID` check right after rejects every 20+ digit value; #76 allowing "." in label chars: labels are produced by `split(".")`, so none can contain ".".

### R7-8 (doc) PR #2 description is stale
Body says "5 thematic commits", "Tests went from 100 to 139", "PR #1 is still unmerged ... This PR does not edit that method (writeback)". Reality: 25 commits, 665 tests, PR #1 merged into the branch (9bc31c5) and writeback rewritten (backup atomic, maybe_written, RecursionError). Update the body (and note the release bump 0.1.0 -> 0.2.0 still pending: CHANGELOG says 0.2.0, pyproject 0.1.0, README pins @v0.1.0).

### R7-9 (nit) `validate_base_url` accepts `https://host:` (empty port) and `https://host:0`
README/CHANGELOG say "valid port". Fix: require 1..65535 when a port is present.

### Accepted / info (not objections)
- `--compressed` decompression bomb: a 300 KB gzip answer inflated to 300 MB in memory in 0.9 s (t2.py). README already states "response size is not capped; DATEV server assumed trusted"; a cap would need `--max-filesize` + post-read check.
- curl without `-q` (_curlrc), no `--` before the URL: same-user threat model / URL validated (unchanged from R6).

## Verified from earlier rounds (no regression found)
R6-1..R6-8 fixes hold (RecursionError classification + 500-char cap, ids before upload [partially, see R7-1], Location kept on bad body, atomic backup, trailers, HEAD -I, mkstemp tracking, repr without password, `.` / `..`, malformed client rows, empty-bytes guard); CI has `permissions: contents: read` and `-W error`.
