> **Status 2026-12-20: noch offen, nicht eingearbeitet.** In `manual_tests/` fehlen weiterhin u. a. MT-DATEV-03b/05b, MT-02b, MT-11b, die Datei-Struktur-Prüfung (hier MT-50b; die Nummer ist inzwischen in Bereich 07 anders belegt) und die Korrekturen D1/D9 in `10_datev.md`. Fallzahlen und Zeilennummern unten sind überholt; die Texte vor dem Übernehmen gegen den heutigen Stand prüfen.

# Vorschläge für manual_tests (Audit R5, 2026-11-29)

**Warum hier und nicht in `manual_tests/*.md`:** Das generierte Testkit (`manual_tests/testpakete/` + `testpakete.manifest.json`) lässt sich nur auf Windows mit Edge neu bauen. Eine Änderung der Quell-Markdowns ohne Neubau würde `test_kit_on_disk_matches_the_sources` in der Windows-CI rot färben. Die Korrekturen D1–D7 (Befund-IDs aus `r5_docs_release_verdict.md`) liegen deshalb hier als fertiger Patch-Text (je Fall: Datei, Stelle, alter Text, neuer Text).

**Einarbeiten (auf Windows mit Edge):**
1. Die Edits unten in `manual_tests/*.md` übernehmen; die 6 neuen Beispieldateien (D7) in `scripts/testkit/samples.py` anlegen und in MT-02b nennen (`test_unused_samples` verlangt, dass jedes Sample von mindestens einem Fall genannt wird); optional Sample `Beispielmappe_Struktur.pdf` für MT-50b.
2. `python scripts/build_testkit.py` ausführen (neu: `manual_tests/testpakete/`, `testpakete.manifest.json`, `00_Start_hier.pdf`; PDFs/Beispieldateien per Git LFS), danach `pytest tests/test_testkit.py`.
3. Version und Fallzahl nachziehen: bei den fünf neuen Fällen (03b, 11b, 02b, 50b, DATEV-05b) steigt die Zahl von 85 auf **90** (MT-DATEV-05b: D10) — `CLAUDE.md` Zeile 677 (`85 test cases.` → `90 test cases.`) und `docs/test-automation-plan.md` Zeile 75 (`## Klassifikation aller 85 Fälle` → `90`, plus fünf Tabellenzeilen für die neuen Fälle (03b, 11b, 02b, 50b, DATEV-05b) inkl. Klassifikation; auch Zeile 3 „85 manuellen Windows-Tests“). Wird nur ein Teil übernommen: 85 + n.
4. MT-DATEV-03b enthält bereits die Zeile „Schritt 2: Das Kennzeichen und **Nach DATEV zurückschreiben** verschwinden **sofort**.“ (D2b ist behoben). D8 (nur Meldungstexte) bleibt ohne Edit.

Zeilennummern beziehen sich auf den Stand HEAD a338dc6 und können abweichen; maßgeblich ist der „alt“-Text.

---

## D1 | CONFIRMED M  (manual_tests/10_datev.md)
Beleg: host.py:607-621 (`save_to_datev`): Titel „In DATEV aktualisieren?“, Ja = einchecken/zurueckschreiben, Nein = `{"verdict":"declined"}`; App.jsx:526-528 `declined` -> `saveFile()` (regulaeres lokales Speichern, kein Fehler). MT-DATEV-03 nennt den falschen Titel und „Nein ... Sie koennen stattdessen ... speichern“.
Edits (exakt, Datei manual_tests/10_datev.md):
1. Zeile 56
   alt: `2. Die Rückfrage „Nach DATEV zurückschreiben?“ mit **Ja** bestätigen.`
   neu: `2. Die Rückfrage **„In DATEV aktualisieren?“** mit **Ja** bestätigen.`
