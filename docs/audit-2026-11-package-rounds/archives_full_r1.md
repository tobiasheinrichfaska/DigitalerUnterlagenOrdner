# belegtool-archives full audit r1 (origin/main 3ed3cef, py3.13 venv; scripts in $SCRATCH/audit/ar/t1..t5.py)
Baseline: 150 tests pass on 3.12/3.13/3.14 with -W error::DeprecationWarning (no tarfile extract() used, so no 3.12-3.14 filter issue).

## AR-1 MEDIUM  tar.gz "header flood": entry cap checked only after getmembers() has built every TarInfo
Repro (t1.py tarhdrs 600000): 1.3 MB .tar.gz of 600k empty-file headers (307 MB inflated, under the 500 MB cap) -> 13.8 s, 901 MB RSS, then "zu viele Einträge (600000 > 500)". At the cap (~1M headers) ~23 s / ~1.5 GB. Plain tar and zip-in-tar nested the same.
Fix: iterate `for m in tf` (lazy) and abort once files > budget.max_members, or cap len(data)//512 headers before opening.

## AR-2 MEDIUM  .msg RTF pipeline = CPU DoS (no deadline, pure-Python)
Repro (t3.py rtf): crafted LZFu stream (all back-references, valid CRC): 0.85 MB in -> 6.8 MB out in 1.5 s (ratio 8x, ~0.6 MB input/s). MAX_RTF_BYTES=32 MB => ~55 s decompress + 272 MB output. rtf_deencap on 8 MB "{}" = 4.2 s, "\b " 1.4 s (0.2-0.5 s/MB) => ~140 s+ on 272 MB. Total >3 min GIL-bound per message; every embedded message repeats it (member cap 500), and the 32 MB comment "output far below bomb cap" ignores time. Not charged to budget.
Fix: read raw_size from the 16-byte header and reject > e.g. 8-16 MB BEFORE decompress; cap MAX_RTF_BYTES to ~2-4 MB; run deencapsulate only if len(rtf) <= cap; optionally time deadline.

## AR-3 LOW/MED  _parse_props reads up to MAX_BODY_BYTES (64 MB) as property table
Repro: 4M-entry table (61 MB): 2.4 s, ~790 MB RSS per message (dict of tuple keys), repeated per embedded message. A real property stream is a few KB.
Fix: cap properties stream at ~1-4 MB (and entries <= 64k).

## AR-4 MEDIUM  EML: unknown charset loses the WHOLE mail incl. attachments
Repro (t2.py badcharset / unknown-8bit): `Content-Type: text/plain; charset=unknown-8bit` (common from Mutt/cron/old MTAs) -> body_part.get_content() LookupError -> except -> result = only "Unbekannte E-Mail – nicht importierbar", no reason, attachments never reached.
Fix: wrap get_content: fall back to get_payload(decode=True).decode("utf-8","replace"); keep processing attachments; give the reason.

## AR-5 MEDIUM  EML routing by case-sensitive byte sniff -> valid mail reported as "Ungültige MSG-Datei"
Repro: `from: a@b\r\nsubject: x\r\ncontent-type: text/plain\r\n\r\nbody` or a mail with only Subject/To headers -> not CFB, no b"From:"/b"Content-Type:" -> falls into the .msg branch -> ValueError("Ungültige MSG-Datei"). Header names are case-insensitive (RFC 5322).
Fix: CFB signature -> msg, everything else -> EML parser (let parse produce the error / empty result); or case-insensitive/line-anchored sniff.

