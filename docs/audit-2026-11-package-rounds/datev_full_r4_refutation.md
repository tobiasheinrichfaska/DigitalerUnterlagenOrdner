# datev-dokab r4 refutation (head 2ea5349 + PR#1 merged, README conflict resolved ours; worktree $SCRATCH/wt_r4b; 365 tests pass)
Repros re-run on this head: audit/r4/t1.py, t2.py, t3.py, new audit/r4/t5.py (missing curl.exe, stalled body). Host traced in core/api.py + webui/src/App.jsx + host.py.

## R4-1 maybe_created for failures before send -> CONFIRMED (LOW-MED), and WIDER than reported
- t1 on new head: connect refused (curl 7) and TLS fail (curl 35) -> DatevMaybeCreated. NEW (t5): curl.exe missing (Popen FileNotFoundError) -> DatevMaybeCreated
  "Verbindungsfehler bei documents_create" via create_document's catch-all `except Exception`; mkstemp/open OSError before Popen goes the same way. urllib transport
  (probe only): URLError(ConnectionRefused / gaierror / SSLCertVerificationError) too.
- Host impact is worse than "needless block": core/api.py:2221 sets _datev_created_unlinked[session]; webui/host expose NO force_refile (grep: no hit in webui/ or host.py;
  HostApi.datev_file has no such parameter) -> the user cannot re-file that document until reopen/Save-As clears it (api.py:455/1044/1133). A DATEV outage at filing time
  therefore wrongly yields "möglicherweise angelegt - NICHT erneut ablegen".
- Not refuted: curl --retry removal made connect-refused-on-POST reach this path directly (before, curl retried it).
- Fix (backward compatible): types.py `class DatevNotSent(DatevError)` (status None). transport: wrap everything before/at Popen (mkstemp, body write, Popen OSError) in
  DatevNotSent; after wait read proc.returncode; if status==0 and rc in NOT_SENT = {1,2,3,5,6,7,35,51,53,54,58,59,60,64,66,77,80,82,83,90,91} -> DatevNotSent
  (message keeps curl stderr). MAYBE-sent (keep DatevMaybeCreated): 28, 52, 55, 56, 18, 92, python-timeout kill, any other rc. 28 stays "maybe" (connect-timeout vs transfer
  not distinguishable by rc; safe direction). 35 on TLS1.3 post-handshake alert could in theory be after send: accepted edge. create_document: `except DatevNotSent: raise` BEFORE the
  generic DatevError branch, and map ConnectionRefused/gaierror/SSLError in the catch-all to a plain DatevError. Old hosts see a plain DatevError (verdict "error", no unlinked flag).
- Tests: Popen Spy with returncode 7/6/35/60 + empty status file -> DatevNotSent, create_document re-raises, file_document returns no maybe_created; rc 56/28/52/55 -> DatevMaybeCreated;
  FileNotFoundError from Popen -> DatevNotSent; host: datev_file on DatevNotSent leaves _datev_created_unlinked empty and a second datev_file is not refused.

## R4-2 truncated response returned as complete -> CONFIRMED (LOW), also wider
- t1: 200 + Content-Length 1000, 13 bytes, close -> get_document_file returns b'%PDF-1.4 part'. NEW (t5): 200 + stalled body -> curl --max-time exit 28 after 30 s, same partial bytes
  returned (so exit 18/23/28/56 all leak). Chain: writeback read-back `sha256(get_document_file(new_file_id))` (inapp.py:454) stores sha(truncated) as baseline -> next write-back
  false conflict_content. Direction is safe everywhere else: a truncated guard read -> sha mismatch -> conflict_content BEFORE the backup is written (backup only after OK), baseline
  from a local file is network-free. No data loss; one lost write-back until reopen. POST 201 truncated -> DatevUnparseableResponse -> created_unlinked (correct, keep).
- Fix: in the curl transport, after reading status: `if rc != 0 and status != 0 and method in (GET, HEAD): raise DatevError(f"unvollständige Antwort (curl {rc})")`.
  Only reads: for POST/PUT/DELETE a 2xx/4xx status is authoritative and the existing body handling already copes (do NOT convert to maybe_created, the server answered).
  Bonus: with_get_retry then retries the incomplete GET once (self-heal). Optional extra: compare len(body) with Content-Length from hdr dump (not needed, rc 18 covers it).
- Tests: Spy rc=18/28/56 + status 200 + short body -> GET raises, retried once by with_get_retry (second call ok -> full bytes); POST 201 rc=18 -> still DatevUnparseableResponse;
  rc=0 unchanged; inapp writeback with read-back raising -> falls back to sha256(edited) (already coded) - assert baseline equals that.