2. Zeile 57 (Schritt 3) bleibt. Zeile 64
   alt: `- Schritt 3: **Nein** schreibt **nichts** nach DATEV. Sie können stattdessen normal mit **💾** lokal speichern.`
   neu: `- Schritt 3: **Nein** schreibt **nichts** nach DATEV, sondern speichert die lokale Datei **sofort** (wie **💾**; das **„•“** verschwindet, kein Fehlerhinweis). Die Rückfrage selbst weist darauf hin, dass DATEV keine Revision behält und der alte Stand überschrieben wird; eine lokale Sicherung wird vorher angelegt.`
   (Hinweis: wenn das Dokument berechnete Varianten hat, erscheint vor dem lokalen Speichern zuerst die Varianten-Frage des Speichern-Dialogs; nicht noetig im Text.)
3. MT-DATEV-04, Schritt 1 (Zeile 77) — dieselbe Rueckfrage kommt zuerst, dann erst die Pruefung:
   alt: `1. Jeden der drei Fälle aus der Tabelle herbeiführen und danach auf **Nach DATEV zurückschreiben** klicken.`
   neu: `1. Jeden der drei Fälle aus der Tabelle herbeiführen, danach auf **Nach DATEV zurückschreiben** klicken und die Rückfrage „In DATEV aktualisieren?“ mit **Ja** bestätigen.`
   Zeile 88 (App.jsx:529-539: nach einem Konflikt laeuft `saveFile()` automatisch):
   alt: `- Ein normales lokales **💾 Speichern** bleibt möglich.`
   neu: `- Zusätzlich wird die lokale Datei automatisch gespeichert (wie **💾**) – die Änderung geht nicht verloren.`
Regressionsschutz: keiner noetig (Text); Kit neu bauen (D9).

## D2 | CONFIRMED M (MT fehlt) — MT-DATEV-03b ausformuliert, + D2b
Beleg: core/api.py:898-905,925-931 (`breaks_link`: Speichern unter an anderen Pfad bei vorhandener Provenienz -> Kopie ohne `datev`, Session `SetDatev(None)` silent, `_datev_baseline` verworfen). In-place (`_norm(path)==_norm(old_path)`) behaelt sie. Kein MT deckt das ab (grep „Speichern unter“ in 10_datev.md: kein Treffer).
Einfuegen in manual_tests/10_datev.md direkt NACH dem Ende von MT-DATEV-03 (vor `## MT-DATEV-04`), mit `---`-Trenner im Dateistil:
```
## MT-DATEV-03b: „Speichern unter…“ löst die DATEV-Verknüpfung

**Ab Version:** 3.11.4

**Voraussetzungen:** MT-DATEV-02 ist durchgeführt: Ein verknüpftes Testdokument (`.belegtool`) ist geöffnet, das Kennzeichen **🔗 Mit DATEV verknüpft** ist sichtbar.

**Schritte:**
1. Einen Eintrag umbenennen und auf **💾** klicken (Speichern am gleichen Ort).
2. Den Pfeil neben **💾** öffnen und **Speichern unter…** wählen. Einen **anderen Namen oder Ordner** angeben und speichern.
3. Mit **📂 Öffnen** zuerst die **neu gespeicherte Kopie**, danach die **ursprüngliche Datei** öffnen.

**Erwartet:**
- Schritt 1: Das Kennzeichen **🔗 Mit DATEV verknüpft** bleibt; die Verknüpfung steht auch in der gespeicherten Datei.
- Schritt 2: Das Kennzeichen und **Nach DATEV zurückschreiben** verschwinden **sofort**.
- Schritt 3, Kopie: **kein** Kennzeichen „Mit DATEV verknüpft“, **keine** Schaltfläche **Nach DATEV zurückschreiben**; stattdessen **Nach DATEV ablegen** (DATEV-Modus an, Verbindung vorhanden).
- Schritt 3, Original: das Kennzeichen ist **weiter vorhanden** (Speichern unter berührt die Originaldatei nicht).
- *Nicht offensichtlich:* Speichern unter **kopiert die DATEV-Herkunft nie** in die neue Datei – eine Kopie kann so nicht versehentlich ein DATEV-Dokument überschreiben.
```
(Rückgängig-Zusage aus dem Bericht („Undo/Redo darf die Verknüpfung nie ändern“) nur durch Commit-Message belegt, nicht im Code nachgelesen -> weggelassen.)

