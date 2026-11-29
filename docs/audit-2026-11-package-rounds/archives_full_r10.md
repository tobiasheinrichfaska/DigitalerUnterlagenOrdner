# belegtool-archives full audit r10 - PR#2 head 2e32074 (explicit-refspec fetch verified; 46 commits over main 3ed3cef; PR#1 = 3827fbd)
VERDICT: **NOT CLEAN: 3 product objections (R10-1 MEDIUM, R10-2 LOW, R10-3 LOW), 1 test-gap objection (R10-4, 11 non-equivalent mutation survivors), INFO items.** Scripts/outputs: $S/audit/r10/ (shapes.py = 50 mail shapes, body_swap.py, applesplit.py, m_probe.py, test_r10_gaps.py = candidate tests, muts.json, mut_out.txt).

## Evidence
- Head 2e32074 == REST head; 679 passed on 3.12/3.13/3.14 with `-X dev -W error -W error::ResourceWarning` (absolute venv paths). Throwaway merge with PR#1 (3827fbd): textually clean, **687 passed** (3.13). PR body (REST): 46 commits, 679 tests, 6/6 check-runs success, test_r9_findings = 8 tests, test_r9_gaps = 32 cases: all verified.
- Wheel+sdist 0.2.0 == `__version__` == pyproject; 5 modules + LICENSE/COPYING; `python -I -X dev -W error -W error::ResourceWarning -c "import belegtool_archives"` clean on 3.12/3.13/3.14 (installed with [msg]); `__all__` resolves. 60 tracked files, no .orig/.rej; every .py has both SPDX lines; CLA section byte-identical to host; lib pyflakes clean (13 unused imports in tests only, INFO). Standalone boundary: only stdlib + olefile/compressed_rtf imports.
- Host consumer (cf. ff03e74, PYTHONPATH=ar_r10): 14 archive/mail/import test files 383 passed, 3 skipped, 1 xfailed (known strict xfail); wider 22-file selection 207 passed + 1 failed = test_public_surface::test_headless_entry_points_import (win32file, Windows-only, not package-caused).
- Fuzz (fresh seeds, -X dev -W error): RTF 100 000 random token strings over cp932/936/949/950/1252/65001/bogus cps (3.12/3.13/3.14): 0 exceptions, 0 lone surrogates in text, 0 invalid NCRs in html, worst 0.03 s; 8 000 mutated mails from 50 real-world shapes (3.12+3.14, 0 unexpected, worst 0.013 s); 1 500 msg mutations (3.14) 0 bad; 150 zip/tar/gz containers (3.13, worst 1.4 s, 530 MB RSS) 0 bad; 2 027+98 CFB corruptions 0 unexpected; hostile timings h1.py all <= 3.9 s (20 000 repair-needing sub-multiparts 3.9 s / 79 MB).
- README examples + new inline note extracted and RUN: all hold (see R10-1/2 for what the note does NOT cover).
- RTF surrogate/DBCS (1ea7589): reviewed; pairs, lone halves, high+high, high then \par/hex/text, DBCS lead byte + `\u`, `\uc0`, skipped destinations: all correct (rtfcases.py). Only issue: docstring says output <= 4/3 of input; `\u-1` (4 bytes) -> `&#65535;` (8 bytes) = 2x (INFO-1, bounded by MAX_DEENCAP_BYTES 4 MiB -> 8 MiB).
- Mutation run 10 (new operator families: and/or swap, `not` deletion, in/not in, is/is not, True/False, binop swap, aug-assign sign, method swap lower/upper/strip/lstrip/startswith/endswith/find/split..., min/max/any/all, `[0]<->[-1]`, ifexp branch swap, return-not; seed 1010; 564 mutants enumerated, 180 run round-robin: archives 102, msg_reader 54, rtf_deencap 23, limits 1) against the FULL suite (3.13, -W error, -x): **155 killed, 25 SURVIVED, 0 timeouts**. 11 non-equivalent (R10-4; candidate tests kill all 11, file green on head: 12 tests), 14 equivalent (below).

