# datev-dokab audit round 5 (PR#2 8f8151d + PR#1 merged; worktree $SCRATCH/dd_r5)
Suite: 459 passed on 3.12/3.13/3.14; `python -W error` import of all submodules OK on 3.12/3.13/3.14;
wheel builds, installs in a clean venv, `python -I -W error -c 'import datev...'` OK. No TODO/print/debug code.

## R5-1 (low) connect-phase timeout classified "maybe sent"
Repro: $SCRATCH/r5x/t3.py (listener with full backlog). curl rc 28 "Failed to connect ... after 15002 ms"
(time_connect=0, size_upload=0) -> transport raises plain DatevError (rc 28 is not in CURL_NOT_SENT) ->
create_document => DatevMaybeCreated / writeback => maybe_written although nothing left the host.
Safe direction (false positive only: user told to check DATEV, no auto-retry). Fix: add `-w "%{http_code} %{time_connect} %{size_upload}"`
(or match stderr "Failed to connect") and treat rc 28 with time_connect==0 as DatevNotSent.

## R5-2 (low) validate_base_url rejects a trailing-dot FQDN
Repro: validate_base_url("https://srv.corp.local.") and "...local.:58452" -> DatevError "ungültiger Hostname"
(empty last label). curl/DNS accept it. Everything else probed is accepted: single label, underscore, uppercase,
punycode, raw IDN, IPv4, [::1]. Zone-id `%25` rejected by design. Fix: `host.rstrip(".")` once before the label loop.

## R5-3 (info/doc)
- README documents NotSent/maybe_written/backup_failed/maybe_created/created+linked, but not `DatevUnparseableResponse`
  (exported in __all__, drives created-unlinked) nor the key name `created_unlinked`; no CHANGELOG file exists;
  no `py.typed` although the package is annotated (wheel contains none).
- with_get_retry ignores Retry-After (fixed 2 s, one retry; reproduced r5x/t5.py) - acceptable.
- After maybe_written the host keeps the OLD baseline (core/api.py: only res.ok updates it); a later retry sees
  conflict_changed -> safe. Host UI (App.jsx) handles the extra keys via the generic non-ok branch + saveFile(); OK.
- Failed GET read now costs 2 x 30 s (observed 62 s) before DatevError instead of silently returning a truncated body: intended.

## Not reproducible / verified OK
curl rc table: 7/35(garbage TLS)/6 -> NotSent (reproduced 35), 52 empty reply, 56 reset, 18 partial GET -> DatevError retried once, POST 200+partial body returned as response (parser decides). rc 55 (TLS1.3 client-cert alert after request) conservatively "maybe". 

## Mutations (see list below)
29 mutations on round-4 code (harness r5x/mut.py, results r5x/mut.out); 22 killed, 7 survived:
- #6 `rc not in (0,)` vs `(0, None)` - equivalent (returncode never None after wait).
- #10/#11 closing `ef`/`sf` when Popen fails (fd leak on the NotSent path) - real test gap, no behavioural bug found.
- #16 dropping DatevAuthError from the maybe_written exclusion - equivalent (401 < 500).
- #21 harmless dummy-assignment mutant - equivalent.
- #23 removing `\\` from the rejected-char list in validate_base_url - test gap (only % and ; covered).
- #26 removing unicode category Cf from the rejection (zero-width chars in host) - test gap.
- #28 DatevNotSent keeping a caller-supplied status (contract says always None) - test gap.