### D2b | ERLEDIGT (7b9603a) — kein Code-Fix mehr nötig. App.jsx:onSaved holt nach „Speichern unter“ den Dokumentzustand neu; das Kennzeichen „Mit DATEV verknüpft“ und „Nach DATEV zurückschreiben“ verschwinden sofort. Die Zeile in MT-DATEV-03b ist daher JETZT aufzunehmen.

## D3 | CONFIRMED M
Beleg: ContextMenu.jsx:176-177 `onDelete([node.id])` bzw. `onDelete()` bei Mehrfachauswahl -> App.jsx:405-410 `deleteSelection(idsOverride)` -> `resolveSel(ids,{warnNone:true})` (App.jsx:303-315, `window.confirm`-Rueckfragen) — also derselbe Weg wie Entf. (Commit 6cf18c7.) Ordner mit Inhalt allein per Rechtsklick -> Rueckfrage „…enthält nicht ausgewählte Elemente…“.
Edits:
1. manual_tests/02_tree_operations.md Zeile 74
   alt: `- *Nicht offensichtlich:* Enthält die Markierung einen Ordner **und** Einträge daraus, fragt BelegTool vorher nach (siehe Bereich 07, MT-52).`
   neu: `- *Nicht offensichtlich:* Enthält die Markierung einen Ordner **und** Einträge daraus – oder löschen Sie per Rechtsklick → **Löschen** einen Ordner mit Inhalt –, fragt BelegTool vorher nach (siehe Bereich 07, MT-52). Das Kontextmenü verhält sich dabei wie **Entf**.`
2. manual_tests/07_keyboard_delete_language.md MT-52: nach Schritt 4 (Zeile 77) einfuegen
   `5. Schritt 1 und Schritt 2 wiederholen, aber das Löschen per **Rechtsklick auf den markierten Ordner → Löschen** statt mit **Entf** auslösen.`
   und nach der Zeile 83 „- Schritt 4: …“ (Erwartet-Ende)
   `- Schritt 5: Das Kontextmenü stellt **dieselben Rückfragen** wie **Entf** und führt zu denselben Ergebnissen; **Abbrechen** lässt alles unverändert.`
   (Hinweis: MT-52 existiert auch in 08 (Status am Ordner) – nur die Datei 07 aendern.)

