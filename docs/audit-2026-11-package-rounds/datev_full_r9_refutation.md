# datev-dokab PR #2 @d526c09 - refutation of round-9 findings (read-only; scratch patch only)

Worktree r9fresh HEAD d526c09 verified. Scratch implementation: `$S/r9ref` (copy), patches
`$S/audit/datev_r9_src.patch` (src, 3 files) + `$S/audit/datev_r9_tests.patch` (tests).
With the patch: 1001 passed on 3.12 / 3.13 / 3.14 with `-W error -X dev` (983 before the new gap tests
+ 18). New tests fail against d526c09 (25 of 37 in test_datev_r9.py red, as intended).

## R9-1 CONFIRMED (low-medium; duplicate-filing risk is real) - fix with a narrower rule than the finding proposed
Evidence of what a real licence answer looks like: only the recorded text "No License found for component
K0001928 ... product 63218" (tests/test_datev_client.py, delivered as a **2xx JSON envelope** `error` +
`error_description`; docs/datev-probe.md only says "missing-license wall"). Nothing in docs/fixtures records a
status code, a 4xx or any 5xx licence answer. So: 2xx envelope = known shape, 4xx plausible, 5xx unknown.
Repro t3 reproduced on 3.13: 500 + `item 9063218 failed` / HTML "License server busy" -> DatevLicenseError ->
create_document re-raises plain -> host gets generic error WITHOUT created_unlinked guard (duplicate DATEV doc
possible); PUT 500 `fail 163218` -> verdict `error` instead of `maybe_written`.
Consequence chain checked: 500 on POST /documents -> DatevError(status 500) -> `DatevMaybeCreated` ->
`file_document` returns `maybe_created` (verified). 500 on PUT -> `maybe_written` (inapp ~l.553, excludes only
NotSent/Auth/License). 2xx licence envelope on create: `_as_json` raises DatevLicenseError with status 200 ->
re-raised plain: correct (a licence refusal is an answer, nothing was created); a generic 2xx error envelope
is DatevError(200) -> `e.status < 500` -> plain too (consistent). No change needed there.
Design (client.py `_error_from_body`, two module regexes):
- `_LICENSE_RE = \b(?:lizenz\w*|licen[sc]e\w*|k0001928|63218)\b` (whole words; kills `9063218`, `163218`).
- status < 500 (2xx envelope, 4xx; 401 never gets here): any `_LICENSE_RE` hit -> DatevLicenseError.
- status >= 500: licence ONLY for the recorded phrase `_LICENSE_STRONG = \bk0001928\b|\bno licen[sc]e found\b`;
  incidental word/id in a 5xx -> plain DatevError -> maybe_created / maybe_written.
  Rationale for not "never for 5xx": keeps the owner's explicit r3/r4 decision "licence on create is a plain
  error" for a genuine DATEV licence text even if the box answers it with 500 (unknown), while the incidental
  cases (the actual bug) are closed. Cost: a real 5xx licence refusal with different wording shows the
  conservative "möglicherweise angelegt - in DATEV prüfen" (safe side).
- Existing test `test_datev_r3::test_401_and_license_on_create_are_plain_errors` used `500 + "Lizenz fehlt"`;
  change its body to the recorded phrase (documented change of contract for weak 5xx text). r4's
  `DatevLicenseError("lic", 500)` test constructs the exception directly: unaffected.
- README l.105 "license answers are plain DatevErrors": add "(2xx/4xx, or 5xx with DATEV's 'No License found ...
  K0001928' text; any other 5xx stays 'unknown outcome')"; CHANGELOG line.
Tests (tests/test_datev_r9.py): `test_5xx_is_never_a_license_error` (3 texts x 3 statuses),
`test_5xx_with_the_recorded_datev_phrase_is_still_a_license_error`, `test_license_hints_are_whole_words`,
`test_license_answer_below_500_still_classifies`, `test_500_with_licence_looking_text_is_maybe_created...`,
`test_put_500_with_licence_looking_text_is_error_class_status_500`.
Severity: low-medium (needs a 5xx whose text contains "license"/an id with 63218; effect = possible duplicate
on a revision-less store). Not high.

## R9-2 CONFIRMED (low, probe-only transport) - docs claim was untrue for error statuses
t1 reproduced: raw `http.client.IncompleteRead` from `e.read()` in the HTTPError handler for GET (1 call, no
retry) and PUT. Also `OSError` (read timeout/reset) from `e.read()` leaks raw (GET: retried by with_get_retry
since OSError; POST/PUT: handled by callers) - same fix covers it.
Fix (transport.py `make_urllib_transport.transport`, HTTPError branch): inner try around `e.read()`:
`except IncompleteRead as ir: body = ir.partial` / `except (HTTPException, OSError): body = b""`; STATUS IS KEPT
(preferred over turning it into a DatevError: a 4xx POST with a cut body stays a plain refusal instead of
becoming maybe_created; GET 5xx still gets its single status retry via `_TRANSIENT`). README/CHANGELOG
sentences then true; add one clause "an error status keeps its status even when the body is cut off".
Test: `test_error_status_with_unreadable_body_keeps_the_status` (IncompleteRead + OSError) through the real
`make_urllib_transport` with a faked opener raising an HTTPError whose body read fails (no TLS server needed).

