# Vorab: Schwärzen (noch nicht verfügbar)

> **Noch nicht testbar.** Das Backend (Befehl `Redact`, `CoreApi.redact`, Mustersuche `find_redaction_matches`) ist fertig und automatisch getestet; die Bedienung (Balken ziehen, Bestätigungsdialog, Schaltflächen „Schwärzen“ und „Als Kopie schwärzen“) gibt es **noch nicht**. Diese Fälle sind für die spätere Oberfläche vorbereitet. Die Datei heißt absichtlich nicht `NN_…md`, damit sie noch nicht ins Testpaket (`testpakete/`) gebaut wird; beim Einbau der Oberfläche in `12_schwaerzen.md` umbenennen und das Testpaket neu erzeugen.

Beispieldatei für alle Fälle: ein PDF mit 3 Seiten, auf Seite 1 ein vertraulicher Text, ein Bild und ein Formularfeld, auf Seite 2 ein Text, der erhalten bleiben soll.

---

## MT-S1: Im Original schwärzen (unwiderruflich)

**Voraussetzungen:** Das Beispiel-PDF ist als Eintrag importiert.

**Schritte:**
1. Eintrag anklicken, Vorschau auf Seite 1.
2. Mit der Maus einen Balken über den vertraulichen Text ziehen.
3. **Schwärzen** wählen und im Bestätigungsdialog **Unwiderruflich schwärzen** bestätigen.
4. Auf **↶ Rückgängig** klicken.
5. Die Datei speichern, wieder öffnen und Seite 1 ansehen.

**Erwartet:**
- Schritt 3: Seite 1 zeigt an der Stelle einen schwarzen Balken; der Rest der Seite sieht aus wie vorher. Eine Liste mit **Hinweisen** nennt, wo noch ungeschwärzte Kopien liegen können (Sicherungsdateien, DATEV, weitere Fenster, Name und Schlagwörter).
- Schritt 4: *Nicht offensichtlich:* **Rückgängig** ist ausgegraut bzw. ändert nichts – die Schwärzung lässt sich nicht zurücknehmen, und frühere Schritte des Dokuments ebenfalls nicht.
- Schritt 5: Der Balken ist noch da. In der Seite lässt sich kein Text mehr markieren oder suchen (Seite 1 ist ein Bild). Seite 2 behält ihren auswählbaren Text.

## MT-S2: Als Kopie schwärzen

**Voraussetzungen:** wie MT-S1.

**Schritte:**
1. Balken ziehen, **Als Kopie schwärzen** wählen.
2. Auf **↶ Rückgängig** klicken, danach auf **↷ Wiederholen**.

**Erwartet:**
- Schritt 1: Direkt unter dem Original erscheint ein neuer Eintrag „… (geschwärzt)“. Das Original ist unverändert und zeigt den Text noch.
- Schritt 2: Rückgängig entfernt die Kopie, Wiederholen bringt sie zurück.
- *Nicht offensichtlich:* Name und Schlagwörter der Kopie sind die des Originals (ergänzt um „(geschwärzt)“) und werden nicht geschwärzt.

## MT-S3: Ungültige Auswahl

**Schritte:**
1. **Schwärzen** wählen, ohne einen Balken gezogen zu haben.
2. Einen Balken so klein ziehen, dass er kaum sichtbar ist.

**Erwartet:**
- Schritt 1: Eine verständliche Meldung („Keine Schwärzungsfläche angegeben“); nichts wird verändert.
- Schritt 2: Ein Balken, der kleiner ist als ein Bildpunkt, zählt nicht als Fläche; es erscheint dieselbe Meldung.

## MT-S4: Eintrag wird gerade im PDF-Tool bearbeitet

**Schritte:**
1. Eintrag per Rechtsklick **Im PDF-Tool öffnen**.
2. Im Hauptfenster versuchen zu schwärzen.

**Erwartet:** Die Schwärzung wird mit dem Hinweis verweigert, dass der Eintrag im PDF-Tool bearbeitet wird; nach Schließen des PDF-Tools funktioniert sie.

