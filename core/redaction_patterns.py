# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Pattern search for the redaction ("Schwärzung"): finds IBAN, Steuer-ID, Steuernummer, USt-IdNr,
BIC, e-mail, phone numbers and birth dates in PLAIN TEXT. Pure: no PDF, no UI, no I/O besides
reading ``redaction_patterns.json`` (the data that drives everything).

A hit is a suggestion for the user, never a guarantee: the search only knows the text layer and
a handful of shapes (see ``manual_tests/vorab_schwaerzen.md``). ``confidence`` says how far it
was checked: ``"validated"`` (check digits / calendar passed) or ``"format"`` (shape only)."""

from __future__ import annotations

import datetime
import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Tuple

DATA_FILE = Path(__file__).with_name("redaction_patterns.json")
MAX_CANDIDATES_PER_FORM = 5000  # a page full of look-alikes must not blow up the answer


class PatternError(Exception):
    """The pattern data is malformed, or an unknown pattern id was asked for."""


@dataclass(frozen=True)
class TextMatch:
    pattern: str
    start: int       # index into the searched text
    end: int         # exclusive
    text: str
    confidence: str  # "validated" | "format"


# --------------------------------------------------------------------------- check digits

def _digits(s: str) -> List[int]:
    return [int(c) for c in s]


def iban_checksum_ok(compact: str) -> bool:
    """ISO 13616 mod-97: move the first four characters to the end, letters become 10..35."""
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}", compact):
        return False
    moved = compact[4:] + compact[:4]
    return int("".join(str(int(c, 36)) for c in moved)) % 97 == 1


def _mod11_10_check(digits: List[int]) -> int:
    """ISO 7064 MOD 11,10 check digit (used by the Steuer-ID and the German USt-IdNr)."""
    product = 10
    for d in digits:
        s = (d + product) % 10
        if s == 0:
            s = 10
        product = (s * 2) % 11
    check = 11 - product
    return 0 if check == 10 else check


def steuer_id_ok(compact: str) -> bool:
    """§ 139b AO: 11 digits, first not 0, ISO 7064 check digit, and among the first ten exactly one
    digit occurs 2 or 3 times (a triple never in a row) while every other digit is single."""
    if not re.fullmatch(r"[1-9]\d{10}", compact):
        return False
    d = _digits(compact)
    first = d[:10]
    counts = {x: first.count(x) for x in set(first)}
    repeated = [x for x, n in counts.items() if n > 1]
    if len(repeated) != 1 or counts[repeated[0]] > 3:
        return False
    if counts[repeated[0]] == 3:
        r = repeated[0]
        if any(first[i] == first[i + 1] == first[i + 2] == r for i in range(8)):
            return False
    return _mod11_10_check(first) == d[10]


def ustid_de_ok(compact: str) -> bool:
    return bool(re.fullmatch(r"DE\d{9}", compact)) and _mod11_10_check(_digits(compact[2:10])) == int(compact[10])


# --------------------------------------------------------------------------- validators
# ``validator(raw, compact, tables, year_max, year_min) -> None | (accepted compact length, strong)``.
# Returning a length shorter than the candidate trims it (an IBAN glued to the next word).

def _v_none(raw, compact, tables, ymax, ymin):
    return (len(compact), False)


def _v_iban(raw, compact, tables, ymax, ymin):
    n = tables["iban_lengths"].get(compact[:2])
    if n is None or len(compact) < n:
        return None
    return (n, True) if iban_checksum_ok(compact[:n]) else None


def _v_ustid(raw, compact, tables, ymax, ymin):
    if compact.startswith("DE"):
        return (len(compact), True) if ustid_de_ok(compact) else None
    return (len(compact), False)  # other countries: shape only (no check digit implemented)


def _v_steuer_id(raw, compact, tables, ymax, ymin):
    return (len(compact), True) if steuer_id_ok(compact) else None


def _v_email(raw, compact, tables, ymax, ymin):
    local = raw.split("@", 1)[0]
    if local.startswith(".") or local.endswith(".") or ".." in raw:
        return None
    return (len(compact), False)


def _v_bic(raw, compact, tables, ymax, ymin):
    return (len(compact), False) if compact[4:6] in set(tables["bic_countries"]) else None


_DATELIKE = re.compile(r"^\d{1,2}[./\- ]\d{1,2}[./\- ]\d{2,4}$")


def _v_phone(raw, compact, tables, ymax, ymin):
    keep = "".join(c for c in raw if c.isdigit() or c == "+")
    lo, hi = tables["phone_digits"]["min"], tables["phone_digits"]["max"]
    n = sum(c.isdigit() for c in keep)
    if not lo <= n <= hi or _DATELIKE.match(raw.strip()):
        return None
    return (len(compact), False)


def _v_date(raw, compact, tables, ymax, ymin):
    s = raw.strip()
    try:
        if "-" in s:
            y, m, d = (int(x) for x in s.split("-"))
        else:
            d, m, y = (int(x) for x in s.split("."))
            if y < 100:
                y += 2000 if y <= ymax % 100 else 1900
        datetime.date(y, m, d)
    except ValueError:
        return None
    return (len(compact), True) if ymin <= y <= ymax else None


VALIDATORS: Dict[str, Callable] = {
    "none": _v_none, "iban": _v_iban, "ustid": _v_ustid, "steuer_id": _v_steuer_id,
    "email": _v_email, "bic": _v_bic, "phone": _v_phone, "date": _v_date,
}


# --------------------------------------------------------------------------- data

@dataclass(frozen=True)
class _Form:
    regex: "re.Pattern"
    context: Optional["re.Pattern"]
    window: int
    reject: Optional["re.Pattern"] = None   # the text before looks like the start of something else (an IBAN head)
    reject_window: int = 0


@dataclass(frozen=True)
class Pattern:
    id: str
    label: str
    priority: int
    separators: frozenset
    validator: str
    forms: Tuple[_Form, ...]


class PatternSet:
    def __init__(self, patterns: Tuple[Pattern, ...], tables: dict, year_min: int):
        self.patterns = patterns
        self.tables = tables
        self.year_min = year_min
        self._by_id = {p.id: p for p in patterns}

    @property
    def ids(self) -> Tuple[str, ...]:
        return tuple(p.id for p in self.patterns)

    def labels(self) -> Dict[str, str]:
        return {p.id: p.label for p in self.patterns}

    def find(self, text: str, pattern_ids: Optional[Iterable[str]] = None, year_max: Optional[int] = None
             ) -> List[TextMatch]:
        """All hits in ``text`` (sorted by position). Overlaps are resolved over ALL patterns (priority,
        then length) BEFORE ``pattern_ids`` filters, so a number is classified the same way whichever
        patterns the user switched on."""
        wanted = self._wanted(pattern_ids)
        ymax = year_max if year_max is not None else datetime.date.today().year
        cands = []
        for p in self.patterns:
            for f in p.forms:
                cands.extend(self._candidates(text, p, f, ymax))
        cands.sort(key=lambda c: (c[0], -(c[2].end - c[2].start), c[2].start))
        taken: List[Tuple[int, int]] = []
        out: List[TextMatch] = []
        for _prio, _i, m in cands:
            if any(m.start < e and s < m.end for s, e in taken):
                continue
            taken.append((m.start, m.end))
            if m.pattern in wanted:
                out.append(m)
        out.sort(key=lambda m: m.start)
        return out

    def _wanted(self, pattern_ids) -> set:
        if pattern_ids is None:
            return set(self.ids)
        if isinstance(pattern_ids, str) or not isinstance(pattern_ids, (list, tuple, set, frozenset)):
            raise PatternError("Ungültige Musterliste.")
        wanted = set(pattern_ids)
        unknown = sorted(str(w) for w in wanted if w not in self._by_id)
        if unknown:
            raise PatternError("Unbekanntes Suchmuster.")
        return wanted

    def _candidates(self, text, p: Pattern, f: _Form, ymax: int):
        validate = VALIDATORS[p.validator]
        n = 0
        for m in f.regex.finditer(text):
            n += 1
            if n > MAX_CANDIDATES_PER_FORM:
                break
            start, end = m.span()
            if f.context is not None and not f.context.search(text[max(0, start - f.window):start]):
                continue
            if f.reject is not None and f.reject.search(text[max(0, start - f.reject_window):start]):
                continue
            raw = m.group()
            compact = "".join(c for c in raw if c not in p.separators)
            res = validate(raw, compact, self.tables, ymax, self.year_min)
            if res is None:
                continue
            length, strong = res
            if length < len(compact):  # trim to the accepted prefix
                seen = 0
                for i, c in enumerate(raw):
                    if c not in p.separators:
                        seen += 1
                        if seen == length:
                            end = start + i + 1
                            break
            yield (p.priority, start, TextMatch(p.id, start, end, text[start:end],
                                                "validated" if strong else "format"))


def _compile(rx: str, what: str):
    try:
        return re.compile(rx)
    except re.error as e:
        raise PatternError(f"Ungültiger regulärer Ausdruck in {what}: {e}") from None


def parse_patterns(data: dict) -> PatternSet:
    """Build a ``PatternSet`` from the JSON structure; every defect is a ``PatternError`` (fail loud)."""
    try:
        if data.get("version") != 1:
            raise PatternError("Unbekannte Version der Mustertabelle.")
        patterns, seen = [], set()
        for raw in data["patterns"]:
            pid = raw["id"]
            if pid in seen:
                raise PatternError(f"Doppeltes Muster: {pid}")
            seen.add(pid)
            if raw["validator"] not in VALIDATORS:
                raise PatternError(f"Unbekannter Prüfer in {pid}: {raw['validator']}")
            forms = []
            for f in raw["forms"]:
                ctx, rej = f.get("context"), f.get("reject_before")
                forms.append(_Form(
                    _compile(f["regex"], pid),
                    _compile(ctx["regex"], pid + "/context") if ctx else None,
                    int(ctx["window"]) if ctx else 0,
                    _compile(rej["regex"], pid + "/reject_before") if rej else None,
                    int(rej["window"]) if rej else 0))
            patterns.append(Pattern(pid, raw["label"], int(raw["priority"]), frozenset(raw["separators"]),
                                    raw["validator"], tuple(forms)))
        return PatternSet(tuple(patterns), data["tables"], int(data["year_min"]))
    except PatternError:
        raise
    except (KeyError, TypeError, ValueError, AttributeError) as e:
        raise PatternError(f"Mustertabelle fehlerhaft: {e!r}") from None


@lru_cache(maxsize=1)
def load_patterns() -> PatternSet:
    with open(DATA_FILE, "r", encoding="utf-8") as fh:
        return parse_patterns(json.load(fh))
