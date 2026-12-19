# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Resource budget of one redaction (audit round 11): bounded stream decoding, streaming digests, a time budget.

A stream is never decoded into memory without knowing an upper bound of its decoded size first: the bound comes from
the filter chain (a first Flate filter is measured by incremental inflation, every other filter has a worst-case
expansion factor). Over the limit -> ``TooLarge`` (a ``Doubt``: the page is rasterised instead of copied). One
operation may decode ``TOTAL_LIMIT`` bytes in all and run ``TIME_LIMIT`` seconds; both refuse with a German reason."""

from __future__ import annotations

import hashlib
import threading
import time
import zlib

import pikepdf

from core.redaction import RedactionError

STREAM_LIMIT = 64 * 2 ** 20     # one content stream / resource stream decoded
TOTAL_LIMIT = 512 * 2 ** 20     # everything decoded for analysis in one operation
DIGEST_LIMIT = 1 * 2 ** 30      # largest stream still compared by its decoded digest (images can be big)
TIME_LIMIT = 120.0              # seconds per redaction

_CHUNK = 1 << 20
_INF = float("inf")
_CANON = {"FlateDecode": "Flate", "Fl": "Flate", "ASCIIHexDecode": "ASCIIHex", "AHx": "ASCIIHex",
          "ASCII85Decode": "ASCII85", "A85": "ASCII85", "RunLengthDecode": "RunLength", "RL": "RunLength",
          "LZWDecode": "LZW", "LZW": "LZW"}
_FACTOR = {"Flate": 1032, "ASCIIHex": 0.5, "ASCII85": 4, "RunLength": 64, "LZW": 2730}

_state = threading.local()


class Doubt(Exception):
    """A kept page cannot be analysed: it is rasterised instead of copied."""


class TooLarge(Doubt):
    """A stream decodes to more than the limit allows."""


def start() -> None:
    """Begin a new operation on this thread: clock and decode counter."""
    _state.deadline = time.monotonic() + TIME_LIMIT
    _state.total = 0


def check_time() -> None:
    deadline = getattr(_state, "deadline", None)
    if deadline is not None and time.monotonic() > deadline:
        raise RedactionError("Zeitlimit überschritten: Die Datei ist zu umfangreich, um sie in angemessener Zeit "
                             "sicher zu schwärzen. Es wurde nichts geschwärzt.")


def _note_decoded(n: int) -> None:
    _state.total = getattr(_state, "total", 0) + n
    if _state.total > TOTAL_LIMIT:
        raise RedactionError("Datei zu komplex: Der Inhalt der Datei ist entpackt zu groß, um ihn sicher zu "
                             "schwärzen. Es wurde nichts geschwärzt.")


def _filters(stream):
    """Canonical filter names of the chain, or None when it is not a plain name / array of names."""
    f = stream.get("/Filter")
    if f is None:
        return []
    items = list(f) if isinstance(f, pikepdf.Array) else [f]
    out = []
    for it in items:
        name = str(it).lstrip("/")
        out.append(_CANON.get(name, name))
    return out


def _has_predictor(stream) -> bool:
    parms = stream.get("/DecodeParms")
    if parms is None:
        return False
    items = list(parms) if isinstance(parms, pikepdf.Array) else [parms]
    for p in items:
        try:
            if p is not None and int(p.get("/Predictor", 1)) > 1:
                return True
        except Exception:
            return True
    return False


def _inflate(raw: bytes, cap: int, sink=None) -> int:
    """Inflate ``raw`` in chunks; the decoded size (stops once it reaches ``cap``); ``sink`` gets every chunk."""
    d = zlib.decompressobj()
    total, buf = 0, raw
    try:
        while buf and not d.eof:
            out = d.decompress(buf, _CHUNK)
            total += len(out)
            if sink is not None and out:
                sink(out)
            if total >= cap:
                return total
            buf = d.unconsumed_tail
            check_time()
    except zlib.error:
        pass
    return total


def _bound(stream, raw: bytes, cap: int):
    """An upper bound of the decoded size (``inf`` when the chain cannot be bounded)."""
    chain = _filters(stream)
    b = float(len(raw))
    for i, f in enumerate(chain):
        if f == "Flate" and i == 0 and b * _FACTOR["Flate"] > cap:
            b = float(_inflate(raw, cap + 1))
        elif f in _FACTOR:
            b *= _FACTOR[f]
        else:
            return _INF
    return b


def fits(stream, limit: int | None = None) -> bool:
    """True iff the decoded size of ``stream`` is within ``limit`` (default ``STREAM_LIMIT``), without decoding
    it in full (at most ``limit + 1`` bytes are inflated to measure). A stream that cannot be read at all fits:
    nothing can expand from it."""
    limit = STREAM_LIMIT if limit is None else limit
    try:
        raw = stream.read_raw_bytes()
    except Exception:
        return True
    return _bound(stream, raw, limit) <= limit


def decode_limited(stream, limit: int | None = None) -> bytes:
    """Decoded bytes of ``stream``; ``TooLarge`` when over the stream limit, ``Doubt`` when it cannot be decoded."""
    limit = STREAM_LIMIT if limit is None else limit
    check_time()
    try:
        raw = stream.read_raw_bytes()
    except Exception as e:
        raise Doubt(str(e)) from e
    if _bound(stream, raw, limit) > limit:
        raise TooLarge("stream too large")
    try:
        data = stream.read_bytes()
    except Exception as e:
        raise Doubt(str(e)) from e
    if len(data) > limit:
        raise TooLarge("stream too large")
    _note_decoded(len(data))
    return data


def decoded_digest(stream):
    """SHA-256 hex of the decoded bytes, or None when it cannot be decoded within ``DIGEST_LIMIT``."""
    try:
        raw = stream.read_raw_bytes()
    except Exception:
        return None
    chain = _filters(stream)
    if chain == ["Flate"] and not _has_predictor(stream):
        h, size = hashlib.sha256(), [0]

        def sink(chunk):
            h.update(chunk)
            size[0] += len(chunk)
        try:
            d = zlib.decompressobj()
            buf = raw
            while buf and not d.eof:
                out = d.decompress(buf, _CHUNK)
                sink(out)
                if size[0] > DIGEST_LIMIT:
                    return None
                buf = d.unconsumed_tail
                check_time()
            return h.hexdigest()
        except zlib.error:
            pass  # a damaged stream: let the library decide below
    if _bound(stream, raw, DIGEST_LIMIT) > DIGEST_LIMIT:
        return None
    try:
        return hashlib.sha256(stream.read_bytes()).hexdigest()
    except Exception:
        return None


def raw_digest(stream):
    try:
        return hashlib.sha256(stream.read_raw_bytes()).hexdigest()
    except Exception:
        return None


def generalized_size(stream) -> float:
    """What a generalized save would decode of ``stream`` (filters this module cannot bound are not decoded by the
    library either: the chain ends there)."""
    try:
        raw = stream.read_raw_bytes()
    except Exception:
        return 0.0
    b = float(len(raw))
    for i, f in enumerate(_filters(stream)):
        if f == "Flate" and i == 0 and b * _FACTOR["Flate"] > DIGEST_LIMIT:
            b = float(_inflate(raw, DIGEST_LIMIT + 1))
        elif f in _FACTOR:
            b *= _FACTOR[f]
        else:
            break
    return b
