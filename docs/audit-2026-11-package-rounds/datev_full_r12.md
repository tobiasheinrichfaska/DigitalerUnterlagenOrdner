# datev-dokab audit round 12 (FULL) - NOT CLEAN (1 low security-ish defect, 12 real mutation survivors, 3 info)

State: PR #2 @9cede53afcf22bef09cbf60440bae9ed7455245b (explicit refspec refs/pull/2/head, rev-parse verified, fresh detached worktree $SCRATCH/dd_r12). PR body: 47 commits / 1251 tests / 6 jobs, all accurate; 6/6 check runs success.

## Run (counts real)
- pytest 1251 passed on 3.12 / 3.13 / 3.14 with -X dev -W error -W error::ResourceWarning (private TMPDIR); 3 concurrent sessions on shared tmp: 3 x 1251 passed; no stray files in worktree.
- Wheel (pip install .) in fresh 3.12/3.13/3.14 venvs: 11 modules, `python -I -W error -X dev -W error::ResourceWarning -c "import all"` from / OK, __all__ = 9.
- Host (/home/user/DigitalerUnterlagenOrdner) against this head (PYTHONPATH, import path verified): 25 datev test files, 505 passed, 5 skipped, 0 failed. Call sites core/api.py (connect worker str(e); writeback with dict prov/baseline; file_document) and tools/datev_probe/probe_gui.py (load_config in try, dms_base_url/self_signed_allowed with dict cfg) are compatible with the round-11 semantics. New backend string "Ungültige Herkunftsdaten." has no en.js/messages.js entry (falls back to German; unreachable from the host, which always passes dicts).
- types.shown fuzz (script $SCRATCH/r12x/shown1.py, 3 interpreters, identical): hostile __str__, __str__ returning non-str, self-recursive __str__, 100k-deep nested list, 10**5000 / -10**5000, 10M-char str, newline/ANSI/lone surrogate, None, bytes: never raises, output <= ~45 chars, repr escapes control chars. No recursion hazard. Only exception: an int SUBCLASS whose bit_length() raises (R12-I1).
- Fresh mutations: 130 AST-generated mutants over all 11 modules (cmp flip, and/or, not-removal, int+1, if-negate, return None, str+X; seed 12, harness $SCRATCH/r12x/mut12.py, result mut12.json; none from the r10/r11 hand lists) + 13 targeted re-checks (tm.py): 101 killed, 29 survived. Survivors analysed below.

## Findings
### R12-1 (LOW, secret disclosure) validate_base_url echoes credentials in its error text
Repro: `validate_base_url("https://admin:SuperSecret@host.example")` -> DatevError "Ungültige DATEV-Adresse 'https://admin:SuperSecret@host.example': nur https ohne Zugangsdaten erlaubt." (same for http://user:pw@h). config.py lines 120/122/128/135 use `raw[:60]!r`. The host puts `str(e)` of a failed connect into `_datev_connect_error` (UI notice) and logs it with exc_info, so a password typed into datev.config.json / the settings override lands in the UI and log; README promises "repr without password" but this path is not covered. Fix: before formatting, redact userinfo (`re.sub(r"//[^/@]*@", "//***@", raw)`) or omit the value when "@" in netloc; add a test asserting the password is not in str(exc).
### R12-2 (LOW, test gaps) 12 real mutation survivors (full suite green with the mutation applied; each reproduced by tm.py)
- inapp.build_create_payload: key `"description"` -> `"descriptionX"` survives (the DocumentCreate description is never asserted!). 
- inapp.writeback: re-read failure (`get_document` raises) `return {"ok":False,"verdict":"error",...}` -> `return None` survives.
- client.list_document_states: endpoint key never exercised (mutated key = KeyError, still green).
- config.resolve_auth_mode: explicit `auth: "sso"` branch ("sso" -> "ssoX") survives.
- inapp.file_document default `domain_id=1` -> 2 survives; default `structure_name="beleg.pdf"` unpinned.
- inapp.DatevService.list_clients: the `{"clients": [...]}` envelope key survives (only the client-level version is tested).
- endpoints: path `/document-files/{file_id}` and `/documents/{id}/structure-items` survive appending a suffix (no URL assertion for get_document_file / list_structure_items).
- inapp.file_document created_unlinked: `created.get("http_status")` key survives; capture_provenance initial dict key `correspondence_partner_guid` survives; client._json Accept header constant survives.
Equivalent (justified): log/diag text and `cc` and/or in _is_my_checkout (diag only, inapp 738/749/751); error-message-only constants (config 70/74/122/128, client 147/256, inapp 199/683, endpoints 39); `int(m.group(1)) <= 23` (fromisoformat rejects 24); `<= 65535` -> 65536 (urlparse's `p.port` already raises); whoami "/user" (Windows-only branch); `rstrip("/")` -> `rstrip("/X")` in list_users.
### R12-I1 (INFO) shown() docstring says "never raises": `class B(int): bit_length = raising` + >4300 digits raises from the fallback. Use `int.bit_length(value)`. Not reachable by normal callers.
### R12-I2 (INFO) R11-1 scope: client public methods still leak a raw ValueError for a >4300-digit int (resolve_client_guid(10**5000), get_document/delete_document/... via build_url str(value) — ValueError is build_url's documented type for bad ids; update_structure_item(comment=bytes/object) and create_document(payload=bytes) raise raw TypeError from json.dumps). CHANGELOG/PR wording ("create field, GUID, date, description, base_url") is accurate; the PR-body sentence "an invalid caller value is always a DatevError" is broader than the code.
### R12-I3 (INFO) `https://h:0080` accepted; settings override `""`/None falls through to the file (documented host normalisation).

## Verified (no regression)
R10-1 stale 401/407 rule and write-once behaviour (tests green, code unchanged since r11), backup-before-upload ordering and atomic backup, config never read from CWD, strict-bool verify_tls, SPDX headers, standalone boundary test, CI matrix (ubuntu+windows x 3.12-3.14), new r11 tests deterministic (no sleeps/random).

Verdict: NOT CLEAN under the owner definition (R12-1 + R12-2). No functional defect in the product behaviour beyond R12-1.
