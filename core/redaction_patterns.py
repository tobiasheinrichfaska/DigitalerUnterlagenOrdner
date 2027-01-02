# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Pattern search for the redaction ("Schwärzung"): finds IBAN, Steuer-ID, Steuernummer, USt-IdNr,
BIC, e-mail, phone numbers and birth dates in PLAIN TEXT. Pure: no PDF, no UI, no I/O besides
reading ``redaction_patterns.json`` (the data that drives everything).

A hit is a suggestion for the user, never a guarantee: the search only knows the text layer and
a handful of shapes (see ``manual_tests/11_schwaerzen.md``). ``confidence`` says how far it
was checked: ``"validated"`` (check digits / calendar passed) or ``"format"`` (shape only)."""

from __future__ import annotations

import bisect
import datetime
import json
import re
import time
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Tuple

DATA_FILE = Path(__file__).with_name("redaction_patterns.json")
MAX_HITS_PER_FORM = 5000  # ACCEPTED hits of one regex form; more is an error, never a silently shortened list
_CLOCK_EVERY = 64         # candidates between two looks at the clock


class PatternError(Exception):
    """The pattern data is malformed, or an unknown / malformed pattern selection was asked for."""


class PatternTimeout(PatternError):
    """The search ran past its deadline."""


class PatternLimit(PatternError):
    """One pattern has more hits than a redaction can take."""


@dataclass(frozen=True)
class TextMatch:
    pattern: str
    start: int       # index into the searched text
    end: int         # exclusive
    text: str
    confidence: str  # "validated" | "format"
    partial: bool = False  # may be only a part: the value seems to go on over a line break


# --------------------------------------------------------------------------- normalisation

_EXTRA_INVISIBLE = {"\u034f"} | {chr(c) for c in range(0xFE00, 0xFE10)}


def _plain(ch: str) -> str:
    """What one character means for the search: "" for an invisible one, the ASCII form of hyphens and spaces."""
    if ch in "\r\n\t ":
        return ch
    if ch == "\x02" or ch == "\ufffe" or "\u2010" <= ch <= "\u2015" or ch == "\u2212":
        return "-"  # pdfium writes a hyphen at a line end as \x02
    if ch == "\u00ad" or ch in _EXTRA_INVISIBLE or unicodedata.category(ch) == "Cf":
        return ""
    return " " if unicodedata.category(ch) == "Zs" else ch


# the line of dots, strokes or hyphens a form prints between a label and its value
_LEADER = re.compile(r"(?:[._\u00b7\u2022\u2024\u2025\u2026\-] {0,2}){4,}")
# strokes inside a mail address are none: "lisa____@web.de", "max@firma----nord.de"; those behind a whole one
# are: "max@web.de____0721 123456"
_TO_AT, _FROM_AT = re.compile(r"[\w.%+\-]{0,64}@"), re.compile(r"@[\w\-]{1,64}$")
_NUMBER = re.compile(r"(?:^|[^\w.%+\-])[\d.\-]{1,64}$|\d{4}$")


def _in_address(text: str, leader) -> bool:
    start, end = leader.span()
    if leader[0].strip("_-") or not text[max(0, start - 1):start].isalnum():
        return False
    rest = _TO_AT.match(text, end)
    if rest and len(rest[0]) > 1 and _NUMBER.search(text[max(0, start - 65):start]):
        return False  # "0721 123456____max@web.de"
    return bool(rest or _FROM_AT.search(text[max(0, start - 65):start]))


def normalize(text: str) -> Tuple[str, Optional[List[int]]]:
    """``(plain text, index of every plain character in ``text``)``; the index is ``None`` when nothing moved.
    A leader counts as one ":": it says that a value follows, and no number runs across it."""
    table = {c: _plain(c) for c in set(text)}
    if all(v == k for k, v in table.items()) and not _LEADER.search(text):
        return text, None
    out, index = [], []
    for i, c in enumerate(text):
        v = table[c]
        if v:
            out.append(v)
            index.append(i)
    plain, pieces, kept, at = "".join(out), [], [], 0
    for m in _LEADER.finditer(plain):
        if _in_address(plain, m):
            continue
        pieces += plain[at:m.start()], ":"
        kept += index[at:m.start() + 1]
        at = m.end()
    return "".join(pieces) + plain[at:], kept + index[at:]


# a value that may go on over a line break: (text before the hit, text after the hit)
_CONTINUES = {
    "email": (re.compile(r"[\w.%+\-'\u2019]\r?\n$"), None),
    "telefon": (re.compile(r"\d\r?\n$"), re.compile(r"\r?\n\d{2}")),
}


def _continues(pattern: str, text: str, start: int, end: int) -> bool:
    before, after = _CONTINUES.get(pattern, (None, None))
    return bool((before and before.search(text[max(0, start - 3):start])) or (after and after.match(text, end)))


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
# Returning a length shorter than the candidate trims it (an IBAN glued to the next word). ``strong`` is True
# (checked), False (shape only) or None (a SHADOW: looks like this pattern but failed its check - it is never
# reported, it only keeps the pieces of the failed candidate from being offered as something else, e.g. the tail
# of a mistyped IBAN as a phone number).

def _v_none(raw, compact, tables, ymax, ymin):
    return (len(compact), False)


def _v_iban(raw, compact, tables, ymax, ymin):
    compact = compact.upper()
    n = tables["iban_lengths"].get(compact[:2])
    if n is None:  # not a country with IBANs ("Nr 2866..."): no IBAN and no shadow
        return None
    capitals = all(c.isupper() for c in [c for c in raw if c.isalpha()][:2])
    if len(compact) >= n:
        numeric = compact[:2] in tables["iban_numeric"]
        if iban_checksum_ok(compact[:n]) and (not numeric or compact[4:n].isdigit()):
            return (n, True)
        # a shadow only for what really looks like a number: capitals and mostly digits (never plain prose)
        digits = sum(c.isdigit() for c in compact[4:n])
        if not (capitals and digits >= (n - 4) * 0.6):
            return None
        return (_shadow_length(raw, n, compact[:2] in tables["iban_numeric"]), None)
    # too short: still a shadow if it is a long run of digits (a cut-off IBAN)
    run = re.match(r"[A-Z]{2}\d+", compact)
    if not (capitals and run and run.end() >= 15):
        return None
    return (_shadow_length(raw, run.end(), compact[:2] in tables["iban_numeric"]), None)


# where a number ends for certain: a line break or a free-standing slash; for a country whose IBAN is digits
# only also the first letter behind the country code
_SHADOW_END = re.compile(r"[\r\n]|\s/|/\s")
_SHADOW_END_NUMERIC = re.compile(r"[A-Za-z\r\n]|\s/|/\s")
_IBAN_LAYOUT = re.compile(r"[\s\-./]+")


def _shadow_length(raw: str, length: int, numeric: bool) -> int:
    """How much of a failed candidate (``length`` compact characters) still counts as one number."""
    head = re.match(r"[^A-Za-z]*[A-Za-z][^A-Za-z]*[A-Za-z]", raw)
    end = (_SHADOW_END_NUMERIC if numeric else _SHADOW_END).search(raw, head.end() if head else 0)
    return length if end is None else min(length, len(_IBAN_LAYOUT.sub("", raw[:end.start()])))


def _v_ustid(raw, compact, tables, ymax, ymin):
    if compact.startswith("DE"):
        return (len(compact), True) if ustid_de_ok(compact) else None
    return (len(compact), False)  # other countries: shape only (no check digit implemented)


def _v_steuer_id(raw, compact, tables, ymax, ymin):
    return (len(compact), True) if steuer_id_ok(compact) else None


_ONLY_NUMBERS = re.compile(r"^[\d.]*\d$")


def _v_email(raw, compact, tables, ymax, ymin):
    local = raw.split("@", 1)[0]
    if "\n" in local:  # the first line belongs to the address only if it evidently goes on
        first, _, local = local.partition("\n")
        first = first.rstrip("\r")
        if not (first.endswith("-") or "." in first or "_" in first) or _ONLY_NUMBERS.match(first):
            return None  # "geb. 12.03.1980" above an address is a value of its own
        local = first + local
    if local.startswith(".") or local.endswith(".") or ".." in raw:
        return None
    return (len(compact), False)


def _v_bic(raw, compact, tables, ymax, ymin):
    return (len(compact), False) if compact[4:6] in set(tables["bic_countries"]) else None


_DATELIKE = re.compile(r"^\d{1,2}[./\- ]\d{1,2}[./\- ]\d{2,4}$")
_ISO_DATE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
_TOKENS = re.compile(r"\d+|[^\W\d_]+")


def _v_phone(raw, compact, tables, ymax, ymin):
    keep = "".join(c for c in raw if c.isdigit() or c == "+")
    lo, hi = tables["phone_digits"]["min"], tables["phone_digits"]["max"]
    n = sum(c.isdigit() for c in keep)
    hi += sum(_count_digits(trunk) for trunk in _TRUNK.findall(raw))
    if n > hi:  # a number of the next column taken along ("0171 12345678 76133 Karlsruhe"): up to a blank
        n = 0
        for group in re.finditer(r"(?<!\S)\S+", raw):
            digits = sum(c.isdigit() for c in group.group())
            if n + digits > hi or (n >= lo and _NEXT_NUMBER.match(raw, group.start())):  # the next number begins
                raw = raw[:group.start()]
                break
            n += digits
        keep = "".join(c for c in raw if c.isdigit() or c == "+")
    if not lo <= n <= hi or _DATELIKE.match(raw.strip()):
        return None
    return (len(keep), False)


_GOES_ON = re.compile(r"[ \t\u00a0/()\-]{0,5}(\d+)(?!\d|[.,:]\d)")   # not a date, an amount or a time
# "07" alone is a pair of digits within a number ("70 19 07"), "07 21" an area code, "0 72 43" one only in front of a
# stroke ("90 24-10 00" ends with such digits, too)
_NEXT_NUMBER = re.compile(r"(?<![\d+.,])(?:\(0[ \u00a0][1-9]|(?<!\d-)0[ \u00a0][1-9]\d(?:[ \u00a0]\d{1,2}){0,2}[ \u00a0]?/|"
                          r"\(?(?:(?:\+|00)[1-9]|0[1-9](?:\d|[ \t\u00a0]\d\d(?!\d))))")
_TRUNK = re.compile(r"^\(?00|\(0\)")   # not part of the 15 digits a number has at most


def _v_date(raw, compact, tables, ymax, ymin):
    s = raw.strip()
    try:
        iso = _ISO_DATE.fullmatch(s)
        if iso:
            y, m, d = (int(x) for x in iso.groups())
        else:
            parts = _TOKENS.findall(s)
            if len(parts) != 3:   # one digit to a box: "1 2 . 0 3 . 1 9 8 0"
                whole = "".join(parts)
                parts = [whole[:2], whole[2:4], whole[4:]]
            d_s, m_s, y_s = parts
            d, y = int(d_s), int(y_s)
            m = int(m_s) if m_s.isdigit() else tables["month_names"][m_s.casefold()]
            if y < 100:
                y += 2000 if y <= ymax % 100 else 1900
        datetime.date(y, m, d)
    except (ValueError, KeyError):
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
    context: Optional["re.Pattern"]   # what has to stand in front of a hit
    window: int
    unless: Optional["re.Pattern"] = None   # what must not: looked for up to the second character of the hit
    unless_window: int = 0


@dataclass(frozen=True)
class Pattern:
    id: str
    label: str
    priority: int
    separators: "re.Pattern"   # one character that is not part of the value itself (spaces, hyphens, ...)
    validator: str
    forms: Tuple[_Form, ...]
    shadow_blocks: Tuple[str, ...] = ()   # what a shadow of this pattern keeps from being offered
    ends_at_hits: bool = False   # searched a second time with the other hits cut out, so it cannot vanish into one
    union_forms: Tuple[_Form, ...] = ()   # can only add: united with the overlapping hits of this pattern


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

    def find(self, text: str, pattern_ids: Optional[Iterable[str]] = None, year_max: Optional[int] = None,
             deadline: Optional[float] = None) -> List[TextMatch]:
        """All hits in ``text`` (sorted by position). Overlaps are resolved over ALL patterns (priority,
        then length) BEFORE ``pattern_ids`` filters, so a number is classified the same way whichever
        patterns the user switched on. ``deadline`` (``time.monotonic()``) bounds the work: ``PatternTimeout``."""
        wanted = self.select(pattern_ids)
        original = text
        text, index = normalize(text)
        ymax = year_max if year_max is not None else datetime.date.today().year
        cands = []
        for p in self.patterns:
            for f in p.forms:
                _check_clock(deadline)
                cands.extend(self._candidates(text, p, f, ymax, deadline))
        # a checked hit beats a shadow of the same priority; then the longer, then the earlier one
        cands.sort(key=lambda c: (c[0], c[3], -(c[2].end - c[2].start), c[2].start))
        starts: List[int] = []   # the taken intervals, disjoint and sorted
        ends: List[int] = []
        taken: dict = {}   # start of a taken interval -> (pattern id, confidence)
        shaded = self._shaded(cands)

        def take(found) -> None:
            for _prio, _start, m, shadow in found:
                if shadow:
                    continue
                i = bisect.bisect_right(starts, m.start)
                if (i and ends[i - 1] > m.start) or (i < len(starts) and starts[i] < m.end):
                    continue
                if _overlaps(shaded.get(m.pattern), m.start, m.end):
                    continue
                starts.insert(i, m.start)
                ends.insert(i, m.end)
                taken[m.start] = (m.pattern, m.confidence)

        take(cands)
        if starts:  # a greedy candidate that ran into a taken hit is looked for again, ending in front of it
            masked = _masked(text, zip(starts, ends))
            again = [c for p in self.patterns if p.ends_at_hits for f in p.forms
                     for c in self._candidates(masked, p, f, ymax, deadline)]
            again.sort(key=lambda c: (c[0], c[3], -(c[2].end - c[2].start), c[2].start))
            take(again)
        for p in self.patterns:
            if p.union_forms:
                self._unite(text, p, starts, ends, taken, shaded.get(p.id), ymax, deadline)
            if p.validator == "phone":
                self._grow(text, p, starts, ends, taken)
        out: List[TextMatch] = []
        for start, end in zip(starts, ends):
            pid, confidence = taken[start]
            if pid not in wanted:
                continue
            a, b = (start, end) if index is None else (index[start], index[end - 1] + 1)
            out.append(TextMatch(pid, a, b, original[a:b], confidence, _continues(pid, text, start, end)))
        return out

    def _unite(self, text, p: Pattern, starts: list, ends: list, taken: dict, shaded, ymax: int,
               deadline: Optional[float]) -> None:
        """Add what ``p.union_forms`` find to the taken intervals. An interval of ``p`` only ever GROWS (by
        the union with what overlaps it), the other patterns' hits are cut out first: nothing is lost."""
        masked = _masked(text, ((s, e) for s, e in zip(starts, ends) if taken[s][0] != p.id))
        found = [c for f in p.union_forms for c in self._candidates(masked, p, f, ymax, deadline)]
        found.sort(key=lambda c: (-(c[2].end - c[2].start), c[2].start))
        extra_starts: List[int] = []   # disjoint among themselves: no chain of candidates inside each other
        extra_ends: List[int] = []
        for _prio, _start, m, shadow in found:
            i = bisect.bisect_right(extra_starts, m.start)
            if shadow or (i and extra_ends[i - 1] > m.start) or \
                    (i < len(extra_starts) and extra_starts[i] < m.end) or _overlaps(shaded, m.start, m.end):
                continue
            extra_starts.insert(i, m.start)
            extra_ends.insert(i, m.end)
        for start, end in zip(extra_starts, extra_ends):
            lo = bisect.bisect_right(ends, start)   # first taken interval that ends behind ``start``
            hi = bisect.bisect_left(starts, end)    # first one that begins at or behind ``end``
            if lo < hi:
                start, end = min(start, starts[lo]), max(end, ends[hi - 1])
                for s in starts[lo:hi]:
                    del taken[s]
            starts[lo:hi] = [start]
            ends[lo:hi] = [end]
            taken[start] = (p.id, "format")

    def _grow(self, text, p: Pattern, starts: list, ends: list, taken: dict) -> None:
        """A form takes a limited number of characters, so a phone hit can end inside a number: in the second one of
        a line ("0721 / 33 44 55 0171 / 9876543") or in a widely written one. Its rest stood readable beside the bar
        (audit round 97). Such a hit grows group by group to the end of the number, never into another hit."""
        lo, hi = self.tables["phone_digits"]["min"], self.tables["phone_digits"]["max"]
        masked = _masked(text, zip(starts, ends))
        for i, start in enumerate(starts):
            if taken[start][0] != p.id:
                continue
            begin, end = start, ends[i]   # ``begin``: where the last number of the hit begins
            at = max(0, start - 3)   # a little more than the hit: what stands around it says where a number begins
            for m in _NEXT_NUMBER.finditer(text[at:end + 20], start + 1 - at):
                if at + m.start() >= end:
                    break
                if _count_digits(text[begin:at + m.start()]) >= lo:
                    begin = at + m.start()
            rest = _GOES_ON.match(masked, end)
            while rest:
                if _NEXT_NUMBER.match(text, rest.start(1)) and _count_digits(text[begin:end]) >= lo:
                    if text[end:rest.start(1)] not in ("/", "-"):
                        break   # a number of its own
                    begin = rest.start(1)   # no form begins behind a mere stroke
                if _count_digits(_TRUNK.sub("", text[begin:rest.end()])) > hi:
                    break
                end = rest.end()
                rest = _GOES_ON.match(masked, end)
            ends[i] = end

    def _shaded(self, cands) -> dict:
        """``{pattern id: (starts, ends)}``: the merged intervals the shadows keep from that pattern. A shadow
        never lies over a CHECKED hit: one that begins with it is dropped, one that runs into it ends there."""
        checked = sorted((m.start, m.end) for _p, _s, m, shadow in cands
                         if not shadow and m.confidence == "validated")
        starts_of = [s for s, _e in checked]
        reach, far = [], 0   # reach[i]: the furthest end of checked[0..i]
        for _s, e in checked:
            far = max(far, e)
            reach.append(far)
        spans: dict = {}
        for _prio, _start, m, shadow in cands:
            if not shadow:
                continue
            i = bisect.bisect_right(starts_of, m.start)
            if i and reach[i - 1] > m.start:
                continue
            end = min(m.end, starts_of[i]) if i < len(starts_of) else m.end
            for blocked in self._by_id[m.pattern].shadow_blocks:
                spans.setdefault(blocked, []).append((m.start, end))
        out = {}
        for pid, found in spans.items():
            starts, ends = [], []
            for start, end in sorted(found):
                if ends and start <= ends[-1]:
                    ends[-1] = max(ends[-1], end)
                else:
                    starts.append(start)
                    ends.append(end)
            out[pid] = (starts, ends)
        return out

    def select(self, pattern_ids) -> set:
        """The validated set of pattern ids (``None`` = all). Anything but a list/tuple/set of known ids is a ``PatternError``."""
        if pattern_ids is None:
            return set(self.ids)
        if not isinstance(pattern_ids, (list, tuple, set, frozenset)) or \
                any(not isinstance(w, str) for w in pattern_ids):
            raise PatternError("Ungültige Musterliste.")
        wanted = set(pattern_ids)
        if any(w not in self._by_id for w in wanted):
            raise PatternError("Unbekanntes Suchmuster.")
        return wanted

    def _candidates(self, text, p: Pattern, f: _Form, ymax: int, deadline: Optional[float]):
        validate = VALIDATORS[p.validator]
        grouped = "hit" in f.regex.groupindex   # a lookahead group: lets candidates start inside each other
        hits = 0
        for k, m in enumerate(f.regex.finditer(text)):
            if k % _CLOCK_EVERY == 0:
                _check_clock(deadline)
            start, end = m.span("hit") if grouped else m.span()
            if f.context is not None and not f.context.search(text[max(0, start - f.window):start]):
                continue
            if f.unless is not None and f.unless.search(text[max(0, start - f.unless_window):start + 2]):
                continue
            raw = text[start:end]
            compact = p.separators.sub("", raw)
            res = validate(raw, compact, self.tables, ymax, self.year_min)
            if res is None:
                continue
            length, strong = res
            if length < len(compact):  # trim to the accepted prefix
                seen = 0
                for i, c in enumerate(raw):
                    if not p.separators.fullmatch(c):
                        seen += 1
                        if seen == length:
                            end = start + i + 1
                            break
            if strong is not None:
                hits += 1
                if hits > MAX_HITS_PER_FORM:
                    raise PatternLimit("Zu viele Treffer für eine Schwärzung – bitte die Suche auf einzelne "
                                       "Muster einschränken.")
            yield (p.priority, start, TextMatch(p.id, start, end, text[start:end],
                                                "validated" if strong else "format"), strong is None)


