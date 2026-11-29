# datev-dokab PR #2 @149e063 - full audit round 15 (read-only)  => OBJECTIONS (not clean)

Run: 1372 passed on py3.12/3.13/3.14 (-X dev -W error -W error::ResourceWarning), 3 concurrent sessions green, wheel build +
`python -I -W error -c "import datev, datev.inapp, datev.transport"` ok, host tests (83 passed, 2 skipped + 12 further host files) green
against this head, per-commit spot check (1778152, 89073fa, 9c9bb71, 0270eee, feb882f) green under -W error, CI 6/6 green,
PR body numbers (58 commits / 1372 / 6 jobs) and CHANGELOG counts match, CLA text identical to host CONTRIBUTING.md, SPDX headers present,
standalone boundary ok. Fresh leak search: 356,642 checks (42 URL shapes x ~1400 secret wrappers incl. U+FF20/FF0F/FF1F/FF03/FF1A, U+2100, tabs,
newlines, NUL, bidi, %40, backslash, IDN/punycode, IPv6, connect() with override and config file, __cause__/__context__/notes/traceback/log capture):
NO secret in any error/log. Residual "secret = text after last @": accepted on merit (syntactically the host; not a credential).

## F1 (low/medium, policy bypass on the SUCCESS path) credential-in-URL accepted, password used as hostname
`validate_base_url` only rejects `@` inside urlparse's netloc. A password followed by `/`, `?` or `#` before the `@` is accepted:
  validate_base_url("https://hunter2#@dokab.example") -> "https://hunter2"   (also "https://hunter2/@dokab.example", "...?@...")
  dms_base_url({"base_url": ...}) -> "https://hunter2/datev/api/dms/v2"
=> connect() goes to host "hunter2" (the password is sent as DNS name, Negotiate probe to that host); the real host is silently dropped.
Rounds 13/14 fixed only the error hint. Repro: $SCRATCH/r15/f1.py. Fix: reject any "@" anywhere in the raw value (hostnames never contain it).

## F2 (low, hardening) curl option injection through an unvalidated URL
`build_curl_args` appends the URL as a bare positional: a base_url starting with "-" (DatevConfig is public; probe_gui passes the GUI entry unvalidated)
becomes an option: base "-o/tmp/pwned" -> last arg "-o/tmp/pwned/info" (repro $SCRATCH/r15/inj.py). In-app path is validated, so only probe/library users.
Fix: `["--url", url]` or refuse a URL not starting with "https://" as DatevNotSent.

## F3 (low, host-side, not a regression) tools/datev_probe/probe_gui.py `connect()` calls `_make_client()` outside `_run`'s try; an invalid typed
base URL now raises DatevError (before: ValueError) into the Tk callback (silent in the windowed exe). Wrap in try/except -> messagebox.

## Mutation run: 150 fresh AST mutants (cmp/bool/not/bconst/int/str/if-swap/call-swap/dropkw/return-None/del-stmt/slice/except/binop; seed 15; all modules), 41 survived.
Real survivors (reproduced by script $SCRATCH/r15/repro_surv.sh + mut*.out), all test gaps, none a code bug:
 M1 endpoints "info": ("GET","/info") -> "/inf" AND -> ("GE",..) both survive: GET /info (the connect probe) is never pinned (URL or method).
 M2 transport.make_urllib_transport default allow_self_signed False->True survives (TLS verification default of the urllib transport untested).
 M3 types.DatevConfig.allow_self_signed default False->True survives (insecure default untested).
 M4 __init__.__all__ entry "DatevConnectClient" misspelled survives (`from datev import *` would raise; no test resolves every __all__ name).
 M5 config._safe_host `startswith("[") and endswith("]")` -> `or` survives (hint host check; one-bracket tail).
 M6 transport.parse_header_dump `and not startswith("HTTP/")` -> `or` survives (status line with ":" in reason phrase).
 M7 client.create_document Location `.split("#",1)` -> rsplit survives (Location with 2+ '#').
 M8 untested diag/log/message text: inapp:447/496(2x)/744/745 (diag breadcrumbs incl. same_dms_user), config:75 (logger.warning deleted), config:156 ("<kein Host>" -> None),
    config:130 ("-_" -> "-": underscore host label in hint), inapp:279/281/656/643("folder" alt key)/683/197/390, synthetic_pdf:31,35 (xref count / /Size off by one
    -> a PDF with a wrong xref count is not detected), inapp:764 (creationflags default, Windows-only).
Equivalent (justified): config:206 split->rsplit w/o maxsplit; transport:125 split->rsplit w/o maxsplit; config:179 `<32`->`<33` (space is rejected by the next check anyway,
 only the message differs); client:94 "utf-8"->"utf-" (codec alias, same codec); inapp:204/197 `what` label unused when `label` given; docstring mutations
 (config:54,251, _log:20, types:63, client:54, inapp:274/720, synthetic_pdf:9, transport:113); __init__/endpoints str keys that fail loudly are killed.
Per the owner definition (complete audit finds an objection) this state is NOT clean: F1 is a real behaviour bug; F2/F3 hardening; M1-M7 pin-able gaps.
