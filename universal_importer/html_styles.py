# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Style sheets of an HTML page in a form xhtml2pdf reads as a browser does (pure).

xhtml2pdf ignores the condition of an ``@media`` rule, so what a page hides on a phone was missing
and the dark view was printed; a colour like ``rgb(0 0 0 / 5%)`` lost its transparency. A surface it
does not draw (a gradient, ``<body bgcolor>``, ``!important`` in a tag) left white text on white paper."""

import colorsys
import re

from PIL import ImageColor

from .html_fields import _STYLE, without_remarks

# The page as its reader saw it: a window on a computer, printed in light colours.
_SCREEN_PX = {"width": 1200, "height": 800}
_VALUES = {"prefers-color-scheme": "light", "orientation": "portrait"}
_MEDIA_HEAD = re.compile(r"@media\b([^{};@]*)\{", re.I)
_BRACE = re.compile(r"[{}]")
_LENGTH = re.compile(r"(\d*\.?\d+)\s*(px|r?em|pt|cm|mm|in)?$")
_PX = {None: 1, "px": 1, "em": 16, "rem": 16, "pt": 96 / 72, "in": 96, "cm": 96 / 2.54, "mm": 96 / 25.4}
_COLOUR = re.compile(r"\b(rgb|hsl)a?\(\s*([\w.%+-]+)\s+([\w.%+-]+)\s+([\w.%+-]+)\s*(?:/\s*([\d.]+)(%?)\s*)?\)", re.I)
_HSL = re.compile(r"\bhsla?\(\s*([+-]?NUM)(?:deg)?[\s,]+(NUM)%[\s,]+(NUM)%\s*(?:[,/]\s*(NUM%?)\s*)?\)"
                  .replace("NUM", r"\d{0,9}\.?\d{1,9}"), re.I)
_TAG = re.compile(r"<[a-z][^<>]*>", re.I)
_IN_BRACKETS = r"\((?:[^()]|\([^()]*\))*\)"
_BACKGROUND = re.compile(rf"(?<![\w-])background(?:-image)?\s*:((?:{_IN_BRACKETS}|[^;{{}}\"'()])*)", re.I)
_BACKGROUND_COLOUR = re.compile(r"(?<![\w-])background(?:-color)?\s*:", re.I)
_GRADIENT = re.compile(r"(?<![\w-])[\w-]*gradient\(((?:[^()]|\([^()]*\))*)\)", re.I)
_BLOCK = re.compile(r"[^{}]+")
_SIZE = r"(?:cover|contain|auto|[\d.]+(?:[a-z]+|%)?)(?![\w.%-])"
# "center / cover" of a short form; the brackets are matched first, so a slash in an address never counts
_SIZE_PART = re.compile(rf"({_IN_BRACKETS})|/\s*({_SIZE}(?:\s+{_SIZE})?)", re.I)
_SIZES = re.compile(r"(?<![\w-])background-size\s*:([^;,!\"'{}]*)", re.I)
_TO_LETTERS = re.compile(r"background-clip\s*:\s*text", re.I)
_POSITION = re.compile(r"(?<![\w.#])[\d.]+(%|[a-z]+)", re.I)
_COLOUR_NAMES = {*ImageColor.colormap, "transparent"}
_ANY_COLOUR = re.compile(r"#[0-9a-f]{3,8}\b|\b(?:rgb|hsl)a?\([^()]*\)|(?<![\w-])[a-z]+(?![\w(-])", re.I)
_IMPORTANT = re.compile(r"!\s*important\b", re.I)
_STYLE_VALUE = re.compile(r"""(\sstyle\s*=\s*)("[^"]*"|'[^']*'|[^\s"'>]+)""", re.I)
_BODY = re.compile(r"<body\b[^<>]*>", re.I)
_TOP = [re.compile(rf"<{tag}\b[^<>]*>", re.I) for tag in ("head", "html", "!doctype")]
_BODY_COLOUR = re.compile(r"""\s(bgcolor|text)\s*=\s*(?:["']\s*)?(#?\w+)""", re.I)