## MT-S5: Ganze Datei rastern

**Schritte:**
1. Balken auf Seite 1 ziehen, den Schalter **Ganze Datei rastern** einschalten, schwärzen.

**Erwartet:** Auch Seite 2 ist jetzt ein Bild (Text nicht mehr markierbar); die Datei ist größer als bei der Schwärzung nur der betroffenen Seite.

## MT-S6: Sicherungskopie der Originaldatei nach dem Schwärzen

**Vorbedingung:** Eine einseitige PDF-Datei wurde direkt geöffnet (nicht als .belegtool) und im Original geschwärzt (MT-S1).

**Schritte:**
1. In der Hinweisliste den Eintrag zur Sicherungskopie lesen (nennt `<Datei>.original.bak`).
2. **Speichern** wählen, die Frage „Originaldatei überschreiben?“ bestätigen.
3. Im Ordner der Datei nachsehen, ob eine `.original.bak`-Datei entstanden ist.
4. Datei erneut öffnen, schwärzen, vor dem Speichern **Sicherungskopie weglassen** wählen und die Warnung bestätigen, dann speichern.

**Erwartet:** Nach Schritt 3 liegt die `.original.bak` mit der **ungeschwärzten** Fassung neben der Datei – sie muss selbst gelöscht werden. Nach Schritt 4 entsteht keine neue Sicherungskopie; die ungeschwärzte Fassung ist danach nicht mehr wiederherstellbar. Die Auswahl gilt nur für diese geöffnete Datei und wird beim erneuten Öffnen vergessen.

## MT-S7: Beschädigter Seitenbaum

**Schritte:**
1. Eine PDF-Datei mit beschädigtem Seitenbaum (dieselbe Seite doppelt eingetragen) öffnen und eine Seite schwärzen.

**Erwartet:** Die Schwärzung wird mit der Meldung „Der Seitenbaum des PDFs ist fehlerhaft … Es wurde nichts geschwärzt.“ abgelehnt; es entsteht weder eine geschwärzte Fassung noch eine Änderung am Dokument.

---

## MT-S9: Mehrseitiges PDF direkt geöffnet, dann geschwärzt und gespeichert

**Voraussetzungen:** Das 3-seitige Beispiel-PDF wird per **Öffnen mit** / Doppelklick direkt geöffnet (es erscheint als neues, noch nicht gespeichertes Dokument).

**Schritte:**
1. Auf Seite 1 einen Balken über den Text ziehen und im Original schwärzen.
2. Die Hinweisliste lesen.
3. **Speichern** wählen, als Namen die Originaldatei wählen und das Überschreiben bestätigen.
4. Im Ordner der Datei nachsehen.

**Erwartet:**
- Schritt 2: *Nicht offensichtlich:* Obwohl das Dokument „neu“ ist, steht in den Hinweisen, dass beim Speichern über die Originaldatei eine Sicherungskopie `<Datei>.original.bak` mit der **ungeschwärzten** Fassung entsteht (mit vollem Pfad), und dass die Originaldatei bis dahin noch ungeschwärzt ist. Es gibt die Möglichkeit, die Sicherung wegzulassen.
- Schritt 4: Ohne Verzicht liegt die `.original.bak` neben der Datei. Mit Verzicht (nur nach Bestätigung, die Originalfassung ist dann unwiederbringlich weg) gibt es keine.
- Wurde die geöffnete Datei aus einer Teilansicht oder Reparatur-Kopie geschwärzt, steht dort der Hinweis auf die weiteren Fenster; die temporäre Datei der Ansicht wird nach dem Schwärzen gelöscht.
- Ein zweites Schwärzen derselben Seite (weiterer Balken) funktioniert; der erste Balken bleibt.


---

## MT-S10: Mustersuche findet IBAN, E-Mail, Telefon und Geburtsdatum