def _count_digits(text: str) -> int:
    return sum(c.isdigit() for c in text)


def _masked(text: str, spans) -> str:
    masked = list(text)
    for start, end in spans:
        masked[start:end] = "\0" * (end - start)
    return "".join(masked)


def _overlaps(spans, start: int, end: int) -> bool:
    if not spans:
        return False
    starts, ends = spans
    i = bisect.bisect_left(starts, end)
    return bool(i and ends[i - 1] > start)


def _check_clock(deadline: Optional[float]) -> None:
    if deadline is not None and time.monotonic() > deadline:
        raise PatternTimeout("Zeitlimit der Mustersuche überschritten. Es wurde nichts übernommen.")


def _compile(rx: str, what: str):
    try:
        return re.compile(rx)
    except re.error as e:
        raise PatternError(f"Ungültiger regulärer Ausdruck in {what}: {e}") from None


def _separator_class(body: str, what: str):
    """``body`` is the inside of a regex character class; empty = no separators."""
    return _compile(f"[{body}]" if body else "(?!)", what + "/separators")


def _parse_form(f: dict, pid: str) -> _Form:
    ctx, unless = f.get("context"), f.get("unless")
    return _Form(_compile(f["regex"], pid), _compile(ctx["regex"], pid + "/context") if ctx else None,
                 int(ctx["window"]) if ctx else 0, _compile(unless["regex"], pid + "/unless") if unless else None,
                 int(unless["window"]) if unless else 0)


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
            forms = [_parse_form(f, pid) for f in raw["forms"]]
            union_forms = [_parse_form(f, pid) for f in raw.get("union_forms", [])]
            patterns.append(Pattern(pid, raw["label"], int(raw["priority"]),
                                    _separator_class(raw["separators"], pid), raw["validator"], tuple(forms),
                                    tuple(raw.get("shadow_blocks", ())), bool(raw.get("ends_at_hits")), tuple(union_forms)))
        return PatternSet(tuple(patterns), data["tables"], int(data["year_min"]))
    except PatternError:
        raise
    except (KeyError, TypeError, ValueError, AttributeError) as e:
        raise PatternError(f"Mustertabelle fehlerhaft: {e!r}") from None


@lru_cache(maxsize=1)
def load_patterns() -> PatternSet:
    with open(DATA_FILE, "r", encoding="utf-8") as fh:
        return parse_patterns(json.load(fh))
