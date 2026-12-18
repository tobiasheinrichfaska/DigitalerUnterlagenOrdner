# Vorab: Schwärzen (noch nicht verfügbar)

> **Noch nicht testbar.** Das Backend (Befehl `Redact`, `CoreApi.redact`) ist fertig und automatisch getestet; die Bedienung (Balken ziehen, Bestätigungsdialog, Schaltflächen „Schwärzen“ und „Als Kopie schwärzen“) gibt es **noch nicht**. Diese Fälle sind für die spätere Oberfläche vorbereitet. Die Datei heißt absichtlich nicht `NN_…md`, damit sie noch nicht ins Testpaket (`testpakete/`) gebaut wird; beim Einbau der Oberfläche in `12_schwaerzen.md` umbenennen und das Testpaket neu erzeugen.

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
