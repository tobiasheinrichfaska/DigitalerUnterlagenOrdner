# Refutation of datev-dokab round 3 (R3-1..R3-7)
Re-ran t1/t2/t3/t4 against $SCRATCH/wt3 (merged PR#1+#2): all repros reproduce as reported.

## R3-1 CONFIRMED, but narrower: MEDIUM -> LOW-MEDIUM (only POST /documents is truly dangerous)
- Repro t4: server got 2 POSTs (503 then 201), client saw one 201. curl `--retry` is method-agnostic: it retries on
  timeout and HTTP 408/429/500/502/503/504 for POST/PUT too; `--retry-connrefused` is safe (request never sent).
  Windows in-box curl.exe (7.55+ / updated builds) has the same rules. The flag is on EVERY call (build_curl_args, one place).
- Why it exists: original probe hardening ("transient drop self-heals" on the big documents list). NOT for SSO: the
  Negotiate 401 round-trip is done inside curl (that is why the body is a file, not stdin); --retry plays no part in it.
  Docs: docs/datev-probe.md ("one --retry"), recipe docs only say body must be replayable. So GET keeps the benefit; POST/PUT needn't.
- Per call: POST /document-files retried = orphan file only (harmless); PUT structure-item = idempotent (same payload) -> retry safe;
  DELETE ~idempotent; POST /documents = DUPLICATE document, no rollback -> the real harm.
- Timing aggravator: curl --max-time 30 < Python backstop 40: a slow create times out at 30 s, curl waits 2 s and re-POSTs
  while the first request is probably committed server-side.
- Host: never retries by itself, but after a plain DatevError (`{"ok":False,"verdict":"error"}`) the user can just press
  "Ablegen" again; `_datev_created_unlinked` only fires on `created:True`. So the gap is real (t1 "503 after commit"/"timeout exc").
- Design (backward compatible):
  1. build_curl_args: add `--retry 1 --retry-connrefused --retry-delay 2` only for GET (and HEAD); for POST/PUT/DELETE only
     `--retry-connrefused --retry 1`? NO - simplest: GET gets full retry, others none. (Connrefused-on-POST retry is safe but not worth a special case.)
  2. A "created: maybe" contract IS sensible, but use a NEW key so old hosts are unaffected: file_document returns
     `{"ok":False,"maybe_created":True,"file_id":..,"error":"... in DATEV prüfen"}` when create_document raised a transport
     error (timeout, 5xx, curl exit != 0 after body sent) - NOT for 4xx/license/3xx (server said no). Do not reuse
     `created:True` (would claim fact, see R3-4). Host change (small, same release): treat `created or maybe_created` as
     refile-guard trigger, with the wording "möglicherweise angelegt - in DATEV prüfen"; `force_refile` stays the escape hatch.
     No automatic retry, no "retry" button for maybe (the check in DATEV is the retry decision). Old host + new package: unchanged
     behaviour (plain error), so no regression.
  3. update_structure_item/upload stay plain errors (idempotent/orphan).
- Tests needed: build_curl_args per method (GET has --retry, POST/PUT/DELETE do not); file_document timeout/5xx -> maybe_created,
  4xx/license -> plain DatevError; host guard on maybe_created.

## R3-2 CONFIRMED (LOW-MED -> LOW: needs a server emitting `"error":null`; r2 itself assumed that)
Repro: 201 `{"id":g,"error":null}` -> DatevError after commit; plain error -> user refiles -> duplicate (R3-1 path, but also
a deterministic one). Inconsistent with r2 `_check_envelope`. Fix: single `_is_error_envelope(parsed)` = truthy error/error_description
used by _as_json/create_document/_check_envelope; in create_document a valid `id` wins. Test: null-error on create (ok) and
get_document (ok); truthy error with 201 still raises; `{"error":""}`/`{"error":false}` decision documented (treat falsy as non-error).

## R3-3 CONFIRMED (LOW). Reproduced: Location ".../documents/" and "documents" -> doc_guid "documents"; id int 123 -> ok:True.
Fix: after resolving id (body or Location) require `writeback._GUID_RE.fullmatch(str(id))` (str only; int id rejected), else
`_created_unlinked` (created:True, status 2xx - the server did answer 2xx, so "created" is factual). Move `_GUID_RE` check into
create_document (return no `id`) so file_document stays simple. Tests: the three Location variants + int id + valid guid in body/Location.

## R3-4 ACCEPTED-RISK with wording tweak. 2xx html from proxy => created:True is a conservative false positive; cost = one manual
check. Only change the text (host `_DATEV_CREATED_UNLINKED_MSG`: "wurde vermutlich angelegt"); do not add logic. Optional: require
Content-Type JSON? Not worth it (Location-only 201 legit).

## R3-5 CONFIRMED (LOW). t2/t3: RecursionError escapes load_config; "https://[::1" ValueError escapes connect() (settings override AND file);
dangling symlink -> {} silently; verify_tls dropped under override+broken file.
Policy: (a) load_config catch (OSError, ValueError, RecursionError) -> DatevError; (b) dangling symlink: it is "file exists but unusable"
-> use `p.is_symlink() or p.exists()` check, raise DatevError like any unreadable file (an absent file stays {}); (c) base_url validation in ONE
function (urlparse inside try ValueError->DatevError; reject NUL/control chars, `.port` access to catch bad ports (ValueError), https only,
no userinfo) used for file AND override; connect() catches it and reports failed connect instead of raising; (d) override+broken file: keep
current "override wins" but ALSO keep nothing from the file; document in README (`verify_tls:false` lost -> TLS error is the visible, safe failure).
Port 99999999/abc: reject via `.port`. Tests: those 6 inputs; override-beats-broken-file with RecursionError.

## R3-6 CONFIRMED (LOW, cosmetic-safe). 19-digit id fails AFTER upload (orphan file, no doc) - harmless but untidy; ids 0/negatives accepted.
Fix: one shared helper (client._ascii_id and writeback._NUM_ID_RE/_is_int_id) : 1 <= id <= 2**63-1 (int or <=19-digit ASCII str, value-checked);
0/negative rejected. Do ids BEFORE the upload where the id comes from provenance (update_structure_item: validate sid/file_id first).
Tests (mutation survivors): 18 vs 19 digits, 2**63-1 / 2**63, 0, -1, " 5"/"007" normalised in URL and body.

## R3-7 CONFIRMED (INFO/packaging). pyproject 0.1.0 != tag v0.1.0 contents (requires-python >=3.12 etc.).
Plan: both PRs change behaviour (r1 errors/ids/created contract, r2/PR#1 backup_failed verdict + this round's maybe_created) => **0.2.0**.
Version lives only in pyproject.toml (no __version__) - keep it so. Bump NOT in either PR (avoids the pyproject/README conflict that already
exists): merge PR#1 and PR#2 (+ fixes), then one tiny "release: 0.2.0" commit on main touching only pyproject.toml + README install line,
tag v0.2.0. Then host: bump pin in requirements.txt and CI job `raster-parity`/import-smoke, handle `maybe_created` + `backup_failed`
in api.py in the SAME host commit, re-run the full 5-layer gate. Also export DatevUnparseableResponse from datev/__init__; README: empty file
=> {}, override beats broken file, RecursionError handling, retry only GET.

## Mutation survivors needing tests (real gaps)
proc.kill() on BaseException/KeyboardInterrupt; _ascii_id 18/19-digit cap; update_structure_item URL sid normalisation (" 5"/"007");
Location with empty last segment; unparseable-2xx bounds 200/299 and `status is not None`.
Equivalent/skip: `_check` lower bound 300 (add one 300 test if cheap), single-candidate `continue` mutant.

## Severity under real threat model
Attacker = hostile/odd server or corrupt local file: low (SSO host on the user's own LAN). Main real-world risk is operational (timeout/502 =>
duplicate DATEV document) -> R3-1 is the only one worth a blocking fix; R3-3 and R3-2 next; the rest may ship in the same 0.2.0 as polish.