## R4-3 PUT timeout -> verdict 'error' -> ACCEPTED-RISK for severity, but CONFIRMED gap; do tier 1 (maybe_written), NO auto-retry
- t3 reproduces {"ok":False,"verdict":"error","error":"Zeitüberschreitung ... PUT ohne Antwort"}. Host trace: HostApi.save_to_datev -> core.datev_save_back returns res untouched (api.py:2051 only
  special-cases checked_out_self) -> App.jsx:571-580: verdict 'error' is not a "guard" verdict, so it shows the raw res.error ("Zeitüberschreitung nach 40s ...") and then calls saveFile()
  (local save) -> the edit is NOT lost, DATEV is never overwritten blindly. But the user is NOT told that DATEV may already hold the edit; the local file keeps the OLD provenance, so the next
  write-back reports conflict_changed (safe, but a dead end until reopen). Same for upload step: orphan file only (harmless). Not enough wording-wise, safe data-wise -> LOW.
- Why not auto-retry: DokAbRev/DMS keep revisions -> a PUT that did land and is retried makes a 2nd revision; a retry after a 40 s timeout stalls the modal UI another 40 s and usually times out
  again; a 5xx PUT may be half-applied. Idempotent in REST terms, but the benefit is small and the cost is user-visible. DELETE is probe-only; upload POST retry only adds orphans.
  Missing retry for PUT/DELETE/upload is therefore ACCEPTED (document it in with_get_retry docstring, already says "Every other method is sent exactly once").
- Fix tier 1: inapp.writeback around upload+PUT: `except DatevError as e: if e is a PUT failure with e.status is None or >=500 -> {"ok":False,"verdict":"maybe_written","error":str(e),
  "backup_path":bp,"new_file_id":new_file_id}`; (4xx, 401, license, validation, upload failures stay 'error'). Host: datev.js DATEV_VERDICT_KEY.maybe_written =
  'DATEV: Rückschreiben unklar - die Änderung wurde möglicherweise übernommen. Bitte in DATEV prüfen (lokal gespeichert).' (+ en.js key, PENDING batch, messages/i18n locks); App.jsx and
  pdftool/main.js need no logic change because `guard = verdict && verdict !== 'error'` already routes it to datevVerdictKey. Tier 2 (optional later): on maybe_written do a read-back
  (get_document change_date_time / structure item file id == new_file_id) and promote to ok.
- Tests: fake client update_structure_item raising DatevError(status None) / (502) -> verdict maybe_written + backup_path + new_file_id; status 400/401 and upload failure -> 'error';
  datev.js unit test for the new key; datev_save_back passes verdict through and does not touch baseline/provenance.

## R4-4 validate_base_url gaps -> CONFIRMED (INFO), no security impact
- t2 on new head: still OK for 'https://host​', '\xa0', 'host%2f.evil.com', 'good.com\\evil.com', 'a..b', '-host', 'host;x', fullwidth/ideographic-dot hosts. Trust decisions use exact loopback names
  (is_loopback), URL is config/%APPDATA% (local, not attacker input), curl rejects them -> failure is "connected:false" without a reason. Fix is cheap: reject whitespace / U+200B-200F / U+2060 / U+FEFF,
  `%`, `\`, `;`, empty labels, leading '-' label, and port 0 / trailing ':'; keep '_' and IPv6/IPv4 forms (intranet names); non-ASCII IDN only via punycode (note in docs) - or leave IDN alone to avoid
  breaking umlaut hosts. More useful companion: make connect() record the get_info exception text for the UI. Priority: lowest; fine to defer. Docstring nit "one retry ... self-heal":
  REFUTED on this head (build_curl_args docstring already says GET retry is with_get_retry; no 'self-heal' string left).

## Mutation survivors (all 3 re-verified on this head: mutant applied to a copy, 365 pass each) -> CONFIRMED test gaps, add tests (no code change)
1. `_GUID_RE.fullmatch(last)` -> `.match` (client.py Location): add to tests/test_datev_r3.py parametrization of non-GUID Locations: ".../documents/<GUID>junk", ".../<GUID>-1", ".../<GUID>x"
   -> result has "location" but NO "id".
2. `proc.kill()` in the TimeoutExpired branch removed: Popen Spy (pattern at tests/test_datev_r3.py:506) whose wait(timeout=) raises TimeoutExpired on the first call; assert kill_calls==1, a
   second wait() (no timeout) happened after the kill, DatevError raised, and the 4-5 temp files are removed. Same for the BaseException branch.
3. maybe_created result `"http_status": e.status` -> None: tests/test_datev_inapp.py with a fake client raising DatevMaybeCreated("x", 502, "b") -> result["http_status"]==502, and status None -> None;
   also assert result["maybe_created"] is True, "created" absent, file_id carried.

Summary: R4-1 CONFIRMED (fix), R4-2 CONFIRMED (fix, 3 lines), R4-3 CONFIRMED-gap/ACCEPTED-risk, tier-1 maybe_written, no auto-retry, R4-4 CONFIRMED-INFO (defer), 3 survivors CONFIRMED (tests only).
