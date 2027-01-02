# 04 — Export, Speichern und Öffnen

PDF-Export (**⬇ Export PDF**), Speichern und erneutes Öffnen im Format `.belegtool` (**💾 Speichern**, **📂 Öffnen**).

---

## MT-14: Export als PDF mit Inhaltsverzeichnis

**Beispieldateien:** `Beispielmappe_mit_Tags.belegtool`

**Voraussetzungen:** BelegTool ist gestartet; `Beispielmappe_mit_Tags.belegtool` ist geöffnet.

**Schritte:**
1. Auf **⬇ Export PDF** klicken (oder **Strg+E**).
2. Im Dialog „PDF exportieren“ **Inhaltsverzeichnis**, **Stichwortverzeichnis (nach Tags)** und **PDF-Lesezeichen (Seitenleiste)** angehakt lassen und auf **Exportieren** klicken.
3. Einen Speicherort wählen – der vorgeschlagene Dateiname ist der **Dokumentname + .pdf** – und speichern.
4. Das exportierte PDF in einem PDF-Betrachter öffnen.
5. Zurück in BelegTool: einige Einträge mit Strg+Klick markieren → Rechtsklick auf einen davon → **Auswahl als PDF exportieren (N)**. (Bei einem einzelnen Eintrag heißt der Menüpunkt **Als PDF exportieren**.)

**Erwartet:**
- Das PDF enthält die Seiten **aller** Dokumente der Mappe (18 Seiten Inhalt).
- Davor stehen ein gedrucktes **Inhaltsverzeichnis** und ein **Stichwortverzeichnis**; die Einträge sind **anklickbar** und springen zur richtigen Seite. Die Seitenleiste des Betrachters zeigt passende **Lesezeichen**.
- In BelegTool erscheint eine grüne Meldung **„✓ PDF exportiert (N Einträge)“**.
- Schritt 5: Das PDF enthält nur die markierten Einträge. Solange etwas markiert ist, zeigt **⬇** die Anzahl als kleine Zahl am Symbol.

**Schritte (Aufteilen in mehrere Dateien – ab Version 3.10.0):**
6. Die Markierung mit **Strg+Klick** wieder aufheben, bis an **⬇** keine Zahl mehr steht. Dann erneut exportieren. Im Dialog **In mehrere Dateien aufteilen** anhaken, bei **max. Seiten pro Datei** `6` eintragen, bei **Trennen bei:** eine Stufe wählen und exportieren. Mit jeder der drei Stufen wiederholen:
   - **oberste Ordner** – ein Ordner der obersten Ebene bleibt zusammen, auch wenn er die Grenze überschreitet;
   - **jeder Ordnergrenze** – ein großer Ordner wird auf mehrere Dateien verteilt, jedes Dokument bleibt aber ganz;
   - **mitten im Dokument** – auch ein einzelnes Dokument darf an der Seitengrenze geteilt werden.

**Erwartet (Aufteilen):**
- Neben dem gewählten Namen entstehen mehrere Dateien (`…_Teil_1.pdf`, `…_Teil_2.pdf`, …); die Meldung lautet **„… — N Dateien“**. Mit der Beispielmappe und 6 Seiten sind es 3 Dateien (**oberste Ordner**), 4 Dateien (**jeder Ordnergrenze**) bzw. 3 Dateien (**mitten im Dokument**).
- Jede Teildatei ist ein gültiges PDF mit **eigenem Inhaltsverzeichnis**, das auf die anderen Teile **verweist** (graue Einträge).
- *Ab Version 3.11.4:* Jeder graue Verweisblock steht unter der Überschrift **„In anderen Dateien:"** (auch wenn er VOR dem eigenen Abschnitt „In dieser Datei:" steht, z. B. in Teil 2), und die **Seitenzahl eines Verweises stimmt in der Zieldatei** — Stichprobe: einen grauen Eintrag aus Teil 1 in der genannten Zieldatei auf der genannten Seite nachschlagen. In älteren Versionen fehlte die Überschrift vor führenden Verweisen und die Seitenzahl konnte um 1 daneben liegen, wenn die Teile verschieden lange Verzeichnisse hatten.
- *Nicht offensichtlich:* Bei **mitten im Dokument** trägt ein geteiltes Dokument den **Seitenbereich** im Namen – hier `Sammelrechnung_Wartung.pdf (S. 1–3)` in der ersten und `Sammelrechnung_Wartung.pdf (S. 4–4)` in der zweiten Datei.
- *Nicht offensichtlich:* Beim Aufteilen sind Stichwortverzeichnis und Lesezeichen im Dialog ausgegraut – die Teildateien bekommen immer ihr eigenes Inhaltsverzeichnis.

