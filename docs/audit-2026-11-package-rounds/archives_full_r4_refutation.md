# belegtool-archives r4 – refutation of R4-1..R4-8 (PR #2 head 0cb06ac + feat/zip-ratio-guard merge)

Reference implementation (all checks below ran against it): tree `$S/ar_r4_ref`, patches `$S/audit/r4ref/r4_fix_src.patch`
(358 lines) + `r4_fix_tests.patch` (42 new tests), against `$S/ar_r4`. Suite: 353 -> 424 passed on py3.11, 3.12.3, 3.13, 3.14.6.
Scripts/outputs: `$S/audit/r4ref/` (`diffrun.py corpus|fuzz`, `adv.py`, `cpu2.py`, `msg1.py`, ...).
Notation: old = policy.default (f3814c4), head = PR #2, ref = head + this fix.

## Verdicts

| id | verdict | severity (mine) |
|---|---|---|
| R4-1 (+1b, 1c) | CONFIRMED, regression of the compat32 switch, silent loss of ALL attachments | MEDIUM (keep): data loss in the main use case; frequency low (sloppy gateways/spam/home-made senders), not Outlook/Gmail |
| R4-2 | CONFIRMED, cost is `email.message._parseparam` (`str.count` on the growing prefix once per `;` inside an open quote), CPython <= 3.12.x | LOW-MEDIUM (desktop DoS, one stall of ~10 s per 1.6 MB; not memory) |
| R4-3 | CONFIRMED (5.7 s -> 0.5 s) | LOW |
| R4-4 | CONFIRMED, not a regression, contradicts "degrades visibly" | LOW |
| R4-5 | CONFIRMED (a: Date unsanitised, b: C1 untested, c: 3 MB .msg subject = 3 000 005-char name) | LOW |
| R4-6 | CONFIRMED (`__version__` 0.1.0, pyproject 0.2.0, README pin v0.1.0) | LOW, release commit, NOT this PR |
| R4-7 | CONFIRMED wording; behaviour kept | INFO/LOW |
| R4-8 | CONFIRMED; 29 tests pass unchanged on ref | test gap |
| R4-9 NEW | an encoded `message/rfc822` that cannot be re-serialised (`inner.as_bytes()` raises UnicodeEncodeError) returns `None` from `_decode_encoded_message`; the part then has no name/disposition and VANISHES silently (head only; found by the fuzz, repro `$S/audit/r4ref/dump.eml`) | LOW |

## R4-1 – safest fix: a post-parse repair loop, strict parse first, verified candidates, visible notice

Why not "always rewrite the multipart Content-Type" (the prototype): it replaces a correct stdlib result by a guess and
regressed `boundary="B\"x"` and `boundary*=`. Why not repair inside `header_fetch_parse`: the header fetch cannot see the body,
so it cannot verify. Design (code in the patch, `archives.py` "tolerant multipart boundary"):