## AR-6 MEDIUM  EML: attached message/rfc822 silently dropped (body of forwarded mail lost)
Repro (t2.py attached-eml): multipart/mixed with `message/rfc822; Content-Disposition: attachment; filename=fwd.eml` -> result is only ['outer.txt']. get_payload(decode=True) is None for message/* (so the "message/rfc822": ".eml" entry in _ctype_ext is dead), and the inner text part is neither attachment nor image so walk() drops it too. No notice. Contradicts the nested-container promise (#12) for the most common nested case (forwarded mail).
Fix: for content-type message/rfc822 take part.get_payload(0).as_bytes() and route through _member_for_attachment/_extract_nested (name from filename or subject + ".eml"); do not descend into it in walk().

## AR-7 LOW/MED  tar.gz/bz2/xz is charged twice: inflation + member reads
Repro (t1.py doublecharge 300): 300 MB tar.gz of one 300 MB PDF -> "TAR-Archiv überschreitet beim Entpacken das Limit" although limit is 500 MB (effective cap for compressed tar = 250 MB; zip = 500 MB). _inflate_tar_stream take_bytes(len(out)) then each member read charges again.
Fix: charge only once (inflation charge, then members of a compressed tar read against a separate sub-budget), or document the 250 MB cap.

## AR-8 LOW  MSG: non-data attachments bypass the member cap; attachment ctor reads up to 4x64 MB strings uncharged
Repro (t5.py 800): 800 attachments with method=2 (link) -> 801 result nodes with BOMB_CAP_ENTRIES=500 (take_member only called for data/embedded). Each MsgAttachment() decodes long/short/display/cid strings (cap 64 MB each) outside the budget; cross-linked FAT chains (olefile does not detect sharing between streams; not crafted here) would multiply the reads.
Fix: take_member() for every attachment; cap name/cid streams at e.g. 64 KB.

## AR-9 LOW  mail paths skip the "%PDF" check and drop reasons
Repro (junk converter): zip member -> "a.png – nicht importierbar (PDF-Inhalt ungültig)"; EML attachment and mail body with the same converter result -> accepted as leaf with b"JUNK" content. _convert_mail_body also drops the failure reason (every other path shows it). _convert is not size-capped (converter output not charged); `data.getvalue().strip()` copies the whole PDF.
Fix: validate in _convert (one place); use data.getvalue()[:1024].lstrip().

## AR-10 LOW  names are not normalised in the library (host _clean_names currently compensates)
- EML attachment filename via encoded-word keeps `../../a\nb\x00.pdf` as leaf name (t2.py fname), not path-split like zip/tar.
- _split_member_path: names consisting only of ./.. (e.g. "../../..", ".") fall back to the raw basename -> leaf named ".." / "." although docstring says they are dropped. Zip names up to 64 KB stay as leaf names (60004 chars). Control/bidi (U+202E) kept, NUL cut by zipfile. "a/../b.pdf" lands in folder "a" (cosmetic). _ensure_folder merges by name only, so a nested-container folder "x.zip" absorbs a later member path "x.zip/y.pdf".
Fix: sanitise in one place (strip control/bidi, cap 255, reject ./..) so the package is safe standalone.

## AR-11 LOW  misc robustness
- Deep multipart (3000 levels) -> RecursionError from the stdlib parser -> whole mail "Unbekannte E-Mail" without reason (500 levels fine). 
- 500 MB deflate zip member (2 MB zip): 0.8 s but RSS 982 MB (data copy + BytesIO(data) + content); nested levels hold their buffers simultaneously, budget bounds decoded bytes, not peak memory.
- Nested ".tar.gz"/".tbz2" member is not in _NESTABLE_EXTS (ext == ".gz") -> "nicht importierbar".
- Symlink/hardlink tar entries are skipped silently (isfile()).

## AR-12 INFO
- CI tests only Python 3.13 although requires-python >=3.10 (3.12/3.14 verified locally: green; 3.10/3.11 untested). No test measures time/RSS, so AR-1/2/3 have no regression guard.
- rtf_deencap docstring "output size never exceeds the input size" is false (\u1 -> &#1;, up to 1.33x).
- olefile recurses over degenerate directory right-sibling chains (~900+ attachments from a hostile/odd writer -> RecursionError -> "Ungültige MSG-Datei"); fails safe, messaging only.
- Checked, no issue: bzip2/LZMA refusal, duplicate zip names (opened by ZipInfo), encrypted members degrade, shared _Budget charge-before-fail, spent budget degrades visibly, multi-stream/double-compressed tar, 3.12-3.14 tarfile filters (extract() unused), standalone boundary test, HOST import of package (no cycle).
