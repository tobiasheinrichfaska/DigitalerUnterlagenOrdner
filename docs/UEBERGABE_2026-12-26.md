# Übergabe 2026-12-26 — BelegTool: Audit-Runden bis 68, Testplan

> Für die nächste Sitzung. Zuerst `CLAUDE.md` lesen. Ersetzt [`UEBERGABE_2026-12-25.md`](UEBERGABE_2026-12-25.md).

## 1. Stand

- Alles Fertige liegt in **`test`**: Pull Requests bis #145 und der mit dieser Übergabe (Runde 68). Keine offenen Zweige mit
  unfertiger Arbeit, keine geplanten Aufgaben aus dieser Sitzung.
- **`master`** ist unberührt; `test` → `master` nur auf Tobias' Wort, nach seinen Handtests.
- Schritte 1 und 2 der alten Übergabe (Runde 21, Dependabot gebündelt) sind erledigt.
- Audit-Runden 21–68 sind behoben. **Noch keine Runde war ohne Befund.** Die Befunde werden kleiner; mehrere kamen aus eigenen
  Korrekturen der Vorrunde, deshalb prüft jede Runde zuerst den letzten Commit.

## 2. Nächste Schritte

1. **Tests:** [`TESTPLAN_2026-12-26.md`](TESTPLAN_2026-12-26.md), Stufe A, dann Stufe B. Auftrag von Tobias vom 2026-12-26. Sinnvoll vor
   weiteren Audits, weil jede Runde die CI braucht.
2. **Audit-Schleife** ab Runde 69: kleine Audits → widerlegen → test-first beheben → wieder, bis **zwei Runden hintereinander** ohne
   Befund sind. Danach ein großes Audit über alles gegenüber `master`.
3. **Abschlussbericht** an Tobias mit den Entscheidungen aus Abschnitt 4.

### So läuft eine Audit-Runde

- Zwei Opus-Agenten, nur lesend, nebeneinander: (a) Python/CI, (b) Oberfläche/Doku/Handtests. Quelle ist ein eigener `git worktree`
  auf dem letzten Commit; jeder arbeitet in einem eigenen Ordner im Scratchpad.
- In den Auftrag gehören: `CLAUDE.md` „Known Limitations“ nicht melden; bekannte offene Punkte (Abschnitt 4); Schwerpunkt Regressionen
  des letzten Commits plus ein wenig geprüfter Bereich; jeden Befund selbst widerlegen und an `ba8ce3a` (Stand vor den Runden)
  gegenprüfen; Ports 5178/5179 meiden; Bericht auf Deutsch unter 600 Wörtern; „keine Befunde“ ist ein gutes Ergebnis.
- Jeden Befund selbst nachstellen. Der Test muss am alten Code rot sein.

### Zuletzt geprüft und noch nicht geprüft

- Zuletzt: Fotos (EXIF, MPO), Umbruch in Texten, Ladegrenzen, mehrere Fenster, PDF-Tool, Vorschau, Baum, Export mit Verzeichnis.
- Noch nie: Mappen nahe 50 000 Einträgen, echte Mappe über 1 GiB, Fehleranzeige bei ganz unlesbarem Beleg.

## 3. Werkzeuge für Cloud-Sitzungen

- Einrichten: `CLAUDE.md`, „Cloud session (Linux)“.
- `scripts/cloud/gate.sh` – ganzes lokales Gate (`python`, `web`, `browser` einzeln möglich).
- `scripts/cloud/pr.sh status|merge` – Prüfungen ansehen, nach `test` mergen, wenn alles grün ist.
- `scripts/cloud/testpaket.sh start|holen` – Testpaket in der CI bauen und übernehmen (nach Änderungen an `manual_tests/*.md`).
- Neue Texte der Oberfläche: `CLAUDE.md`, „Batch-translate policy“ (en.js, Schlüsselzahl in `i18n.test.js` und zweimal in `CLAUDE.md`).

**Regeln:** eigener Zweig → `test` → `master` nur durch Tobias; Tests nie überspringen, um grün zu werden; ein roter CI-Job wird
höchstens einmal wiederholt; nie `build.ps1` im Haupt-Checkout am PC (löscht `dist` mit der echten DATEV-Konfiguration); nichts aus
`dist/` oder `Beta-Feedback/` ins Repo; keine echten Mandantendaten; grün meldet nur, wer das Gate in dieser Sitzung gesehen hat.