## D4 | CONFIRMED M — MT-11b
Beleg: core/api.py:1229 (no-gain nur bei `dpi <= DEFAULT_COMPRESSION_DPI`), core/api.py:2187 (`_bake_no_gain` ebenso), `_clear_no_gain` (R2N-2), core/commands.py:666 `CommandError("Diese Methode liefert bei diesem DPI keine kleinere Fassung.")` (en.js:298). UI-Seite: PreviewControls.jsx:167 Apply-Button nur `disabled={off || applied}` -> bei nicht mehr angebotener Methode bleibt er aktiv (laut CLAUDE.md „Open 3b second half“ ist der Dropdown-Fallback noch offen -> Schritt 5 ist daran gekoppelt und deshalb als „soweit die Schaltfläche aktiv ist“ formuliert).
Einfuegen in manual_tests/03_preview_and_compression.md nach MT-11 (vor `## MT-12`, Zeile 51), im Dateistil:
```
## MT-11b: DPI wechseln – ein Verfahren fällt weg, das Urteil „nichts kleiner“ bleibt aus

**Ab Version:** 3.11.4

**Beispieldateien:** `Farbscan_Rechnung_3_Seiten.pdf`

**Voraussetzungen:** BelegTool ist gestartet; die Datei ist importiert.

**Schritte:**
1. Den Eintrag `Farbscan_Rechnung_3_Seiten` anklicken, warten, bis die Liste die Verfahren zeigt (150 DPI). Auf den **roten Punkt vorn** am Eintrag achten.
2. Den **DPI**-Regler auf **300** ziehen und loslassen.
3. Den Regler zurück auf **150** ziehen und loslassen.
4. Speichern, das Fenster schließen, die Datei erneut öffnen, den Eintrag anklicken.
5. Ein JPEG-Verfahren (Farbe) wählen, den Regler auf einen DPI-Wert ziehen, bei dem das Verfahren **nicht mehr in der Liste** steht (z. B. 200), und – falls **❓ Lesbarkeit geprüft** dann noch klickbar ist – darauf klicken.

**Erwartet:**
- Schritt 2: Bei 300 DPI bietet die Liste nichts Kleineres an („unkomprimierte Fassung“). 
- *Nicht offensichtlich:* Der **rote Punkt bleibt** – ein Test bei hoher DPI stempelt das Dokument **nicht** dauerhaft als „nichts zu komprimieren“.
- Schritt 3 und 4: Bei 150 DPI bietet die Liste wieder die JPEG-Verfahren an; auch nach dem Neuöffnen steht der rote Punkt noch und die Verfahren werden wieder angeboten.
- Schritt 5: Statt eines stillen Nichts erscheint die rote Meldung **„Diese Methode liefert bei diesem DPI keine kleinere Fassung.“**; **↶ Rückgängig** bekommt **keinen** neuen Schritt, das Dokument bleibt unverändert.

**Hinweis:** Ob die Auswahlliste nach dem DPI-Wechsel selbst auf ein gültiges Verfahren zurückspringt, ist noch nicht umgesetzt (Schritt 5 prüft nur die Meldung). Bitte nicht als neuen Fehler melden.
```
(Schritt 5 entfernen, falls die Pruefung nach UI-Fallback-Fix anders aussieht.) Kit-Sample vorhanden (`Farbscan_Rechnung_3_Seiten.pdf`, test_colour_scan_offers_smaller_variants).

## D5 | CONFIRMED M — MT-50b des Berichts KORRIGIERT
Belegt: core/api.py `_history_locked` (undo/redo gesperrt, wenn der naechste Schritt – inkl. `SetNodeBytes` des PDF-Tool-Speicherns – den gesperrten Knoten betrifft; Meldung „Dieser Knoten wird gerade im PDF-Tool bearbeitet und kann nicht gleichzeitig geändert werden.“); host.py:222-228 Close-Guard „PDF-Tool noch offen“; host.py:211-214 + pdftool/main.js:68,351 (PDF-Tool meldet dirty -> „Ungespeicherte Änderungen“); App.jsx:252 `__belegRefresh` (host.py:337-352).
**Falsch am Bericht:** Die Meldung `_MULTI_SHEET_MSG` sieht der Tester beim Datei-Oeffnen NICHT: `_startup_target_from_argv` (host.py:826-832) leitet eine .pdf mit `/JSONStructure` still in den ORGANIZER; `get_pdf_bytes`/`_dispatch_pdf_bytes` (api.py:1295,1437) liefern die Meldung nur, wenn eine Nicht-Single-Sheet-Session doch am PDF-Tool haengt (kein normaler UI-Weg). Ein Test „Meldung erscheint“ ist deshalb nicht belegt und entfaellt.
Edits manual_tests/09_pdf_tool.md:
1. MT-51 Schritte: Zeile 4 ersetzen
   alt: `4. Das PDF-Tool-Fenster schließen und im Hauptfenster das Dokument ansehen.`
   neu:
   `4. Das PDF-Tool-Fenster **offen lassen**, im Hauptfenster auf das Dokument achten und dort **↶ Rückgängig** drücken.`
   `5. Im PDF-Tool erneut Text hinzufügen, **nicht speichern**, und das PDF-Tool-Fenster schließen. Die Rückfrage mit **Abbrechen** beantworten, dann das Fenster mit **💾** speichern und schließen.`
   `6. Im Hauptfenster das Dokument ansehen. Danach das PDF-Tool erneut über **Im PDF-Tool öffnen** starten, es offen lassen und das **Hauptfenster** schließen; die Rückfrage mit **Abbrechen** beantworten.`
