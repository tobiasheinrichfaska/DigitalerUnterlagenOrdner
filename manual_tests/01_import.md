# 01 — Import

Dateien in den Dokumentbaum holen – mit **📥 Importieren** oder durch Ziehen aus dem Windows-Explorer – und die Sicherheitsprüfung beim Import.

---

## MT-01: Einzelnes PDF importieren

**Beispieldateien:** `Rechnung_5_Seiten.pdf`

**Voraussetzungen:** BelegTool ist gestartet – mit dem leeren „Dokument 1“ oder mit einem bereits geöffneten Dokument.

**Schritte:**
1. In der Symbolleiste auf **📥 Importieren** klicken.
2. Im Dateidialog `Rechnung_5_Seiten.pdf` auswählen und bestätigen. (Der Dialog erlaubt auch eine Mehrfachauswahl.)
3. Als Alternative dieselbe Datei aus dem Explorer **auf das Fenster ziehen** und loslassen:
   - auf den Hintergrund → sie landet im markierten Ordner, sonst auf der obersten Ebene;
   - auf eine Ordnerzeile → sie landet in diesem Ordner;
   - zwischen zwei Zeilen → sie landet genau an dieser Stelle.

**Erwartet:**
- Im **Baum** (links) erscheint ein neuer Eintrag, benannt nach der Datei (`Rechnung_5_Seiten`).
- Ein Klick darauf zeigt die fünf Seiten in der **Vorschau** (rechts).
- *Nicht offensichtlich:* Für einen Moment kann ein hell **gestreifter Platzhalter** in Seitengröße zu sehen sein, bevor die echte Seite erscheint. Die Vorschau füllt sich nach und nach.
- Das Dokument hat jetzt ungespeicherte Änderungen: Neben **💾** und hinter dem Dokumenttitel steht ein **„•“**.
- Jeder Import ist **ein** Rückgängig-Schritt: **↶ Rückgängig** entfernt ihn wieder.
- *Nicht offensichtlich:* Der Vorschau-Cache füllt sich von selbst (unten in der Statusleiste: „Cache füllt“), auch ohne dass Sie den Eintrag anklicken.

---

## MT-01b: BelegTool-Dokument in ein geöffnetes Dokument importieren

Ein `.belegtool` lässt sich nicht nur öffnen, sondern auch in ein anderes Dokument **hinein**holen.

**Beispieldateien:** `Beispielmappe.belegtool`, `Zweite_Mappe.belegtool`

**Voraussetzungen:** BelegTool ist gestartet; `Beispielmappe.belegtool` ist mit **📂 Öffnen** geöffnet.

**Schritte:**
1. Den Ordner **02 Bank** anklicken.
2. **📥 Importieren** → `Zweite_Mappe.belegtool` auswählen.
3. **↶ Rückgängig** klicken.

**Erwartet:**
- Der **Inhalt** der zweiten Mappe erscheint im Ordner **02 Bank**: die Ordner **Beiträge** und **Veranstaltungen** mit ihren Dokumenten.
- *Nicht offensichtlich:* Es entsteht **kein** umschließender Ordner „Zweite_Mappe“ – die obersten Einträge der importierten Mappe werden direkt eingefügt.
- Der Dokumenttitel bleibt „Beispielmappe“; die Datei `Zweite_Mappe.belegtool` selbst wird nicht verändert.
- Schritt 3 nimmt den gesamten Import in **einem** Schritt zurück.

**Hinweis (nach 3.11.4):** Liegt ein `.belegtool` **in einem ZIP-Archiv oder als E-Mail-Anhang**, bleiben Ordner, Namen, Status und Tags ebenfalls erhalten. Ist das nicht möglich (Datei beschädigt oder zu groß), wird es als ein einzelner Beleg übernommen und eine Meldung nennt den Grund.

---

## MT-02: Bild importieren (JPG / PNG / WEBP / HEIC / BMP / TIFF)

**Beispieldateien:** `Foto_Kassenbon.jpg`, `Scan_Quittung.png`, `Grafik_Diagramm.webp`, `Handyfoto_Beleg.heic`, `Scan_Kontoblatt.bmp`, `Scan_Vertrag.tif`

**Voraussetzungen:** BelegTool ist gestartet.

**Schritte:**
1. **📥 Importieren** anklicken und alle sechs Bilddateien auf einmal auswählen.
2. Die sechs neuen Einträge nacheinander anklicken.