## 4. Offene Entscheidungen bei Tobias

| Thema | Frage | Empfehlung |
|---|---|---|
| iPhone-Fotos (HEIC), WebP | werden verlustfrei entpackt, rund 26 MB je Foto | als hochwertiges JPEG ablegen |
| dieselbe Datei in zwei Fenstern | nur ein Hinweis beim Öffnen; das spätere Speichern gewinnt | beim Speichern nachfragen |
| eingebettete Dateien (E-Rechnung ZUGFeRD, PDF-Portfolio) | nur ein Hinweis, sie gehen nicht mit | mitführen |
| PDF-Tool: Notizen mit Zeichen wie ✓ oder auf gedrehten Seiten (PT-3) | werden unvollständig gespeichert, obwohl „Gespeichert ✓“ erscheint | bald beheben |
| Sprache, Baumbreite, Tag-Favoriten | gehen beim Schließen verloren | in die Benutzereinstellungen |
| CI auf `test` nach dem Merge | oft derselbe Stand wie im Pull Request | siehe Testplan, Stufe A.3 |
| `max_pages` für belegtool-compress; privates Begleit-Repo; Version 3.12.0 vor dem nächsten Release (alle Testpaket-PDFs neu) | offen | – |
| was dauerhaft in die Cloud geht | Tabelle in `CLAUDE.md`, „Cloud session“ | so festlegen |

**Braucht eine Paketänderung** in `belegtool-archives` (dort Pull Request, Tag durch Tobias): leere Ordner aus ZIP/TAR fallen ohne Hinweis weg;
eine Mail mit leerem HTML-Teil zeigt eine leere Seite; Text vor einem Anhang fällt weg, wenn danach ein HTML-Teil folgt.

**Kleinere Reste:** Office-Meldungen fehlen in `en.js`; Dependabot-Hinweis 160 (Pillow ImageMath, kein Patch, Funktion wird nicht
genutzt); die geplante Aufgabe „Wochenprüfung“ scheiterte am 2026-12-20 mit „Prompt is too long“ (nächster Lauf 2026-12-27); `CLAUDE.md`
ist sehr lang und sollte gekürzt werden.

## 5. Von Tobias am PC zu testen

- **DATEV** (echtes DATEVconnect): MT-DATEV-03 ablegen → ändern → zurückschreiben; MT-DATEV-06 „gleicher Mandant“ nach Öffnen per
  Doppelklick; ausgecheckte Datei bei ausgeschaltetem DATEV-Modus öffnen, dann einschalten; Aussehen des Ablage-Dialogs.
- **Fenster:** maximiert schließen und wieder öffnen; Kontextmenü und PDF-Tool-Leiste bei 200 % Skalierung.
- **Office:** echte Word/Excel/PowerPoint-Dateien, auch mit Kennwort (MT-03d). **Acrobat:** gespeicherte Formulare aus mehreren PDFs.
- **Dateien:** Speichern in sehr lange Pfade und in Dateien, die ein anderes Programm offen hält.

## 6. Ältere Mappen: wann neu importieren

Die Korrekturen wirken nur für neue Importe. Prüfen oder neu importieren lohnt bei:

- Hochkantfotos vom Handy (15-mal zu groß; eine Mappe über 1 GiB, die sich unvollständig öffnete, öffnet sich jetzt ganz),
- Mails und HTML-Dateien mit Formularfeldern, langen Zeilen, Tabellen über mehrere Seiten, Bildern mit Prozentgröße oder
  Handy-/Dunkel-Regeln, dazu Textdateien (Beträge konnten umbrochen sein) und PNG mit einer durchsichtigen Farbe (schwarz),
- PDFs mit ausgeblendeten Ebenen und Dokumenten aus mehreren Formularen,
- Formularen, die mit einem Stand von `test` zwischen #129 und #131 gespeichert wurden,
- Belegen, die nach Ziehen am DPI-Regler bestätigt wurden: Die Qualität kann niedriger sein als angezeigt.
