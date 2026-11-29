# belegtool-archives r3 — refutation of R3-1..R3-6 + 9 survivors (PR#2 f3814c4 + PR#1)

Method: reproduced every claim on a copy of the reviewer's worktree ($S/r3wt), then built the fix in $S/r3ref and measured/mutated it.
Result patch (3 files, all on top of PR#2+PR#1): `$S/audit/archives_r3_refuter_fix.patch` (belegtool_archives/archives.py, msg_reader.py, tests/test_r3_hardening.py, 36 new tests).
Suite on r3ref: 308 passed (272 old + 36 new). Mutation run of the new code + the 9 old survivors: 17/17 killed (script $S/audit/r3/mut2.py).
Severity frame: desktop tool, user imports own exports; CPU DoS = long freeze of an uncancellable worker thread.

## R3-1 CONFIRMED (MEDIUM) — fix measured: 178 ms/part -> 2.9 ms/part (60x)
Where exactly: `policy.default` has NO header cache; every `part.get_content_type()/get_content_maintype()/get_content_charset()/get()`
runs `headerregistry.ContentTypeHeader.parse` -> `_header_value_parser.parse_content_type_header` again (get_bare_quoted_string ->
get_encoded_word per word). cProfile on 10 parts: 106 registry parses (~10/part: ~3 inside the feedparser while parsing — it calls
get_content_type/maintype per part —, then get_body/_find_body, walk-loop maintype, `_one_part` maintype + type, `part.get("Content-Disposition")`, charset). One parse of a 15 KB
Content-Type = 20 ms, so a stdlib-side cache would still leave 20 ms/part; only not parsing at all is cheap.
Does compat32 avoid it? Yes: `Message.get_content_type` = `_splitparam(str)`, 0.004 ms for the same header (measured).
Obstacle: `EmailMessage.get_body/is_attachment` need parsed header objects (`c_d.content_disposition`). Fix (in the patch, ~20 lines):
`_MAIL_POLICY = policy.compat32.clone(message_factory=_MailPart)` with `class _MailPart(EmailMessage)` overriding `is_attachment` via
`get_content_disposition()`; two `part.get(...)` call sites -> `_raw_header(...)` (compat32 returns `Header` objects for 8-bit values:
`'Header' object has no attribute 'lower'` shows up in 2 old tests otherwise); `msg["date"]` -> `_raw_header`. `_CappedPolicy` deleted
(nothing parses headers any more; the cap stays for `decode_header`, which is quadratic in encoded-word count: 20k words 0.7 s, 50k words 4 s).
Numbers on the reviewer's repro (m3.py, 15 KB name, N=100): ct_words_param 16.6 s -> 0.27 s; cd_inline_words 3.9 s -> 0.31 s (3 ms/part); all other variants <= 3.6 ms/part.
Per MB of mail now ~0.2 s instead of 6-10 s. A part-count cap is NOT needed any more (500 attachment cap exists; inline parts cost 3 ms) —
optional hardening only. Regression tests: deterministic (registry parser monkeypatched to raise) + loose time bound (60 parts x 15 KB < 5 s).

## R3-2 CONFIRMED (LOW-MEDIUM) — ladder designed, no risk from the cp1252 holes
Latin-1 label + Windows-1252 bytes (€ „ “) is the commonest real mislabel (Outlook, many gateways); WHATWG decodes iso-8859-1/latin1/l1/ascii as windows-1252.
Ladder (in the patch, `_decode_text`):
1. BOM sniff first (FF FE 00 00 / 00 00 FE FF -> utf-32, EF BB BF -> utf-8-sig, FF FE / FE FF -> utf-16), strict; on failure fall through.
2. label in LATIN1_FAMILY {iso-8859-1, iso8859-1, iso_8859-1, latin-1, latin1, l1, cp819, ibm819, us-ascii, ascii, ansi_x3.4-1968}: utf-8 strict -> cp1252 strict -> latin-1.
   (iso-8859-15 deliberately NOT in the family: 0xA4 is EUR there, cp1252 would give the wrong sign. Other real labels e.g. iso-8859-2 untouched: tested 0xF8 -> ř.)
3. any other label: label (+aliases) -> utf-8 -> cp1252 -> latin-1 (unchanged).
Risk check: cp1252 is undefined at 0x81/0x8D/0x8F/0x90/0x9D; Python raises there, so such text falls through to latin-1 (same as today). A genuine latin-1 text with C1 controls is not
a real thing; a genuine latin-1 text that happens to be valid UTF-8 multibyte (e.g. "Ã¼") is practically nonexistent. BOM false positive needs a latin-1 text starting "ÿþ" AND decoding strictly as UTF-16: ignorable.
Applies to Subject/filename words too (same helper): "Preis 5€" and "Rü€.pdf" survive. 14 parametrised tests.

## R3-3 CONFIRMED (MEDIUM-LOW) — aliasing is real; fix measured 9.4 s -> 0.2 s
Aliasing in practice: olefile does not check sector-chain overlap; the reviewer's CFB (hand-crafted, 4.3 MB, N=16 embedded messages whose RTF dirent points to one 4 MiB chain) reproduced
9.1 s here (r3.py 16) and r4.py (100 embedded sharing one 6 MiB body) 6.5 s. Real Outlook never writes this; a hostile .msg (typical phishing carrier) can. 500 members -> minutes.
Better than a budget alone: the cost is the pure-Python CRC (0.68 s per 4 MiB). RTF CRC = CRC-32 with init 0 / no final xor, and
`F(0,d) = zlib.crc32(d) ^ zlib.crc32(bytes(len(d)))` (linearity). Verified equal to `compressed_rtf.crc32` on 0/1/7/4096/70000 random bytes and 4 MiB: 3 ms vs 680 ms. That alone makes N=16 0.2 s.
Plus the per-file read budget (defence in depth, in the patch): `MAX_READ_BYTES = 64 MiB`, shared via `parent._read_left` like `_rtf_left`; `_stream_path(..., charge=True)` charges `ole.get_size(path)` per
read (same stream twice = twice) and raises `MsgTooLarge("Lese-Budget der Datei erschöpft")` (already degrades visibly through the existing handlers); attachment payload reads pass `charge=False`
(they are charged by the importer's own 500 MB budget — charging them here would refuse legitimate big attachments). r4.py: 6.5 s -> 0.7 s. Tests: CRC equivalence, aliased-read charge (limit patched to 10 kB).
Note: 64 MiB is also the single-body cap, so one legitimate 64 MiB body uses the whole budget; later embedded bodies degrade visibly. Acceptable (bodies of that size do not occur).

## R3-4 CONFIRMED (LOW) — frequency unverified; fix in patch (18 lines)
Reproduced (f2.py): base64 AND quoted-printable CTE on message/rfc822: stdlib feedparser parses the still-encoded text as a message (baseline: forwarded folder holds one "E-Mail.txt" of base64 text; qp mangled
the same way, attachment lost). Fix: `_decode_encoded_message(inner, cte)` = `inner.as_bytes()` -> `binascii.a2b_base64` / `quopri.decodestring` -> `_parse_mail`; ids of the garbage-parsed sub-tree still go into `skip`
(else they would be walked at the outer level). Undecodable -> None -> ordinary attachment path (no crash; tested). After the fix `b64fwd.eml/{body, a.pdf}` and `qpfwd.eml/{body, a.pdf}` match the plain forward.
RFC 2046 forbids it, so ACCEPTED-RISK would also be defensible; the patch is cheap and tested, ship it.

## R3-5 CONFIRMED but only in PR#2 as written (LOW) — becomes a non-issue with R3-1's fix; kept honest
Cause: `_CappedPolicy.header_fetch_parse` blanks the Content-Type DURING parsing, so the feedparser saw no boundary. Under compat32 the cap is applied after parsing (structure already built) so the repro
(3500 params, 27 KB) keeps the attachment already; but the root's Content-Type would still be deleted afterwards -> real body no longer selected as body (text lost; mutant N1 proves it: attachments kept,
body gone). So the patch exempts `content-type/content-disposition/content-transfer-encoding/mime-version` from `_drop_oversized_headers` (they are plain strings, parsed linearly: 4 MB Content-Type with 350k params 0.86 s, 400 KB 0.06 s)
and moves the cap to what is actually quadratic: the NAME taken out of them (`_filename_of`: value > 16 KiB -> try the next header, fall back to "Anhang"). Test asserts attachment AND body survive. No boundary-splitting fallback or notice needed.

## R3-6 plan (docs/version) — split between PR#2 and the release commit
PR#2 (cheap, no tag implied): README line 44 licence text (`".[msg]"  # + .msg support (olefile BSD-2, compressed-rtf MIT)`) — it is a factual error in the diff's own domain; document the caps
(header 16 KiB incl. what is exempt, charset ladder, forwarded-mail folders, tar placeholders "Verknüpfung"/"Archiv beschädigt", RTF 4/8/16 MiB + de-encap 4 MiB, MAX_READ_BYTES, `limits.ZIP_*` by NAME) in README "Limits"; the 36 tests.
Release commit (after PR#2 merges; 0.2.0): `__version__` single-sourced: `from importlib.metadata import version, PackageNotFoundError`; `try: __version__ = version("belegtool-archives") except PackageNotFoundError: __version__ = "0+unknown"`
(no more "0.1.0" vs wheel 0.2.0; add a test comparing it with `pyproject.toml` when the source tree is present); README pin line `@v0.1.0` -> `@v0.2.0`; tag v0.2.0.
Host TODO (separate host PR, same session as the pin bump): bump `requirements.txt` `belegtool-archives @ ...@v0.2.0` + CI job pins, delete `_zip_ratio_guard` wrapper in `universal_importer/archives.py` (it raises for the WHOLE archive and makes the package's per-member degrade unreachable, also for nested zips),
re-run `tests/test_zip_member_guard_host.py`, `tests/test_limits.py`, `tests/test_no_gpl_msg_deps.py`; CLAUDE.md pin/version text.

## R3-7 (info, not asked) — tar hardlink -> "Verknüpfung" is cheap to import via `tf.extractfile`; skip unless wanted.

## Survivors (all now killed by tests/test_r3_hardening.py, cheapest deterministic form)
- M1/M2 (cap 16K->64K, `>`->`>=`): assert `_MAX_HEADER_BYTES == 16*1024`; Subject of exactly cap chars kept, cap+1 dropped (base name starts with "xxxx" or not). Kills both.
- M11 (no unfold): `filename="abc\r\n def.pdf"` -> must equal `abc def.pdf` (mutant keeps the CRLF in the name). The RFC 2047 and RFC 2231 folded variants do NOT discriminate (checked) — do not use them.
- M12 (2231 charset ignored): `filename*=iso-8859-2''%F8ada.pdf` -> "řada.pdf" (utf-8/cp1252 guess would give "øada").  windows-1252 would NOT kill it (ladder reaches cp1252 anyway).
- M13 (header order): CD `filename=cd.pdf` + CT `name=ct.pdf` -> "cd.pdf" present, "ct.pdf" absent.
- M19 (forwarded name): filenames "weiter"->"weiter.eml", "weiter.pdf"->"weiter.pdf.eml", "weiter.eml" stays.
- M18 (forwarded container member): NOT equivalent after all — with `_ARCHIVE_MAX_MEMBERS=5` and empty forwarded mails, exactly 2 folders fit (body + 2x(container+body)); mutant fits 4.
- M24 (final RTF size check): hand-built LZFu stream "control 0x00 + 8 literals" (CRC from compressed_rtf), `decompress_rtf(blob, 8)` ok, `(blob, 4)` raises `MsgTooLarge` — the in-loop check only runs between control bytes.
- M36 (attach props cap): attachment with method 7 whose `__properties_version1.0` is padded past `MAX_ATTACH_PROPS_BYTES` -> reason "ohne Daten" (props ignored), mutant gives "Web-Verweis".
- M9 (us-ascii alias) stays EQUIVALENT (codec alias exists); with the new latin-1 family the label is also listed there.
New-code mutants N1..N8 (structure-header exemption, name cap, latin-1 family, BOM, CTE decode, read charge, CRC, compat32 vs default): all killed (N1 only after strengthening R3-5's test to check the body text, not just the attachment).

## Verdicts
R3-1 CONFIRMED MEDIUM (fix: compat32 + _MailPart, -60x) | R3-2 CONFIRMED LOW-MEDIUM (ladder in patch) | R3-3 CONFIRMED MEDIUM-LOW (zlib CRC + read budget) | R3-4 CONFIRMED LOW (decode CTE, frequency unknown)
R3-5 CONFIRMED for PR#2 as written, resolved by R3-1 + structure-header exemption | R3-6 CONFIRMED (README licence line is the only item that must be in PR#2) | survivors: all 9 testable, tests included.
Not tested here: Python 3.12/3.14 (only the 3.13 venv was available); compat32 behaviour is stdlib-stable across them, but run the CI matrix. No real-world .eml corpus was available to diff old vs new trees — the 272 existing mail tests (charsets, nested, forwarded, bomb) pass unchanged.
