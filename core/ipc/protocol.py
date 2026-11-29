# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Message framing for the core IPC: 4-byte big-endian length + UTF-8 JSON.

Transport-agnostic: the read side takes a ``read_exact(n)`` callable (returns
exactly ``n`` bytes, or ``b""`` at end-of-stream), so the same code works over a
named pipe or an in-memory buffer in tests.
"""

import json
import struct
from typing import Any, Callable, Optional

_HEADER = struct.Struct(">I")  # unsigned 32-bit length prefix
MAX_MESSAGE_BYTES = 256 * 1024 * 1024  # 256 MiB hard cap (previews/PDF blobs)
MAX_REQUEST_BYTES = 16 * 1024 * 1024   # server side: requests are small JSON commands
_CHUNK = 1024 * 1024  # R3-C7: never ask the transport for a header-claimed length in one go


class FrameTooLarge(ValueError):
    """The header announces a payload above the accepted size. The payload was NOT read,
    so the stream is out of sync: the receiver answers with an error frame and closes."""


def encode(obj: Any) -> bytes:
    """Serialize a JSON-able object to a length-prefixed frame."""
    payload = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    return _HEADER.pack(len(payload)) + payload


def read_message(read_exact: Callable[[int], bytes],
                 max_bytes: int = MAX_MESSAGE_BYTES) -> Optional[Any]:
    """Read one framed message; returns ``None`` at end-of-stream. The payload is read in
    bounded chunks, so a forged header cannot make the transport reserve ``length`` bytes
    up front (R3-C7); ``max_bytes`` caps the accepted frame size."""
    header = read_exact(_HEADER.size)
    if not header or len(header) < _HEADER.size:
        return None
    (length,) = _HEADER.unpack(header)
    if length > max_bytes:
        raise FrameTooLarge(f"message too large: {length} bytes")
    if length == 0:
        return {}
    parts = []
    remaining = length
    while remaining > 0:
        chunk = read_exact(min(remaining, _CHUNK))
        if not chunk:
            return None  # truncated → treat as closed
        parts.append(chunk)
        remaining -= len(chunk)
    return json.loads(b"".join(parts).decode("utf-8"))


def reader_for_bytes(data: bytes) -> Callable[[int], bytes]:
    """A ``read_exact`` over an in-memory buffer (for tests)."""
    pos = 0

    def read_exact(n: int) -> bytes:
        nonlocal pos
        chunk = data[pos:pos + n]
        pos += len(chunk)
        return chunk

    return read_exact
