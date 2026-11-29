# datev-dokab round 7 - refutation (PR #2 @5ace5ed, worktree $SCRATCH/r7wt)
Re-ran r7x/t1.py + t4.py: every repro reproduces. None refuted; severities hold (all low). Host: core/api.py datev_file/datev_export pass
folder_id/register_id/domain_id/document_date/fiscal_* STRAIGHT to svc.file_document with no validation (webui sends Number(x)/ISO date from
server-listed options, but the bridge is untrusted input; client_guid is resolved or taken from the dialog list). Every svc call is wrapped
in `except Exception` (writeback L~2030, file_document) -> raw exceptions become {ok:false,verdict:"error"}, never cross the bridge.

R7-1 CONFIRMED (the README L109 + CHANGELOG L34-35 claim is false for domain/folder/register). IMPLEMENT (not weaken): orphan uploads are real harm.
  Design (backward compatible, all in file_document's pre-upload build_create_payload call, so errors are raised BEFORE upload):
  - build_create_payload: domain_id/folder_id/register_id -> client._ascii_id(x,"domain_id"/...) (None stays None for folder/register; domain default 1).
    Server-returned ids are ints or ASCII numeric strings, so legit callers are unaffected; 0, <0, >int64, floats, bool, fullwidth digits, " 5 " now DatevError.
  - client_guid / user_guid: _GUID_RE.fullmatch (already in writeback) else DatevError.
  - receipt_date: datetime.date.fromisoformat (accept "YYYY-MM-DD" only) else DatevError. fiscal_year: int 1..9999 via ASCII-digit check,
    fiscal_month 1..12; invalid -> DatevError (not silently dropped: filing without the Veranlagungsjahr is a silent data error). Empty/None stays "not given".
  - file_document returns DatevError to host -> host turns into {ok:false,error}. Tests: parametrized bad values -> client.calls == [] (no upload).
R7-2 CONFIRMED (low). Raw TypeError from list_placements/_parse_folders/list_clients/pick_connection_user on non-list shapes; writeback calls
  _is_my_checkout (-> pick_connection_user(self._safe_users())) outside any try, and _safe_users only wraps the client call, not the parse.
  Host catches it, but the user then sees "error" instead of LOCKED/CHECKED_OUT_SELF (fails safe: nothing written). Fix: `if not isinstance(x, list): x = []`
  guards (same as resolve_client_guid) in the 4 spots; pick_connection_user: resources not list -> None; writeback: wrap _is_my_checkout in try -> treat as
  "not mine" (conservative LOCKED). Tests with the t1.py B shapes.
R7-3 CONFIRMED. build_url: reject value None or "" (str(value).strip()=="" too) with ValueError (same as '.'/'..'). Test both templates.
R7-4 CONFIRMED (low, long-path only). parse_checkout_path: segment must be re.fullmatch(r"[0-9]{1,19}") AND 1..2**63-1 else treat as no match (return None
  same as other non-matching); removes ValueError and file_id 0/huge.
R7-5 CONFIRMED as doc/behaviour gap, probe-only (host uses the curl transport which raises DatevError). Cheapest: catch (DatevError, OSError) in with_get_retry
  (OSError only for GET/HEAD, so no write is ever replayed) + test with ConnectionResetError (calls==2). Keep wording.
R7-6a CONFIRMED: `except (OSError, ValueError, TypeError)` around makedirs/join/_write_backup_atomic -> backup_failed (NUL / non-str backup_dir). Test with "a\x00b" and 5.
R7-6b CONFIRMED (docs wrong). Name contains file_id which changes each write-back -> one backup per write-back, never pruned (t4: _1000/_1001/_1002).
  Recommend FIX DOCS (backward compatible; each backup is the distinct pre-overwrite server state = the real undo history; renaming would destroy older undos):
  "each write-back adds datev_backup_<doc>_<file_id>.pdf; pruning is the caller's job"; drop "replaced" in docstring+README. Host could prune later.
R7-7 CONFIRMED all 9 need a test (all deterministic, no network):
  1 os.close(fd): monkeypatch os.fdopen to raise OSError, record os.close via wrapper (assert called with the mkstemp fd) AND assert os.fstat(fd) raises EBADF and no *.tmp left; cheapest = recorder.
  2 active "" : pick_connection_user([{"id":"a","active":""},{"id":"b","active":True}]) -> b.
  3 domain filter: two domains with distinct folder ids, call list_placements(domain_id=2) -> only domain 2 folders.
  4 worst_title_collision: provenance_stats fixture with 2 distinct collision sizes -> assert exact max.
  5 resolve_client_guid number: assert result["number"] == requested number.
  6 revision_comment: fake transport capture the PUT body; assert revision_comment present (and APP_NAME passthrough).
  7 HTTPError.close: fake urlopen raising HTTPError subclass with close recorder; assert closed after the DatevError.
  8 system32_exe: monkeypatch SystemRoot env to tmp path -> returned path under it (and fallback when unset).
  9 CERT_NONE: capture ssl context passed to urlopen (monkeypatch) for allow_self_signed True -> verify_mode == CERT_NONE, False -> CERT_REQUIRED.
  Equivalent mutants (27,32,54,76) accepted as justified.
R7-8 PARTLY STALE: CHANGELOG already says "0.2.0 (unreleased ...) pyproject version bumped with the release tag" - no change needed there; README still pins @v0.1.0 by design
  until tag. PR #2 body is stale (5 commits/139 tests/PR#1 unmerged) -> refresh to: ~26 commits, 665 tests, PR #1 merged (9bc31c5), writeback rewritten, pyproject stays 0.1.0 until release commit. (gh pr view blocked here: GraphQL 403; use REST.)
R7-9 CONFIRMED nit: "https://h:" and ":0" pass (urlparse port None / 0). Fix: if ":" after host in netloc, require p.port is not None and 1<=p.port<=65535 (check netloc.rsplit(":",1) for non-bracket and "]:" for IPv6).
ACCEPTED-RISK unchanged: gzip inflation (documented), curl without -q / no `--`.

Suggested commits on PR #2 (thematic): (1) validate create inputs before upload [R7-1, R7-3, R7-4, R7-9] + tests; (2) shape-surprise/robustness [R7-2, R7-5, R7-6a] + tests;
(3) docs [R7-6b, README L109 wording to match, R7-8 PR body]; (4) tests-only for the 9 survivors [R7-7]. Keep pyproject 0.1.0.
