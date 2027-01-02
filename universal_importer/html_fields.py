# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Form fields of an HTML page as plain text (pure).

xhtml2pdf turns them into PDF fields: those of one name all show the first value, those without a
name are missing, long values are cut and a tick follows ``value`` instead of ``checked``. A saved
form then says something else than the page did, so filled fields are written out as text."""

import re
from html import escape, unescape
from html.parser import HTMLParser

# each pattern is linear: bounded tag length, content that stops at the next tag of its own kind
_INPUT = re.compile(r"<input\b[^>]{0,4000}>", re.I)
_TEXTAREA = re.compile(r"(<textarea\b[^>]{0,4000}>)((?:(?!</?textarea)[\s\S])*)</textarea\s*>", re.I)
_SELECT = re.compile(r"(<select\b[^>]{0,4000}>)((?:(?!</?select)[\s\S])*)</select\s*>", re.I)
_STYLE = re.compile(r"<style\b[^>]{0,4000}>((?:(?!</?style)[\s\S])*)</style\s*>", re.I)
_FIELD = re.compile(r"<(?:input|textarea|select)\b", re.I)
_WHOLE_TAG = re.compile(r"""<(?:=\s{0,9}(?:"[^"]*+"|'[^']*+')|[^<>=]++|=)*+>""")
# a remark of a sheet up to its first end (without one: the rest); "/*" in a text or an address is none
_REMARK = re.compile(r"""(\\.|"(?:[^"\\\n]|\\[\s\S])*+"?|'(?:[^'\\\n]|\\[\s\S])*+'?|\burl\((?!\s{0,9}["'])[^)]*+)|/\*(?:(?!\*/)[\s\S])*+(?:\*/)?""", re.I)
_MEDIA = re.compile(r"@media\b[^{}@]*\{(?:[^{}]*\{[^{}]*\})*[^{}]*\}", re.I)
_RULE = re.compile(r"(?:^|(?<=[{}]))([^{}]*)\{([^{}]*)\}")
_NOT_SHOWN = re.compile(r"display\s*:\s*none", re.I)
_SIMPLE = re.compile(r"""([a-z]\w*)?((?:[.#][\w-]+|\[type\s*=\s*["']?\w+["']?\])*)$""", re.I)
_PART = re.compile(r"""([.#])([\w-]+)|\[type\s*=\s*["']?(\w+)""", re.I)
_MAX_RULES = 1000  # each is compared with every check box
_NO_TEXT = frozenset(("hidden", "submit", "button", "reset", "image", "file", "color"))


def without_remarks(sheet: str) -> str:
    return _REMARK.sub(lambda m: m[1] or "", sheet)


class _Attributes(HTMLParser):
    def __init__(self, tag: str):
        super().__init__()
        self.found = {}
        self.feed(tag)

    def handle_starttag(self, tag, attrs):
        self.found = {k: v or "" for k, v in attrs}


class _Options(HTMLParser):
    """The options of a list: [text, chosen]."""

    def __init__(self, content: str):
        super().__init__(convert_charrefs=True)
        self.options, self._open = [], False
        self.feed(content)
        self.close()

    def handle_starttag(self, tag, attrs):
        self._open = tag == "option"
        if self._open:
            self.options.append(["", "selected" in dict(attrs)])

    def handle_endtag(self, tag):
        self._open = False

    def handle_data(self, data):
        if self._open:
            self.options[-1][0] += data


def _hiding_selectors(html: str) -> list:
    """(tag, ids, classes, type) of the elements a style sheet hides on every medium. Of a selector
    only the last element counts; one with a state (``:checked``) hides nothing for sure."""
    found = []
    for sheet in _STYLE.findall(html):
        for selectors, rules in _RULE.findall(_MEDIA.sub("", without_remarks(sheet))):
            if not _NOT_SHOWN.search(rules):
                continue
            for selector in selectors.split(","):
                match = _SIMPLE.match(re.split(r"[\s>+~]+", selector.strip())[-1])
                if match and match[0]:
                    parts = _PART.findall(match[2])
                    found.append(((match[1] or "").lower(), frozenset(v for k, v, _t in parts if k == "#"),
                                  frozenset(v for k, v, _t in parts if k == "."),
                                  frozenset(t.lower() for _k, _v, t in parts if t)))
    usable = [rule for rule in dict.fromkeys(found) if rule[0] in ("", "input")]
    return usable[:_MAX_RULES]


def _plain_ends(html: str) -> str:
    """A ``>`` inside a quoted value of a field ("Max <max@x.de>", "v => check(v)") masked: the patterns above take
    the first one for the end of the tag, and the value or the tick was missing."""
    parts, at = [], 0
    while field := _FIELD.search(html, at):
        whole = _WHOLE_TAG.match(html, field.start(), field.start() + 4000)
        end = whole.end() if whole else field.end()
        parts.append(html[at:end])
        if whole:
            parts[-1] = html[at:field.start()] + whole[0][:-1].replace(">", "&gt;") + ">"
        at = end
    return "".join(parts) + html[at:]


def show_fields(html: str) -> str:
    """``html`` with its filled fields, lists, check boxes and radio buttons as text."""
    html = _plain_ends(html)
    hiding = None

    def hidden(found) -> bool:
        return "hidden" in found or bool(_NOT_SHOWN.search(found.get("style", "")))

    def hidden_by_sheet(found, kind) -> bool:
        nonlocal hiding
        if hiding is None:
            hiding = _hiding_selectors(html)
        classes = set(found.get("class", "").split())
        return any(ids <= {found.get("id")} and wanted <= classes and types <= {kind}
                   for _tag, ids, wanted, types in hiding)

    def text(value: str) -> str:
        # the spaces: a page often has none between a label and its fields
        return f" <u>{'<br>'.join(escape(line) for line in value.strip().splitlines())}</u> "

    def for_input(match) -> str:
        found = _Attributes(match[0]).found
        kind = found.get("type", "").strip().lower()
        if kind in _NO_TEXT:
            return match[0]
        if hidden(found):
            return ""
        if kind in ("checkbox", "radio"):
            ticked = "checked" in found
            # a menu switch. Only here the style sheet is asked, and only roughly (no cascade): an
            # answer (a tick, a value) is always shown, one too many does less harm than one lost
            if not ticked and hidden_by_sheet(found, kind):
                return ""
            ends = "[]" if kind == "checkbox" else "()"
            return f" <span>{ends[0]}{'x' if ticked else '&nbsp;'}{ends[1]}</span> "
        value = found.get("value", "")
        if kind == "password" and value:
            value = "*****"
        return text(value) if value.strip() else match[0]

    def for_textarea(match) -> str:
        if hidden(_Attributes(match[1]).found):
            return ""
        return text(unescape(match[2])) if match[2].strip() else match[0]

    def for_select(match) -> str:
        found = _Attributes(match[1]).found
        if hidden(found):
            return ""
        options = _Options(match[2]).options
        chosen = [" ".join(label.split()) for label, picked in options if picked]
        if "multiple" not in found:  # a browser shows the last chosen one, else the first
            chosen = chosen[-1:] or [" ".join(label.split()) for label, _picked in options[:1]]
        return text(", ".join(chosen)) if any(chosen) else f" <u>{'&nbsp;' * 10}</u> "

    shown = _SELECT.sub(for_select, _TEXTAREA.sub(for_textarea, html))
    return _INPUT.sub(for_input, shown)