---

## MT-15: Speichern und wieder öffnen (.belegtool)

**Beispieldateien:** `Beispielmappe_mit_Status.belegtool`, `Farbscan_Rechnung_3_Seiten.pdf`

**Voraussetzungen:** BelegTool ist gestartet; `Beispielmappe_mit_Status.belegtool` ist geöffnet. Zur Vorbereitung:
- `Farbscan_Rechnung_3_Seiten.pdf` importieren, ein Verfahren wählen und mit **❓ Lesbarkeit geprüft** übernehmen;
- einen Ordner über den Pfeil **▾** zuklappen;
- einen Eintrag umbenennen.

**Schritte:**
1. Auf **💾 Speichern** klicken (oder **Strg+S**).
2. Auf den kleinen Pfeil **▾** rechts neben **💾** klicken → **Speichern unter…** wählen und einen neuen Speicherort angeben.
3. Das Fenster schließen.
4. BelegTool starten und die eben gespeicherte Datei mit **📂 Öffnen** laden.

**Erwartet:**
- Der Baum kommt **genau so** zurück: dieselben Ordner, Namen, Reihenfolge, Status-Punkte, **zugeklappte** Ordner, Tags und derselbe Komprimierungsstand.
- Die Vorschau zeigt die Seiten wieder (ein gestreifter Platzhalter kann kurz aufblitzen).
- *Nicht offensichtlich:* **💾** speichert eine bereits gespeicherte Datei **an Ort und Stelle** ohne Rückfrage; das **„•“** verschwindet und es erscheint **„✓ Gespeichert“**. Ein Dokument ohne Speicherort fragt beim ersten Speichern nach dem Ziel.
- *Ab Version 3.10.0:* Speichern ist eine **geteilte Schaltfläche** – der Hauptteil speichert, der Pfeil **▾** öffnet das Menü mit **Speichern unter…** (fragt immer nach einem neuen Ziel). Das Menü schließt mit **Esc**, bei einem Klick daneben oder nach der Auswahl. In älteren Versionen stehen dafür zwei getrennte Schaltflächen in der Symbolleiste.
- *Ab Version 3.11.4:* Wird nach dem Speichern alles per **↶ Rückgängig** zurückgenommen, verschwindet das **„•"** wieder – das Schließen fragt dann nicht mehr nach ungespeicherten Änderungen.

---

## MT-15d: Beschädigte .belegtool-Datei öffnen (Original bleibt geschützt)

**Beispieldateien:** `Defekte_Mappe.belegtool` (absichtlich beschädigt mitgeliefert: die eingebettete Struktur behauptet mehr Seiten, als die Datei enthält)

**Voraussetzungen:** BelegTool ist gestartet.

**Schritte:**
1. `Defekte_Mappe.belegtool` mit **📂 Öffnen** laden.
2. Die Warnmeldung lesen.
3. **💾 Speichern** (oder **Strg+S**) drücken.