## R10-1 MEDIUM (product): a binary part with neither a filename nor `Content-Disposition: attachment` is dropped silently
`_one_part`: attachment iff `"attachment" in disp or (fname and ...)`; an `application/*`, `audio/*`, `video/*` leaf without a usable name is skipped without a placeholder. Repro (shapes.py `pdf no name no disp`, `pdf inline no filename`, `related inline pdf cid noname`, `octet no name no disp`, `pdf name in Content-Description only`, `no body only pdf noname`): mail with `Content-Type: application/pdf` + base64 and no Content-Disposition/name (python `MIMEApplication(data)` without add_header, homegrown mailers) or `Content-Disposition: inline` (PDF in multipart/related referenced by Content-ID) -> result is only the body entry, the PDF is gone, no message. For a single-part `application/pdf` mail without name the whole payload vanishes. README states "An inline part without a filename is not an attachment" so this is documented, but it is exactly the silent-loss class the README denies for everything else.
Fix: after the body/image/multipart/message branches, every remaining leaf with a decodable non-empty payload is an attachment named `Anhang<ext from type>` (exclude only `application/pgp-encrypted` + `*-signature` control parts); also use Content-Description as a name fallback. Pin with the 5 shapes above.

## R10-2 LOW (product, pinned by r4/r9 tests): text parts are dropped silently
(a) Apple Mail splits a message as text / inline attachment / text: only the FIRST text part becomes the body (`msg.get_body`), "AFTER-TEXT betrag 99" is lost (applesplit.py; also two plain text parts in multipart/mixed). (b) inline `text/*` with a filename (csv, xml - e.g. an XRechnung/ZUGFeRD XML -, ics, vcf, html, txt) is dropped (pinned by `test_inline_text_calendar_and_text_signatures_stay_out`, justified there as "signature"; real signatures are `application/pgp-signature`/`pkcs7-signature`, which ARE imported). (c) `inline text/html; filename=r.html` + plain body: the html FILE wins `get_body` (html preferred) and becomes "the body", the real plain body is lost (shapes.py `inline text/html named + plain body`).
Fix: further text parts with content become `<base> (Teil n).txt/.html`; inline text with a filename is an attachment unless it is the chosen body. Needs an owner decision (pins change).

## R10-3 LOW (product): a named attachment whose payload decodes to nothing leaves no trace
`content = part.get_payload(decode=True); if content: ...` (no else for non-message types): `Content-Disposition: attachment; filename=e.pdf` with a base64 body of invalid characters / empty -> nothing, no placeholder (shapes.py `bad base64`, `empty pdf part`). The user cannot tell the invoice existed. Fix: `_not_importable(fname, reason="Inhalt leer oder nicht dekodierbar")`.

## R10-4 LOW (tests): 11 non-equivalent survivors, each reproduced; candidate $S/audit/r10/test_r10_gaps.py (12 tests, green on head, each mutant verified KILLED by killcheck.py)
M010 trim of RFC 2231-decoded file name blanks (`.strip()`->`.lstrip()`), M017 `exists(emb) and get_type==STORAGE` -> `or` (stream-typed 3701000D), M031 `_budget_for` first injected converter wins, M043 nested **tar** folder depth (`folder_depth + 1`) not pinned (zip is), M045 `\u` inside a skipped destination (fonttbl) must not emit, M093 double-charge hint only for compressed tar, M101 undecodable encoded rfc822 name (`fname or ...`), M134 `_split_member_path("../")` fallback `rstrip("/")`, M144 image branch `"inline" in disp or cid` (bare image dropped / inline without cid imported), M159 RFC 2231 `boundary*0*=` (`star.strip("*")`; needs a repair-forcing header, the sniffing fallback masks it otherwise), M172 multi-stream gzip tar (`if not buf or ...` - the documented pigz/pbzip2 support had NO test).
Equivalent (14): M019/M154/M129/M178/M047/M089 `_rtf_left`/`_read_left`/`produced` are 1-element lists ([0]==[-1]); M116 1-tuple from struct.unpack; M103 message/rfc822 payload is a 1-element list; M080 `split('"')` vs `rsplit('"')` without maxsplit; M102 `bool(mask & f)` vs `int(...)` (only truthiness used, `if self.strings_unicode`); M108 `.strip()[:N].strip()` vs `.lstrip()[:N].strip()` (trailing blanks removed by the second strip); M052 `_clean_cte` fallback only compared with fixed tokens that always pass the token regex; M044 `listdir(True, True)` adds storages, none is named `...001F`; M061 `candidates[-1]` differs only for the labels `x-latin1`/`cp-819` (INFO-2: those prefixed labels currently decode cp1252 text as latin-1 C1 controls, i.e. the head is inconsistent with the README for them; the mutant would be better).

