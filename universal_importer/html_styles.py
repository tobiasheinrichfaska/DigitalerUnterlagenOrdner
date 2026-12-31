# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Style sheets of an HTML page in a form xhtml2pdf reads as a browser does (pure).

xhtml2pdf ignores the condition of an ``@media`` rule, so what a page hides on a phone was missing
and the dark view was printed; a colour like ``rgb(0 0 0 / 5%)`` lost its transparency. A surface it
does not draw (a gradient, ``<body bgcolor>``, ``!important`` in a tag) left white text on white paper."""

import re

from PIL import ImageColor

from .html_fields import _COMMENT, _STYLE

# The page as its reader saw it: a window on a computer, printed in light colours.
_SCREEN_PX = {"width": 1200, "height": 800}
_VALUES = {"prefers-color-scheme": "light", "orientation": "portrait"}
_MEDIA_HEAD = re.compile(r"@media\b([^{};]*)\{", re.I)
_BRACE = re.compile(r"[{}]")
_LENGTH = re.compile(r"(\d*\.?\d+)\s*(px|r?em|pt|cm|mm|in)?$")
_PX = {None: 1, "px": 1, "em": 16, "rem": 16, "pt": 96 / 72, "in": 96, "cm": 96 / 2.54, "mm": 96 / 25.4}
_COLOUR = re.compile(r"\b(rgb|hsl)a?\(\s*([\w.%+-]+)\s+([\w.%+-]+)\s+([\w.%+-]+)\s*(?:/\s*([\d.]+)(%?)\s*)?\)", re.I)
_TAG = re.compile(r"<[a-z][^<>]*>", re.I)
_BACKGROUND = re.compile(r"(?<![\w-])background(?:-image)?\s*:([^;{}\"']*)", re.I)
_GRADIENT = re.compile(r"gradient\((.*)", re.I | re.S)
_ANY_COLOUR = re.compile(r"#[0-9a-f]{3,8}\b|\b(?:rgb|hsl)a?\([^()]*\)|(?<![\w-])[a-z]+(?![\w(-])", re.I)
_IMPORTANT = re.compile(r"!\s*important\b", re.I)
_STYLE_VALUE = re.compile(r"""(\sstyle\s*=\s*)("[^"]*"|'[^']*'|[^\s"'>]+)""", re.I)
_BODY = re.compile(r"<body\b[^<>]*>", re.I)
_BODY_COLOUR = re.compile(r"""\s(bgcolor|text)\s*=\s*["']?\s*(#?\w+)""", re.I)


def _pixels(text: str):
    match = _LENGTH.match(text.strip())
    return float(match[1]) * _PX[match[2]] if match else None


def _feature_applies(feature: str) -> bool:
    name, colon, value = (part.strip() for part in feature.partition(":"))
    if not colon:
        return _range_applies(feature)
    bound, _, side = name.rpartition("-")
    if side in _SCREEN_PX and bound in ("min", "max", "min-device", "max-device"):
        limit = _pixels(value)
        if limit is None:
            return True
        return _SCREEN_PX[side] <= limit if bound.startswith("max") else _SCREEN_PX[side] >= limit
    return _VALUES.get(name, value) == value  # an unknown one: as before


def _range_applies(feature: str) -> bool:
    """``width <= 600px``, ``400px < width < 600px``; a bare name (``color``) applies."""
    parts = [part.strip() for part in re.split(r"([<>]=?|=)", feature)]
    values = [_SCREEN_PX.get(part, _pixels(part)) for part in parts[::2]]
    if None in values:
        return True
    tests = {"<": lambda a, b: a < b, "<=": lambda a, b: a <= b, ">": lambda a, b: a > b,
             ">=": lambda a, b: a >= b, "=": lambda a, b: a == b}
    return all(tests[sign](a, b) for sign, a, b in zip(parts[1::2], values, values[1:]))


def media_applies(query: str) -> bool:
    """Does an ``@media`` rule apply to the printed page? ``query``: what stands before its brace."""
    def one(text: str) -> bool:
        text = text.strip()
        negated = re.match(r"not\b", text)
        kind = re.match(r"(?:(?:not|only)\s+)?([a-z]+)", text)
        fits = (kind is None or kind[1] in ("all", "print", "pdf", "not")) and all(
            _feature_applies(feature) for feature in re.findall(r"\(([^()]*)\)", text))
        return fits != bool(negated)
    return any(one(text) for text in query.lower().split(","))


def _without_other_media(sheet: str) -> str:
    if not _MEDIA_HEAD.search(sheet):
        return sheet
    sheet = _COMMENT.sub("", sheet)
    parts, at = [], 0
    while match := _MEDIA_HEAD.search(sheet, at):
        parts.append(sheet[at:match.start()])
        at = match.end()
        if media_applies(match[1]):
            parts.append("@media all {")
            continue
        depth = 1
        for brace in _BRACE.finditer(sheet, at):
            depth += 1 if brace[0] == "{" else -1
            at = brace.end()
            if not depth:
                break
        else:
            at = len(sheet)
    return "".join(parts) + sheet[at:]


def _old_colours(css: str) -> str:
    def written(match) -> str:
        kind, *channels, alpha, percent = match.groups()
        if alpha is None:
            return f"{kind}({','.join(channels)})"
        return f"{kind}a({','.join(channels)},{float(alpha) / (100 if percent else 1):g})"
    return _COLOUR.sub(written, css)


def _plain_surfaces(css: str) -> str:
    """A gradient as its first colour one can see: xhtml2pdf draws none."""
    def drawn(match) -> str:
        gradient = _GRADIENT.search(match[1])
        for colour in _ANY_COLOUR.findall(gradient[1]) if gradient else ():
            if colour[0] == "#" or "(" in colour or colour.lower() in ImageColor.colormap:
                last = " !important" if _IMPORTANT.search(match[1]) else ""
                return f"background-color:{colour}{last}"
        return match[0]
    return _BACKGROUND.sub(drawn, css)


def _printed_tag(match) -> str:
    tag = match[0]
    if "(" in tag:
        tag = _plain_surfaces(_old_colours(tag))
    # xhtml2pdf drops what is marked so in a tag; it stands above every sheet anyway
    return _STYLE_VALUE.sub(lambda m: m[1] + _IMPORTANT.sub("", m[2]), tag) if "!" in tag else tag


def _body_colours(match) -> str:
    """The colours of an old ``<body bgcolor text>`` as a rule, below everything a style says."""
    names = {"bgcolor": "background-color", "text": "color"}
    rules = [f"{names[name.lower()]}:{'#' if re.fullmatch(r'[0-9a-fA-F]{6}', value) else ''}{value}"
             for name, value in _BODY_COLOUR.findall(match[0])]
    return f"<style>body{{{';'.join(rules)}}}</style>{match[0]}" if rules else match[0]


def printed_styles(html: str) -> str:
    """``html`` with only those ``@media`` rules that apply, and colours and surfaces xhtml2pdf can draw."""
    def sheet(match) -> str:
        return match[0].replace(match[1], _plain_surfaces(_old_colours(_without_other_media(match[1]))))
    html = _STYLE.sub(lambda m: sheet(m) if m[1] else m[0], html)
    return _BODY.sub(_body_colours, _TAG.sub(_printed_tag, html), count=1)