**Erwartet:**
- Die Datei öffnet (hier: ein Beleg gekürzt, der zweite übersprungen), aber **mit sichtbarer Warnung**: „Datei beschädigt geladen: … — Speichern legt eine neue Datei an."
- *Besonders wichtig:* **💾 Speichern überschreibt die beschädigte Datei NICHT** — es öffnet den **Speichern-unter-Dialog** (die App hat den Pfad absichtlich nicht übernommen). Der vorgeschlagene Dateiname endet auf **„(wiederhergestellt)"**, damit nicht versehentlich per Enter + „Ersetzen" doch das Original überschrieben wird. Das Original bleibt unverändert auf der Platte.
- In Versionen vor 3.11.4 öffnete eine beschädigte Datei **still** als leeres oder flaches Dokument und Strg+S überschrieb das Original kommentarlos — genau dieses Verhalten darf nicht mehr auftreten.
- Der Import einer beschädigten `.belegtool` über **📥 Importieren** wird mit Begründung **abgelehnt** (statt ein beschädigtes Fragment einzubetten).
- *Nicht offensichtlich:* Ist in einer Mappe nur eine einzelne Seite beschädigt, fehlt nur diese Seite; die Meldung nennt den Eintrag, und alle anderen Einträge behalten ihre eigenen Seiten. Fehlen Seiten, deren Platz nicht mehr feststellbar ist (wie in dieser Beispieldatei), steht zusätzlich „Seiten fehlen, die Zuordnung ist unsicher – bitte jeden Eintrag prüfen“ in der Meldung.
- *Hinweis:* Auch extern veränderte Dateien werden erkannt — z. B. meldet eine von einem Fremdwerkzeug um Seiten ergänzte Datei „… Seiten mehr als die Struktur beschreibt", und ein von einem Fremdwerkzeug „optimiertes"/neu geschriebenes BelegTool-Dokument behält seine Ordnerstruktur.

---

## MT-15b: Datei per Doppelklick öffnen (Dateizuordnung)

**Beispieldateien:** `Beispielmappe.belegtool`

**Voraussetzungen:** BelegTool ist **aus dem Microsoft Store** installiert und im Moment **nicht** gestartet. (Die ZIP-Version registriert keine Dateizuordnung – dort ist dieser Test nicht durchführbar.)

**Schritte:**
1. Im Windows-Explorer das Symbol und den Dateityp von `Beispielmappe.belegtool` ansehen.
2. Die Datei **doppelklicken**.
3. BelegTool schließen. Rechtsklick auf die Datei → **Öffnen mit**.

**Erwartet:**
- Schritt 1: Der Explorer zeigt als Typ **„BelegTool-Dokument“** und das BelegTool-Symbol.
- Schritt 2: BelegTool startet und zeigt die Beispielmappe direkt an – ohne den Umweg über **📂 Öffnen**.
- Schritt 3: **BelegTool** wird in der Liste „Öffnen mit“ angeboten.
- *Nicht offensichtlich:* Sind mehrere BelegTool-Varianten installiert (z. B. Store und eine ältere Testversion), kann Windows beim ersten Doppelklick fragen, welche App die Datei öffnen soll.

---

## MT-15c: Ein einzelnes PDF mit „Öffnen“ laden

**Beispieldateien:** `Rechnung_5_Seiten.pdf`, `Teil_A_1_Seite.pdf`

**Voraussetzungen:** BelegTool ist gestartet (leeres Dokument, keine ungespeicherten Änderungen).

**Schritte:**
1. Auf **📂 Öffnen** klicken. Im Dateidialog den Dateityp auf **„PDF (*.pdf)“** stellen und `Rechnung_5_Seiten.pdf` wählen.
2. Den Eintrag im Baum anklicken.
3. Auf **💾 Speichern** klicken und als `.belegtool` an einem neuen Ort speichern.
4. Auf **📂 Öffnen** klicken und `Teil_A_1_Seite.pdf` wählen.

