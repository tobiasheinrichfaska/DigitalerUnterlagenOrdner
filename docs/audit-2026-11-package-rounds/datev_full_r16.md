# datev-dokab PR #2 @64507b8 - audit round 16 (full)
Verified: refs/pull/2/head = 64507b8e83a6; fresh detached worktree; 62 commits (PR body ok).
Run: 1469 tests (3.12, 3.14: 1469 passed; 3.13 w/o pikepdf: 1468 passed + 1 skipped = the pikepdf-only synthetic-PDF test, also skipped in CI)
under -B -X dev -W error -W error::ResourceWarning on cold caches; `python -W error -X dev -m compileall` and compile() of all 58 .py: clean on 3.12/3.13/3.14;
3 concurrent sessions green; wheel build + `python -I -W error -c import ...` of every module + all __all__ names ok; SPDX on all files; CLA section byte-identical to host;
no host imports; host DATEV tests (25 files incl. coreapi/provenance/probe guard: 506 passed, 5 skipped) green against this head; host has no matcher for the DATEV address texts (placeholder text shows as plain German, fine).
README has only install fences (nothing to run); CHANGELOG/PR body numbers (62 commits, 1469, 6 jobs) match.
Mutations: 175 fresh AST mutants (seed 16; new operators ifneg/dropraise/boolleft/idx/argswap/dropif/aug/dropcb/chain + slice/exc/str/int/cmp/bool), 39 survived (all listed below).

## R16-1 (low, hardening; not reachable in-app, all in-app header values/methods are constants) CR/LF in header VALUES and METHOD pass build_curl_args
R15-F2 validated header NAMES only. build_curl_args('GET','https://h/x',{'Accept':'a\r\nX-Injected: 1'}) and method 'GET\r\nX-MethodInj: 1' are accepted and curl really sends the extra
headers / a request-line split (repro: $SCRATCH/r16/inj.py + srv.py -> req.log shows "X-Injected: 1", "X-MethodInj: 1 /x HTTP/1.1"). A NUL in a value/method makes Popen raise ValueError
(not DatevNotSent/DatevError; with_get_retry does not catch it). CHANGELOG sentence "-X values ... cannot be taken for options" is true but misses request-line injection.
Fix: in build_curl_args refuse any header value / method containing CR, LF or NUL (and non-token method) as DatevNotSent.
## R16-2 (low, hardening; unvalidated library/probe base_url only) curl URL globbing duplicates a request
`--globoff` is missing. build_url('https://127.0.0.1:48443/{a,b}','/documents') + POST -> curl sends TWO POSTs (/a/documents and /b/documents), reproduced against a local TLS server.
Path params/query are quoted, so only a base_url with { } [ ] (DatevConfig/probe_gui typed value; validate_base_url strips the path so in-app is safe) reaches it. Fix: add "-g"/"--globoff".
## Info
I-1 curl inherits HTTPS_PROXY/https_proxy (no --noproxy): reproduced (traffic goes to the env proxy). Accepted/undocumented; consider a README line.
I-2 history: 8ece630, 2100c25 (and 3ba3f9f, already stated in PR body) are red on a cold cache under -W error (SyntaxError invalid escape '\;' in tests/test_datev_r15_at_sign.py, fixed only in 64507b8); 149e063 and 9bc31c5 green. Squash-merge makes it moot.
I-3 urllib transport accepts file:// (reads local files) besides http:// (README documents "does not enforce https"; probe-only).
## Mutation survivors (real test gaps, all reproduced by editing a copy and running the full suite: 1469 passed)
M1 inapp.build_create_payload default domain_id=1 -> 2.   M2 client.update_structure_item return key "raw_body" renamed.   M3 client PUT content_type "application/json" -> "application/jso".
M4 inapp.connect(settings=None): `(settings or {})` -> `(settings)` (AttributeError on the no-settings path, never exercised).   M5 inapp.writeback `get_document(...) or {}` -> no default (a `null` document body then yields verdict error instead of conflict_content).
M6 transport.make_urllib_transport timeout 30->31.   M7 config._HINT_SCHEMES "ftps"; _safe_host IPv6 alphabet without '.' (embedded IPv4); inapp:449 and :716 `except Exception` narrowed (resolve-failed / _safe_users fallbacks untested).
Equivalent (justified): inapp._checked_date clock check (killed on 3.14, on 3.12/3.13 fromisoformat rejects the same values) and `<=59`->`<=60` (fromisoformat rejects :60); config:180 raise removed (the next isspace/Cc check refuses the same input, message only);
config:179 `<32`->`<=32`; "Zl"/"Zp" categories (isspace already true); inapp:475/738 `x or x` forms only change a None case to the same refusal; inapp:530 "doc" fallback name; all message/log/docstring string mutants (init:3, _log:3/26/33, client:112/119(killed? no: 119 survived=BOM message comment variant not the lstrip; the lstrip mutant is killed)/217/239, config:66/76/206/208/243, endpoints:3, inapp:41/199/274/467/503/710, provenance:76, types:43).
## Verdict: NOT clean by the owner definition (R16-1, R16-2 are real, reproduced, low; M1-M7 pin-able gaps).
