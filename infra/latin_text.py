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
    "\u0127": "h", "\u0126": "H", "\u1e9e": "SS",
})
NOT_CP1252 = r"[^\x00-\x7f\xa0-\xff€‚ƒ„…†‡ˆ‰Š‹ŒŽ‘’“”•–—˜™š›œžŸ]"
_NOT_CP1252 = re.compile(NOT_CP1252)
# Letters, digits, mathematical and currency signs carry content; a lost emoji does not.
_CONTENT = ("L", "N", "Sm", "Sc")


def to_cp1252(text: str) -> tuple[str, bool]:
    """(`text` in cp1252 characters, whether content was replaced by "?").

    NFC first: macOS delivers umlauts decomposed, and a lone combining mark is not in cp1252.
    Then the stand-ins and accents folded away (Şahin -> Sahin); what is left becomes "?"."""
    lost = False

    def fold(match) -> str:
        nonlocal lost
        ch = match.group()
        base = "".join(c for c in unicodedata.normalize("NFKD", ch).translate(_STAND_INS)
                       if not unicodedata.combining(c))
        if base and not _NOT_CP1252.search(base):
            return base
        category = unicodedata.category(ch)
        if category in ("Cf", "Mn", "Me"):
            return ""  # draws nothing of its own
        lost = lost or category.startswith(_CONTENT)
        return "?"

    return _NOT_CP1252.sub(fold, unicodedata.normalize("NFC", text)), lost
