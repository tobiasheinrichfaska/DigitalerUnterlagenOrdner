# belegtool-archives full audit r1 — REFUTER verdicts (origin/main 3ed3cef, worktree $SCRATCH/audit/ar_wt; scripts $SCRATCH/audit/ar2/)

Host call chain (verified in /home/user/DigitalerUnterlagenOrdner): extension routes FIRST (`CoreApi._import_path` / `PDFStorage._load_pdf`:
`.zip`->extract_zip, `.tar/.tgz/.tar.gz`->extract_tar, `.eml/.msg`->extract_email; the package's byte-sniff only decides eml-vs-msg INSIDE `.eml`/`.msg` files).
Host reads the WHOLE file into memory, NO file-size cap, `UniversalImporter` wrappers `_sanitized` (host `_clean_names` -> `sanitize_node_name`) post-process every name.
Import runs on the pywebview bridge thread (UI not frozen, but GIL-bound work slows the whole host); no cancel hook exists in import path
(cancel tokens only exist for compression). So any CPU cost below is uncancellable until done.

## Summary
| id | verdict | severity (my judgement) |
|----|---------|-------------------------|
| AR-4 | CONFIRMED (fix) | HIGH (data loss, realistic) |
| AR-6 | CONFIRMED, narrowed (fix) | MEDIUM (data loss, realistic) |
| AR-5 | CONFIRMED (fix) | LOW-MEDIUM (loud refusal, not silent) |
| AR-2 | CONFIRMED, measured (fix) | MEDIUM (hostile file only) |
| AR-1 | CONFIRMED (fix) | MEDIUM-LOW (hostile file only; RSS matters on terminal server) |
| AR-8 | CONFIRMED (fix, trivial) | LOW |
| AR-3 | CONFIRMED (fix, trivial) | LOW |
| AR-11 nestable ".tar.gz"/".tbz2"/".tar.xz" member | CONFIRMED (fix) | LOW-MEDIUM (realistic, loud) |
| AR-11 rest (deep multipart, 982 MB RSS, symlinks) | ACCEPTED-RISK | INFO (host ratio guard S-5 caps the 500 MB zip member case; deep multipart is subsumed by AR-4 per-stage try) |
| AR-7 | ACCEPTED-RISK, optional 3-line fix | LOW |
| AR-9 | REFUTED for the product / ACCEPTED for standalone | INFO |
| AR-10 | REFUTED for the product / ACCEPTED for standalone | INFO |
| AR-12 | ACCEPTED (CI matrix + docstring = trivial, include) | INFO |

## AR-4 CONFIRMED — HIGH
Re-run (ar2/cs.py) over 28 charset labels. Whole mail incl. ALL attachments collapses to "Unbekannte E-Mail – nicht importierbar" (no reason) for:
`unknown-8bit`, `x-unknown`, `default`, **`iso-8859-8-i`** (Outlook Hebrew), `cp-1252`, `cp-850`, `x-mac-roman` (old Apple Mail), `x-sjis`, `x-user-defined`, `3d-ascii`.
Fine: utf-8/utf8/windows-1252/shift_jis/euc-kr/gb18030/ibm850/macintosh/koi8-u/quoted/`utf-8; format=flowed`.
Cause: `body_part.get_content()` raises LookupError; the single outer `try` covers body AND the attachment loop, so the PDFs (the invoices) are never reached.
Real-world: Exim/Mutt/cron-bounce mail, Hebrew Outlook, legacy Mac/JP clients. Not DoS: it is silent loss in a document-collection tool.
Fix (backward compatible): (a) `_text_of(part)`: `try part.get_content()` / `except (LookupError, UnicodeError)`: `raw=part.get_payload(decode=True) or b""`, try charset via alias map
(strip `x-`, `cp-NNN`->`cpNNN`, `iso-8859-8-i`->`iso-8859-8`, `x-mac-roman`->`mac_roman`, `x-sjis`->`shift_jis`), else utf-8 strict, else cp1252 with `errors="replace"`; never raise.
(b) Isolate failures: body extraction in its own try (body failure -> `_not_importable(file_name, reason=...)` and CONTINUE with attachments); wrap each `walk()` part in try/except -> `_not_importable(fname, reason=str(e))`;
only a failure of `BytesParser` itself yields "Unbekannte E-Mail", now with `reason=str(e)`. (c) tests: parametrised charsets above, body-failure-still-yields-attachments, RecursionError(3000 levels) yields reason not silent.

## AR-6 CONFIRMED, narrowed — MEDIUM
Re-run (ar2/fw.py): outer mail with `message/rfc822` (attachment+filename, inline, or no filename; and a top-level message/rfc822) -> `['outer.txt','rechnung.pdf']`.
Narrowing vs the audit: `msg.walk()` DOES descend into message/rfc822, so the INNER mail's real PDF/image attachments are extracted — but FLAT at top level, without a folder, and the
inner mail's own body (HTML/plain; very commonly *the* invoice text of a forwarded mail), its subject and the `.eml` itself are silently dropped (no notice). Nested-container promise (#12) is not kept for the most common nested case.
Real-world: Gmail/Outlook "Forward as attachment", abuse/bounce reports, accountants forwarding invoices — common.
Fix: in the walk loop, `if part.get_content_type()=="message/rfc822"`: `inner = part.get_payload(0)`; `data = inner.as_bytes(policy=policy.SMTP)` (fall back to `bytes(inner)`);
name = filename or sanitized inner subject + ".eml"; route through `_member_for_attachment(data, name)` (-> `_extract_nested`, depth/budget/charge as for any member, `take_member`/`would_exceed` first);
mark the subtree so the walk does not ALSO emit its attachments (skip parts whose ancestor is that rfc822 part: build `skip_ids=set(id(p) for p in inner.walk())`). Result: folder `fwd.eml` -> body + attachments. Tests: nested body + attachment, depth limit, `inline` no-filename variant.

## AR-5 CONFIRMED — LOW-MEDIUM
Host routing by extension happens first, so only a file NAMED `.eml/.msg` is affected. Re-run: `from:`/`subject:` lowercase or Subject/To-only (no From:, no `Content-Type:`) in a `.eml` -> "Ungültige MSG-Datei" (loud error, not silent loss).
Likelihood: Outlook/Gmail/Thunderbird/Apple exports all emit canonical `From:`; lowercase-all or `Content-type:` (PHP `mail()`) without From, X-Unsent drafts, hand-generated test mails are the realistic hits. Also the error text names the wrong format.
Fix: not CFB -> EML parser always. To keep garbage refused (tests/test_msg_parity.py:258-272 only feeds CFB-signature / truncated CFB data, unaffected), require a header-like first line:
`re.match(rb"\s*(?:[!-9;-~]+:|From )", data[:8192])` (RFC 5322 field-name chars, case-insensitive by construction) else `ValueError("Ungültige E-Mail-/MSG-Datei")` — do NOT rename the existing CFB message (test regex `Ungültige MSG-Datei`; keep that string for CFB paths).

## AR-2 CONFIRMED — MEASURED at the cap (not extrapolated) — MEDIUM
ar2/rtfcap.py builds a valid LZFu stream (CRC ok, header `{\rtf1\ansi\fromhtml1 `, then back-references that replicate `{}`; 7.5-8x expansion) and runs the real code:
- 4 MB stream: decompress 7.8 s (30 MB out); `deencapsulate` 12.2 s; end-to-end `extract_email_to_structure` on the 4.1 MB .msg: **22.4 s**.
- **31 MB stream (the MAX_RTF_BYTES cap): decompress 61.4 s -> 233 MB, deencap 100.4 s (returns None), ~162 s CPU, RSS 401 MB**, one thread, GIL held in pure Python, uncancellable.
- Cost ~5 s per MB of hostile input; no host size cap on the file; embedded messages repeat it (each needs its own stream in the file; cross-linked FAT sharing NOT demonstrated).
- `compressed_rtf.decompress` ignores the header `raw_size` in the compressed branch (my crafted blob had raw_size=0 and still expanded), so `raw_size` is attacker-controlled and must be enforced by us.
- A hand-written bytearray LZFu loop is NOT faster (5.4 s vs 7.8 s) — the cost is inherent per-byte Python, so the fix must be caps, not an optimisation.
Real-world legit: RTF bodies of normal mails are KB-low-MB; hex-encoded inline images in RTF bodies are the large legit case (a few MB).
Fix: (1) read `comp_size`/`raw_size` from the 16-byte header before decompressing; reject (-> body absent / `MsgTooLarge`) if `raw_size > 16 MB` (own `MAX_RTF_RAW`) and, because the lib ignores raw_size, replace `compressed_rtf.decompress` by a small own loop (the one in ar2/fastlz.py is verified equal on the test blob) that stops at `raw_size` and verifies `len(out)==raw_size`; (2) `deencapsulate` only if `len(rtf) <= 8 MB` else return the raw .rtf as body (same fallback as an ordinary RTF); (3) shared per-import RTF budget (e.g. 32 MB total decoded RTF) carried from the top message to embedded ones so 500 embedded messages cannot multiply it. Worst case after fix: ~3 s + ~3 s per import. Keep CRC check. Tests: raw_size lie, raw>cap, budget across embedded, time-bounded (`< 10 s`) guard test.

## AR-1 CONFIRMED — MEDIUM-LOW
Re-run `t1.py tarhdrs 600000`: 1.34 MB .tar.gz -> **13.6 s, 900 MB RSS** then "zu viele Einträge". Prototype of the fix (ar2/lazy.py): lazy `for m in tf` aborting at 501 file members = 0.012 s.
Host has no size cap, so the 1.3 MB file reaches it; terminal-server deployment makes 0.9-1.5 GB per hostile import relevant. Plain tar and nested tar identical.
Fix: replace `file_members=[... tf.getmembers()]` with a lazy loop: collect `file_members` while `len(file_members) <= budget.max_members` (raise the existing "zu viele Einträge" text once exceeded, keep the message with `>`-count unknown -> say ">500"), and cap TOTAL headers walked (files+dirs+links) at e.g. 20 000 (`max(20_000, 40*max_members)`), else same error. Keep `sum(m.size)` check on the collected list.

## AR-8 CONFIRMED — LOW
Re-run `t5.py 800`: 800 `method=2` attachments -> 801 nodes with BOMB_CAP_ENTRIES=500 (cost 0.7 s, so no DoS; only the member cap is soft). Embedded variant gave 252 here (fixture quirk), not re-investigated.
Fix: `budget.take_member()` for every attachment kind incl. non-data/unsupported (the loop already checks `can_take_member()` first); cap name/cid/display-name streams at 64 KB in `msg_reader` (`_string(..., cap=...)`).

## AR-3 CONFIRMED — LOW
Measured directly (ar2/pp.py): a 61 MB property stream with unique tags -> 2.0 M dict entries, 2.5 s, ~+300-400 MB. Per message; needs the 61 MB physically in the file (embedded repeat bounded by file size; FAT cross-linking not demonstrated).
Fix: property stream cap 4 MB (real ones are KB; entries <= 64 k, `_parse_props` loops `range(header, min(len,cap), 16)`).

## AR-11 (.tar.gz nested) CONFIRMED — LOW-MEDIUM
`_NESTABLE_EXTS` is matched on `os.path.splitext` -> `.gz/.bz2/.xz/.tbz2/.txz` never match, so a `x.tar.gz` inside a zip/mail is "nicht importierbar" although the host accepts it at top level. Realistic (loud, not silent).
Fix: `_is_nestable`: `name.lower().endswith((".zip",".tar",".tgz",".tar.gz",".tbz2",".tar.bz2",".txz",".tar.xz",".eml",".msg"))` and route all tar flavours to `extract_tar` (the decompressor factory already sniffs magic). Host top-level routing unchanged.
Rest of AR-11: deep multipart (3000 levels) is hostile-only and fixed incidentally by AR-4 (loud with reason); 982 MB RSS for a 500 MB member is already blocked in the product by host `_zip_ratio_guard` (>100 MB and >200x); symlink/hardlink skip is correct for a document importer.

## AR-7 ACCEPTED-RISK (optional 3-line fix) — LOW
Reproduced: 300 MB tar.gz with one 300 MB PDF -> error "überschreitet beim Entpacken das Limit von 500 MB" although the real limit for compressed tar is ~250 MB (inflation charged, then each member read charged again).
It is conservative, loud (not silent), the same double count already applies to every nested container (zip in zip), and the host never meets a legit >250 MB tgz of PDFs in practice. Only the message is misleading.
Optional fix, safe: compressed tar -> the inflated buffer is already charged, so skip `take_bytes` for member reads of that buffer (members are slices of it; the guard `len(content)<=remaining` can stay against `budget.max_bytes`); or just fix the text ("... (komprimiertes TAR zählt doppelt)"). Recommend: reword only, unless the 3-line fix is wanted.

## AR-9 / AR-10 — REFUTED for the shipped product, ACCEPTED as standalone-library hygiene
- AR-9: host converter (`UniversalImporter.convert`) enforces `_EXPECTED_MAGIC` (.pdf -> `%PDF`) and raises `Unerwarteter Inhalt`, for BOTH zip and mail members; the junk-converter repro only fires with a custom converter. Only cosmetic leftovers: `_convert_mail_body` swallows the reason (`except Exception: return _not_importable(filename)`) — include `reason=str(e)` in the AR-4 PR (one line). `data.getvalue().strip()` copy: negligible.
- AR-10: host wraps all three extractors in `_sanitized` -> `sanitize_node_name`: path stripped (both separators), control/bidi removed, `".."`/`"."`/empty -> "Datei", 200 chars cap (read in converters.py:244-252). Leaf `..` / `\n` / U+202E / 60 000-char names never reach the tree. Standalone users are outside this repo's scope; optional: also strip control chars + cap 255 in `_split_member_path`.

## AR-12 — ACCEPTED, include trivially
CI python matrix 3.10/3.12/3.13/3.14 (requires-python >=3.10 untested for 3.10/3.11 — if a version fails, raise `requires-python`); fix false `rtf_deencap` docstring ("output never exceeds input": `\uN` -> `&#N;`, up to 1.33x).
Add guard tests for AR-1/2/3 as time-bounded (`< N s`) not RSS.

## Suggested single PR on top of origin/main (independent of PR #1), in this commit order (test first each)
1. EML robustness (AR-4 + AR-5 + AR-6 + reasons from AR-9): the only DATA-LOSS items; touches `extract_email_to_structure` only.
2. Resource caps (AR-1 lazy tar iteration; AR-2 raw_size/own LZFu loop/RTF budget/deencap cap; AR-3 property-stream cap; AR-8 take_member + string caps).
3. Small: `_is_nestable` for `.tar.gz` etc. (AR-11), AR-7 message reword, AR-12 CI matrix + docstring.
After merge: tag, bump pin in host `requirements.txt` + CI `raster-parity` (per CLAUDE.md change flow). Host needs no code change; consider a host-side import size warning separately (host reads whole file, no cap, not in this repo).