1. **Strict compat32 parse exactly as today.** A well-formed mail never touches the new code (no extra pass, no rewritten header).
2. **`_find_repairs(msg)`**: after the parse, every part that is declared multipart (or lax `multipart / mixed`, `multipart;`, `;multipart/...`)
   but whose payload is still ONE STRING (that is exactly feedparser's NoBoundary / StartBoundaryNotFound outcome) and non-blank gets
   candidate boundaries from its RAW header (`_boundary_candidates`: quoted-terminated with `\"` unescape, unterminated quote up to `;`/space,
   unquoted, `boundary*=cs'l'v%XX`, `boundary*0=/boundary*1=` concatenation; first 64 `boundary` words, 200 chars each, scanned in place, no
   per-match slicing). A candidate is accepted ONLY if the body really contains a `--<candidate>` / `--<candidate>--` line (same test as
   feedparser, CRLF/CR/LF aware: `(?<![^\r\n])--B(?:--)?[ \t]*(?:\r\n|\r|\n|\Z)`; `re.M ^` knows only LF and lost a CR-only mutant).
   This verification is what makes decoys harmless (`x-a="see boundary=ZZ"`, two `boundary=` params, >16 KB headers).
3. **Sniff** (only if no header candidate verified): an opener line `--X` of the body that also has a closer `--X--` (or occurs twice), 100k-match cap.
   Handles the gateway-wrapped `Content-Type: multipart/mixed;\r\nboundary="B"` (unindented), which old AND head lose.
4. The replacement header `multipart/<sub>; boundary="B"` (quoted/escaped) is stored in a policy clone (`_MailPolicy.repairs`: raw value -> replacement)
   and the WHOLE message is re-parsed; up to 4 passes (each pass repairs one nesting level; depth > 4 of sloppy-in-sloppy falls to 5).
5. **Layer 3 notice**: in `_eml_children`, a still-unsplit multipart (non-blank string payload) yields
   `Anhänge – nicht importierbar (MIME-Struktur nicht lesbar (Multipart ohne gültige Grenze))` (counts as a member, so the 500 cap bounds it).
   A legitimately empty multipart (`--Z--` only, list payload) gets none.
6. **R4-1b**: `Content-Transfer-Encoding` is reduced to its leading token in `header_fetch_parse` (`base64;`, `base64 (c)`, `"base64"`, `base64 base64`);
   the rfc822 branch uses the same `_clean_cte`.
7. R4-1c (decoy / `boundary*0=` behind a >16 KB header) is solved by the same verification (the reduced header may pick ZZ; the repair pass takes the real one).

Measured (fresh generated corpus `diffrun.py corpus`: 8 type forms x 6 boundary shapes x 20 parameter forms x 5 suffixes = 4 810 sloppy variants + 10 CTE):
head regresses vs old in **1 080** variants (finds fewer attachments), ref in **0**; ref finds more than old in 1 056, residual 304 are
`boundary=B"x` (a raw `"` inside an UNQUOTED boundary: nonsense) and all of those show the visible notice. Differential fuzz (14 000 header-biased
mutations of the 150-mail corpus, two seeds): head 38+34 attachment regressions, ref 1 (seed 1, it 4242) — and that one is identical in head: R4-9 above,
fixed by a placeholder (`kodierte E-Mail nicht lesbar`). Original 36-case `sloppy.py`: 8 regressions -> 0 (7 remaining diffs are old-loses/ref-finds).
`sloppy2.py` (CTE) 1 diff = ref now decodes `"base64"` (old did not), `sloppy3.py` 1 diff = gateway wrap recovered. The 150-mail `cmp.py`: head 5 diffs, ref 7
(+`boundary_missing_param`: attachment now recovered by the sniff, +`long_subject_5k`: intended 200-char cap).
Adversarial cost of the new code (`adv.py`, 3.13 / 3.12.3): 700 KB header of `boundary= ;` 0.20 s / -, 21 MB body without boundary lines and a sloppy CT 1.5 s,
300k `--x` lines 0.22 s, 1000 sibling unsplittable multiparts 0.13 s / 0.30 s (500 member cap), nested sloppy depth 3 repaired, 5+ shows the notice.
Residual both old and head (not a regression, INFO): a header line without a colon before Content-Type, `Content-Type : x` (space before colon), two Content-Type
headers (text first): the message is plain text for the parser, no multipart is declared, nothing to repair or flag.

## R4-2 – where the cost is, and the fix (lowering the cap to 4 KB is NOT enough)

`cProfile` on 3.12.3: 0.508 of 0.592 s in `str.count` called 216 115 times from `email.message._parseparam`, one call per part (our `_filename_of`
`get_params`) plus `get_boundary`. The loop runs once per `;` that is inside an open quote and re-counts quotes over the whole prefix. A *balanced*
quote does not help (`a="` + 16 000 `;` + `"` is equally quadratic) so a parity pre-scan of the quotes is insufficient. A 4 KB cap leaves 0.69 s / 100 parts
(~1.7 s/MB, 6.9 ms per part) – bounded but still 30x the linear cost.
Fix (in the patch): `_quoted_semicolons(value)` = `value.replace('\\"','').split('"')` and sum of `;` in the odd segments – linear, C speed; `_param_hazard`
= `len > 256 and quoted_semicolons > 32`. A hazardous Content-Type/Disposition is reduced exactly like an oversized one (`header_fetch_parse`), and `_filename_of`
skips it (no name, like above 16 KB). Real headers have 0-2 semicolons in quotes. `_reduced_structure_header` also searches the boundary only for `multipart*`
(the regex ran 11x per part over 16 KB). Measured 3.12.3: 100 parts x 16 KB Content-Disposition 9.79 s -> 0.05 s, Content-Type name= 9.83 s -> 0.06 s, multipart
`x="` ... 9.83 s -> 0.05 s; 3.13/3.14 unchanged. Test `test_hostile_quote_header_stays_cheap_on_every_python` (< 2 s) fails on head under 3.12.3.

## R4-3 – cache the directory once per file

`MsgMessage._attach_index` is shared with the parent (like `_rtf_left`); the first `attachments()` walks `listdir(False, True)` once and builds
`prefix tuple -> ordered {__attach… names}` (same filter as before: name at index n of an entry under the prefix). 300 embedded + 40 000 junk storages:
5.70 s -> 0.50 s. `strings_unicode` listdir only runs for the ROOT (children use the parent) – no change needed. Test counts `OleFileIO.listdir` calls (<= 2 for 30 embedded).

## R4-4 – message/* attachments

`message/global` is treated like rfc822 (folder). Any other `message/*` that is named or `attachment` (delivery-status, disposition-notification, partial, external-body
with a filename) gives `<name> – nicht importierbar (Nachrichtenteil nicht unterstützt)` and its inner parts are skipped (no leaf flattening). Unnamed DSN parts of a
bounce stay silent on purpose (no noise on every bounce). A zero-length ordinary attachment stays silent (unchanged). Verified with `ds.py`.

## R4-5 – names

Date goes through `_UNSAFE_NAME_CHARS` (BEL/ESC/TAB/C1/bidi) and is capped at 64, subject at 200 (`_build_base_name`); `.msg` subject read with `MAX_NAME_BYTES` and a
`MsgTooLarge` is treated as no subject (`E-Mail`); 3 MB subject name: 3 000 005 -> 11 chars. C1 (b) is in the regex; the new test pins `\x85`.

## R4-6 / R4-7 / R4-8

- R4-6: single source `__version__ = importlib.metadata.version("belegtool-archives")` with a `"0.0+unknown"` fallback (test: equals pyproject), README pin bump
  `@v0.2.0` in the release commit with the tag. Do not mix into this PR.
- R4-7: **keep the aborts**: top-level > 500 members / declared total > 500 MB / top-level `_ArchiveTooLarge` are refused WITH a reason (`ValueError`), which is the
  safe choice for the hostile case and the host shows the reason; reword README: intro "all hard; an over-limit member degrades, a top-level container over the member/size
  cap is refused whole with a reason" and the first table row split in two. Optional (INFO): exclude ratio-suspect members from the declared total so the 600 MB-zeros case
  degrades per member like the 150 MB one – not recommended in this PR (security-sensitive pre-check).
- R4-8: adopt all 29 of `$S/audit/r4/test_r4_gaps.py` unchanged (they pass on ref on 3.11–3.14), as `tests/test_r4_gaps.py`. Of the 26 untested constants worth a
  pinned/boundary test (one parametrised `test_documented_limits_are_pinned`, they are in the README so pinning is legitimate): A2-A4 (120/20000/24), M1/M2/M6/M7/M8
  (64/2/4/64/64 KiB), A47 (16 KB structural boundary, now also the 256/32 hazard constants), M27/M28 (embedded by method 5 vs by props), M29, D2/D6/D7; skip A66/A68/M44 as cosmetic.
  Spot-check of the 20 equivalents (5): **A15** equivalent (needs `file_size > 100 MiB` AND the ratio; with `compress_size == 0` both branches suspect), **A43** equivalent in
  effect (a type token > 200 chars is an unknown type either way), **A74** equivalent (measured: QP and base64 encoded rfc822 with a 216-char Subject and a 200-char unfoldable
  header give identical trees with/without `max_line_length=0`), **M42** equivalent (dead attribute, `_depth` only assigned at msg_reader.py:259 – remove it), **A37** equivalent
  ONLY at the default 500 members (`max(20000, 40*max_members)`): kill it with a budget of 1000 members; so 4 of 5 equivalent, A37 is conditional.

## Commits on PR #2 (thematic, test first inside each)

1. `fix(email): tolerant multipart boundary, CTE token and visible notice (R4-1, R4-9)` – repair loop, `_clean_cte`, notice, undecodable rfc822 placeholder + sloppy/regression tests.
2. `fix(email): linear guard for quote-hazard parameter headers (R4-2)` – `_param_hazard`, reduced-header tweak, 3.12.3 cost test.
3. `fix(msg): one directory walk per file, bounded subject (R4-3, R4-5c)`.
4. `fix(email): message/* attachments and sanitised, capped names (R4-4, R4-5a/b)`.
5. `test: adopt the 29 mutation-gap tests and pin the documented limits (R4-8)`.
6. `docs: limits wording (R4-7)`. R4-6 stays for the release commit.