## R9-3 CONFIRMED (low) - verified: 3.12 and 3.13 reject `T24:00:00`, 3.14 accepts (fromisoformat -> next day)
Regex already excludes tz suffixes, `T` without time, `T00:00`, leap-second shape; only hour 24 differs
(`23:59:60` and `12:60:00` are rejected on all three). Fix (inapp.py): `_DATE_RE` gets capture groups for
h/m/s and `_checked_date` requires h<=23, m<=59, s<=59 before the (still used) calendar check via
fromisoformat. Test `test_date_clock_is_checked_explicitly` (6 bad values) + midnight/23:59:59 accepted; red on
3.14 against d526c09, green on all three after. Host never sends it (T00:00:00) -> impact only direct callers
(orphan upload before a 4xx). Severity low.

## R9-4 CONFIRMED (low) - narrow: only a hostile/odd server
t4: server `document_file_id` 0 / -5 / 10^19 / 2^70 replaced the valid path id; `valid_provenance` False, garbage persisted.
Fix (inapp.py `capture_provenance`): after the existing str->int coercion, accept only `1 <= dfid <= MAX_ID`
(import `MAX_ID` from client); else keep the path id and `logger.warning` once with the value capped at 40 chars.
Whitespace/leading-zero strings (" 7 ", "007") keep working (still valid). Tests:
`test_invalid_server_file_id_keeps_the_path_id` (7 values) + `test_valid_server_file_id_still_wins`.

## R9-5 test gaps - ALL 15 killable; tests in tests/test_datev_r9_mutation_gaps.py (one file, 18 tests)
Each verified by re-applying the mutant to the patched tree: 13,23,24,26,28,32,41,42,43,49,52,53,65,102,109 all KILLED.
Cheapest assertion: [13] resolve_client_guid skips rows with ""/None id; [23/24] injected base with trailing "/" -> exact
URL `.../clients` `.../users` (recording transport; set `_iam_base` directly); [26] `sha256(None)==sha256(b"")`;
[28] pick_connection_user with active "no"; [32] is_my_checkout with " AB-1 " vs "ab-1" both directions;
[41] writeback ok result `structure_item_id == 9085409`; [42] two clients same number, names B,A -> A,B;
[43] row with only `guid`; [49] file_document `source_name == structure_name`; [52] `_structure_items_list`
drops id-less items (keeps id 0); [53] forward-slash checkout path -> `source_name == "Rechnung.pdf"` (POSIX
basename does not split backslashes - so use "/" in the test); [65] spy on `tempfile.mkstemp` -> `dir` ==
dirname(target); [102] `program_keeps_revisions(" DMS ")`; [109] `match_entries(desc=None, title="")` matches.
"Equivalents" re-checked: [68] (`rc in (28,7)`) and [88] (DEL, rejected by the next check, only the message differs)
are really equivalent. [35] (`or "f"`) is NOT equivalent with a FakeClient (writeback with file_id None/"abc" writes
`..._f.pdf`; the real client rejects a missing id earlier) and [89] (`;` in path/query: `https://h/p;a=1` is
rejected only because of that check, accepted by the mutant) - both are killable and I added tests
(`test_writeback_backup_name_falls_back_...`, `test_semicolon_anywhere_in_the_base_url_is_refused`, both verified
killing). So: 17 real gaps, 2 true equivalents; kill rate with them 128 -> 126/128 effective.

## R9-6 INFO - no code change recommended
`_text_of` returns "" for non-str names: a numeric client name is not a documented DATEV shape; the number is shown,
nothing is lost, and strings are bit-identical to before. A log line would fire per element on every list call
(noise) - if wanted, one `logger.debug` per `list_clients` call with a count of blanked names; int coercion
`str(v)` for plain ints (not bool) is a 3-line optional alternative. Decision: leave.

## Commit grouping on PR #2 (thematic, tests first in each)
1. `fix(client): licence class only for answers, whole-word hints (R9-1)` - client.py `_error_from_body`,
   test_datev_r9.py (R9-1 part), test_datev_r3 body tweak, README l.105 + CHANGELOG.
2. `fix(transport): error status survives an unreadable body (R9-2)` - transport.py HTTPError branch + test + README/CHANGELOG clause.
3. `fix(inapp): interpreter-independent date clock, invalid server file id ignored (R9-3, R9-4)` - `_checked_date`/`_DATE_RE`,
   `capture_provenance` + tests.
4. `test: round-9 mutation gaps (R9-5)` - tests/test_datev_r9_mutation_gaps.py only (no src).
Version/pin note unchanged (0.1.0 vs CHANGELOG 0.2.0 still pending). Test count claim in PR body: 946 -> 1001.
