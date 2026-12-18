# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Redaction ("Schwärzung"): pure region types, normalisation/clamping, and the data-driven
list of warnings about copies that a redaction cannot reach. No PDF, no UI, no I/O.

A region is a box in FRACTIONS (0..1) of the VISIBLE page (rotation/CropBox applied), origin
top-left: ``(page, x0, y0, x1, y1)``. Untrusted wire values are clamped like ``Compress``."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable, Tuple

REDACT_DPI = 200            # owner decision 2026-12-15: fixed 200 DPI colour
MAX_REGIONS = 2000
MIN_SIDE = 1e-4             # smaller than ~1 px on any page: a sliver, dropped


class RedactionError(Exception):
    """A redaction could not be done or its result failed the self-check (fail closed)."""


@dataclass(frozen=True)
class Region:
    page: int
    x0: float
    y0: float
    x1: float
    y1: float


def _num(v) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise RedactionError("Ungültige Schwärzungsfläche (Zahl erwartet).")
    if not math.isfinite(v):
        raise RedactionError("Ungültige Schwärzungsfläche (keine endliche Zahl).")
    return float(v)


def _unpack(raw) -> tuple:
    if isinstance(raw, Region):
        return raw.page, raw.x0, raw.y0, raw.x1, raw.y1
    if isinstance(raw, dict):
        try:
            return tuple(raw[k] for k in ("page", "x0", "y0", "x1", "y1"))
        except KeyError:
            raise RedactionError("Ungültige Schwärzungsfläche (Felder fehlen).") from None
    if isinstance(raw, (list, tuple)) and len(raw) == 5:
        return tuple(raw)
    raise RedactionError("Ungültige Schwärzungsfläche.")


def normalize_regions(raw: Iterable, page_count: int) -> Tuple[Region, ...]:
    """Validate + clamp. Corners are ordered, coordinates clamped to 0..1, slivers dropped.
    A page outside the document, NaN/inf, a non-number, or no usable region at all → error."""
    if not isinstance(raw, (list, tuple)) or not raw:
        raise RedactionError("Keine Schwärzungsfläche angegeben.")
    if len(raw) > MAX_REGIONS:
        raise RedactionError("Zu viele Schwärzungsflächen.")
    out = []
    for item in raw:
        page, *coords = _unpack(item)
        if isinstance(page, bool) or not isinstance(page, int):
            raise RedactionError("Ungültige Schwärzungsfläche (Seitennummer).")
        if not 0 <= page < page_count:
            raise RedactionError(f"Seite {page + 1} liegt außerhalb des Dokuments.")
        a, b, c, d = (_num(v) for v in coords)
        x0, x1 = sorted((min(1.0, max(0.0, a)), min(1.0, max(0.0, c))))
        y0, y1 = sorted((min(1.0, max(0.0, b)), min(1.0, max(0.0, d))))
        if x1 - x0 < MIN_SIDE or y1 - y0 < MIN_SIDE:
            continue
        out.append(Region(page, x0, y0, x1, y1))
    if not out:
        raise RedactionError("Keine verwertbare Schwärzungsfläche (leer oder außerhalb der Seite).")
    return tuple(out)


def affected_pages(regions: Iterable[Region]) -> Tuple[int, ...]:
    return tuple(sorted({r.page for r in regions}))


# Where a copy of the redacted content can survive that we do not control. Data, not branching:
# (code, fact key, predicate over the fact value, STATIC German text — the UI translates it via
# en.js — and what to show as ``details``). Dynamic values never go into the text.
_WARNINGS = (
    ("original_backup", "backup_files", bool,
     "Sicherungskopien der Originaldatei enthalten noch die ungeschwärzte Fassung. Bitte selbst löschen.",
     lambda v: list(v)),
    ("datev", "datev_linked", bool,
     "Das Dokument ist mit DATEV verbunden: Die Ablage dort enthält (und der Server behält "
     "möglicherweise) die ungeschwärzte Fassung.", lambda v: []),
    ("datev_backups", "datev_backups", bool,
     "Lokale DATEV-Sicherungen (Ordner datev_backups, 30 Tage) können die ungeschwärzte Fassung enthalten.",
     lambda v: []),
    ("other_window", "other_windows", lambda v: bool(v),
     "Dieselbe Quelle ist noch in einem weiteren Fenster geöffnet: Dort bleibt die ungeschwärzte "
     "Fassung sichtbar, bis es geschlossen wird. Auch geöffnete Teilansichten (Tag-Ansicht, Reparatur) halten "
     "eine ungeschwärzte Kopie in einem temporären Ordner, bis das Fenster geschlossen wird.", lambda v: [str(v)]),
    ("backup_on_save", "backup_on_save", bool,
     "Beim nächsten Speichern dieser Datei legt BelegTool eine Sicherungskopie der Originaldatei an – darin bleibt die "
     "ungeschwärzte Fassung erhalten. Vor dem Speichern kann die Sicherung für diese Datei ausdrücklich weggelassen werden.",
     lambda v: list(v)),
    ("saved_file", "saved_file_stale", bool,
     "Die gespeicherte Datei enthält noch die ungeschwärzte Fassung, bis Sie speichern.", lambda v: []),
    ("compressed_source", "compressed_source", bool,
     "Geschwärzt wird die angezeigte Fassung (die komprimierte, falls Sie komprimiert haben): Sie wird die neue Quelle, "
     "die unkomprimierte Qualität der übrigen Seiten ist danach nicht mehr verfügbar.", lambda v: []),
    ("reduced_resolution", "reduced_pages", bool,
     "Auf sehr großen Seiten wurde die Auflösung unter 200 DPI gesenkt (Speicherbegrenzung); die geschwärzten "
     "Seiten sind dort weniger scharf.", lambda v: [str(p + 1) for p in v]),
    ("name_tags", "name_tags", lambda v: True,
     "Name und Schlagwörter des Eintrags werden nicht geschwärzt – bitte prüfen, ob dort vertrauliche "
     "Angaben stehen.", lambda v: []),
)

WARNING_TEXTS = tuple(w[3] for w in _WARNINGS)


def redaction_warnings(facts: dict) -> list:
    """``[{code, text, details}]`` for the copies a redaction cannot reach, from observed ``facts``."""
    out = []
    for code, key, test, text, details in _WARNINGS:
        value = facts.get(key)
        if key == "name_tags" and value is None:
            value = True
        if value is not None and test(value):
            out.append({"code": code, "text": text, "details": details(value)})
    return out
