# Vorschläge für manual_tests (Audit R5, 2026-11-29)

**Warum hier und nicht in `manual_tests/*.md`:** Das generierte Testkit (`manual_tests/testpakete/` + `testpakete.manifest.json`) lässt sich nur auf Windows mit Edge neu bauen. Eine Änderung der Quell-Markdowns ohne Neubau würde `test_kit_on_disk_matches_the_sources` in der Windows-CI rot färben. Die Korrekturen D1–D7 (Befund-IDs aus `r5_docs_release_verdict.md`) liegen deshalb hier als fertiger Patch-Text (je Fall: Datei, Stelle, alter Text, neuer Text).

**Einarbeiten (auf Windows mit Edge):**
1. Die Edits unten in `manual_tests/*.md` übernehmen; die 6 neuen Beispieldateien (D7) in `scripts/testkit/samples.py` anlegen und in MT-02b nennen (`test_unused_samples` verlangt, dass jedes Sample von mindestens einem Fall genannt wird); optional Sample `Beispielmappe_Struktur.pdf` für MT-50b.
2. `python scripts/build_testkit.py` ausführen (neu: `manual_tests/testpakete/`, `testpakete.manifest.json`, `00_Start_hier.pdf`; PDFs/Beispieldateien per Git LFS), danach `pytest tests/test_testkit.py`.
3. Version und Fallzahl nachziehen: bei den vier neuen Fällen (03b, 11b, 02b, 50b) steigt die Zahl von 85 auf **89** — `CLAUDE.md` Zeile 677 (`85 test cases.` → `89 test cases.`) und `docs/test-automation-plan.md` Zeile 75 (`## Klassifikation aller 85 Fälle` → `89`, plus vier Tabellenzeilen für die neuen Fälle inkl. Klassifikation; auch Zeile 3 „85 manuellen Windows-Tests“). Wird nur ein Teil übernommen: 85 + n.
4. Hinweis D2b: MT-DATEV-03b erst um die „Kennzeichen verschwindet sofort“-Zeile ergänzen, wenn der Code-Fix (`datev_unlinked`) da ist. D8 (nur Meldungstexte) bleibt ohne Edit.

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
- Schritt 3, Kopie: **kein** Kennzeichen „Mit DATEV verknüpft“, **keine** Schaltfläche **Nach DATEV zurückschreiben**; stattdessen **Nach DATEV ablegen** (DATEV-Modus an, Verbindung vorhanden).
- Schritt 3, Original: das Kennzeichen ist **weiter vorhanden** (Speichern unter berührt die Originaldatei nicht).
- *Nicht offensichtlich:* Speichern unter **kopiert die DATEV-Herkunft nie** in die neue Datei – eine Kopie kann so nicht versehentlich ein DATEV-Dokument überschreiben.
```
(Zeile „Kennzeichen verschwindet sofort nach Schritt 2“ NICHT aufnehmen, solange D2b offen ist — siehe unten. Rueckgaengig-Zusage aus dem Bericht („Undo/Redo darf die Verknuepfung nie aendern“) nur durch Commit-Message belegt, nicht im Code nachgelesen -> weggelassen.)

### D2b (NEU, L) | CONFIRMED durch Lesen
Nach „Speichern unter“ aktualisiert die UI die DATEV-Anzeige nicht: `onSaved` (App.jsx:576) setzt nur `dirty`/`notice`; die Save-Antwort ist `{ok, session, path}` (core/api.py:936, kein `tree`), das Kennzeichen/Button kommen aus `state.tree.datev` (App.jsx:494) -> „🔗 Mit DATEV verknüpft“ und „Nach DATEV zurückschreiben“ bleiben bis zur naechsten Mutation/Neuoeffnung sichtbar, obwohl die Session unverknuepft ist. Klick auf den Button: host `save_to_datev` fragt noch „In DATEV aktualisieren?“, dann `datev_save_back` -> „Dieses Dokument ist nicht (gültig) mit DATEV verknüpft.“ (core/api.py:1829) – es wird nichts geschrieben (sicher), aber irrefuehrend.
Fix-Skizze: core/api.py `save()` Rueckgabe um `"datev_unlinked": breaks_link` erweitern; App.jsx `onSaved`: `if (resp?.ok) { ...; if (resp.datev_unlinked) { patchProvenance(null); setDatevOpen(null) } }` (`patchProvenance` existiert, App.jsx:496). Test: App.datev.test.jsx (Proxy-Bridge: `saveFileAs` -> `{ok:true,datev_unlinked:true}` -> Badge verschwindet) + tests/test_datev_coreapi.py (Antwort enthaelt `datev_unlinked` True nur bei Pfadwechsel mit Provenienz). Nach dem Fix in MT-DATEV-03b Erwartet ergaenzen: `- Schritt 2: Das Kennzeichen und **Nach DATEV zurückschreiben** verschwinden **sofort**.`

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
   - `Bild_Zu_Gross_Pixel.png`: `Image.new("1", (11000, 10000))` als PNG (≈110 MP > `MAX_IMAGE_PIXELS_IMPORT` 100 MP, Datei nur wenige KB).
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