2. MT-51 Erwartet: Zeile 46 ersetzen durch
   `- Schritt 3 (zusätzlich): Das Hauptfenster aktualisiert sich **ohne Klick** – das **„•“** erscheint und die Vorschau zeigt die Notiz.`
   `- Schritt 4: **↶ Rückgängig** wird abgelehnt: „Dieser Knoten wird gerade im PDF-Tool bearbeitet und kann nicht gleichzeitig geändert werden.“ Dasselbe gilt für **↷**, solange der nächste Schritt dieses Dokument berührt.`
   `- Schritt 5: Beim Schließen des PDF-Tool-Fensters mit ungespeichertem Text erscheint **„Ungespeicherte Änderungen“**; **Abbrechen** hält das Fenster offen.`
   `- Schritt 6: Das Hauptfenster hat die gespeicherte Notiz übernommen (**„•“**, **↶ Rückgängig** nimmt sie zurück, sobald das PDF-Tool geschlossen ist). Beim Schließen des Hauptfensters bei offenem PDF-Tool fragt BelegTool **„PDF-Tool noch offen“** („… gehen dessen ungespeicherte Änderungen verloren. Trotzdem schließen?“); **Abbrechen** hält beide Fenster offen.`
   (der bisherige Satz „Schritt 4: Das Hauptfenster zeigt ungespeicherte Änderungen … erst 💾 im Hauptfenster schreibt …“ wandert in Schritt 6, gekuerzt: `**↶ Rückgängig** nimmt das zurück; erst **💾** im Hauptfenster schreibt die Änderung in die `.belegtool`-Datei.`)
3. MT-50 Schritt 3 (Zeile 16): `3. Im Hauptfenster versuchen, dasselbe Dokument zu drehen (**↻**) oder zu löschen (**Entf**).` -> unveraendert lassen (Undo/Redo steht jetzt in MT-51).
4. NEUER Fall MT-50b (nach MT-50, vor MT-51), belegt durch host.py:826-832:
```
## MT-50b: Eine Datei mit Dokumentstruktur öffnet im Organizer, nicht im PDF-Tool

**Ab Version:** 3.11.4

**Beispieldateien:** `Beispielmappe.belegtool`

**Voraussetzungen:** BelegTool ist beendet. `Beispielmappe.belegtool` ist **kopiert und die Kopie in `Beispielmappe_Kopie.pdf` umbenannt** (Endung ändern).

**Schritte:**
1. Die Datei `Beispielmappe_Kopie.pdf` per **Öffnen mit → BelegTool** öffnen (oder `BelegTool.exe Beispielmappe_Kopie.pdf` starten).
2. Danach ein **normales** PDF (z. B. `Rechnung_5_Seiten.pdf`, aus den Beispieldateien von MT-01) auf dieselbe Weise öffnen.

**Erwartet:**
- Schritt 1: Es öffnet sich der **Organizer** mit dem **vollständigen Baum** (Ordner und Belege) – **nicht** das PDF-Tool mit nur einem Blatt.
- Schritt 2: Ein einzelnes PDF ohne Struktur öffnet im **PDF-Tool** (**✎ Text**, **💾 Speichern**).
- *Nicht offensichtlich:* So kann das Speichern im PDF-Tool eine Mappe nie auf ihr erstes Blatt verkleinern.
```
(Falls der Fix-Agent die Beispielmappe nicht als `.pdf` kopieren lassen will: Sample `Beispielmappe_Struktur.pdf` in samples.py anlegen = Bytes von `_belegtool("Beispielmappe", BEISPIELMAPPE)`; dann `**Beispieldateien:**` entsprechend, und der Umbenennschritt entfaellt.)