**Erwartet:**
- Schritt 1: Das PDF wird als **neues Dokument** geöffnet. Der Dokumenttitel ist der Dateiname („Rechnung_5_Seiten“); im Baum steht ein Eintrag mit 5 Seiten. Das **„•“** (ungespeichert) steht sofort da, und unten in der Statuszeile erscheint der Hinweis „✓ Mehrseitiges PDF als neues, noch nicht gespeichertes Dokument geöffnet …“.
- Schritt 3: **💾 Speichern** fragt nach einem Namen (vorgeschlagen: `Rechnung_5_Seiten.belegtool`). Es entsteht eine `.belegtool`-Datei; die ursprüngliche PDF-Datei bleibt unverändert, das „•“ verschwindet.
- Schritt 4: Das einseitige PDF öffnet ohne „•“ und ohne Hinweis.
- *Nicht offensichtlich:* Wird das mehrseitige PDF ohne Änderung wieder geschlossen (Fenster-X oder **📂 Öffnen** einer anderen Datei), fragt BelegTool trotzdem nach dem Verwerfen – das neue Dokument ist ja noch nirgends gespeichert.
- *Unterschied zu Importieren:* **📂 Öffnen** ersetzt das angezeigte Dokument, **📥 Importieren** fügt die Datei dem geöffneten Dokument hinzu.

**Hinweis:** Das Öffnen mehrseitiger PDFs als neues Dokument ist erst in Versionen **nach 3.11.4** enthalten. Ein **einseitiges** PDF ersetzt **💾 Speichern** erst nach einer Rückfrage, siehe MT-15e.

---

## MT-15e: Speichern bei einem PDF – Rückfrage und Sicherungskopie

**Beispieldateien:** `Teil_A_1_Seite.pdf`

**Voraussetzungen:** BelegTool ist gestartet. Eine **Kopie** von `Teil_A_1_Seite.pdf` liegt in einem eigenen Ordner; dort gibt es noch keine Datei mit der Endung `.bak`.

**Schritte:**
1. Die PDF-Datei mit **📂 Öffnen** laden.
2. Den Eintrag anklicken und mit **↻** drehen.
3. Auf **💾 Speichern** klicken. In der Rückfrage auf **Abbrechen** klicken und den Ordner im Explorer ansehen.
4. Erneut auf **💾 Speichern** klicken und diesmal **Überschreiben** wählen. Den Ordner ansehen.
5. Noch einmal drehen und **💾 Speichern**.
6. BelegTool schließen, neu starten, dieselbe PDF-Datei öffnen, drehen und **💾 Speichern**.
7. BelegTool schließen. Die PDF-Datei im Ordner (nicht die `.bak`) durch eine **neue Kopie** der Beispieldatei mit demselben Namen ersetzen. BelegTool starten, die Datei öffnen, drehen, **💾 Speichern** und **Überschreiben** wählen.

**Erwartet:**
- Schritt 3: Die Rückfrage „Originaldatei überschreiben?“ nennt die Datei und die Sicherungskopie. Nach **Abbrechen** sind Datei (Änderungsdatum) und Ordner unverändert, das „•“ bleibt.
- Schritt 4: Im Ordner liegt zusätzlich `Teil_A_1_Seite.pdf.original.bak` mit dem **alten** Stand; die PDF-Datei ist neu geschrieben.
- Schritt 5: Gespeichert **ohne** erneute Rückfrage; es entsteht keine weitere Sicherung.
- Schritt 6: Gespeichert **ohne** Rückfrage, keine weitere Sicherung: Seit Schritt 4 ist die Datei eine BelegTool-Datei.
- Schritt 7: Die Rückfrage kommt wieder. Die neue Sicherung heißt `…original-2.bak`; die erste bleibt unverändert.
- *Nicht offensichtlich:* Ein **mehrseitiges** PDF kommt gar nicht so weit: **💾 Speichern** fragt dort nach einem Namen (MT-15c); wählt man darin das Original, erscheint dieselbe Rückfrage.
- *Nicht offensichtlich:* Um die Sicherung anzusehen, eine Kopie davon anlegen und die Endung `.bak` entfernen.
- *Nicht offensichtlich:* Dieselbe Rückfrage kommt im PDF-Tool-Fenster (Öffnen mit, MT-15f). Lässt sich die Sicherungskopie nicht anlegen (z. B. Ordner ohne Schreibrecht für neue Dateien), erscheint eine Meldung und das Original bleibt unverändert.