**Erwartet:**
- Jedes Bild wird in ein **einseitiges PDF** umgewandelt und erscheint als eigener Eintrag im Baum.
- Die Vorschau zeigt jedes Bild als genau eine Seite.
- Jede Seite ist eine **A4-Seite**: hoch bei hochkant aufgenommenen (und quadratischen) Bildern, quer bei breiten. Das Bild ist ganz sichtbar und nicht verzerrt.
- *Nicht offensichtlich:* Weiße Ränder neben dem Bild sind deshalb richtig. Verlustfreie Bilder (z. B. PNG) bleiben verlustfrei – Schrift darin ist beim Hineinzoomen nicht durch JPEG-Artefakte verwaschen.
- *Nicht offensichtlich:* Die Einträge heißen wie die Bilddatei mit angehängtem `.pdf` (z. B. `Foto_Kassenbon.jpg.pdf`).

**Hinweis:** **Bekannte Einschränkung:** Von einer **mehrseitigen** TIFF-Datei (z. B. Fax oder Stapelscan) wird nur die **erste Seite** übernommen. Bitte nicht als neuen Fehler melden.

---

## MT-03: E-Mail mit Anhängen importieren (.eml / .msg)

**Beispieldateien:** `Mail_mit_Anhaengen.eml`

**Voraussetzungen:** BelegTool ist gestartet. Wer Outlook hat, kann zusätzlich eine eigene `.msg`-Datei testen (eine Mail aus Outlook auf den Desktop ziehen).

**Schritte:**
1. **📥 Importieren** → `Mail_mit_Anhaengen.eml` auswählen.
2. Den neuen Ordner aufklappen und die Einträge darin anklicken.

**Erwartet:**
- Für die E-Mail entsteht ein **Ordner**, benannt nach der Datei. Darin liegen der Mailtext und jeder Anhang als eigener Eintrag:
  - der Mailtext („Belege Januar 2025 …“),
  - `Rechnung_Januar.pdf` (2 Seiten),
  - `Foto_Kassenbon.jpg` (1 Seite).
- *Nicht offensichtlich:* Der vierte Anhang lässt sich nicht umwandeln. Er erscheint trotzdem – als Eintrag mit dem Namen `Messwerte.xyz – nicht importierbar (Nicht unterstützter Dateityp: .xyz)`. Der **Grund in Klammern** ist gewollt: Sie sehen, warum etwas fehlt, statt dass es stillschweigend verschwindet.

**Hinweis:** Das direkte Ziehen einer Mail **aus Outlook** in das Fenster funktioniert nicht (Outlook übergibt keine echte Datei). Speichern Sie die Mail zuerst als `.msg` oder `.eml` und importieren Sie diese Datei.

---

## MT-03b: Text- und HTML-Dateien importieren (.txt / .md / .html)

**Beispieldateien:** `Notiz.txt`, `Liesmich.md`, `Bestellbestaetigung.html`

**Voraussetzungen:** BelegTool ist gestartet.

**Schritte:**
1. **📥 Importieren** → alle drei Dateien auf einmal auswählen.
2. Die drei neuen Einträge nacheinander anklicken.

**Erwartet:**
- Jede Datei wird in ein PDF umgewandelt und erscheint als eigener Eintrag (`Notiz.pdf`, `Liesmich.pdf`, `Bestellbestaetigung.pdf`).
- Die Vorschau zeigt den Text lesbar, **Umlaute** eingeschlossen.
- Bei der HTML-Datei ist die Überschrift „Bestellbestätigung“ als Überschrift gesetzt.
- *Nicht offensichtlich:* Zeichen außerhalb des Windows-Zeichensatzes (z. B. kyrillische Buchstaben, Emoji) erscheinen als **?**. Gehen dabei Buchstaben oder Ziffern verloren, nennt eine Meldung die Datei; bei Emoji allein nicht. Für manche Zeichen gibt es einen lesbaren Ersatz („Ş“ wird zu „S“, in Text und Markdown „→“ zu „->“; in HTML bleibt der Pfeil stehen); Tabulatoren werden zu vier Leerzeichen.
- *Nicht offensichtlich:* Eine Markdown-Datei wird als **reiner Text** übernommen – die Zeichen `#`, `*` und `-` bleiben sichtbar und werden nicht als Formatierung umgesetzt.