## D6 | CONFIRMED L
Beleg: core/api.py:466-469 (`_pending_view_dirs` -> `_paths[sid] = None`), host.py:573-598 (`save_file`: kein Pfad -> `save_file_as`, Vorschlag = Dokumentname inkl. Tag-Praefix), core/api.py:929 (danach gebunden).
Edit manual_tests/05_react_ui.md, nach Zeile 276 (der „Das neue Dokument trägt …“-Zeile) neue Zeile:
`- *Nicht offensichtlich:* **Strg+S** im neuen Fenster öffnet immer **Speichern unter…** (Vorschlag = Name mit Tag-Präfix); die temporäre Kopie wird nie stillschweigend überschrieben. Nach dem Speichern ist das Fenster an die gewählte Datei gebunden, ein zweites **Strg+S** speichert dann dort.`

## D7 | CONFIRMED L  (Importverhalten: converters.py:42-67 EXIF/Alpha-weiss/100-MP-Cap, :93-117 Dekodierung, importer.py:26,31 .gif/.jfif/.htm)
1. manual_tests/01_import.md MT-02 (Zeile 52) Ueberschrift: `## MT-02: Bild importieren (JPG / PNG / WEBP / HEIC / BMP / TIFF)` -> `## MT-02: Bild importieren (JPG / PNG / WEBP / HEIC / BMP / TIFF / GIF)`; `**Beispieldateien:**`-Liste und „alle sechs“ NICHT aendern (kein GIF-Sample) — alternativ GIF weglassen. (Empfehlung: Ueberschrift unveraendert lassen, GIF/JFIF nur in MT-02b.)
2. Neue Samples in scripts/testkit/samples.py (Muster `Sample(name, beschreibung, lambda: bytes)`, deterministisch, `_settle` wie bei den anderen):
   - `Handyfoto_Hochkant_EXIF.jpg`: PIL-Bild 400x300 (quer, Text „OBEN“ am oberen Rand des Bildes), `exif = Image.Exif(); exif[0x0112] = 6; img.save(buf, "JPEG", exif=exif)` (Anzeige: um 90° gedreht, hochkant).
   - `Logo_Transparent.png`: RGBA 300x120, Alpha 0 ausser einem dunklen Schriftzug.
   - `Bild_Zu_Gross_Pixel.png`: `Image.new("1", (11000, 10000))` als PNG (≈110 MP > `MAX_IMAGE_PIXELS` 100 MP, Datei nur wenige KB).
   - `Notiz_cp1252.txt`: `"Grüße aus Köln: Äpfel, Öl, Übung, Straße, 5 €".encode("cp1252")`.
   - `Notiz_UTF16.txt`: `codecs.BOM_UTF16_LE + "Grüße aus Köln: Äpfel, Öl, Übung".encode("utf-16-le")`.
   - `Seite_meta_charset.htm`: `<html><head><meta charset="iso-8859-1"></head><body><h1>Prüfung</h1><p>Äpfel, Öl, Übung</p></body></html>` als `.encode("latin-1")`.
3. Neuer Fall, einfuegen nach MT-02 (vor `---`/MT-03) in 01_import.md:
```
## MT-02b: Bildmerkmale und Zeichensätze beim Import

**Ab Version:** 3.11.4

**Beispieldateien:** `Handyfoto_Hochkant_EXIF.jpg`, `Logo_Transparent.png`, `Bild_Zu_Gross_Pixel.png`, `Notiz_cp1252.txt`, `Notiz_UTF16.txt`, `Seite_meta_charset.htm`

**Voraussetzungen:** BelegTool ist gestartet.

**Schritte:**
1. **📥 Importieren** → alle sechs Dateien auf einmal auswählen.
2. Die neuen Einträge nacheinander anklicken.

**Erwartet:**
- `Handyfoto_Hochkant_EXIF.jpg.pdf` steht **aufrecht** (hochkant) in der Vorschau, nicht gedreht.
- `Logo_Transparent.png.pdf`: Die transparenten Flächen sind **weiß**, nicht schwarz.
- `Bild_Zu_Gross_Pixel.png` wird **nicht** importiert; die Meldung nennt „Bild zu groß (Pixel)“; BelegTool bleibt bedienbar, die übrigen Dateien sind importiert.
- `Notiz_cp1252.pdf`, `Notiz_UTF16.pdf` und `Seite_meta_charset.pdf` zeigen **Umlaute und €-Zeichen lesbar**.
```
   (Meldungsform pro Datei: `_friendly_import_error`-Praefix „<Datei>: …“; im Test `test_testkit.py`-Stil gegen `CoreApi` pruefen, bevor der exakte Wortlaut fest in den Text geht; „Teilweise importiert — …“ kann den Satz umrahmen.)
