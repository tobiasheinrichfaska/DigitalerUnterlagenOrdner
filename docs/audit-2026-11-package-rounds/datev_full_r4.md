# datev-dokab audit r4 (PR#2 @a23a1ba + PR#1 merged, only README conflict; 342 tests pass; wheel builds, 11 modules + licences)
Worktree $SCRATCH/wt_r4; repros in $SCRATCH/audit/r4 (run: `python tX.py <worktree>`; t1 = local https server + real curl via curlw.py (strips --negotiate), t2 = base_url matrix, t3 = writeback PUT timeout, t4 = id/GUID/Location matrix, mut.py = 37 mutants).
No data-loss or security finding. Four reproducible gaps (all LOW / LOW-MED):

R4-1 LOW-MED  maybe_created is also raised for failures BEFORE the request is sent. create_document maps every DatevError with status None to
 DatevMaybeCreated, and the curl transport raises status None for ALL curl failures (it never reads proc.returncode). t1.py:
 connect refused (curl 7), TLS handshake fail (curl 35) -> DatevMaybeCreated "SSO/curl fehlgeschlagen: curl: (7) ..." although nothing was sent.
 Correct maybe: reset after body (56), 502, python 40 s kill (status None, "Zeitüberschreitung"), curl 28. 408 is a plain DatevError (fine).
 Host effect (core/api.py:2221): _datev_created_unlinked[session] is set -> re-filing refused ("NICHT erneut ablegen") until force_refile.
 --retry-connrefused is now also gone for POST, so a transient connect-refused (DATEV service restart between upload and create) now hits this path.
 Fix: transport raises DatevNotSent (DatevError subclass, status None) for curl exit 5/6/7/35/51/58/59/60/77 (check proc.returncode); create_document re-raises it as plain error.
R4-2 LOW  curl exit code ignored -> a truncated response is returned as complete. t1.py: server sends 200 + Content-Length 1000 but 13 bytes then closes (curl 18):
 get_document_file returns b'%PDF-1.4 part' without error. Effects: writeback read-back after a successful PUT stores sha256(truncated) as the new baseline
 (next write-back falsely conflict_content); a truncated guard read only yields conflict_content (safe). POST 201 truncated -> DatevUnparseableResponse (correct).
 Fix: if proc.returncode not in (0,) and status != 0 -> DatevError("unvollständige Antwort (curl N)").
R4-3 LOW-MED  asymmetric unknown-outcome handling for PUT. t3.py: update_structure_item times out after the PUT left -> writeback returns
 {"ok":False,"verdict":"error","error":"Zeitüberschreitung ...","backup_path":...}: indistinguishable from a refused write; DATEV may already hold the edit
 (next write-back then reports conflict_changed, safe, but the user is told "failed" and a local save is offered as if nothing changed).
 Also: PUT (idempotent), DELETE and POST /document-files are no longer retried at all (r3 removed --retry for everything but GET/HEAD) - a retry of the same PUT is safe.
 Fix: verdict "maybe_written" for status None/>=500 after the PUT (host warns "in DATEV pruefen"), and/or one client-level retry of the identical PUT.
R4-4 INFO  validate_base_url policy gaps (t2.py): accepts 'https://ho st', 'https://host ' (trailing space), U+200B/U+00A0, '%2f', backslash hosts, ':0', 'host:', 'a..b', '-host'.
 curl rejects them ("URL rejected"), so there is NO TLS-trust/redirect bypass (is_loopback needs the exact names; 'localhost.', '127.1', '[::ffff:127.0.0.1]' fail closed),
 but connect() then succeeds with feature None ("connected": false, get_info exception swallowed) without naming the bad address.
 Fix: also require a hostname matching [A-Za-z0-9.-]+|[IPv6] and no whitespace. Uppercase scheme, userinfo, fragments/queries, ports 65536/abc, '[::1' are handled correctly.
 (pre-existing, host side: infra/settings._coerce silently drops a non-https dms_base_url -> falls back to the default host.)
Docs nit: build_curl_args docstring still says "one retry let a transient drop self-heal" (now GET/HEAD only).

## Checked, no finding
 - ids: 1..2**63-1 enforced in client + writeback, 2**63 rejected, "0012" -> 12, whitespace/bool/float/fullwidth rejected; uppercase GUID accepted (body + Location), braces/urn/dashless ->
   created-unlinked (not a realistic DATEV format); a valid body id beats a truthy error field (documented). Location ".../structure-items" -> unlinked (safe direction).
 - writeback order: sid validated -> backup written -> upload -> PUT; backup_failed returns before any upload; a backup left behind by a later failure is the server-now bytes (a
   prior successful PUT changes change_date_time, so the retry returns conflict_changed BEFORE the backup file is rewritten).
 - 401/license/3xx/4xx on POST are not maybe_created; 5xx, 502, timeout, reset are; python backstop kill after POST = maybe_created (t1 "hang").
 - SSO/Negotiate: --retry is unrelated to the 401 probe/replay (file body replay unchanged); recipe doc has no transient needing retry on writes.
 - merged exports (DatevMaybeCreated, DatevUnparseableResponse), README (both paragraphs kept), wheel contents/metadata OK; version still 0.1.0 (R3-7 known).

## Mutation round (37 new mutants on r2/r3/PR1 code): 34 killed, 3 survived
 - Location last-segment `_GUID_RE.fullmatch` -> `.match` survives (test gap: Location ".../<guid>junk" not asserted).
 - `proc.kill()` in the TimeoutExpired branch removed survives (no test asserts the curl process is killed on timeout, only that DatevError is raised).
 - maybe_created result's `http_status` (e.status -> None) survives (not asserted).
