# datev-dokab r1 refutation (origin/main 9d57650, worktree $SCRATCH/dd_r1; PR #1 branch untouched)
Re-ran repro.py + leak.py: every reproduction holds (A..L). Verdicts are about REACHABILITY / severity under the real model:
per-user TS desktop, trusted internal DATEV server, host wraps writeback/file/capture in `except Exception`, but the persisted
`provenance` inside a received .belegtool IS untrusted input (host gates it with valid_provenance before write-back).

| id | verdict | honest severity | note |
|----|---------|-----------------|------|
| D-1 | CONFIRMED | Medium-High (reliability), Low (confidentiality) | see below |
| D-2 | CONFIRMED (hardening) | Low | PUT 204 documented (recipe s.5); 2xx envelope seen only on GET; 3xx impossible w/o proxy. Host also saves local copy, so no data loss, only a false "synced". |
| D-3 | CONFIRMED | Medium (ops) | silent fallback to placeholder host; status() shows base_url/config_present, so diagnosable but not obvious |
| D-4 | ACCEPTED-RISK | Low | urllib transport only used by tools/datev_probe in Basic mode (probe_gui.py:237); base_url is config-trusted; SSO path (curl) pins https + proto-redir. Optional 6-line no-redirect handler |
| D-5 | REFUTED as live bug (defensive nit) | Info | v3.11.2 fix was the structure-item `id` as numeric string (already handled: int(structure_item_id) in PUT, str fixtures). Live-derived fixture tests/test_datev_inapp.py:247 + recipe s.4 show `document_file_id` is INT; capture_provenance already coerces. Failure mode would be safe anyway (no_structure_item -> filesystem save). Cheap `_same_id` ok to include |
| D-6 | ACCEPTED-RISK | Low | 201 with neither body nor Location contradicts recipe s.4; curl path lowercases Location. Cheap fix ok |
| D-7 | CONFIRMED | Low | probe+Basic only; 1 line |
| D-8 | CONFIRMED | Low | robustness only (hostile/odd server not in model) |
| D-9 | CONFIRMED | Low | GUID+"\n" is %0A-quoted in URL, backup name sanitized -> harmless 404; fullmatch is free |
| D-10 | CONFIRMED | Low | "²" crash only via odd checkout folder / server id; caught by host |
| D-11 | CONFIRMED (crash part) / ACCEPTED (name-only owner) | Low | name-only ownership is the documented, DATEV-ticketed decision (CLAUDE.md); wrong verdict is never an overwrite |
| D-12 | ACCEPTED-RISK + small fix | Low | fallback is NECESSARY: live TS has 0 IAM records linked to the SID (CLAUDE.md), `user` is mandatory in DocumentCreate. Real side effect: `_is_my_checkout` feeds the fallback user's id as my_dms_id, so a checkout by that arbitrary first-active person reads CHECKED_OUT_SELF instead of LOCKED (still no API write; only message + local save). Fix: pass my_dms_id only when matched via SID |
| D-13 | ACCEPTED-RISK | Low | ids from .belegtool pass valid_provenance (GUID/digits) so `..` cannot come from the file; Location comes from the trusted server. Optional guard in client |
| D-14 | ACCEPTED-RISK | Low | trusted internal server; curl --max-time 30 bounds it |
| D-15 | ACCEPTED-RISK (document) | Low | -k is required operationally (self-signed DATEVconnect); add one README sentence |
| D-16 | REFUTED/ACCEPTED | Info | file name = guid+file_id; a retry after failed PUT rewrites identical server bytes (server unchanged); next successful write-back has a new file_id -> new name. Only a crash mid-write could truncate. Belongs to PR #1 follow-up, not here |
| P-1 | CONFIRMED | Info | CI matrix 3.10/3.12/3.13/3.14 (host CI runs 3.12/3.13/3.14) |
| P-5 | ACCEPTED | Info | frozen exe (real deployment) reads next to exe; site-packages case is dev only; mention in README |

## D-1 detail (the one worth fixing first)
Verified: leak.py "fd growth after 50 calls: 200" (4 fds/request: out,hdr,status,err; `mkstemp()[1]` drops the fd; int has no finalizer) and
"leaked temp files: 5" when the body write raises before the `try`. Real chain: host builds ONE curl transport per connect epoch
(inapp.connect) and every DatevConnectClient call (info, get_document, list_clients (60 s cache), file_document, writeback x ~6 calls) goes through it,
so it IS the production path, not only the probe.
Windows consequences: (a) os.remove of a file with an open CRT handle -> PermissionError WinError 32 (CRT _open opens without FILE_SHARE_DELETE;
standard documented Windows behaviour, mkstemp docs: "caller is responsible for closing the file descriptor") -> swallowed by `except OSError: pass`, so
`datevprobe_out_*` (downloaded client PDF) survives in the user's %TEMP% (per-user profile on the TS -> confidentiality impact low, disk hygiene real).
(b) MSVC CRT default limit 512 open fds (_setmaxstdio) -> ~125 DATEV requests in one process, then os.open/open fail PROCESS-WIDE with EMFILE
(also .belegtool save, temp files, not just DATEV). Both Windows points are not verifiable on this Linux box; Linux growth is proven. Severity Medium-High
because the failure is process-wide and delayed, Low for confidentiality.
Fix (backward compatible, no signature change): helper `_mk(prefix)`: `fd,p=tempfile.mkstemp(prefix=prefix); os.close(fd); return p`; create ALL files
(incl. body) inside the `try`, tracked in a list so `finally` removes whatever exists; optionally a private `tempfile.mkdtemp(prefix="datevprobe_")` and
`shutil.rmtree(ignore_errors=True)` in finally (also fixes ordering/hygiene). Add tests: fd count stable over 20 fake-curl calls (skip if no /proc/self/fd;
use a fake curl script like r1/fakecurl.sh), and no leftover files when body is not bytes.

## Suggested single PR "hardening r1" (separate from PR #1), one commit per group, tests first
1. transport: D-1 (+ pre-try cleanup), D-7 (lowercase header keys in urllib transport), D-4 optional (no-redirect opener, https-only unless loopback).
2. config: D-3 (utf-8-sig; detect FF FE/FE FF -> utf-16; catch OSError+ValueError; require dict; log warning with file name; base_url isinstance str), P-4 duplicate import.
3. client: D-2 (update_structure_item/delete_document accept only 200-299 AND run the 2xx envelope check when body non-empty JSON; 204 empty OK; 3xx -> DatevError),
   D-8 (`str()` coerce error/description), D-9/D-10 (fullmatch, `[0-9]+` ASCII via re.fullmatch), D-6 (file_document: no id -> ok False + `created:True`, error text; host shows it), D-5 `_same_id` str-compare.
4. inapp: D-11 crash guards (isinstance dict for checkout_user, str() sid), D-12 (my_dms_id only when SID-matched).
5. docs/CI: README security notes (D-15 -k scope, D-12 first-active fallback, P-5), CI python matrix (P-1), pyproject classifiers (P-2).
Skip: D-13, D-14, D-16 (document only). All changes keep existing public signatures; 100 baseline tests must stay green; then tag v0.1.1 and bump pins in host requirements.txt + CI raster-parity.
