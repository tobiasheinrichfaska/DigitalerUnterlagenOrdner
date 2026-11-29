# datev-dokab audit r3 (PR#2 @6e92386 + PR#1 @19d943c merged; only README conflicts; 199 tests pass)
Worktree $SCRATCH/wt3. Repros: $SCRATCH/audit/r3/t1.py (file_document matrix), t2/t3.py (config), t4.py (curl retry), t5.py (urllib 3xx), mut.py (33 mutants).
Run: `python t1.py <worktree>`.

## Findings
R3-1 MEDIUM  curl `--retry 1` re-POSTs non-idempotent calls; `created` contract covers only 2xx bodies.
 Repro t4.py: local https server answers the first POST with 503, second with 201; the arguments from build_curl_args
 (only `--negotiate -u :` removed, sandbox curl lacks SPNEGO) -> server received 2 POSTs, client sees one final 201. Retry also
 fires on timeout/408/429/500/502/503/504. Applies to POST /document-files, POST /documents, PUT structure-item.
 Result: duplicate DATEV documents (DokAb has no rollback) with no signal. t1.py "503 after commit" and "timeout exc":
 create_document raises a plain DatevError although the document may exist (no created/maybe_created flag), so
 the r2 "created" state machine is complete only for 2xx. Pre-existing arg, but it undermines the new contract.
 Fix: `--retry` only for GET (build_curl_args by method); for POST/PUT map timeout/5xx after the request left to a
 DatevError with `maybe_created=True` (file_document -> {"ok":False,"created":None,...}); document it in the README.
R3-2 LOW-MED  create_document / _as_json test envelope by key presence, `_check_envelope` (r2) tolerates `"error": null`.
 Repro t1.py "201 json with error:null": 201 body {"id":"<guid>","error":null} -> DatevError raised AFTER the document exists,
 no created flag -> caller retries -> duplicate. Same rule makes get_document of a document with an `error: null` field fail.
 Needs a server that emits null error fields (the r2 change assumes it can). Fix: one shared `_is_error_envelope(parsed)`
 (truthy error/error_description) used by _as_json, create_document and _check_envelope; in create_document an `id` present => success.
R3-3 LOW  Location/id fallback still unvalidated (R2-6 only half fixed: query/fragment).
 Repro t1.py: 201 empty + Location ".../documents/" -> ok:True, provenance.doc_guid == "documents"; 201 body {"id":123} -> ok:True with
 doc_guid 123 (int); Location ".../dms/v2/documents" -> doc_guid "documents". list_structure_items fails silently (sid None),
 UI shows "filed", provenance never write-back-capable. Fix: require writeback._GUID_RE.fullmatch(str(id)) else _created_unlinked.
R3-4 LOW  `created: True` is also claimed when the 2xx is NOT from DATEV: t1.py "200 html (proxy page)" -> created True/"NICHT erneut ablegen".
 Conservative, but the text states as fact that DATEV created it; suggest "moeglicherweise angelegt" wording (host text/en.js).
R3-5 LOW  config policy gaps (t2.py/t3.py):
 - RecursionError (file "[" * 100000) escapes load_config as RecursionError, not DatevError -> README claim broken, and
   DatevService.connect(override) does not apply the r2 "override beats broken file" rule (it only catches DatevError). Fix: catch (OSError, ValueError, RecursionError).
 - dms_base_url: base_url "https://[::1" -> ValueError("Invalid IPv6 URL") from urlparse, escapes connect() for settings override
   AND file base_url (t3.py), not DatevError. Embedded NUL in host ("https://h\x00st") is accepted and reaches the curl argv (ValueError at Popen).
 - dangling symlink datev.config.json -> {} silently (FileNotFoundError path), unlike every other unusable file.
 - BOM-only, UTF-16-BOM-only, directory (-> DatevError), file-as-DATEV_CONFIG_DIR (-> DatevError on POSIX), valid symlink: fine. PermissionError is OSError -> DatevError (not testable as root).
 - With override + broken file, `verify_tls:false` of the file is silently dropped (file_cfg={}), so a self-signed non-default host then fails TLS. Not in README.
R3-6 LOW  `_ascii_id`: str capped at 18 digits but int unbounded and `writeback._NUM_ID_RE` unbounded: id "1234567890123456789" (valid int64) ->
 DatevError AFTER the upload (t1.py: orphan file, nothing created). In update_structure_item a 19+ digit provenance sid passes valid_provenance
 and fails after the upload (orphan upload; verdict error, no data loss). `{"id":0}`/negatives accepted. Ids > 2^31 (9999999999) and JSON numbers ok;
 leading zeros ("0012") normalise to 12 (URL and body consistent). Fix: cap to 19 digits/<=2**63-1 everywhere, reject <=0.
R3-7 INFO packaging/docs: pyproject version stays 0.1.0 but metadata differs from tag v0.1.0 (requires-python >=3.12): needs v0.1.1 + host pin bump.
 `DatevUnparseableResponse` is not exported from datev/__init__. No py.typed (not claimed). Source is actually 3.10-compatible
 (ast.parse feature_version 3.10 ok), so >=3.12 is policy only. Wheel (built): 11 modules + LICENSE/COPYING, no tests; ok.
 README does not mention: empty file => {}, override beats broken file, RecursionError. Diag note matches code (SID/user/computer in diag; no credentials/Authorization logged anywhere).
 curl Basic header never sent (-H Authorization skipped), `_error_from_body` puts server text into messages (fine).

## Checked, no finding
3xx/envelope/BOM on PUT/DELETE; urllib no-redirect + Authorization not re-sent (t5.py); 201/204/200-empty with Location; ids > 2^31, ids as JSON numbers vs strings;
fds/tmp cleanup; created:True/ok:False path set exactly on 2xx unparseable and idless; license envelope on 2xx -> DatevLicenseError (not created, correct).

## Mutation round (copy of merged worktree, 33 mutants, round-2 code)
Killed 24, 9 survived (1 NOMATCH skipped): 
- real test gaps: `except BaseException: proc.kill()` removal (no test that curl is killed on KeyboardInterrupt); `_ascii_id` 18-digit cap (19-digit not tested);
  `update_structure_item` URL sid normalisation (" 5"/"007" in URL not asserted); Location with empty last segment; unparseable-2xx bounds (200, 299) and `status is not None`.
- equivalent/low value: `_check` lower bound 300 (300 itself untested), `for p in candidates: continue` (single candidate).
