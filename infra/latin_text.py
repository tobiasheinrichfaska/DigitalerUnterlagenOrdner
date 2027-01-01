# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Text for the built-in PDF fonts, which only have the characters of cp1252 (pure)."""

import re
import unicodedata

# Readable stand-ins for characters Unicode itself does not decompose.
_STAND_INS = str.maketrans({
    "\u2212": "-", "\u2010": "-", "\u2011": "-", "\u2012": "\u2013", "\u2015": "\u2014", "\u2044": "/",
    "\u2264": "<=", "\u2265": ">=", "\u2260": "!=", "\u2192": "->", "\u2190": "<-",
    "\u0131": "i", "\u0142": "l", "\u0141": "L", "\u0111": "d", "\u0110": "D",
    "\u2611": "[x]", "\u2612": "[x]", "\u2705": "[x]", "\u2713": "[x]", "\u2714": "[x]",
    "\u2610": "[ ]", "\u25a1": "[ ]", "\u2717": "[-]", "\u2718": "[-]", "\u274c": "[-]",
    "\u25cf": "•", "\u25aa": "•", "\u25a0": "•", "\u25cb": "o", "\u25ba": ">", "\u25b6": ">", "\u2605": "*",
    "\u0127": "h", "\u0126": "H", "\u1e9e": "SS",
})
NOT_CP1252 = r"[^\x00-\x7f\xa0-\xff€‚ƒ„…†‡ˆ‰Š‹ŒŽ‘’“”•–—˜™š›œžŸ]"
_NOT_CP1252 = re.compile(NOT_CP1252)
# Letters, digits, mathematical and currency signs carry content; a lost emoji does not.
_CONTENT = ("L", "N", "Sm", "Sc")


def _stand_in(ch: str, before: str) -> str:
    """Readable replacement of `ch`, or "" if there is none; `before` is the character before it.
    A raised digit, a fraction or a circled digit must not join the number before it."""
    parts = ch.translate(_STAND_INS)
    if parts == ch:
        parts = unicodedata.normalize("NFKD", ch)
        if "\u0338" in parts:
            return ""  # a struck-out sign means the opposite of the sign
    base = "".join(c for c in parts.translate(_STAND_INS)
                   if not unicodedata.combining(c))
    if not base or _NOT_CP1252.search(base):
        return ""
    kind = unicodedata.decomposition(ch).split(" ")[0]
    if kind == "<super>" and not (before and before not in "¹²³"
                                  and unicodedata.decomposition(before).startswith("<super>")):
        return "^" + base
    if kind == "<circle>":
        return f"({base})"
    if kind == "<fraction>" and before.isdigit():
        return " " + base
    return base


def to_cp1252(text: str, before: str = "") -> tuple[str, bool]:
    """(`text` in cp1252 characters, whether content was replaced by "?").

    NFC first: macOS delivers umlauts decomposed, and a lone combining mark is not in cp1252.
    Then the stand-ins and accents folded away (Şahin -> Sahin); what is left becomes "?".
    `before`: the character in front of `text`, if it is only a piece."""
    lost = False

    def fold(match) -> str:
        nonlocal lost
        ch = match.group()
        base = _stand_in(ch, match.string[match.start() - 1] if match.start() else before)
        if base:
            return base
        category = unicodedata.category(ch)
        if category in ("Cf", "Mn", "Me"):
            return ""  # draws nothing of its own
        lost = lost or ch == "\ufffd" or category.startswith(_CONTENT)
        return "?"

    return _NOT_CP1252.sub(fold, unicodedata.normalize("NFC", text)), lost
