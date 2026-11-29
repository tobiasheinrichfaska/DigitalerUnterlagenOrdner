# datev-dokab audit round 13 (FULL) - NOT CLEAN (1 low defect, 10 real mutation survivors)
State: PR #2 @220326ed802c1a730c0b1c46b481678284a4e59d (refs/pull/2/head, rev-parse verified, worktree $SCRATCH/dd_r13, git status clean after all runs). PR body (50 commits / 1305 tests / 6 jobs / 40 tests in r12_secrets) accurate; 6/6 check runs success.
## Run
- pytest 1305 passed on 3.12/3.13/3.14 with -X dev -W error -W error::ResourceWarning (private TMPDIR, 3 parallel). Wheel `pip install .` in fresh 3.12/3.13/3.14 venvs: 10 submodules import under `python -I -W error -X dev -W error::ResourceWarning` from /, __all__=9.
- Host (25 files mentioning datev) against this head via PYTHONPATH (path verified): 504 passed, 5 skipped, 1 failed = tests/test_acceptance_features.py::TestCompression::test_variants_persist... (belegtool_compress rasteriser call-count; unrelated to datev; passes 3/3 when re-run alone, with this head and with main = flaky under load).
- Per-commit spot check (every 9th commit, 6 commits): all green (101 ... 1251).
- SPDX header on all datev/*.py + tests/*.py; CLA paragraph verbatim in host CONTRIBUTING; standalone boundary test green.
- Secret redaction (7ffd63e): leak1 (34 hostile base_url shapes), leak2 (400k random shapes, secret in userinfo/path/query/fragment/port), leak3 (real curl transport with fake curl: Basic creds in DatevConfig; argv, stderr, timeout __context__ TimeoutExpired argv, traceback.format_exception), leak4 (12 hostile config files incl. password inside bad JSON/UTF-16/latin-1/deep nesting/bigint: str, repr, traceback chain, log records). Result: password never reaches str/repr/traceback/log; argv carries no Authorization/-u secret ("-u :"); config errors contain only decoder position text. grep of all f-strings/raise/logger/diag/exc_info: no other credential path.
- Mutations: 150 fresh AST mutants (new operators: bool-const flip, arith swap, stmt->pass, raise->pass, str drop-first-char, slice+1, except-narrow, boolop operand drop, return not/None, None->0; seed 13, 1552 candidates, harness $SCRATCH/r13x/mut13.py): 117 killed, 33 survived. 23 equivalent (log/diag/message text, unused defaults, duplicate feature=None) justified in the list below; 10 real.
## Findings
### R13-1 (LOW) _url_hint is unbounded: the R12-1 fix lost the old raw[:60] bound
Repro: validate_base_url("https://"+"a"*100000+":99999") -> DatevError of 100062 chars; "x"*500000+"://h" -> 500066 chars (scheme echoed). Host puts str(e) in UI/log. Fix: truncate scheme and host (e.g. [:60]) in _url_hint; add a test len(str(e)) < 200.
### R13-2 (LOW, test gaps; 10 real survivors, each reproduced with $SCRATCH/r13x/tm13.py: full suite green with the mutation)
a. inapp.connect: `.get("feature")` -> `.get("featureX")` survives (connect(client=fake) feature/connected never asserted).
b. endpoints: "domains": ("GET",..) -> ("ET",..) survives (list_domains method never asserted).
c. transport.make_curl_sso_transport default allow_self_signed False -> True survives (no test pins that the DEFAULT verifies TLS, i.e. no -k).
d. config.is_loopback: `except ValueError: return False` -> True survives (unparseable URL would get -k).
e. client.list_documents default filter=None -> 0 survives (default call URL never asserted: would send ?filter=0).
f. inapp.file_document success result key "http_status" survives (r12 pinned only the created_unlinked one).
g. synthetic_pdf: content stream "BT /F1.." -> "T /F1.." survives (stream content never validated; only the %PDF shell).
h. transport: default `curl=None` -> 0 survives (default system32 path never exercised through make_curl_sso_transport()).
i. inapp._same_id: dropping `a is None` survives (_same_id(None,"None") would be True).
j. inapp._current_user_sid: subprocess.run text=True -> False survives (bytes -> except -> None; Windows-only, untested on Linux).
Equivalent (justified): log/diag text and removed logger calls (client 307 msg, inapp 503/492/497/750/447/371, config 69, _log 33), error-message-only strings (client 209, endpoints 42, inapp 193/196/200 labels, transport 259), unused Accept defaults (client 97/130: every caller passes accept), duplicate `feature = None` (inapp 386/391: except branch re-sets it), transport body=None default (client always passes body), sid_match first operand (inapp 730: second operand + equality decide), settings=None default (`settings or {}`).
### Info
- I1: userinfo without a username whose password contains / ? # is parsed by urlparse as the HOST (https://pw?x@h -> "https://pw"); the hint then shows it. Inherent to scheme://host.
- I2: json.JSONDecodeError.doc (full config text incl. password) stays on e.__cause__; never printed by traceback/str/log, only reachable by code that introspects the cause.
- I3: curl stderr is echoed unbounded in "SSO/curl fehlgeschlagen: ..." (no secret; curl messages are short).
## Verified, no regression
backup-before-upload ordering and atomic backup, R10-1 401/407 rule, config never from CWD, strict-bool verify_tls, curl rc classification, with_get_retry, repr without password, README has no runnable Python examples (pip lines + result-dict literals match code), CHANGELOG/PR numbers accurate. Host call sites (core/api.py str(e), probe_gui load_config in try) compatible.
Verdict: NOT CLEAN under the owner definition (R13-1 + R13-2). No functional product defect beyond R13-1.
