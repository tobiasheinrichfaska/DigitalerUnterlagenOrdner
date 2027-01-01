# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Tokeniser for page content streams: which resources does a stream look up, and in which category.

Pure (bytes in, names out). A name counts only as the operand of the operator that resolves it in that
category (``Do`` -> /XObject, ``Tf`` -> /Font, ``gs`` -> /ExtGState, ``sh`` -> /Shading, ``cs``/``CS`` and the
colour space of an inline image -> /ColorSpace, ``scn``/``SCN``/``sc``/``SC`` -> /Pattern, ``BDC``/``DP`` ->
/Properties). Names in strings, comments, arrays, dictionaries and inline image data never count. A stream
this does not parse completely raises ``Unparseable`` - the caller must then not copy the page (fail closed)."""

from __future__ import annotations

import re

WS = b"\x00\t\n\x0c\r "
DELIM = b"()<>[]{}/%"
CATS = ("/XObject", "/Font", "/ExtGState", "/ColorSpace", "/Pattern", "/Shading", "/Properties")
_OPERAND_CAT = {b"Do": ("/XObject", -1), b"Tf": ("/Font", -2), b"gs": ("/ExtGState", -1), b"sh": ("/Shading", -1),
                b"cs": ("/ColorSpace", -1), b"CS": ("/ColorSpace", -1), b"scn": ("/Pattern", -1),
                b"SCN": ("/Pattern", -1), b"sc": ("/Pattern", -1), b"SC": ("/Pattern", -1),
                b"BDC": ("/Properties", -1), b"DP": ("/Properties", -1)}
_NUM = re.compile(rb"^[+-]?(\d+\.?\d*|\.\d+)$")
_WS_RUN = re.compile(rb"[\x00\t\n\x0c\r ]+")
_HEXCH = re.compile(rb"^[0-9A-Fa-f\x00\t\n\x0c\r ]*$")
_HEXESC = re.compile(rb"#([0-9A-Fa-f]{2})?")
_NAME_RE = re.compile(rb"/([^\x00\t\n\x0c\r \[\]()<>{}/%]+)")
_DEVICE_CS = {"/G", "/RGB", "/CMYK", "/I", "/DeviceGray", "/DeviceRGB", "/DeviceCMYK", "/Indexed", "/Pattern"}
_IMG_CS_KEYS = {"/CS", "/ColorSpace"}
_MAX_DEPTH = 64
_MAX_OPERANDS = 4096


class Unparseable(Exception):
    """The content stream is not parsed completely: nothing may be concluded from it."""


def spelled(raw: bytes) -> str:
    """The name ``raw`` (without its slash) as pikepdf spells it: bytes that are no UTF-8 as surrogates, a "#"
    that starts no code as a zero (audit round 86)."""
    raw = _HEXESC.sub(lambda h: bytes([int(h.group(1), 16)]) if h.group(1) else b"\0", raw)
    return "/" + raw.decode("utf-8", "surrogateescape")


def _spellings(raw: bytes):
    name = spelled(raw)
    return {name, name.encode("utf-8", "surrogateescape").decode("latin-1")}


def all_names(data: bytes) -> set:
    """Every name token anywhere (also in strings and comments) - the OLD, category-blind reading; kept only
    for tests that simulate the former planner."""
    out = set()
    for m in _NAME_RE.finditer(data):
        out |= _spellings(m.group(1))
    return out


def _find_ei(data: bytes, start: int) -> int:
    """Index just after the ``EI`` that ends an inline image whose data begins at ``start``."""
    i = start
    while True:
        j = data.find(b"EI", i)
        if j < 0:
            raise Unparseable("inline image without EI")
        before_ok = j == start or data[j - 1] in WS or data[j - 2:j] == b"~>"
        after = data[j + 2:j + 12]
        after_ok = (j + 2 >= len(data)) or (data[j + 2] in WS and all(32 <= b < 127 or b in WS for b in after))
        if before_ok and after_ok:
            return j + 2
        if after_ok:  # the end, or part of the picture: what follows would be taken for the other
            raise Unparseable("inline image with an unclear end")
        i = j + 1


def used_resources(data: bytes, ops: set | None = None) -> dict:
    """``{category: {name, ...}}`` for every category in ``CATS`` (all keys present). ``ops``, if given, collects
    every operator token seen (as bytes)."""
    out = {c: set() for c in CATS}
    n = len(data)
    i = 0
    operands = []          # top-level operands of the current operation: ("name", spellings) | ("other", None)
    stack = []             # open "[" / "<<" containers
    inline = None          # items collected between BI and ID

    def push(item):
        if stack:
            return
        if inline is not None:
            inline.append(item)
            return
        operands.append(item)
        if len(operands) > _MAX_OPERANDS:
            raise Unparseable("too many operands")

    while i < n:
        c = data[i:i + 1]
        if c in (b"\x00", b"\t", b"\n", b"\x0c", b"\r", b" "):
            i = _WS_RUN.match(data, i).end()
        elif c == b"%":
            while i < n and data[i] not in (10, 13):
                i += 1
        elif c == b"(":
            depth, i = 1, i + 1
            while depth:
                if i >= n:
                    raise Unparseable("unterminated string")
                b = data[i]
                if b == 0x5C:
                    i += 1
                elif b == 0x28:
                    depth += 1
                elif b == 0x29:
                    depth -= 1
                i += 1
            push(("other", None))
        elif c == b"<":
            if data[i + 1:i + 2] == b"<":
                if len(stack) >= _MAX_DEPTH:
                    raise Unparseable("too deep")
                stack.append(b"<<")
                i += 2
            else:
                j = data.find(b">", i + 1)
                if j < 0 or not _HEXCH.match(data[i + 1:j]):
                    raise Unparseable("bad hex string")
                i = j + 1
                push(("other", None))
        elif c == b">":
            if data[i + 1:i + 2] != b">" or not stack or stack[-1] != b"<<":
                raise Unparseable("stray >")
            stack.pop()
            i += 2
            push(("other", None))
        elif c == b"[":
            if len(stack) >= _MAX_DEPTH:
                raise Unparseable("too deep")
            stack.append(b"[")
            i += 1
        elif c == b"]":
            if not stack or stack[-1] != b"[":
                raise Unparseable("stray ]")
            stack.pop()
            i += 1
            push(("array", None))
        elif c in (b"{", b"}", b")"):
            raise Unparseable("unexpected delimiter")
        elif c == b"/":
            j = i + 1
            while j < n and data[j] not in WS and data[j] not in DELIM:
                j += 1
            push(("name", _spellings(data[i + 1:j])))
            i = j
        else:
            j = i
            while j < n and data[j] not in WS and data[j] not in DELIM:
                j += 1
            tok = data[i:j]
            i = j
            if _NUM.match(tok) or tok in (b"true", b"false", b"null"):
                push(("other", None))
                continue
            if stack:
                raise Unparseable("operator inside a container")
            if ops is not None:
                ops.add(tok)
            if tok == b"BI":
                if inline is not None:
                    raise Unparseable("nested BI")
                inline = []
                operands.clear()
            elif tok == b"ID":
                if inline is None:
                    raise Unparseable("ID outside an inline image")
                _inline_colour_space(inline, out)
                inline = None
                i = _find_ei(data, i + 1)
                operands.clear()
            elif inline is not None:
                raise Unparseable("operator inside an inline image dictionary")
            else:
                spec = _OPERAND_CAT.get(tok)
                if spec is not None:
                    cat, pos = spec
                    if len(operands) >= -pos and operands[pos][0] == "name":
                        out[cat] |= operands[pos][1]
                    elif cat in ("/XObject", "/Font", "/ExtGState", "/Shading"):
                        raise Unparseable(f"{tok!r} without a name operand")
                operands.clear()
    if stack or inline is not None:
        raise Unparseable("unterminated construct")
    return out


def _inline_colour_space(items, out) -> None:
    """``/CS``/``/ColorSpace`` of an inline image dictionary: a non-device name is a /ColorSpace resource."""
    for k in range(0, len(items) - 1, 2):
        key, val = items[k], items[k + 1]
        if key[0] != "name" or not (key[1] & _IMG_CS_KEYS):
            continue
        if val[0] == "name" and not (val[1] & _DEVICE_CS):
            out["/ColorSpace"] |= val[1]