4. MT-03b Erwartet (Zeile ~104) ergaenzen: `- Auch Windows-Textdateien (ANSI) und UTF-16 zeigen die Umlaute korrekt (siehe MT-02b).`

## D9 | CONFIRMED M (manual_tests/10_datev.md) — Sicherungsordner ist %LOCALAPPDATA%
Beleg: seit R6 liegen die DATEV-Sicherungen unter `%LOCALAPPDATA%\DigitalerUnterlagenOrdner\datev_backups\` (Löschung nach 30 Tagen beim Start; altes Roaming-Verzeichnis ebenfalls aufgeräumt).
1. Zeile 63
   alt: `Unter `%APPDATA%\DigitalerUnterlagenOrdner\datev_backups\` liegt eine Sicherung des **vorherigen** DATEV-Stands, angelegt **vor** dem Überschreiben.`
   neu: `Unter `%LOCALAPPDATA%\DigitalerUnterlagenOrdner\datev_backups\` liegt eine Sicherung des **vorherigen** DATEV-Stands, angelegt **vor** dem Überschreiben (Sicherungen werden nach 30 Tagen beim Start gelöscht).`
2. Zeile 184: `unter `%APPDATA%\DigitalerUnterlagenOrdner\datev_backups\`` -> `unter `%LOCALAPPDATA%\DigitalerUnterlagenOrdner\datev_backups\``.

## D10 | CONFIRMED M — MT-DATEV-05b (Ablage-Schutzmechanismen)
In manual_tests/10_datev.md nach MT-DATEV-05 einfügen (Fallzahl 89 -> 90):
```
## MT-DATEV-05b: Ablage-Schutzmechanismen
**Voraussetzung:** DATEV-Modus an, verbunden, Testmandant. Ein Dokument mit mehreren Teilen beim Export (Aufteilen) bereit.
**Schritte:**
1. Ein bereits mit DATEV verknüpftes Dokument öffnen und **Nach DATEV ablegen** versuchen (falls der Eintrag noch erreichbar ist).
2. Im Ablage-Dialog ein ungültiges Belegdatum (z. B. 31.02.) bzw. Monat ohne Jahr eingeben.
3. Während einer laufenden Ablage (großes Dokument) im selben Fenster eine zweite Ablage bzw. einen Export starten.
4. Export → **Nach DATEV ablegen (gleicher Mandant)** mit Aufteilung in mehrere Dateien; eine Datei vorher in DATEV sperren/entfernen, sodass ein Teil scheitert.
**Erwartet:**
- Schritt 1: Meldung „Dokument ist bereits mit DATEV verknüpft.“; nichts wird abgelegt.
- Schritt 2: „Bitte ein gültiges Belegdatum wählen.“; „Ablegen“ bleibt gesperrt bzw. wird abgelehnt.
- Schritt 3: „DATEV-Ablage läuft bereits.“; der Export ist während der Ablage gesperrt.
- Schritt 4: „Nur X von Y Teil(en) nach DATEV abgelegt — die bereits abgelegten bleiben in DATEV.“ plus „Nicht abgelegt: <Namen>“.
- Wechselt man während der Ablage das Dokument im Fenster, meldet die App „…Verknüpfung nicht übernommen.“ und das neue Dokument bleibt unverknüpft.
- Ein Lesezeichen-Export ohne Seiten (leere Teile) erzeugt keinen Fehler/Absturz (D4 des R7-Audits).
```

