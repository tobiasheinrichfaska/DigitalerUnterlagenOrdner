# datev-dokab r2 refutation (read-only). Re-ran r2/t3.py, t5.py on dd2_merged; traced host core/api.py.

| ID | Verdict | Note |
|---|---|---|
| R2-1 | CONFIRMED (MEDIUM) | t3 re-run: broken file + settings override still raises DatevError; empty/whitespace file raises; host `_datev_connect_worker` swallows (logger.warning) -> datev_status() only "Keine Verbindung..." |
| R2-2 | CONFIRMED (MEDIUM) | t5 re-run: 2 calls = 2x POST /document-files + 2x POST /documents. Host datev_file returns res unchanged; datev_export records ok:false/doc_guid None, ignores `created` |
| R2-3 | CONFIRMED test gap (LOW) | only 302 tested |
| R2-4 | CONFIRMED (LOW) | BOM + `error:null`; M6 survivor = test gap |
| R2-5 | CONFIRMED (LOW) | inapp.py:336 isdigit; upload id bool/float/huge |
| R2-6 | CONFIRMED (LOW) | Location with ?query becomes doc id |
| R2-7 | CONFIRMED (LOW/INFO) | RecursionError in _as_json; host catches Exception -> no fix needed beyond `except (ValueError, RecursionError)` |
| R2-8 | CONFIRMED (LOW) | curl not killed on BaseException |
| R2-9 | ACCEPTED-RISK | see below |
| R2-10 | CONFIRMED (INFO) | requires-python >=3.10 vs CI 3.12+; decide: set >=3.12 (matches CLAUDE.md "running from source works on 3.12+") |

## R2-2 correct behaviour
Package (file_document), backward compatible (keeps ok/error/created/http_status keys, adds keys only):
- Invariant: once POST /documents answered 2xx the document EXISTS; creation must never be retried by the host. Without a doc id there is nothing to adopt, so provenance cannot be set; the right result is a distinct, non-retryable "created, unlinked" state.
- Return `{"ok": False, "created": True, "linked": False, "file_id": <int>, "http_status": .., "error": "Dokument wurde in DATEV angelegt, konnte aber nicht verknuepft werden - NICHT erneut ablegen, bitte in DATEV pruefen (Beleg: <description>)."}`. file_id lets support find it.
- Also treat a 2xx whose body create_document cannot parse (it raises DatevError with .status 2xx, e.g. HTML/invalid JSON) as the same created:true/unknown state: in file_document wrap `create_document` in `except DatevError as e: if e.status and 200 <= e.status < 300: return created-unlinked dict; else raise`. (Today that case raises and the host reports a plain error -> same double-create on retry.)
- Optional recovery before giving up: `list_documents(filter=description eq '<desc>')` is unverified on the live DokAb; do NOT add (unverifiable; CLAUDE.md says live behaviour only verified manually). Mention only.
- Success path unchanged: ok:True + provenance (+ `created: True`, additive, harmless).
Tests: created:true carries file_id/linked False; 2xx-unparseable create -> created:true; 4xx on create -> still raises (not created); error text contains "nicht erneut".

Host (core/api.py) - tolerates old package v0.1.0 (it only has `created` + the old error text; new keys read with .get):
- datev_file: `if res.get("created") and not res.get("ok")`: log diag, set `res["error"]` to the localized "angelegt, nicht verknuepft - nicht erneut ablegen" text (host-owned, so v0.1.0 gets the safe wording too), keep ok:false, add `res["created_unlinked"]=True`; remember `self._datev_created_unlinked[session]=name` and make a repeated datev_file for the same session (same content hash) refuse with that message unless the user explicitly passes `force=True` -> never silent re-create. Local file untouched (already true).
- datev_export: per part `filed.append({..., "created": bool(r.get("created")), ...})`; `done` stays ok-only, add `created_unlinked = sum(created and not ok)`; error text "Nur {done} von {n} abgelegt; {k} weitere in DATEV angelegt aber nicht verknuepft - nicht erneut ablegen."; a retry of the whole export must be warned the same way.
- i18n: new de strings -> en.js keys + PENDING_TRANSLATIONS (bump the key count in i18n.test.js), and a messages.js template for the dynamic count text (CLAUDE.md convention). UI (App.jsx:608, pdftool/main.js:361) needs no change if the message is in `error`.
- Also the existing-file-level issue: filing the same document twice is ALSO possible after a user-visible success; out of scope.

