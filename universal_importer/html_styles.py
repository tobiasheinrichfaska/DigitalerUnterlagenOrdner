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
_GRADIENT = re.compile(r"(?<![\w-])[\w-]*gradient\(((?:[^()]|\([^()]*\))*)\)", re.I)
_BLOCK = re.compile(r"[^{}]+")
# the background is cut to the letters or repeated in a small size: no surface
_PARTLY = re.compile(r"background-clip\s*:\s*text|background-size\s*:(?!\s*(?:cover|auto|100%(?:\s+100%)?\s*(?:[;!\"'}]|$)))"
                     r"|\)[^;{}()]*/\s*(?!cover|auto|100%(?:\s+100%)?\s*(?:[;,!\"'}]|$))[\d.]", re.I)
_COLOUR_NAMES = {*ImageColor.colormap, "transparent"}
_ANY_COLOUR = re.compile(r"#[0-9a-f]{3,8}\b|\b(?:rgb|hsl)a?\([^()]*\)|(?<![\w-])[a-z]+(?![\w(-])", re.I)
_IMPORTANT = re.compile(r"!\s*important\b", re.I)
_STYLE_VALUE = re.compile(r"""(\sstyle\s*=\s*)("[^"]*"|'[^']*'|[^\s"'>]+)""", re.I)
_BODY = re.compile(r"<body\b[^<>]*>", re.I)
_TOP = [re.compile(rf"<{tag}\b[^<>]*>", re.I) for tag in ("head", "html", "!doctype")]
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


def _brightness(colour: str):
    """0 (black) to 255 as the colour looks on paper; ``None`` if what lies below it shows through."""
    parts = re.split(r"[\s,()/]+", colour.lower().rstrip(")"))
    alpha = 1.0
    if len(parts) > 4:
        alpha = float(parts[4].rstrip("%") or 0) / (100 if parts[4].endswith("%") else 1)
        colour = f"{parts[0].rstrip('a')}({','.join(parts[1:4])})"
    try:
        red, green, blue, *rest = ImageColor.getrgb(colour)
    except ValueError:
        return None
    alpha *= rest[0] / 255 if rest else 1
    return None if alpha < 0.5 else 255 - alpha * (255 - (red * 299 + green * 587 + blue * 114) / 1000)


def _gradient_colour(gradient: str):
    """The first colour of a gradient that can stand for all of it: none of them see-through, none light
    where another is dark (a stripe at the edge, a pattern of dots)."""
    colours = [colour for colour in _ANY_COLOUR.findall(gradient)
               if colour[0] == "#" or "(" in colour or colour.lower() in _COLOUR_NAMES]
    seen = [_brightness(colour) for colour in colours]
    return colours[0] if seen and None not in seen and max(seen) - min(seen) <= 128 else None


def _plain_surfaces(css: str) -> str:
    """A gradient that fills its surface as one colour: xhtml2pdf draws none. Any other is left out as before,
    so that it does not cover the text it underlines or stands beside."""
    def drawn(match) -> str:
        gradients = _GRADIENT.findall(match[1])
        if not gradients:
            return match[0]
        colour = _gradient_colour(gradients[0])
        if colour is None:  # the colour named beside it is what the page shows below it
            colour = next((c for c in _ANY_COLOUR.findall(_GRADIENT.sub(" ", match[1]))
                           if c[0] == "#" or "(" in c or c.lower() in ImageColor.colormap), None)
        last = " !important" if _IMPORTANT.search(match[1]) else ""
        return f"background-color:{colour}{last}" if colour else match[0]

    def block(match) -> str:
        return match[0] if _PARTLY.search(match[0]) else _BACKGROUND.sub(drawn, match[0])
    return _BLOCK.sub(block, css) if "gradient(" in css.lower() else css


def _printed_tag(match) -> str:
    tag = match[0]
    if "(" in tag:
        tag = _plain_surfaces(_old_colours(tag))
    # xhtml2pdf drops what is marked so in a tag; it stands above every sheet anyway
    return _STYLE_VALUE.sub(lambda m: m[1] + _IMPORTANT.sub("", m[2]), tag) if "!" in tag else tag


def _body_colours(html: str) -> str:
    """The colours of an old ``<body bgcolor text>`` as a rule before every sheet: any style counts for more."""
    body = _BODY.search(html)
    names = {"bgcolor": "background-color", "text": "color"}
    rules = [f"{names[name.lower()]}:{'#' if re.fullmatch(r'[0-9a-fA-F]{6}', value) else ''}{value}"
             for name, value in (_BODY_COLOUR.findall(body[0]) if body else ())]
    if not rules:
        return html
    top = next((match.end() for match in (tag.search(html, 0, body.start()) for tag in _TOP) if match), 0)
    return f"{html[:top]}<style>body{{{';'.join(rules)}}}</style>{html[top:]}"


def printed_styles(html: str) -> str:
    """``html`` with only those ``@media`` rules that apply, and colours and surfaces xhtml2pdf can draw."""
    def sheet(match) -> str:
        return match[0].replace(match[1], _plain_surfaces(_old_colours(_without_other_media(match[1]))))
    html = _STYLE.sub(lambda m: sheet(m) if m[1] else m[0], html)
    return _body_colours(_TAG.sub(_printed_tag, html))
