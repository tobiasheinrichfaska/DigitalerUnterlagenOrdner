# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Text of the NATIVE dialogs (confirm boxes, file-dialog filters) shown by ``host.py``.

The UI language lives in the web view (localStorage ``beleg.lang``); the page pushes it to
its window's ``HostApi.set_language``. German is the source language; English is the only
host-side translation (every other language falls back to German, like the web UI does for
keys still pending in the batch translation). The keys are the German texts and MUST also
exist in ``webui/src/i18n/en.js`` with the same English value (guarded by
``tests/host/test_dialog_text.py``)."""

EN = {
    "Ungespeicherte Änderungen": "Unsaved changes",
    "Das Fenster schließen und die ungespeicherten Änderungen verwerfen?":
        "Close the window and discard the unsaved changes?",
    "Ein geöffnetes PDF-Tool-Fenster hat ungespeicherte Änderungen. "
    "Alle Fenster schließen und die Änderungen verwerfen?":
        "An open PDF tool window has unsaved changes. Close all windows and discard the changes?",
    "Ein geöffnetes PDF-Tool-Fenster hat ungespeicherte Änderungen. "
    "Das Fenster schließen und die Änderungen verwerfen?":
        "An open PDF tool window has unsaved changes. Close it and discard the changes?",
    "PDF-Tool noch offen": "PDF tool still open",
    "Zu diesem Dokument ist noch ein PDF-Tool-Fenster geöffnet. "
    "Beim Schließen gehen dessen ungespeicherte Änderungen verloren. Trotzdem schließen?":
        "A PDF tool window is still open for this document. Closing discards its unsaved changes. Close anyway?",
    "Dateien überschreiben?": "Overwrite files?",
    "Diese Dateien existieren bereits und werden überschrieben:":
        "These files already exist and will be overwritten:",
    "Originaldatei überschreiben?": "Overwrite the original file?",
    "„{name}“ wird durch den Export ersetzt. Vorher wird die Sicherungskopie „{backup}“ angelegt.":
        "“{name}” will be replaced by the export. The backup copy “{backup}” is created first.",
    "„{name}“ wird durch den Export ersetzt. Es wird keine Sicherungskopie angelegt.":
        "“{name}” will be replaced by the export. No backup copy will be created.",
    "In DATEV aktualisieren?": "Update in DATEV?",
    "OK:  Änderungen nach DATEV zurückschreiben (einchecken). DATEV Dokumentenablage behält "
    "keine Revision — der alte Stand wird überschrieben; eine lokale Sicherung wird vorher angelegt.":
        "OK:  write the changes back to DATEV (check in). DATEV Dokumentenablage keeps no "
        "revision — the old version is overwritten; a local backup is made first.",
    "Abbrechen:  nicht nach DATEV schreiben, nur die ausgecheckte Datei lokal speichern — Sie checken später in DATEV ein.":
        "Cancel:  do not write to DATEV, only save the checked-out file locally — you check it in via DATEV later.",
    "Alle Dateien (*.*)": "All files (*.*)",
    "Unterstützte Dateien ({pattern})": "Supported files ({pattern})",
}


def tr(lang, text, **vars):
    """Translate German ``text`` for ``lang`` (an app language code such as ``en-GB``)."""
    if str(lang or "").lower().startswith("en"):
        text = EN.get(text, text)
    return text.format(**vars) if vars else text