**Hinweis (nach 3.11.4):** Manche HTML-Seiten (auch Mailtexte) lassen sich nicht darstellen. Dann wird **nur der Text** ohne Formatierung und Bilder übernommen, und eine Meldung nennt Datei und Grund. Enthält die Seite gar keinen Text, wird sie mit Meldung abgelehnt.

---

## MT-03c: Office-Dateien importieren (Word / Excel / PowerPoint / OpenDocument)

**Beispieldateien:** `Brief.docx`, `Tabelle.xlsx`, `Praesentation.pptx`, `Text.odt`, `Tabelle.ods`, `Folien.odp`

**Voraussetzungen:** BelegTool ist gestartet. Notieren Sie im Testprotokoll, ob **Microsoft Office** (Word, Excel, PowerPoint) auf diesem PC installiert ist – das Ergebnis hängt davon ab.

**Schritte:**
1. **📥 Importieren** → `Brief.docx` auswählen.
2. Die übrigen fünf Dateien auf einmal importieren.
3. Die neuen Einträge nacheinander anklicken.

**Erwartet (mit installiertem Office):**
- Jede Datei wird über das passende Office-Programm in ein **einseitiges PDF** umgewandelt und erscheint als Eintrag.
- In der Vorschau steht jeweils der Kenntext der Datei, z. B. „BelegtoolGoldenWord2026“ beim Word-Dokument (die Kenntexte stehen oben in der Tabelle der Beispieldateien).
- *Nicht offensichtlich:* Der **erste** Office-Import einer Sitzung kann einige Sekunden dauern, weil die Office-Anbindung erst dann geladen wird. Danach bleibt kein unsichtbares Word, Excel oder PowerPoint im Hintergrund offen.

**Erwartet (ohne Office):**
- Es wird nichts importiert. Eine rote Meldung mit **⚠** nennt den Grund je Datei: „…: Office-Programm zum Konvertieren nicht verfügbar (Word/Excel/PowerPoint erforderlich)“.
- PDF-, Bild-, Archiv- und E-Mail-Import funktionieren unabhängig davon weiter.

---

## MT-03d: Office-Datei mit Kennwort wird abgelehnt, ohne dass etwas hängt

**Voraussetzungen:** Microsoft Office ist installiert. Legen Sie sich in Word, Excel und PowerPoint je eine kleine Datei an und speichern Sie sie über **Datei → Informationen** und dann **Dokument schützen** (Word), **Arbeitsmappe schützen** (Excel) bzw. **Präsentation schützen** (PowerPoint) **→ Mit Kennwort verschlüsseln** mit einem Kennwort, einmal im neuen Format (`.docx`/`.xlsx`/`.pptx`) und einmal als „97–2003“ (`.doc`/`.xls`/`.ppt`). Legen Sie zusätzlich eine `.xls` an, die **nur ein Kennwort zum Ändern** hat (Speichern unter → Tools → Allgemeine Optionen), ohne Kennwort zum Öffnen. Öffnen Sie den Task-Manager auf der Registerkarte **Details**.

**Schritte:**
1. **📥 Importieren** → die kennwortgeschützte `.doc` auswählen.
   - Sofort eine rote Meldung mit **⚠**: „… ist kennwortgeschützt – bitte ohne Kennwort speichern und erneut importieren“. Im Task-Manager erscheint kein `WINWORD.EXE`.
2. Dasselbe mit der kennwortgeschützten `.ppt`, `.docx` und `.pptx`.
   - Dieselbe Meldung, ohne dass PowerPoint oder Word startet.
3. Die kennwortgeschützte `.xls` importieren.
   - Nach wenigen Sekunden eine rote Meldung „….xls: Datei ist passwortgeschützt“, **ohne Kennwort-Dialog**. Danach ist kein `EXCEL.EXE` mehr im Task-Manager.
4. Die kennwortgeschützte `.xlsx` importieren.
   - Sofort dieselbe Meldung wie in Schritt 1 („… ist kennwortgeschützt – bitte ohne Kennwort speichern …“); kein Excel startet.
5. Die `.xls` mit **nur** einem Kennwort zum Ändern importieren.
   - Der Import **gelingt**, die Tabelle erscheint als Eintrag.

**Erwartet:** Keine Kennwort-Datei lässt BelegTool hängen, und kein Office-Programm bleibt danach im Task-Manager zurück. *Nicht offensichtlich:* Eine `.xls` (Excel 97–2003) wird nicht vorab geprüft, weil Excel auch Dateien ohne Öffnen-Kennwort intern verschlüsselt; Excel bekommt ein falsches Kennwort mitgegeben und lehnt selbst ab. Eine `.xlsx` mit Öffnen-Kennwort wird dagegen sofort abgelehnt (Schritt 4). Wird die Datei aus Schritt 5 abgelehnt, bitte mit dem genauen Meldungstext melden.