**Hinweis:** Erst in Versionen **nach 3.11.4** enthalten. **Speichern unter…** in der Rückfrage lässt das Original unberührt. `.belegtool`-Dateien und aus DATEV ausgecheckte Dateien werden wie bisher ohne Rückfrage gespeichert.

---

## MT-15g: Export auf das geöffnete PDF – Rückfrage und Sicherungskopie

**Beispieldateien:** `Rechnung_5_Seiten.pdf`

**Voraussetzungen:** BelegTool ist gestartet. Eine **Kopie** von `Rechnung_5_Seiten.pdf` liegt in einem eigenen Ordner; dort gibt es noch keine Datei mit der Endung `.bak`.

**Schritte:**
1. Die PDF-Datei mit **📂 Öffnen** laden.
2. Auf **⬇ Export PDF** klicken, im Dialog **Exportieren** wählen. Im Speicherdialog den vorgeschlagenen Namen (= die geöffnete Datei) im selben Ordner bestätigen und das Ersetzen mit **Ja** bestätigen.
3. In der Rückfrage „Originaldatei überschreiben?“ auf **Abbrechen** klicken und den Ordner im Explorer ansehen.
4. Den Export wiederholen und diesmal mit **OK** bestätigen.

**Erwartet:**
- Schritt 2: Nach dem Windows-Speicherdialog kommt eine **zweite** Rückfrage von BelegTool; sie nennt die Datei und die Sicherungskopie.
- Schritt 3: Datei (Änderungsdatum) und Ordner sind unverändert.
- Schritt 4: `Rechnung_5_Seiten.pdf.original.bak` enthält den alten Stand, die PDF-Datei ist der Export.
- *Nicht offensichtlich:* Die **beschädigte** Originaldatei einer reparierten Kopie (MT-05c) lässt sich auch per Export nicht überschreiben – es erscheint eine rote Meldung.
- *Nicht offensichtlich:* Auch ein BelegTool-Dokument, das **als `.pdf` gespeichert und gerade geöffnet** ist, ist kein Ziel für den Export (ein Export ist ein flaches PDF ohne Ordner und Namen): Es erscheint eine rote Meldung, die Datei bleibt unverändert. Bei einem Dokument `….belegtool` hängt BelegTool an denselben Namen `.pdf` an; das Dokument bleibt auch dann unberührt.

**Hinweis:** Erst in Versionen **nach 3.11.4** enthalten.

---

## MT-15f: Ein PDF per „Öffnen mit“ an BelegTool übergeben

**Beispieldateien:** `Teil_A_1_Seite.pdf`, `Rechnung_5_Seiten.pdf`

**Voraussetzungen:** Eine Version **nach 3.11.4** ist aus dem Microsoft Store oder maschinenweit (`install-machinewide.ps1`) installiert. Vorher notieren, welches Programm sich bei einem **Doppelklick** auf ein PDF öffnet.

**Schritte:**
1. Rechtsklick auf `Teil_A_1_Seite.pdf` → **Öffnen mit** → **BelegTool** (ggf. über **Andere App auswählen**; **nicht** „Immer“ wählen).
2. Das Fenster schließen und die Datei **doppelklicken**.
3. Rechtsklick auf `Rechnung_5_Seiten.pdf` → **Öffnen mit** → **BelegTool**.
4. BelegTool deinstallieren und erneut **Öffnen mit** ansehen.

