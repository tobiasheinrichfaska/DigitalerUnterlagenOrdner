# Terminologie-Vereinheitlichung (2026-11-28) — Nachzug für den geparkten Testkit-Patch

Festlegung: Eintrag im Baum = **Eintrag** (nie Knoten/Element), einzelnes PDF-Blatt = **Beleg**,
ganze `.belegtool`-Datei = **Dokument**, **Komprimierung** (nie Kompression), **Aufteilen**
(nie Splitten/Teilen für die Aktion). `manual_tests/*.md` und `scripts/testkit/samples.py`
wurden bewusst NICHT angefasst (Kit geparkt, `test_kit_on_disk_matches_the_sources` muss grün
bleiben). Beim Einspielen von `OFFEN_manual_tests_2026-11-27.patch` zusätzlich diese Labels
anpassen (alt → neu, so wie sie in der Oberfläche stehen):

| Alt | Neu | Fundstellen (Auswahl) |
|---|---|---|
| Splitten (Kontextmenü) | Aufteilen | 02 (Z. 3, 22), 05 (55, 61, 283), 06 (3, 103, 110, 117), 08 (72, 81), 09 (23), README (125), `scripts/testkit/samples.py` (474/475) |
| N Seiten pro Knoten… / Seiten pro Knoten: | N Seiten pro Eintrag… / Seiten pro Eintrag: | 02 (16) |
| Kompression läuft … | Komprimierung läuft … | 03 (43), 04 (161), 05 (77), 06 (133) |
| Kompressions-DPI (Tooltip) | Komprimierungs-DPI | — |
| Kompressionsmethode (Auswahlfeld) | Komprimierungsmethode | — |
| Knoten auswählen für die Vorschau | Eintrag auswählen für die Vorschau | — |
| {n} Elemente (Drag-Vorschau bei Mehrfachauswahl) | {n} Einträge | — |
| Dialog: „…nicht ausgewählte Elemente…“ / „…die ausgewählten Elemente…“ | „…Einträge…“ | Export-Rückfragen |
| `{n} Dokument(e) haben berechnete Komprimierungs-Alternativen.` (Speichern-Dialog) | `{n} Beleg(e) haben …` | — |
| Fehlermeldungen: „Knoten hat keine Daten zum Teilen/Komprimieren/Drehen.“, „Knoten ist als nicht komprimierbar markiert.“, „Ein Knoten kann nicht in sich selbst …“, „Zum Zusammenführen sind mindestens zwei Knoten nötig.“, „Die zusammenzuführenden Knoten müssen …“, „Dieser Knoten ist bereits im PDF-Tool geöffnet.“ / „… wird gerade im PDF-Tool bearbeitet …“, „Knoten hat keine PDF-Daten.“ | gleiche Sätze mit **Eintrag**/**Einträge**; „Teilen“ → „Aufteilen“; „ein darin liegendes Element“ → „ein darin liegender Eintrag“ | Hilfetexte/Tester-Erwartungen |
| `Kompression fehlgeschlagen.` | `Komprimierung fehlgeschlagen.` | — |
| Hilfe (DE): Knoten → Eintrag; „komprimierten Knotens“ → „komprimierten Belegs“; „splitten“ → „aufteilen“; „alle enthaltenen Dokumente“ → „Belege“ | — | 08 (Hilfe-Fälle) |

Neu in der Oberfläche (für die Kit-Texte): PDF-Tool hat jetzt Zoom (−/＋/„Seitenbreite“, Strg+Mausrad,
Strg + +/−/0) und Seitennavigation (▲/▼, Seitenfeld, Bild↑/Bild↓) — 09 (PDF-Tool) ergänzen. Das PDF-Tool und die
nativen Dialoge folgen der im Organizer gewählten Sprache (de/en; übrige Sprachen zeigen Deutsch bis zur Übersetzungsrunde).