## Attachment-classification table (head 2e32074; leaf parts; "nothing lost / no dup / no junk" checked with shapes.py)
| shape | result |
|---|---|
| Apple Mail `inline; filename=x.pdf` (+ iOS, with folded params) | attachment OK |
| `attachment` without filename, name in Content-Type / RFC2231 / RFC2047 name | attachment OK (named) |
| no disposition, name only in Content-Type (pdf/txt/jpg) | attachment OK |
| inline image with/without Content-ID, filename or `Bild_<cid>.png` | imported once OK; two `image.png` both kept (host must rename) |
| bare image: no disp, no cid, no name | **dropped** (documented as image rule; same class as R10-1) |
| inline pdf + Content-ID in multipart/related, with filename | OK; **without filename dropped (R10-1)** |
| bare `application/pdf` / octet-stream, no name no disp | **dropped (R10-1)** |
| inline `text/*` with filename (csv/xml/ics/vcf/html/txt) | **dropped (R10-2b)** |
| second text part after an inline attachment (Apple Mail) | **dropped (R10-2a)** |
| multipart/signed S/MIME: `smime.p7s` attachment | one "nicht importierbar (kein Konverter)" leaf per mail (visible, junk-ish, by design) |
| S/MIME encrypted `application/pkcs7-mime` (with/without disp) | body empty + one `smime.p7m` placeholder OK |
| PGP/MIME encrypted: `pgp-encrypted` version part | silently dropped (control part, fine); `encrypted.asc` inline -> placeholder OK (fixed by R9-3); `signature.asc` placeholder (attachment or inline) |
| winmail.dat (TNEF, with/without disp) | placeholder, contents not unpacked (INFO-3) |
| Gmail calendar: `application/ics; attachment` | placeholder OK; `text/calendar` in alternative / inline named -> dropped (alternative: fine) |
| forwarded message/rfc822 (attachment or inline, with PDF inside) | folder with its own body + attachments OK, no duplicates |
| forwarded .msg inside .eml (octet-stream / ms-outlook, inline or not, no disp) | recursed into folder OK |
| Mailman digest / multipart/digest (parts without Content-Type) | each message -> folder OK; footer text part dropped (R10-2a) |
| DSN / MDN (`message/delivery-status`, `disposition-notification`, `text/rfc822-headers`) | dropped (informational); embedded original rfc822 -> folder OK |
| `message/partial` named | placeholder OK |
| duplicate names `a.pdf` x2 | both kept at package level OK |
| invalid base64 / empty named attachment | **nothing (R10-3)**; bad quoted-printable -> placeholder "PDF-Inhalt ungültig" OK |

## INFO
- INFO-1 `rtf_deencap` docstring "at most 4/3" is wrong (2x, see above). INFO-2 see M061. INFO-3 TNEF (winmail.dat) placeholders hide the real attachments of Outlook-sent mails (visible, no loss of knowledge). INFO-4 `test_inline_smime_signature_with_a_filename_is_one_attachment_not_a_crash` asserts `count <= 1` (passes when the part is dropped): weak. INFO-5 13 unused imports in tests (pyflakes). INFO-6 PR body "46 commits / 679 / 6 jobs" correct.