---

## MT-03e: Ihr eigenes PowerPoint bleibt beim Import offen

**Beispieldateien:** `Praesentation.pptx`

**Voraussetzungen:** Microsoft PowerPoint ist installiert. Öffnen Sie in PowerPoint eine eigene Präsentation und tippen Sie etwas auf eine Folie, **ohne zu speichern**.

**Schritte:**
1. In BelegTool **📥 Importieren** → `Praesentation.pptx` auswählen.
   - Die Präsentation erscheint als Eintrag in BelegTool.
2. Zu PowerPoint wechseln.
   - PowerPoint ist noch offen, Ihre Präsentation mit dem ungespeicherten Text ist unverändert da.
3. PowerPoint ganz schließen (Ihre Präsentation verwerfen), im Task-Manager warten, bis kein `POWERPNT.EXE` mehr da ist (kann einige Sekunden dauern), und `Praesentation.pptx` noch einmal importieren.
   - Der Import gelingt, danach ist kein `POWERPNT.EXE` mehr im Task-Manager.

**Erwartet:** BelegTool schließt nie ein PowerPoint, in dem noch etwas offen ist. *Nicht offensichtlich:* PowerPoint läuft immer nur einmal; BelegTool benutzt dann dasselbe PowerPoint und schließt danach nur die eigene Präsentation.

---

## MT-04: Archiv importieren (.zip / .tar)

**Ab Version:** 3.10.0

**Beispieldateien:** `Belege_mit_Unterordnern.zip`, `Belege_Archiv.tar`

**Voraussetzungen:** BelegTool ist gestartet.

**Schritte:**
1. **📥 Importieren** → `Belege_mit_Unterordnern.zip` auswählen.
2. Den neuen Ordner vollständig aufklappen.
3. Den Import mit `Belege_Archiv.tar` wiederholen.

**Erwartet:**
- Die **Ordnerstruktur des Archivs bleibt erhalten**. Für das ZIP entsteht:
  - Ordner `rechnungen` › Ordner `2024` › `beleg.pdf` und `kassenbon.jpg`
  - Ordner `rechnungen` › Ordner `2023` › `beleg.pdf`
  - Ordner `vertraege` › `mietvertrag.pdf`
- *Nicht offensichtlich:* Ein Unterordner wird ein echter **Ordner** im Baum – es entsteht **kein** Dokument, das wörtlich `rechnungen/2024/beleg.pdf` heißt.
- *Nicht offensichtlich:* Die beiden gleichnamigen Dateien `beleg.pdf` (2023 und 2024) bleiben **beide** erhalten; keine geht verloren.
- Das TAR-Archiv ergibt `bank` › `2025` › `kontoauszug.pdf` und `bank` › `2024` › `kontoauszug.pdf`.

**Hinweis:** Sehr große oder böswillig gepackte Archive (zu viele Einträge oder entpackt zu groß) werden abgelehnt, statt den Arbeitsspeicher zu füllen. Das lässt sich mit den Beispieldateien nicht auslösen.

**Hinweis (ab 3.11.4):** ZIP-Einträge, die mit **BZip2 oder LZMA** gepackt sind (einstellbar z. B. in 7-Zip; Standard ist Deflate), werden aus Sicherheitsgründen nicht entpackt – sie erscheinen als `… – nicht importierbar (nicht unterstütztes Komprimierverfahren …)`. Die übrigen Einträge des Archivs importieren normal. Ebenso bricht ein einzelner defekter oder passwortgeschützter Eintrag das Archiv nicht mehr ab, sondern erscheint mit seinem Grund. Dasselbe gilt für einen sehr großen Eintrag (über 100 MB) mit unplausibler Kompressionsrate (`… – nicht importierbar (ZIP-Archiv enthält einen Eintrag mit unplausibler Kompressionsrate)`).

---

## MT-05: Import-Sicherheit – getarnte Programmdatei wird abgelehnt

Geprüft wird der **Inhalt** einer Datei, nicht nur ihre Endung.

**Beispieldateien:** `getarnte_EXE_rechnung.pdf`, `Mail_mit_getarnter_EXE.eml`