## D11 | CONFIRMED M — Ergänzungen aus R7/R8 (Kernverhalten)
(a) MT-06 (02_tree_operations.md, „N Seiten pro Knoten…“), nach „mit `2` ergibt zwei Einträge…“ anfügen (Code-Fix R8-H15 ist drin):
   `- *Nicht offensichtlich:* Ist die eingegebene Seitenzahl **gleich oder größer** als die Seitenzahl des Dokuments (z. B. `10` bei 3 Seiten), bricht **N Seiten pro Knoten…** mit der Meldung „Die Teilgröße ist nicht kleiner als die Seitenzahl des Dokuments – es würde nur ein Teil entstehen.“ ab; es wird nichts geändert. (Die Variante **→ neuer Ordner** legt in diesem Fall einen Ordner mit einem Teil an.)`
(b) MT-56 (F2-Umbenennen, 08_status_dots_help.md) anfügen: `- Ein Name nur aus Leerzeichen wird abgelehnt: „Der Name darf nicht leer sein.“; der alte Name bleibt.`
(c) MT-41 (Tags, 05_react_ui.md) anfügen: `- Tags werden normalisiert: „  Spende “ wird zu „Spende“, „a  b“ und „a b“ sind dasselbe Tag, eine zweite Schreibweise desselben Unicode-Zeichens (z. B. ä einmal zusammengesetzt, einmal als a + ¨) erzeugt kein Duplikat.`
(d) MT-47 / MT-12-Bereich (06_status_cache_compression.md bzw. 03) anfügen: `- Zwei bereits komprimierte (gespeicherte, „bereits komprimiert (keine Quelle)“) Dokumente zusammenführen: das Ergebnis bleibt komprimiert, ist nicht erneut komprimierbar und zeigt keinen roten Ring. Wird ein bereits komprimiertes mit einem unkomprimierten Dokument zusammengeführt, lässt sich das Ergebnis nicht komprimieren.`
(e) D-Hinweis: R7-M1 (Seitenzahl-Guard bei Compress) nur automatisiert (tests/test_audit_r7_semantics.py); keine MT, da nur mit Alt-Dateien herstellbar.

## D12 | CONFIRMED L — Status-Formen, Tastatur, Dateisperre, Drag
(a) MT-53/54/55 (08_status_dots_help.md): „gelber/grüner/roter Punkt“ -> „Punkt/Symbol in Gelb/Grün/Rot (jeder Status hat zusätzlich eine eigene Form: rot = Quadrat, gelb = Dreieck, grün = Kreis, schwarz = Raute)“; MT-55 „roter Punkt vorn“ -> „roter Ring vorn“. Statusänderungen werden von Screenreadern angesagt (Live-Region) – nur Hinweis, nicht prüfbar ohne Screenreader.
(b) MT-04/MT-05 (Tastatur) neuer Absatz: `- Tab erreicht den Baum als **einen** Stopp (die Pfeiltasten bewegen sich darin); nach dem Schließen eines Dialogs kehrt der Fokus zur auslösenden Schaltfläche zurück; Tastenkürzel (Entf, Strg+S …) wirken nicht, solange ein Dialog offen ist.`
(c) MT-59 (Dateisperre) anfügen: `- Nach einem unterbrochenen Speichern (Datei hat .bak/.wip daneben) stellt das nächste Öffnen den alten Stand wieder her, behält .bak bis zum Erfolg und „Speichern unter“ an einen neuen Pfad ignoriert alte .bak/.wip.`
(d) MT-09/MT-48 anfügen: `- Ein Ziehen eines Knotens auf sich selbst oder einen seiner Nachfahren bewirkt nichts. Ziehen einer Gruppe/Mehrfachauswahl legt die Knoten in der **Reihenfolge des Dokuments** ab. Ein Datei-Drop auf die Wurzel importiert genau einmal. In der Tag-/Gruppenansicht funktioniert die Pfeilnavigation.`