**Voraussetzungen:** Ein Text-PDF (kein Scan) mit erfundenen Daten ist als Eintrag importiert, z. B. eine Zeile „IBAN DE89 3704 0044 0532 0130 00“, eine E-Mail-Adresse, eine Telefonnummer „0721 1234567“ und „geb. 12.03.1980“. Zusätzlich eine Rechnungsnummer und ein Rechnungsdatum ohne „geb.“.

**Schritte:**
1. Eintrag auswählen und die Mustersuche starten (alle Muster).
2. Die Trefferliste ansehen.
3. Mit einem Klick auf einen Treffer die Stelle in der Vorschau ansehen.
4. Alle Treffer übernehmen und im Original schwärzen (wie MT-S1).
5. Die Mustersuche noch einmal starten.

**Erwartet:**
- Schritt 2: IBAN, E-Mail, Telefonnummer und Geburtsdatum stehen in der Liste, jeweils mit dem gefundenen Text. *Nicht offensichtlich:* Die Rechnungsnummer und das Rechnungsdatum (ohne „geb.“ davor) stehen **nicht** darin; ein Treffer ist ein Vorschlag, die Auswahl entscheidet die Person.
- Schritt 3: Der Balken liegt genau über dem Text, mit einem schmalen Rand, nicht über der Nachbarzeile.
- Schritt 4: Danach ist an allen Stellen ein schwarzer Balken; die Seite ist ein Bild.
- Schritt 5: *Nicht offensichtlich:* Die Suche findet nichts mehr, und die Seite wird als „ohne Textebene“ gemeldet (weil sie jetzt ein Bild ist). Das ist richtig und kein Fehler.

## MT-S11: Gedrehte, beschnittene und umbrochene Seiten

**Voraussetzungen:** Drei PDFs mit derselben IBAN: Seite um 90° gedreht, Seite mit kleinerem Ausschnitt (CropBox), IBAN über einen Zeilenumbruch auf zwei Zeilen verteilt.

**Schritte:**
1. Jedes PDF importieren und die Mustersuche starten.
2. Je Treffer die Stelle in der Vorschau ansehen.

**Erwartet:**
- Der Balken sitzt auf der **angezeigten** Seite genau über der IBAN (gedreht und beschnitten wie angezeigt).
- Die umbrochene IBAN ist **ein** Treffer mit **zwei** Balken (je Zeile einer); beim Schwärzen werden beide schwarz.

## MT-S12: Gescannte Seiten (keine Texterkennung)

**Voraussetzungen:** Ein PDF mit 2 Seiten: Seite 1 mit Text und einer IBAN, Seite 2 ein Scan (nur ein Bild) mit einer IBAN darauf.

**Schritte:**
1. Eintrag auswählen und die Mustersuche starten.
2. Den Hinweis lesen.

**Erwartet:**
- Nur die IBAN auf Seite 1 wird gefunden.
- Ein Hinweis nennt **Seite 2** als „ohne Textebene“: dort wurde kein Text gefunden, und es gibt **keine Texterkennung (OCR)**; diese Seite muss von Hand geschwärzt werden. *Nicht offensichtlich:* Der Hinweis erscheint auch dann, wenn auf der Seite für das Auge eine IBAN zu sehen ist.

## MT-S13: Suche bei unlesbarer oder riesiger Datei

**Voraussetzungen:** Ein beschädigtes PDF (nach Reparatur-Angebot geöffnet) oder ein sehr langes PDF (mehrere hundert Seiten).

**Schritte:**
1. Mustersuche starten.

**Erwartet:**
- Entweder die Treffer kommen, oder es erscheint eine **sichtbare Fehlermeldung mit Grund** (nicht lesbar, Zeitlimit, zu viele Treffer). *Nicht offensichtlich:* Bei Zeitlimit oder zu vielen Treffern gibt es bewusst **keine** Teilergebnisse, damit niemand eine unvollständige Liste für vollständig hält; die Suche lässt sich auf einzelne Muster einschränken.
- Nichts im Dokument ändert sich durch die Suche (kein Rückgängig-Schritt, nicht „geändert“ markiert).

## MT-S14: IBAN mit ungewöhnlichen Trennzeichen, Kleinschreibung und Tippfehler