# Lengths of the window, in points of an A4 page; a height it can hold
_OF_WINDOW = {"vw": 5.4, "vh": 7.8, "vmin": 5.4, "vmax": 7.8}
_PAGE_HEIGHT_PT = 760
_LETTER_SIZE = re.compile(r"(?<![\w-])(font-size\s*:\s*)(\d{0,9}\.?\d{1,9})(vw|vh|vmin|vmax)\b", re.I)
_LINE_THROUGH = re.compile(r"(?<![\w-])text-decoration-line(?=\s*:)", re.I)
# xhtml2pdf measures a line without them but draws it with them: the text ran over the amount beside it
_SPACING = re.compile(r"(?<![\w-])((?:letter|word)-spacing)\s*:(?:[^;{}\"'()*]|\((?:[^;{}\"'()]|\([^;{}\"'()]*\))*+\))*+", re.I)
_LEAST_HEIGHT = re.compile(r"(?<![\w-])min-height\s*:\s*(\d{0,9}\.?\d{1,9})\s*([a-z]+)", re.I)
_HEIGHT = re.compile(r"(?<![\w-])height\s*:(?!\s*auto\b)", re.I)
_IN_PLACE = re.compile(r"(?<![\w-])position\s*:\s*relative\b", re.I)
_INVISIBLE = re.compile(r"(?<![\w-])visibility\s*:\s*(?:hidden|collapse)\b", re.I)
# by a rule, or by a script: style.visibility = …, .css('visibility', …), {visibility: '…'}
# (not the word in a sentence, nor the "visibility": "public" of a page's data: audit round 84)
_QUOTE = r"""(?:["']|&quot;|&\#39;)"""
_VISIBLE_AGAIN = re.compile(rf"\bvisibility(?:\s*:\s*visible|{_QUOTE}?\s*:\s*{_QUOTE}(?:visible|inherit|initial|unset|{_QUOTE})"
                            rf"|{_QUOTE}\s*[,\]])|\.visibility\s*=", re.I)
_CELL = re.compile(r"<t[dh]\b", re.I)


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
    def mixed(match) -> str:  # xhtml2pdf knows no hsl()
        hue, full, light = float(match[1]) % 360 / 360, min(float(match[2]), 100) / 100, min(float(match[3]), 100) / 100
        red, green, blue = (round(part * 255) for part in colorsys.hls_to_rgb(hue, light, full))
        alpha = match[4]
        share = float(alpha.rstrip("%")) / (100 if alpha.endswith("%") else 1) if alpha else 1
        return f"rgb({red},{green},{blue})" if share >= 1 else f"rgba({red},{green},{blue},{share:g})"

    def written(match) -> str:
        kind, *channels, alpha, percent = match.groups()
        if alpha is None:
            return f"{kind}({','.join(channels)})"
        return f"{kind}a({','.join(channels)},{float(alpha) / (100 if percent else 1):g})"
    return _COLOUR.sub(written, _HSL.sub(mixed, css))


def _seen(colour: str):
    """(red, green, blue, share that covers what lies below), or ``None`` for what is no such colour."""
    parts = re.split(r"[\s,()/]+", colour.lower().rstrip(")"))
    alpha = 1.0
    if colour.lower() == "transparent":
        return 0, 0, 0, 0.0
    try:
        if len(parts) > 4:
            alpha = float(parts[4].rstrip("%")) / (100 if parts[4].endswith("%") else 1)
        if len(parts) > 3:
            colour = f"{parts[0].rstrip('a')}({','.join(re.sub(r'[.][0-9]+', '', part) for part in parts[1:4])})"
        red, green, blue, *rest = ImageColor.getrgb(colour)
    except ValueError:
        return None
    return red, green, blue, alpha * (rest[0] / 255 if rest else 1)


def _brightness(seen) -> float:
    """0 (black) to 255 as the colour looks on paper."""
    red, green, blue, alpha = seen
    return 255 - alpha * (255 - (red * 299 + green * 587 + blue * 114) / 1000)


def _hard_edge(gradient: str) -> bool:
    """Two colours meet at a line (stripes, an underline) instead of running into each other."""
    places = [match[0] for match in _POSITION.finditer(re.sub(r"\([^()]*\)", "", gradient)) if match[1].lower() not in ("deg", "turn", "rad", "grad")]
    return any(not place.endswith("%") for place in places) or len(set(places)) < len(places)


def _gradient_colour(gradient: str, on_picture: bool):
    """One colour that can stand for all of a gradient, so that its text can be read whatever its colour:
    the first one; the middle where a dark one runs into a light one; ``None`` for stripes and for what shows
    the ground below. A veil over a picture (which is not loaded): its thickest colour."""
    colours = [colour for colour in _ANY_COLOUR.findall(gradient)
               if colour[0] == "#" or "(" in colour or colour.lower() in _COLOUR_NAMES]
    seen = [_seen(colour) for colour in colours]
    if not seen or None in seen:
        return None
    if min(each[3] for each in seen) < 0.5:
        return colours[max(range(len(seen)), key=lambda at: seen[at][3])] if on_picture else None
    light = [_brightness(each) for each in seen]
    if max(light) - min(light) <= 128:
        return colours[0]
    if _hard_edge(gradient):
        return None
    return "rgb({},{},{})".format(*(round(sum(each[at] for each in seen) / len(seen)) for at in range(3)))