**Voraussetzungen:** BelegTool ist gestartet. Die Beispieldatei `getarnte_EXE_rechnung.pdf` ist eine **harmlose Attrappe**: Sie beginnt mit den zwei Buchstaben, an denen Windows-Programme erkannt werden, enthält sonst nur Text und lässt sich nicht ausführen.

**Schritte:**
1. **📥 Importieren** → `getarnte_EXE_rechnung.pdf` auswählen.
2. **📥 Importieren** → `Mail_mit_getarnter_EXE.eml` auswählen und den neuen Ordner aufklappen.

**Erwartet:**
- Schritt 1: Die getarnte Datei wird **nicht** als PDF übernommen. Es erscheint eine rote Meldung mit **⚠**, die den Grund nennt („… sieht aus wie Windows-Programm (EXE/DLL), nicht wie .pdf – abgelehnt.“).
- Schritt 2: Im Mail-Ordner steht der Anhang als `rechnung.pdf – nicht importierbar ('rechnung.pdf' sieht aus wie Windows-Programm (EXE/DLL), nicht wie .pdf – abgelehnt.)`. Der zweite Anhang `echte_Rechnung.pdf` wird normal importiert.
- *Nicht offensichtlich:* Das ist das gewollte Sicherheitsverhalten. Eine umbenannte EXE oder ein Skript wird sichtbar abgelehnt und nicht stillschweigend „irgendwie“ übernommen. Dieselbe Prüfung lehnt Word-/Excel-/PowerPoint-Dateien ab, die auf eine externe Vorlage im Netz verweisen.

---

## MT-05c: Beschädigte Datei – Ablehnung mit Angebot zur Reparatur

**Beispieldateien:** `Rechnung_mit_Vorspann.pdf`, `Archiv_als_PDF_benannt.pdf`

**Voraussetzungen:** BelegTool ist gestartet, das Dokument ist leer und noch nicht gespeichert. `Rechnung_mit_Vorspann.pdf` hat fremde Daten vor dem eigentlichen PDF (wie bei einem missglückten Download).

**Schritte:**
1. **📂 Öffnen** → `Rechnung_mit_Vorspann.pdf` auswählen und die Rückfrage mit **Abbrechen** beantworten.
2. **📂 Öffnen** → dieselbe Datei noch einmal und die Rückfrage mit **OK** beantworten.
3. **💾 Speichern** anklicken.
4. **📥 Importieren** → `Archiv_als_PDF_benannt.pdf` auswählen.

**Erwartet:**
- Schritt 1: Die Datei wird **nicht** geöffnet. Die Rückfrage nennt den Grund („zusätzliche Daten vor dem PDF-Anfang“) und bietet die Reparatur an. Nach **Abbrechen** bleibt alles wie zuvor, die rote Meldung mit **⚠** steht da.
- Schritt 2: Die reparierte Kopie erscheint, gilt als **ungespeichert** („•“ am Speichern-Knopf) und meldet, dass die Originaldatei nicht verändert wurde.
- Schritt 3: Es öffnet sich **Speichern unter** mit dem Vorschlag „Rechnung_mit_Vorspann (repariert)“. Die Originaldatei bleibt, wie sie war.
- Schritt 4: Die Datei ist in Wahrheit ein ZIP-Archiv. Sie wird als Archiv importiert und eine Meldung sagt, dass die Endung nicht zum Inhalt passt.
- *Nicht offensichtlich:* Ist im Fenster schon etwas enthalten, öffnet sich die reparierte Kopie in einem **neuen Fenster**.

**Hinweis (nach 3.11.4):** Dieselbe Prüfung gilt für PDFs **in einem ZIP-/TAR-Archiv oder als E-Mail-Anhang** und für `.dbeleg`-Dateien. Ein beschädigtes PDF im Archiv erscheint als `beleg.pdf – nicht importierbar (…Grund…)`; eine Reparatur wird dort nicht angeboten (die Datei dazu einzeln entpacken und importieren).

---

## MT-05b: Nicht unterstützte Datei und Teilimport

**Beispieldateien:** `Unbekanntes_Format.xyz`, `Rechnung_5_Seiten.pdf`

**Voraussetzungen:** BelegTool ist gestartet. Im Dateidialog von **📥 Importieren** ist die Datei `.xyz` nur sichtbar, wenn der Dateityp-Filter unten rechts auf **„Alle Dateien“** steht – oder Sie ziehen die Dateien aus dem Explorer auf das Fenster.

