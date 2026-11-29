# Ergebnis des Windows-PC-Laufs (2026-11-28)

Stand: Branch von `claude/nice-pascal-8zay7u` (`077cbec`) plus eingespielte Manual-Test-Änderungen.
Windows 11 (26300), Python 3.13.13, Node 24.22.1, WebView2/Edge 158, Word/Excel/PowerPoint vorhanden.
Anleitung der Phasen: [`windows-pc-testlauf.md`](windows-pc-testlauf.md).

| Phase | Ergebnis |
|---|---|
| 1a pytest | Erster Lauf: 1 failed, 1491 passed, 9 skipped, 1 xfailed. Ursache: Symlink-Test ohne das Windows-Recht (`WinError 1314`). Nach der Korrektur: **1491 passed, 10 skipped, 1 xfailed** |
| 1c lint, 1d vitest + Playwright + CSP, 1e Build | OK |
| 2a `build.ps1`, 2b Bundle-Prüfung | OK (alle Module und Lizenztexte, `pdfium.dll`, kein x265/fitz/extract_msg/pillow_heif, CSP-Meta) |
| 2c Exe-Smoketest | Warnung „Fenster schließen wirkungslos“. Nachgeprüft mit 60 s Wartezeit: 3 von 3 Starts beendet, nach 12 s / 3 s / 3 s |
| 5a Raster-Parität, 5b Laufzeit ohne PyMuPDF | OK |
| Tester-Kit | Neu gebaut: 88 PDFs, 200 Dateien |
| 3 GUI per CDP | nicht implementiert |
| 4 Manuell | **offen** (Mensch am Bildschirm, inkl. echte `.msg`, HEIC, DATEV-Testumgebung) |

## Offen für die nächste Sitzung

- **Schließen der Exe dauert:** direkt nach dem Start 12 s, sonst 3 s (gemessen 20 s nach dem Start, Ursache nicht
  untersucht). Das Skript wartet nur 10 s.
- **`THIRD_PARTY_NOTICES.md`** nannte andere Versionen als `requirements.txt` (z. B. pypdf 7.1.1 statt 6.21.4). Jetzt
  aus der Build-Umgebung neu erzeugt. `gen_third_party_notices.py` nur in einer Umgebung aus den festgelegten Versionen laufen lassen.
- **Headless Edge hängt gelegentlich** beim Drucken des Kits; `scripts/testkit/pdf.py` wiederholt jetzt.
- **Terminologie:** In den Anleitungen sind nur die Beschriftungen aus der Oberfläche angepasst. Der Fließtext sagt weiterhin
  „Dokument“ für einen einzelnen Beleg.
- **CI auf PR #12:** `test_orphan_view_dir_swept_when_never_opened` war unter Python 3.12 rot; im PC-Lauf (3.13) nicht
  aufgetreten.