def _fills(size: str) -> bool:
    """Does a background of this size cover its surface (or is it repeated as a pattern, drawn as a line)?"""
    parts = re.findall(r"(\d*\.?\d+)(%|[a-z]*)|[a-z]+", size.lower())
    return all(not number or unit in ("%", "px") and float(number) >= 100 for number, unit in parts)


def _plain_surfaces(css: str) -> str:
    """A gradient that fills its surface as one colour: xhtml2pdf draws none. Any other is left out, so that
    it neither covers the text it underlines or stands beside nor takes away the colour named before it."""
    def block(match) -> str:
        text = match[0]
        sizes = _SIZES.findall(text) + [m[2] for value in _BACKGROUND.findall(text)
                                        for m in _SIZE_PART.finditer(value) if m[2]]
        letters = _TO_LETTERS.search(text)
        surface = not letters and all(map(_fills, sizes))

        def drawn(match) -> str:
            value = match[1]
            gradients = _GRADIENT.findall(value)
            if not gradients:
                return match[0]
            on_picture = "url(" in value.lower() and not _BACKGROUND_COLOUR.search(text, 0, match.start())
            colour = _gradient_colour(gradients[0], on_picture) if surface else None
            if colour is None and not letters:  # the colour named beside it is what the page shows below it
                colour = next((c for c in _ANY_COLOUR.findall(_GRADIENT.sub(" ", value))
                               if c[0] == "#" or "(" in c or c.lower() in ImageColor.colormap), None)
            last = " !important" if _IMPORTANT.search(value) else ""
            if colour:
                return f"background-color:{colour}{last}"
            return "" if _BACKGROUND_COLOUR.search(text, 0, match.start()) else match[0]
        return _BACKGROUND.sub(drawn, text)
    return _BLOCK.sub(block, css) if "gradient(" in css.lower() else css


def _old_lengths(css: str) -> str:
    """Notations xhtml2pdf ignores: a letter size of the window (it became tiny), a line through a price, and the
    least height of a page, without which the foot at its end was printed over the text."""
    def height(match) -> str:
        unit = match[2].lower()
        points = float(match[1]) * (_OF_WINDOW[unit] if unit in _OF_WINDOW else _PX.get(unit, 0) * 0.75)
        return f"height:{min(points, _PAGE_HEIGHT_PT):g}pt" if points else match[0]

    def block(match) -> str:
        text = match[0]
        return _LEAST_HEIGHT.sub(height, text) if _IN_PLACE.search(text) and not _HEIGHT.search(text) else text
    css = _LETTER_SIZE.sub(lambda m: f"{m[1]}{float(m[2]) * _OF_WINDOW[m[3].lower()]:g}pt", css)
    css = _SPACING.sub(r"\1:0", _LINE_THROUGH.sub("text-decoration", css))
    return _BLOCK.sub(block, css) if _LEAST_HEIGHT.search(css) else css


def _without_sizes(css: str) -> str:
    """``background: #036 url(x) center / cover`` without its size: xhtml2pdf takes that for the colour."""
    return _BACKGROUND.sub(lambda m: _SIZE_PART.sub(lambda part: part[1] or "", m[0]), css)


def _without_invisible(match) -> str:
    """Leaves out what a tag hides by ``visibility``; a cell stays, empty: the amounts behind it would change column."""
    tag = match[0]
    if not any(_INVISIBLE.search(style[2]) for style in _STYLE_VALUE.finditer(tag)):
        return tag
    if _CELL.match(tag):
        return tag + '<div style="display:none">'  # ends with the cell
    return _STYLE_VALUE.sub(lambda m: m[1] + _INVISIBLE.sub("display:none", m[2]), tag)


def _printed_tag(match) -> str:
    tag = match[0]
    if "(" in tag or "/" in tag[1:-2]:
        tag = _without_sizes(_plain_surfaces(_old_colours(tag)))
    if ":" in tag:
        tag = _STYLE_VALUE.sub(lambda m: m[1] + _old_lengths(m[2]), tag)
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
        rules = _without_other_media(without_remarks(match[1]))  # first: a rule inside a remark took its end along
        return match[0].replace(match[1], _without_sizes(_plain_surfaces(_old_colours(_old_lengths(rules)))))
    html = _STYLE.sub(lambda m: sheet(m) if m[1] else m[0], html)
    html = _body_colours(_TAG.sub(_printed_tag, html))
    # only what a tag hides, and only if nothing is shown again: a lost value would be worse than one too many
    return html if not _INVISIBLE.search(html) or _VISIBLE_AGAIN.search(html) else _TAG.sub(_without_invisible, html)