**Voraussetzungen:** Ein Text-PDF mit erfundenen Daten, auf getrennten Zeilen: (a) die IBAN „DE89 3704 0044 0532 0130 00“ mit schmalen Leerzeichen (aus Word kopiert) oder Bindestrichen zwischen den Gruppen, (b) dieselbe IBAN in Kleinbuchstaben „de89 …“, (c) eine IBAN mit absichtlich falscher letzter Ziffer „DE89 3704 0044 0532 0130 01“, danach „Tel 0721 1234567“, (d) „IBAN DE89 3704 0044 0532 0130 00 Tel 0721 1234567“.

**Schritte:**
1. Eintrag auswählen und die Mustersuche starten (alle Muster).
2. Die Trefferliste ansehen.

**Erwartet:**
- (a), (b) und (d): Die IBAN steht in der Liste, jeweils als **ein** Treffer über die ganze Zeichenfolge. In (d) steht die Telefonnummer **zusätzlich** als eigener Treffer.
- (c): *Nicht offensichtlich:* Die IBAN mit falscher Prüfziffer wird **nicht** vorgeschlagen (sie ist keine gültige IBAN) und ihre Ziffern erscheinen auch **nicht** als „Telefonnummer“; die Telefonnummer dahinter steht aber in der Liste. Ein Tippfehler in einer IBAN muss deshalb von Hand gefunden werden.
- Nicht erkannt werden (bekannte Grenzen): IBAN in Vollbreiten-Schrift, Punkte oder Schrägstriche als Trennzeichen, Länder, die nicht in der IBAN-Tabelle stehen.

## MT-S15: Treffer außerhalb der sichtbaren Seitenfläche

**Voraussetzungen:** Ein PDF, dessen Seite so beschnitten ist (CropBox), dass die IBAN-Zeile außerhalb des angezeigten Ausschnitts liegt (in der Vorschau nicht zu sehen), und ein zweites PDF, bei dem nur die halbe IBAN-Zeile sichtbar ist.

**Schritte:**
1. Erstes PDF: Mustersuche starten.
2. Zweites PDF: Mustersuche starten und den Treffer ansehen.

**Erwartet:**
- Erstes PDF: Es gibt **keinen** Treffer zum Schwärzen; stattdessen erscheint ein Hinweis, dass ein Treffer außerhalb der sichtbaren Seitenfläche liegt und nicht abgedeckt werden kann (mit der Seitenzahl). *Nicht offensichtlich:* Der Text steckt weiter in der Datei und gilt **nicht** als geschwärzt, solange die Seite nicht in ein Bild umgewandelt wird.
- Zweites PDF: Der Balken deckt den sichtbaren Teil ab und ragt nicht über den Seitenrand hinaus.

## MT-S16: Grenzen der Suche (viele Treffer, riesige Seite)

**Voraussetzungen:** (a) Ein PDF mit mehr als 2000 Telefonnummern oder E-Mail-Adressen auf einer Seite, (b) ein PDF mit mehreren tausend elfstelligen Rechnungsnummern und einer gültigen Steuer-ID ganz am Ende, (c) ein PDF mit einer extrem aufgeblähten Seite (sehr großer Seiteninhalt, z. B. eine Testdatei „Dekompressionsbombe“).

**Schritte:**
1. Jede Datei auswählen und die Mustersuche starten.

**Erwartet:**
- (a): Sichtbare Fehlermeldung „Zu viele Treffer …“ (keine Teilliste); die Suche mit nur einem Muster funktioniert, wenn dessen Treffer unter dem Limit liegen.
- (b): Die Steuer-ID am Ende wird **gefunden**; die Rechnungsnummern verstopfen die Suche nicht (frühere Fassung hat nach 5000 Kandidaten stillschweigend aufgehört).
- (c): Die Suche meldet **schnell** (wenige Sekunden) „Eine Seite enthält zu viel entpackten Inhalt …“; die Anwendung bleibt bedienbar (die Vorschau anderer Einträge hängt nicht).
