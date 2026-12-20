# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Resource budget of one redaction (audit round 11): bounded stream decoding, streaming digests, a time budget.

A stream is never decoded into memory without knowing an upper bound of its decoded size first: the bound comes from
the filter chain (worst-case expansion factors; where those exceed the limit the chain is measured stage by stage,
each stage bounded by the limit, so a normal ``[ASCII85, Flate]`` stream is not refused). Over the limit -> ``TooLarge`` (a ``Doubt``: the page is rasterised instead of copied). One
operation may decode ``TOTAL_LIMIT`` bytes in all and run ``TIME_LIMIT`` seconds; both refuse with a German reason."""

from __future__ import annotations

import base64
import hashlib
import threading
import time
import zlib

import pikepdf

from core.redaction import RedactionError

STREAM_LIMIT = 64 * 2 ** 20     # one content stream / resource stream decoded
TOTAL_LIMIT = 512 * 2 ** 20     # everything decoded for analysis in one operation
DIGEST_LIMIT = 1 * 2 ** 30      # largest stream still compared by its decoded digest (images can be big)
MIDDLE_LIMIT = 32 * 2 ** 20     # most that a stage in front of another filter is decoded into memory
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


def reset() -> None:
    """End of an operation: no clock or counter of it reaches the next caller on this thread."""
    _state.deadline = None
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


def _inflate(raw: bytes, cap: int, sink=None, strict=False) -> float:
    """Inflate ``raw`` in chunks; the decoded size (stops once it reaches ``cap``); ``sink`` gets every chunk.

    A damaged stream: ``inf`` when ``strict``, else one chunk more than what came out (the failing call may
    have held that much)."""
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
        return _INF if strict else total + _CHUNK
    return total


def _ascii85_body(data: bytes) -> bytes:
    data = data.translate(None, b" \t\r\n\x0c\x00\x0b")
    if data.startswith(b"<~"):
        data = data[2:]
    end = data.find(b"~")
    return data if end < 0 else data[:end]


def _ascii85_size(data: bytes) -> int:
    data = _ascii85_body(data)
    z = data.count(b"z")
    return z * 4 + (len(data) - z) * 4 // 5


def _ascii85(data: bytes, cap: int):
    """The decoded bytes, or None when they cannot be bounded by ``cap``."""
    if _ascii85_size(data) > cap + 4:
        return None
    data = _ascii85_body(data)
    check_time()
    try:
        return base64.a85decode(data)
    except ValueError:
        return None


def _asciihex(data: bytes, cap: int):
    end = data.find(b">")
    data = (data if end < 0 else data[:end]).translate(None, b" \t\r\n\x0c\x00\x0b")
    if len(data) % 2:
        data += b"0"
    try:
        out = bytes.fromhex(data.decode("ascii"))
    except (ValueError, UnicodeDecodeError):
        return None
    return out if len(out) <= cap else None


def _runlength_size(data: bytes, cap: int) -> int:
    total = i = 0
    while i < len(data) and total <= cap:
        n = data[i]
        if n == 128:
            break
        if n < 128:
            total += n + 1
            i += n + 2
        else:
            total += 257 - n
            i += 2
    return total


def _lzw_size(data: bytes, cap: int, early: int) -> int:
    """Decoded length of an LZW stream (only the lengths of the table entries are kept)."""
    lengths = [1] * 256 + [0, 0]
    total = acc = bits = 0
    width, prev = 9, None
    for n, byte in enumerate(data):
        if not n % 65536:
            check_time()
        acc = ((acc << 8) | byte) & 0xFFFFFF
        bits += 8
        while bits >= width:
            bits -= width
            code = (acc >> bits) & ((1 << width) - 1)
            if code == 256:
                del lengths[258:]
                width, prev = 9, None
                continue
            if code == 257:
                return total
            if code < len(lengths):
                size = lengths[code]
            elif prev is not None:
                size = prev + 1
            else:
                return total
            total += size
            if total > cap:
                return total
            if prev is not None and len(lengths) < 4096:
                lengths.append(prev + 1)
                if len(lengths) + early >= (1 << width) and width < 12:
                    width += 1
            prev = size
    return total


def _parms(stream, index: int):
    """The decode parameters of filter ``index`` (a single dictionary counts for every filter)."""
    parms = stream.get("/DecodeParms")
    if parms is None:
        return None
    if isinstance(parms, pikepdf.Array):
        return parms[index] if index < len(parms) else None
    return parms


def _predictor_row(stream, index: int) -> float:
    """0 without a predictor, else the bytes of one row (a predictor pads its last row to the full length);
    ``inf`` when the parameters cannot be read."""
    try:
        p = _parms(stream, index)
        if p is None or int(p.get("/Predictor", 1)) <= 1:
            return 0.0
        columns, colors, bits = (int(p.get(k, d)) for k, d in
                                 (("/Columns", 1), ("/Colors", 1), ("/BitsPerComponent", 8)))
        if min(columns, colors, bits) < 1:
            return _INF
        return float((columns * colors * bits + 7) // 8)
    except Exception:
        return _INF


def _early_change(stream, index: int) -> int:
    p = _parms(stream, index)
    return int(p.get("/EarlyChange", 1)) if p is not None else 1


def _measure(stream, raw: bytes, cap: int, chain: list) -> float:
    """An upper bound of the decoded size of ``raw`` under ``chain`` (all names known to ``_FACTOR``).

    Fails closed: ``inf`` when a stage in front of another one cannot be decoded exactly (damaged, too large to
    hold, or with a predictor, whose output is not what the next stage gets here)."""
    rows = [_predictor_row(stream, i) for i in range(len(chain))]
    bound = float(len(raw))
    for f, row in zip(chain, rows):
        bound = bound * _FACTOR[f] + row
    if bound <= cap:
        return bound
    data = raw
    middle = min(cap, MIDDLE_LIMIT)
    for i, f in enumerate(chain):
        check_time()
        if i == len(chain) - 1:
            if f == "Flate":
                size = _inflate(data, cap + 1)
            elif f == "ASCII85":
                size = _ascii85_size(data)
            elif f == "ASCIIHex":
                size = (len(data) + 1) // 2
            elif f == "RunLength":
                size = _runlength_size(data, cap)
            else:
                size = _lzw_size(data, cap, _early_change(stream, i))
            return size + rows[i]
        if rows[i]:
            return _INF
        if f == "Flate":
            parts: list = []
            size = _inflate(data, middle + 1, parts.append, strict=True)
            data = b"".join(parts) if size <= middle else None
        elif f == "ASCII85":
            data = _ascii85(data, middle)
        elif f == "ASCIIHex":
            data = _asciihex(data, middle)
        else:  # no bounded decoder for a run-length / LZW stage in front of another one
            return _INF
        if data is None:
            return _INF
    return float(len(data))


def _bound(stream, raw: bytes, cap: int):
    """An upper bound of the decoded size (``inf`` when the chain cannot be bounded)."""
    chain = _filters(stream)
    if any(f not in _FACTOR for f in chain):
        return _INF
    try:
        return _measure(stream, raw, cap, chain)
    except RedactionError:
        raise
    except Exception:
        return _INF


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
    chain = []
    for f in _filters(stream):
        if f not in _FACTOR:
            break
        chain.append(f)
    return _measure(stream, raw, DIGEST_LIMIT, chain)
