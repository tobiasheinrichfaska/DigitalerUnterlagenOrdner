# Refutation of review of belegtool-archives PR#1 (measured 2026-11-28, 4 cores, fullvenv python -I)

Measurements (repro unchanged): lie.py 400 3 -> accepted, 0.7 s, RSS 826 MB. lie.py 400 0 (honest) -> refused. repro.py a (5x99MiB) -> accepted 0.9 s, RSS 612 MB.
Baseline with NO guard: raw inflate of 400 MB zeros = 0.81 s (repro e). The PR comment's "~30 s / ~1.5 GiB" is NOT reproduced: real cost is ~1 s / ~0.8 GB.

(A) lying compress_size bypass: CONFIRMED as a fact (guard is bypassable, trivially), but severity is LOW not HIGH. Bypass only gets what was already
    legal before the PR: <= BOMB_CAP_BYTES (500 MB) actually read, enforced by f.read(remaining+1) + shared budget. Cost ~1 s, <~1 GB.
(B) S-5 still reachable via 5x99 MiB: CONFIRMED, ACCEPTED-RISK. 495 MB total is inside the designed 500 MB budget; 0.9 s, 612 MB. Any per-member threshold has this
    gap; the guard cannot close it, only the total cap does. Not a DoS for a desktop tool (one user, own file, ~1 s, then a "PDF" of zeros fails downstream).
(C) bound real work: PARTLY CONFIRMED. The real bound already exists (total cap, actual-read). A ratio guard on declared sizes is only a cheap pre-filter against
    honest bombs; it gives no security against a deliberate attacker. Worth fixing only for memory (f.read(500MB) = one 500 MB bytes + BytesIO copy ~ 2x).
(D) harsh whole-archive refusal: CONFIRMED (design inconsistency). Per-member degrade matches bzip2/LZMA/corrupt handling and loses nothing else in the archive.
(E) tests weak: CONFIRMED (AttributeError-only failures on old code; nested test should assert the Kompressionsrate reason; add lying-header/ZIP64/cs=0 cases).
(F) docs/semver: CONFIRMED but trivial (behaviour change -> 0.2.0, README bullet, then bump pin in host requirements.txt + CI raster-parity). Only if the guard is kept.

Worst real cost under existing caps: ~500 MB decoded, ~1 s inflate on zeros (slower for less trivial data but still bounded by 500 MB), peak RSS ~1 GB
(read buffer + BytesIO copy; nested levels share one budget so it does not multiply). Acceptable on a desktop; marginal on a small terminal-server session
(several users x 1 GB), which is the only real argument for tightening.

## Recommendation (minimal, works against lying headers)
Option 1 (recommended, smallest): keep the declared-size check but make it per-member degrade (`_not_importable(base, reason=ZIP_RATIO_REFUSAL)`, continue) -> fixes D,
  fine as honest-bomb pre-filter; state in docs that it is NOT a security boundary; the 500 MB cap is. Fixes E with reason-asserting tests. Close A/B as accepted.
Option 2 (if memory on terminal servers matters): replace read(remaining+1) by a chunked loop (1 MiB) with (i) a per-member cap, e.g. 200 MiB, raising -> degrade that
  member, and (ii) optionally count compressed bytes consumed by wrapping the BytesIO passed to ZipFile in a class counting read() bytes (ZipExtFile reads raw
  via self._fileobj; position is observable with tell()), abort when inflated > 200 * consumed_compressed AND inflated > 100 MiB. This is lie-proof because it
  uses real consumed bytes (padding is never consumed after the deflate stream ends: the lie.py padding is simply not read, so the real ratio stays ~1000:1 -> refused).
  Trade-off: ~25 lines + tests, still degrades per member; legit sparse data at >200:1 over 100 MiB gets degraded (same FP as the PR).
Not recommended: per-archive wall-clock budget (nondeterministic, flaky on slow/RDP machines).
Decision: Option 1 now (+ tests/docs, 0.2.0); Option 2 only as a follow-up if memory is a reported problem.
