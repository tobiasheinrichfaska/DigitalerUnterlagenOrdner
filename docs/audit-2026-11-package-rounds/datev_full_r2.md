# datev-dokab audit r2 (PR #2 = 34bda44, merged view = PR#1 19d943c + PR#2)
Worktrees: $SCRATCH/dd2_pr2, $SCRATCH/dd2_merged (merge of PR2 into PR1 branch, uncommitted). Repros: $SCRATCH/audit/r2/t1..t5.py, mut.py.
Merge: only README.md conflicts (docs, both sides add text near backup/security notes). Code merges clean (inapp.py auto-merged).
Tests: PR#2 139 passed; merged (README markers left in) 140 passed.

## What holds (no finding)
- D-1: fds closed exactly once (mkstemp fd closed in _mk, no other close). t1.py: fd growth 0 and 0 leftover temp files on success x30, non-bytes body, curl timeout, missing curl, 3rd mkstemp failing, KeyboardInterrupt in wait. Files closed before removal (status/err via `with`), so Windows os.remove sharing violation is gone for our own handles.
- D-9: fullmatch only drops the trailing "\n" case; braces/no-dash/urn forms were already rejected before; upper/lower-case still accepted. No legit form newly rejected.
- D-12: live TS case ok. nolink users + label "WTS (USER1)" + USERNAME=user1 -> checked_out_self on main AND merged (session-user rule is unchanged). Only changes: fallback-user id no longer counts (other user's checkout with fallback id: self -> locked, correct). Matches CLAUDE.md rule.
- D-2 204/201/200-empty/"[...]"/html bodies still succeed; recipe documents 200/201/204 only, no 3xx. Merged PR1+PR2 semantic combination fine (backup_failed + envelope).

## Findings
R2-1 MEDIUM  Broken datev.config.json now blocks DATEV entirely and the reason never reaches the user.
 Repro t3.py: file '{bad' next to exe -> DatevService.connect({}) raises DatevError; ALSO with settings override {"dms_base_url":"https://good:1"} (load_config() is called before the override is looked at -> a settings override can no longer work around a bad file; before: it did). Host core/api.py _datev_connect_worker swallows it (`except Exception` -> logger.warning) -> UI only shows the generic "Keine Verbindung zur DATEV-Schnittstelle." (status() has config_present but connect never produced a service). tools/datev_probe/probe_gui.py:65 `self.cfg = load_config()` in __init__ -> uncaught exception at probe startup (GUI never appears).
 Also: a 0-byte / whitespace-only file (typical "created empty file") is now a hard error.
 Fix: in connect() only call load_config when no override is set, or catch DatevError there and keep it as `config_error` carried in the service/status; host: store the exception text in _datev_failed state and return it from datev_status().error; probe: try/except around load_config -> log + {}. Treat empty/whitespace file as {}.

R2-2 MEDIUM(UX/dup)  file_document ok:false + created:true -> retry double-creates; host ignores `created`.
 Repro t5.py: two calls -> 2x POST /document-files + 2x POST /documents (2 documents + 2 orphan files in DATEV, DokAb has no rollback). core/api.py datev_file returns res unchanged (no provenance adopt, no local persist -> no data loss, local file untouched); App.jsx:608 / pdftool/main.js:361 only show res.error, nothing reads `created`, message text does not tell "do not file again". datev_export (core/api.py ~2240): the part is recorded ok:false, doc_guid None, and the summary says "Nur n von m abgelegt - die bereits abgelegten bleiben", i.e. it under-counts: the unlinked doc exists in DATEV too.
 New German error string has no en.js/messages.js entry (CLAUDE.md convention) -> untranslated.
 Fix: error text "... nicht erneut ablegen, bitte in DATEV pruefen"; host: for created:true put a warning flag into the filed[] entry/summary ("angelegt, nicht verknuepft"), de/en keys; optionally try to recover the id (GET /documents?filter on description) before giving up.

R2-3 LOW  _check rejects ANY 3xx, but surviving mutant M5 shows only 302 is tested (bound 303 passes tests). Add 301/307/308 params. Behaviour itself correct (no redirect documented in recipe).

R2-4 LOW  _check_envelope is weaker/stricter than expected in edge cases (t2.py): body with UTF-8 BOM before '{' is not detected (PUT 200 b'\xef\xbb\xbf{"error":..}' -> success); `{"id":1,"error":null}` is rejected as failure (key presence, same rule as _as_json; only matters if DATEV ever returns an `error:null` field on PUT/DELETE success). Mutant M6 (check only error_description) survives: add a test for {"error":"x"} alone on update/delete. Suggest decode with utf-8-sig and treat falsy `error` as not-an-error.

R2-5 LOW  Incomplete D-10: inapp.py:336 (capture_provenance) still `dfid.strip().lstrip("-").isdigit()` then int() -> "²" raises ValueError (caught by surrounding try, logs "structure-item resolve failed", structure_item_id unset => later no_structure_item). Use re.fullmatch like client.py.
 client.upload_document_file returns weird ids unchanged: {"id":true} -> True (int(True)=1 binds the new doc to file #1), {"id":12.0}/{"id":"１２"} pass through, 5000-digit string -> ValueError (int-digit limit) AFTER the upload (orphan). update_structure_item(sid="5\n") sends body id 5 but URL .../5%0A. All need a hostile/odd server; fix: validate file_id/sid as ASCII int (reject bool/float), raise DatevError.

R2-6 LOW  create_document id from Location is not validated: Location ".../documents/<guid>?x=1" -> id "<guid>?x=1" (t2.py) -> file_document reports ok:True with a bad doc_guid (valid_provenance later refuses the write-back; list_structure_items(new_guid) quoted ->404 -> sid None, silently). Fix: strip query/fragment, require GUID fullmatch else treat as no-id (-> created:true path).

R2-7 LOW  Robustness: _as_json catches only ValueError: 100k-deep JSON -> RecursionError (not DatevError); NaN/Infinity accepted by json.loads. get_info huge ints -> DatevError (python limit) fine. All wrapped by host `except Exception`; Info.

R2-8 LOW  curl child not killed on non-timeout BaseException (KeyboardInterrupt/SystemExit/thread abort during proc.wait): finally deletes the temp files, curl keeps running and (Linux) recreates the -o file after removal (t1 case 4 'leaked 1' in merged run; Windows: remove fails while curl holds it). Fix: `except BaseException: proc.kill(); proc.wait(); raise` around wait.

R2-9 INFO  endpoints.build_url: ".." and "." ids are not neutralised (quote keeps dots) - D-13 accepted-risk stays; no new path-injection: "/" "?" "#" "%" NUL are all percent-encoded (t2.py). Query values urlencoded. synthetic_pdf: text escaped (\ ( )), cp1252 'replace'; probe-only. _log.diag: all server-controlled strings are formatted with %r/!r so no log-line injection; BUT the always-on diag breadcrumbs (inapp.py:340/378/569) persist Windows USERNAME, COMPUTERNAME, SID, IAM user names/ids and checkout_computer in the host's belegtool_diag.log (PII; document in README/PRIVACY). decide_save_back compares change_date_time as raw strings (no ISO parse): if the server omits it both sides are "" and the guard degrades to the sha256 check - acceptable.
R2-10 INFO  pyproject requires-python ">=3.10" vs CI/classifiers 3.12-3.14 only; README conflict with PR#1 to resolve by hand when merging.

## Mutation round (30 mutants on merged copy; mut.py)
Killed 26. Survived: M3b (urllib HTTPError path headers not lowercased), M5 (3xx bound 303), M6 (envelope only error_description), M22 (SID compare case-insensitivity). Add 4 tests.