## R2-1 policy
- Empty / whitespace-only file: treat as `{}` + logger.warning (a created-but-empty file is a normal artefact, no information lost, not a security risk). `null` stays an error? -> also `{}` is wrong; keep error for null/list/non-object (explicit wrong content).
- Malformed/non-object file: fail LOUD when it is the only source (no override): DatevError with file name (current behaviour, correct: never silently use the default host). With a settings `dms_base_url` override the file is irrelevant for the host: connect() must not abort - catch DatevError around load_config, log, use `{}` (override wins; verify_tls then falls to defaults = the stricter behaviour, self-signed only for loopback). Fix in connect(): `try: file_cfg = load_config() except DatevError: if not override: raise; file_cfg = {}`.
- Surface the reason: package: keep raising; host `_datev_connect_worker` stores `str(e)` in `self._datev_connect_error`; datev_status() returns it as `error` (replace generic text, still German; DatevError message already names the file). Probe (tools/datev_probe/probe_gui.py:65): try/except DatevError -> messagebox/log + `{}`.
- Package tests: empty file -> {}; bad file + override -> connect ok; bad file no override -> raises with filename.

## R2-9
ACCEPTED-RISK. The ownership breadcrumb (`[datev] checkout ownership:` with USERNAME/COMPUTERNAME/SID/IAM ids) is the intended field diagnostic named in CLAUDE.md (diag log + DATEV ticket evidence). Two cheap mitigations, no behaviour change: (a) README/PRIVACY sentence that the host diag log holds these; (b) optional: log SID as `...<last 6>` (comparison already done before logging). Note host log lives next to the exe (shared install dir on a TS; falls back to _log_dir) - already documented as accepted; log is bounded at 1 MB.

## Mutation survivors - all need a test (no code change)
- M3b: urllib HTTPError path lowercases headers: test via fake opener raising HTTPError with `Location`/mixed-case header -> client sees `location`.
- M5: parametrize 301/303/307/308 -> DatevError; 399 -> error, 400 -> normal error path.
- M6: PUT/DELETE 200 body `{"error":"x"}` alone (no error_description) must raise (update_structure_item + delete_document).
- M22: SID compare: `me_dms.sid` upper vs `_my_sid` lower -> checked_out_self via sid path (my_dms_id accepted).

## Fix grouping
PR #2 additional commits (package): (1) file_document created-unlinked result + 2xx-unparseable (R2-2); (2) connect(): override beats broken file, empty file = {}, probe guard (R2-1); (3) R2-3/4/5/6/7/8 together: utf-8-sig decode in _check_envelope + falsy `error` not an error (careful: keep `error:null` accepted only on PUT/DELETE), regex fullmatch in capture_provenance, validate upload/sid ids as ASCII int (reject bool/float), strip query/fragment + GUID fullmatch for Location id, `except (ValueError, RecursionError)`, `except BaseException: proc.kill(); proc.wait(); raise`; (4) the four mutant tests; (5) README note R2-9 + requires-python.
README conflict (PR#1 vs PR#2, only file): merge PR#1 first, rebase PR#2, keep BOTH paragraphs (PR#1's backup_failed/backup_dir text under the write-back section, PR#2's security/config notes in its own section); no code conflict (inapp.py auto-merges, 140 tests pass). Re-run the full package suite after resolving.
Host (main repo, separate, after tag+pin bump): datev_file/datev_export created-unlinked handling + retry guard, `_datev_connect_error` surfaced in datev_status, de/en strings + messages.js templates + PENDING_TRANSLATIONS/key-count, tests in tests/test_datev_coreapi.py with a fake service returning `{"ok":False,"created":True}` (also run once against old-shape result without `linked`/`file_id`).
