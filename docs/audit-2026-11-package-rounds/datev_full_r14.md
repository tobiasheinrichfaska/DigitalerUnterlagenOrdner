# datev-dokab audit round 14 (FULL) - NOT CLEAN (1 low defect with leak, 1 low API-hardening, test gaps)
State: PR #2 head d116913ecd3160d93f3839dd3a2b6f3f0a30c6f5 (fetched refs fix/hardening-audit-r1, rev-parse verified, detached worktree $SCRATCH/dd_r14, git status clean after all runs).
## Run
- pytest 1338 passed on 3.12/3.13/3.14 with -X dev -W error -W error::ResourceWarning; 3 concurrent sessions on the SHARED system tmp: 3x 1338 passed.
- Wheel build (pip wheel .) -> 10 submodules + metadata + LICENSE/COPYING; install in fresh 3.12/3.13/3.14 venvs, `python -I -X dev -W error -W error::ResourceWarning`: all submodules import, __all__=9.
- Host (25 tests/*.py mentioning datev incl. test_datev_coreapi/provenance_roundtrip) via PYTHONPATH (path verified = worktree): 505 passed, 5 skipped, 0 failed (the known flaky variants test passed).
- Per-commit spot check (every 11th, 5 commits, py3.13): green under the repo's CI command at that time; commits c16bad6 and 6032ba9 are RED only under `-W error` (test-code warnings fixed later; CI began using -W error in round 6) = info, not a defect.
- PR body: 54 commits (rev-list origin/main..HEAD = 54), 1338 tests, 6 CI jobs all success on d116913: accurate. One wording slip: "Round 13 applied (3 commits: 0270eee, 028ba15, d116913's parents)" - round 13 is 4 commits (0270eee, 028ba15, 60a1b3c, d116913).
- SPDX header (2 lines) on every datev/*.py and tests/*.py; CLA section of CONTRIBUTING.md identical to the host copy (diff only a trailing blank line of my extraction). README has no runnable Python (pip lines verified; result-dict literals match code). CHANGELOG test counts (1338/1305) accurate.
- Mutations: 170 fresh AST mutants (new operators: compare flip, int+1, and/or, kwarg drop, if-negate, not-removal, str append, defaults, dict-key drop, str-method removal, except removal, index shift; seed 14, 1645 candidates, harness $SCRATCH/r14x/mut14.py): 169 applicable, 140 killed, 29 survived (triage below).
## Findings
### R14-1 (LOW, real, reproduced) _url_hint still leaks a password fragment when the password contains '@' followed by '/', '?' or '#'
The R13-I1 fix only triggers when an '@' lies OUTSIDE the parsed netloc. A password with '@' then '/' ends the netloc inside the password, so '@' IS in netloc and the old branch shows urlparse's host = text between the password's '@' and '/':
  validate_base_url("https://user:abc@MIDDLESECRET/tail@host.example") -> "Ungültige DATEV-Adresse https://middlesecret: nur https ohne Zugangsdaten erlaubt."   (same for ?  and #, http scheme, and with :99999)
Repro: $SCRATCH/r14x/leak_hint.py <worktree>; fuzz $SCRATCH/r14x/fuzz_hint.py (60k cases, windows of the secret, finds 117 leaking cases with '@' in the url).
Why tests miss it: test_property_a_secret_over_a_hostile_alphabet_never_appears checks only the two sentinels at the ENDS of the secret, never the middle (where the leaked text sits). The CHANGELOG/PR claim ("never anything before an @") is scoped to '@' outside the netloc, so it is true as worded but the guarantee "a secret never appears" is not.
Fix (verified in a copy: 1338 tests pass, MIDDLESECRET cases show https://host.example): in _url_hint use the tail branch whenever "@" in raw; if "@" in p.netloc and tail: return f"{_cut(p.scheme)}://{_cut(tail)}" (scheme is clean), else the existing <Zugangsdaten entfernt> form. Strengthen the property test to check every 4-char window of the secret.
### R14-2 (LOW, API hardening, reproduced; partly documented as "known") unguarded urlparse leaks the netloc incl. userinfo through its ValueError
urlparse raises ValueError("netloc '<netloc>' contains invalid characters under NFKC normalization") for e.g. a '℀' in the netloc; the text contains user:password. Unguarded sites: config.self_signed_allowed (line 227), master_data_base_url / iam_base_url (called by DatevConnectClient.__init__):
  self_signed_allowed({}, "https://user:SECRETPW℀@host/x") -> ValueError "netloc 'user:SECRETPW℀@host' contains invalid characters..."
  DatevConnectClient(DatevConfig("https://u:SECRETPW℀@h/datev/api/dms/v2"), tr) -> same.
Reachability: NOT reachable from the in-tree host call sites (inapp.connect passes only validate_base_url-checked/default URLs; probe_gui passes dms_base_url() output; the user-typed probe field is the user's own text). CHANGELOG already says self_signed_allowed is "known, not changed" but not that the message carries the credentials. Fix: wrap the three urlparse calls like is_loopback (catch ValueError, raise/return OUTSIDE the except block) or document that the client constructor requires a validated URL.
### R14-3 (LOW, test gaps; 29 survivors, 13 real, rest equivalent) - each reproduced as "full suite green with the mutation"
Real (behaviour not pinned):
 a. inapp 443 `1 <= dfid <= MAX_ID` -> `1 < dfid` (server document_file_id == 1 would be ignored)
 b. inapp 298 _same_id: dropping .strip() (padded "5 " vs 5)
 c. transport 81 parse_header_dump no-status-line start (-1 -> -2)
 d. client 281 create_document: dropping lstrip("﻿")/strip() (BOM body: json.loads raises -> would be unparseable)
 e. transport 298 cleanup `except OSError: pass` removed (a failing os.remove, Windows sharing violation, would propagate)
 f. client 174 get_document_raw Accept header text
 g. inapp 762 whoami argument list (Windows-only, mocked run)
 h. transport 90 header key .strip()
 i. inapp 195/200/205, client 209: the German message labels ("Domänen-ID", "Ordner-ID", Bezeichnung/Dateiname, "Mandant ... nicht gefunden") - R8 CHANGELOG documents these labels
Equivalent (justified): inapp 249/250 minute/second `<= 59` -> 60 (fromisoformat rejects minute/second 60 on 3.12-3.14, checked) and hour `<= 23` -> 24 (only matters on 3.14, where the existing T24:00:00 test kills it; survives on 3.13 because fromisoformat itself rejects); inapp 743/745/751 (diag-only duplicate of the ownership comparison; the real decision is is_my_checkout); client 154 kwarg accept (default is the same value); config 171 rsplit index (netloc has no '@' there, [0]==[-1]); config 134 extra char X (alnum already allows it); client 301 maxsplit 1->2 (same first element); transport 223 mkstemp prefix (leak tests glob datevprobe_*; the mutant removes files just as well); config 71/80 log text; endpoints 39 message text; config 148 message text.
### Info
- I1: PR body round-13 line miscounts commits (see above). I2: early history commits are red under -W error (see above). I3: with the R14-1 fix the hint for `https://user:pw@host` changes nothing (still https://host).
## Verified, no regression
backup-before-upload ordering and atomic backup (tmp in same dir, fsync, os.replace, cleanup on BaseException), R10-1 401/407 rule, curl rc/status table (NotSent set, 28 with appconnect 0 and size 0), config never from CWD, strict-bool verify_tls, with_get_retry (GET/HEAD once), repr without password, no Authorization/-u secret in argv, curl stderr capped at 500 after read (no redaction exists on that path, nothing to cut), load_config chain dropped (cause/context None), no secret in any logger/diag/f-string (grep of all), host call sites (inapp.connect, probe_gui) only pass validated URLs.
Verdict: NOT CLEAN under the owner definition (R14-1 real leak of a password fragment into a host-visible message; R14-2; R14-3 test gaps).
