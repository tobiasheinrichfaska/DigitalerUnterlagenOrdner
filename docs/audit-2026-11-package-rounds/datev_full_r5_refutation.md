# datev-dokab round 5 refutation (read-only; worktree dd_r5 @9b7d306)

## R5-1 connect-phase timeout = "maybe sent": CONFIRMED (not refuted). Fix it.
Reproduced again (r5x/t3.py): rc 28 "Failed to connect ... after 15002 ms: Timeout was reached", 15 s -> plain DatevError
-> create_document => DatevMaybeCreated. Harm is real, not cosmetic: the host treats maybe_created as "do not refile in this session",
so a user whose DATEV server was merely unreachable (the most common failure on a terminal server) is blocked from retrying.
Fix design (robust): extend the write-out to `-w "%{http_code} %{time_appconnect} %{size_upload}"` (curl.exe shipped from Win10 1803 = 7.55;
time_appconnect since 7.19, size_upload ancient; numbers always printed C-locale "0.000000"). On failure curl still prints them (verified: "000 0.000000 0.000000 0").
Parse: tokens = status_text.split(); status = int(tokens[0]) (the current `[-3:]` slice MUST change, it would read "0 0"). Rule: status==0 and rc==28
and time_appconnect==0 (TLS handshake never completed => request bytes cannot have been sent; covers connect timeout AND handshake stall)
=> DatevNotSent. If fields missing/unparseable => stay conservative (DatevError). Prefer appconnect over time_connect (also covers TLS-stall);
do NOT match stderr text: the wording differs between 7.x ("Connection timed out after N milliseconds") and 8.x ("Failed to connect ... Timeout was reached").
Proxy case: appconnect is for the target TLS, still 0 => safe. Tests: transport with fake curl script writing "000 0.000000 0.000000 0"+rc 28 => NotSent;
"000 0.01 0.05 120"+rc 28 => DatevError (maybe); garbage status => DatevError.

## R5-2 trailing-dot FQDN rejected: CONFIRMED regression. Fix it.
validate_base_url did not exist on main (9d57650) nor PR#2's earlier head (34bda44); main's dms_base_url took any urlparse host, so
"https://srv.corp.local." worked before and is now rejected (both with and without port; dms_base_url silently falls back to the default
host - worse than an error). Fix: `host = host[:-1] if host.endswith(".") else host` (ONE dot only; "a.." and "." still rejected by the empty label;
bare "." -> empty host). Keep returning the original netloc. Tests: accepts "srv.local." and "srv.local.:58452"; rejects "srv.local..", "https://.", "https://.:1".

## R5-3 docs
- README: add DatevUnparseableResponse (exception tree, and that create_document maps it to created_unlinked) and the result keys
  created_unlinked / linked: CONFIRMED worth a few lines.
- CHANGELOG.md: yes, create a short one (Keep-a-Changelog style, a single "0.2.0" section summarising R1-R5 behaviour changes: NotSent,
  maybe_created/maybe_written, backup_failed, created_unlinked, base_url policy, GET retry in Python, truncated-GET error). pyproject still says
  version 0.1.0 => bump to 0.2.0 together with the tag (the pin in the host requires the tag).
- py.typed: only 38 annotation hits across 12 modules, no mypy run in CI => package is partially typed; shipping py.typed would assert
  guarantees nobody checks. REFUTED as a needed fix: skip (or add only after a mypy pass is green in CI).
- Retry-After ignored: accepted.

## Mutation gaps (all four need tests; none is an equivalent mutant)
1. fd close on Popen failure (#10/#11): test monkeypatching subprocess.Popen to raise OSError, count open fds / assert sf/ef closed (e.g. wrap open
   with a recorder) and DatevNotSent raised + temp files removed.
2. Backslash rejected (#23): parametrised "https://a\\b", "https://srv\\@evil".
3. Cf in host (#26): "https://srv​.local", "https://srv‮.local" (the existing space/control tests do not cover Cf).
4. DatevNotSent status contract (#28): DatevNotSent("x", status=500).status is None.

## Verdict / round 6?
R5-1 and R5-2 are small and local; R5-1 changes the stdout parsing of every request, so it is the only item with non-trivial blast radius.
No round 6 of full audit needed IF: (a) fixes + the 4 mutation tests + R5-1/R5-2 tests land, (b) suite green on 3.12/3.13/3.14 and the
Windows CI job (the curl write-out parse is the thing that only a real curl.exe run verifies - run the existing t3-style listener test on windows-latest),
(c) rerun the 29-mutation harness: expect only the 3 genuinely equivalent survivors (#6, #16, #21) and the new write-out mutants killed.
Then a focused delta review of only the transport.py parse diff (not a full round) and declare clean. Rounds have converged: R5 found 0 high/medium.