**Schritte:**
1. Nur `Unbekanntes_Format.xyz` importieren.
2. `Rechnung_5_Seiten.pdf` und `Unbekanntes_Format.xyz` **zusammen** importieren (im Dialog beide markieren).

**Erwartet:**
- Schritt 1: Es entsteht **kein** Eintrag. Eine rote Meldung mit **⚠** lautet „Unbekanntes_Format.xyz: Dateityp .xyz wird nicht unterstützt“.
- Schritt 2: Das PDF wird importiert. Zusätzlich erscheint die Meldung „⚠ Teilweise importiert — Unbekanntes_Format.xyz: Dateityp .xyz wird nicht unterstützt“.
- *Nicht offensichtlich:* Eine nicht lesbare Datei bricht den Import der übrigen Dateien **nicht** ab; Sie erfahren genau, welche Datei fehlt und warum.

---

## MT-06: Verschachtelte Container importieren (Archiv/E-Mail in einem anderen)

Ein Archiv oder eine E-Mail **innerhalb** eines anderen Containers wird geöffnet und nicht als „nicht importierbar“ abgelegt.

**Ab Version:** 3.10.0

**Beispieldateien:** `Verschachtelt_ZIP_in_ZIP.zip`, `Mail_mit_ZIP_Anhang.eml`, `Zu_tief_verschachtelt.zip`

**Voraussetzungen:** BelegTool ist gestartet.

**Schritte:**
1. **📥 Importieren** → `Verschachtelt_ZIP_in_ZIP.zip`. Den neuen Ordner vollständig aufklappen.
2. **📥 Importieren** → `Mail_mit_ZIP_Anhang.eml`. Den neuen Ordner vollständig aufklappen.
3. **📥 Importieren** → `Zu_tief_verschachtelt.zip`. Alle Ebenen aufklappen.

**Erwartet:**
- Schritt 1: Das innere Archiv erscheint als **eigener Ordner** `ebene_2.zip`; darin liegt `beleg_ganz_innen.pdf`. Daneben liegt `beleg_ebene_1.pdf`.
- Schritt 2: Im Mail-Ordner liegen der Mailtext und ein Ordner `unterlagen.zip` mit `beleg_im_zip.pdf`.
- Schritt 3: Der Baum folgt der Verschachtelung `ebene_2.zip` › `ebene_3.zip` › … › `ebene_11.zip`. In jeder Ebene liegt ein Beleg.
- *Nicht offensichtlich:* Die Verschachtelung ist auf **10 Ebenen** begrenzt (bis Version 3.11.2: 3 Ebenen). Das noch tiefer liegende Archiv wird nicht geöffnet, sondern erscheint als `ebene_12.zip – nicht importierbar (zu tief verschachtelt)`. Das ist ein Schutz vor Endlos-Archiven und kein Fehler.

**Hinweis:** Die Größen- und Mengenbegrenzung gilt **gemeinsam für alle Ebenen**. Ist sie mitten im Import ausgeschöpft, erscheinen der betroffene innere Container **und alle weiteren Einträge** als „… – nicht importierbar (Limit überschritten)“ – der Import bricht nicht ab, und jeder übersprungene Eintrag ist mit Grund sichtbar.

---

## MT-06b: Während eines Imports ein anderes Dokument öffnen

**Ab Version:** 3.11.5

**Beispieldateien:** `Text.odt`, `Rechnung_5_Seiten.pdf`, `Beispielmappe.belegtool`

**Voraussetzungen:** BelegTool ist gestartet mit einem leeren, neuen Dokument; **Microsoft Office** ist installiert (der erste Office-Import dauert einige Sekunden – das ist das Zeitfenster für Schritt 2).

**Schritte:**
1. Beide Dateien `Text.odt` und `Rechnung_5_Seiten.pdf` zusammen aus dem Explorer auf das Fenster ziehen.
2. Sofort, solange die Platzhalter im Baum stehen, **Strg+O** drücken und `Beispielmappe.belegtool` öffnen.

**Erwartet:**
- Die geöffnete Beispielmappe bleibt **unverändert**: keine der beiden Dateien steht darin, kein **„•“**.
- Eine rote Meldung mit **⚠** lautet „Import abgebrochen, weil inzwischen ein anderes Dokument geöffnet wurde. Nicht importiert: …“ und nennt die Dateien.
- Die Platzhalter im Baum sind verschwunden.