**Erwartet:**
- Schritt 1: BelegTool wird angeboten und zeigt das einseitige PDF im PDF-Tool-Fenster. Läuft BelegTool schon, entsteht ein zweiter Programmstart – das ist so gewollt.
- Schritt 2: Es öffnet sich **dasselbe Programm wie vorher** – BelegTool macht sich nicht zum Standardprogramm.
- Schritt 3: Das mehrseitige PDF erscheint im **Hauptfenster mit dem Baum** (ein Eintrag mit 5 Seiten, „•“ und Hinweis wie in MT-15c), nicht im PDF-Tool.
- Schritt 4: BelegTool wird für PDF nicht mehr angeboten.

---

## MT-17: Übernommene Komprimierung verwirft die Quelle (nicht umkehrbar)

Sobald ein Dokument komprimiert übernommen („Lesbarkeit geprüft“) und gespeichert ist, enthält die Datei nur noch das komprimierte Ergebnis. Das unkomprimierte Original wird verworfen.

**Beispieldateien:** `Farbscan_Rechnung_3_Seiten.pdf`

**Voraussetzungen:** BelegTool ist gestartet; die Datei ist importiert.

**Schritte:**
1. Den Eintrag anklicken, ein Verfahren wählen (z. B. **JPEG (Farbe)** oder **JPEG (Graustufen)**) und auf **❓ Lesbarkeit geprüft** klicken.
2. Mit **💾 Speichern** als `.belegtool` speichern.
3. Das Fenster schließen, BelegTool starten und die gespeicherte Datei mit **📂 Öffnen** laden.
4. Denselben Eintrag anklicken und die Auswahlliste der Verfahren ansehen.

**Erwartet:**
- Die gespeicherte Datei ist deutlich **kleiner** als die importierte PDF-Datei (im Explorer vergleichen). Nach dem Öffnen wird das Dokument weiterhin korrekt angezeigt.
- *Wichtig:* Die Auswahlliste zeigt **„bereits komprimiert (keine Quelle)“** und ist **gesperrt**. Erneutes Komprimieren und Zurücksetzen sind nicht mehr möglich, weil das Original beim Speichern absichtlich verworfen wurde. Das ist gewollt und **nicht umkehrbar**.
- Ein Dokument, das vor dem Speichern **nicht** übernommen wurde, behält seine Quelle und bleibt nach dem Öffnen voll komprimierbar.

---

## MT-19: Speichern-Dialog – Komprimierungs-Alternativen mitspeichern oder nicht

Die Rückfrage erscheint nur, wenn es **berechnete, aber noch nicht übernommene** Komprimierungs-Alternativen gibt.

**Beispieldateien:** `Farbscan_Rechnung_3_Seiten.pdf`

**Voraussetzungen:** BelegTool ist gestartet; die Datei ist importiert. **Nicht** auf „Lesbarkeit geprüft“ klicken.

**Schritte:**
1. Den Eintrag anklicken und warten, bis in der Auswahlliste die Verfahren mit Größen stehen.
2. Auf **💾 Speichern** (Strg+S) klicken und den erscheinenden Dialog lesen.
3. Auf **Wie geplant speichern** klicken und dann einen Speicherort wählen. Die Dateigröße im Explorer notieren.
4. Über **▾ → Speichern unter…** in eine zweite Datei speichern, diesmal mit **Original speichern**. Größen vergleichen.

**Erwartet:**
- Es erscheint der Dialog **„Komprimierungs-Alternativen speichern?“** mit drei Schaltflächen: **Wie geplant speichern**, **Original speichern**, **Abbrechen**.
- **Wie geplant speichern** → größere Datei; nach dem Öffnen stehen die Verfahren sofort bereit (kein „Komprimierung läuft …“).
- **Original speichern** → kleinere Datei; nach dem Öffnen werden die Verfahren bei Bedarf neu berechnet.
- **Abbrechen** → es wird nichts gespeichert; das **„•“** bleibt stehen.
- *Nicht offensichtlich:* Der Dialog erscheint **nur**, wenn Alternativen vorhanden sind. Wurde nichts berechnet oder ist jedes Dokument bereits übernommen, speichert BelegTool ohne Rückfrage.
