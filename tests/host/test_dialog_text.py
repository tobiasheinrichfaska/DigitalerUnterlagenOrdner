# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Native dialog text (infra/dialog_text.py) stays in step with the web UI's en.js."""
import os
import re

from infra.dialog_text import EN, tr

EN_JS = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                     "webui", "src", "i18n", "en.js")


def _js(s):
    return "'" + s.replace("\\", "\\\\").replace("'", "\\'") + "'"


def test_german_is_the_source_and_english_translates():
    assert tr("de", "Dateien überschreiben?") == "Dateien überschreiben?"
    assert tr("fr", "Dateien überschreiben?") == "Dateien überschreiben?"  # falls back to German
    assert tr("en-GB", "Dateien überschreiben?") == "Overwrite files?"
    assert tr("en-US", "Unterstützte Dateien ({pattern})", pattern="*.pdf") == "Supported files (*.pdf)"
    assert tr("de", "Unterstützte Dateien ({pattern})", pattern="*.pdf") == "Unterstützte Dateien (*.pdf)"


def test_every_native_text_has_the_same_english_in_en_js():
    norm = lambda x: re.sub(r"\s+", " ", x)  # noqa: E731
    src = norm(open(EN_JS, encoding="utf-8").read())
    for de, en in EN.items():
        assert norm(_js(de)) in src, f"missing key in en.js: {de}"
        assert norm(_js(en)) in src, f"missing/different English in en.js: {en}"
