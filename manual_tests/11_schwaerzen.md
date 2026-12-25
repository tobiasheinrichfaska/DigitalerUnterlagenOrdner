# 11 — Schwärzen

> **Einstieg:** Eintrag wählen, in der Werkzeugleiste **▮** (Schwärzen) klicken (oder Rechtsklick **Schwärzen…**), Balken über die Vorschau ziehen.
>
> **Text markierbar?** Die Vorschau zeigt jede Seite als Bild – ob sich Text markieren oder ein Formularfeld anklicken lässt, prüfen Sie per Rechtsklick auf den Eintrag → **Im PDF-Tool öffnen**. Danach das PDF-Tool-Fenster wieder schließen: Solange es offen ist, ist der Eintrag gesperrt (siehe MT-S4).
>
> **Beispiel-PDF:** Das „Beispiel-PDF“ der Fälle MT-S0 bis MT-S9 und MT-S24 bis MT-S26 ist `Schwaerzen_Beispiel_3_Seiten.pdf`: auf Seite 1 ein vertraulicher Text, ein Bild und ein ausgefülltes Formularfeld, auf Seite 2 ein Text, der erhalten bleiben soll („Seitenzwei-Merktext“), Seite 3 ein gewöhnlicher Beleg.
>
> **Mustersuche (MT-S10 bis MT-S23):** im Schwärzen-Modus unter „Text suchen nach“. „Mustersuche starten“ heißt in den Fällen: alle Muster angehakt lassen und **Treffer suchen** klicken.
>
> **Bereits automatisch abgedeckt (hier nicht wiederholen):** Balken-Geometrie bei Zoom/Scrollen, Verschieben/Löschen per Tastatur, Rückgängig/Wiederholen des Entwurfs, Bestätigungsdialog mit allen Hinweisen, Token-Ablauf, Fehlermeldungen (Vitest + Playwright), die Meldung bei verworfenem Entwurf unter offenem Dialog („Der Beleg hat sich geändert, die Balken wurden verworfen …“) und die Rückfrage nach einer Inhaltsänderung zwischen Rückfrage und Bestätigung („Der Eintrag hat sich seit der Rückfrage geändert …“) – beide lassen sich von Hand kaum herbeiführen. Von Hand nur: Aussehen, echtes PDF, gespeicherte Dateien.

## MT-S0: Balken ziehen und bearbeiten (Entwurf)

**Beispieldateien:** `Schwaerzen_Beispiel_3_Seiten.pdf`, `Teil_A_1_Seite.pdf`

**Voraussetzungen:** `Schwaerzen_Beispiel_3_Seiten.pdf` und `Teil_A_1_Seite.pdf` sind als zwei Einträge importiert; `Schwaerzen_Beispiel_3_Seiten.pdf` ist angeklickt (Vorschau zeigt Seite 1).

**Schritte:**
1. In der Werkzeugleiste **▮ Schwärzen** klicken.
   - Über der Vorschau erscheint ein hell hinterlegter Bereich mit der Überschrift „Schwärzen: ‹Name des Eintrags›“, die Seiten sind rot gestrichelt umrandet und die Schaltfläche ▮ in der Werkzeugleiste ist rot; die Schaltflächen **Auf Original anwenden…** und **Als Kopie schwärzen** sind blass dargestellt und nicht anklickbar; die Komprimierungs-/Drehen-Leiste ist ausgeblendet.
2. Auf Seite 1 mit der Maus ein Rechteck über den Text ziehen.
   - Ein schwarzer Balken liegt genau auf dem gezogenen Bereich; die Zusammenfassung nennt 1 Balken; beide Schaltflächen sind jetzt aktiv.
3. Den Balken an eine andere Stelle ziehen.
   - Er folgt der Maus und bleibt beim Loslassen dort.
4. Den Balken anklicken, **Entf** drücken.
   - Der Balken verschwindet.
5. Wieder einen Balken ziehen, dann **Balken hinzufügen** klicken.
   - Ein zweiter Balken erscheint in Standardgröße.
6. Ein winziges Rechteck ziehen (kaum eine Mausbewegung).
   - Hinweis „Der Balken war zu klein und wurde nicht angelegt.“; kein neuer Balken.
7. Einen anderen Eintrag im Baum anklicken.
   - Eine Rückfrage erscheint: „Die gezogenen Schwärzbalken sind noch nicht angewendet und gehen verloren. Trotzdem verwerfen?“. Es ist noch nichts passiert.
8. Die Rückfrage mit **Abbrechen** beantworten.
   - Der bisherige Eintrag bleibt angeklickt, der Schwärzen-Modus ist noch an, die Balken liegen unverändert.
9. Erneut einen anderen Eintrag anklicken und die Rückfrage mit **OK** beantworten.
   - Der andere Eintrag ist angeklickt, der Schwärzen-Modus endet, die Balken sind verworfen.

**Erwartet:** *Nicht offensichtlich:* Solange nicht bestätigt wurde, ändert sich am Dokument nichts (kein „ungespeichert“-Punkt). Die Rückfrage erscheint nur, wenn mindestens ein Balken liegt; ohne Balken wechselt der Eintrag ohne Rückfrage.

## MT-S0a: Entwurf nicht versehentlich verwerfen

**Beispieldateien:** `Schwaerzen_Beispiel_3_Seiten.pdf`, `Teil_A_1_Seite.pdf`

**Voraussetzungen:** wie MT-S0, Schwärzen-Modus an, ein Balken auf Seite 1, der Fokus liegt im Baum oder in der Vorschau (nicht auf dem Balken).

**Schritte:**
1. **Entf** drücken.
   - Der Eintrag wird **nicht** gelöscht, der Balken bleibt.
2. Eine **Pfeiltaste** (↑ oder ↓) drücken.
   - Der Eintrag wechselt nicht; der Balken bleibt.
3. **Einfg** drücken.
   - Der Eintrag wird nicht „aufgenommen“ (kein gestrichelter Rahmen); der Balken bleibt.
4. In der Leiste **Schwärzen beenden** klicken.
   - Rückfrage „Die gezogenen Schwärzbalken sind noch nicht angewendet und gehen verloren. Trotzdem verwerfen?“.
5. **Abbrechen** klicken.
   - Der Schwärzen-Modus bleibt an, der Balken bleibt.
6. In der Werkzeugleiste **▮ Schwärzen** klicken (der Schalter ist an).
   - Dieselbe Rückfrage. Mit **OK** endet der Modus, die Balken sind weg.
7. Wieder **▮ Schwärzen**, einen Balken ziehen, dann **📂 Öffnen** klicken.
   - Ist das Dokument ungespeichert (z. B. gerade importiert), kommt zuerst „Eine andere Datei öffnen und die ungespeicherten Änderungen verwerfen?“ – mit **OK** beantworten. Danach dieselbe Rückfrage zu den Balken, **vor** dem Windows-Öffnen-Dialog.
8. Die Rückfrage mit **Abbrechen** beantworten.
   - Es öffnet sich kein Windows-Dialog; der Schwärzen-Modus und der Balken bleiben.
9. **⬇ Export PDF** klicken, danach **Strg+S** drücken.
   - Beide Male kommt die Rückfrage „Die gezogenen Schwärzbalken sind noch nicht angewendet: Die Datei enthält den Beleg ungeschwärzt. Trotzdem fortfahren?“. Mit **Abbrechen** wird keine Datei geschrieben, der Balken bleibt. (Dieselbe Frage kommt vor „Speichern unter…“ und den DATEV-Schaltflächen.)

**Erwartet:** *Nicht offensichtlich:* Solange der Schwärzen-Modus an ist, wirken Entf, Pfeiltasten und Einfg nicht auf den Baum (vorher löschte Entf außerhalb eines Balkens den Eintrag, den man gerade schwärzt). Ein Balken lässt sich nur löschen, wenn er selbst angeklickt ist (MT-S0 Schritt 4). Ohne Balken endet der Modus ohne Rückfrage.

## MT-S0b: Seitenbereich

**Beispieldateien:** `Schwaerzen_Beispiel_3_Seiten.pdf`

**Voraussetzungen:** wie MT-S0, Schwärzen-Modus an, ein Balken auf Seite 1.

**Schritte:**
1. Den Balken auf Seite 1 anklicken.
   - Der Balken ist ausgewählt; **Übertragen** ist jetzt anklickbar (ohne ausgewählten Balken bleibt es grau – ein frisch gezogener Balken ist noch nicht ausgewählt).
2. Im Feld „Ausgewählten Balken auch auf Seiten:“ `2-3` eintragen und **Übertragen** klicken.
   - Auf Seite 2 und 3 liegt derselbe Balken an gleicher Stelle; die Zusammenfassung nennt 3 Balken.
3. Im Feld `9` eintragen und **Übertragen** klicken.
   - Die Meldung „Seite außerhalb des Belegs.“; keine Balken kommen hinzu.

**Erwartet:** *Nicht offensichtlich:* Der Seitenbereich kopiert nur den Balken, nichts wird geschwärzt, bevor Sie bestätigen.

## MT-S0c: Bestätigungsdialog und Fehleranzeige

**Beispieldateien:** `Schwaerzen_Beispiel_3_Seiten.pdf`

**Voraussetzungen:** wie MT-S0, ein Balken gezogen.

**Schritte:**
1. **Auf Original anwenden…** klicken.
   - Dialog „Im Original schwärzen?“ mit Liste der Hinweise (z. B. Sicherungskopie, DATEV, weitere Fenster, Name/Schlagwörter) und dem Satz, dass keine Texterkennung stattfindet. Fokus liegt auf **Abbrechen**. Bei einer zuvor komprimierten Fassung nennt dieser Dialog „Ersetzen schwärzt die angezeigte komprimierte Fassung“.
2. **Abbrechen** klicken.
   - Dialog zu; nichts geschwärzt, Balken bleiben im Entwurf.
3. Erneut **Auf Original anwenden…**, dann **Unwiderruflich schwärzen**.
   - Ergebnisdialog mit dem Text „… wurde im Original geschwärzt. Die Selbstprüfung des Aufbaus hat bestanden: Die geschwärzten Seiten sind reine Bilder ohne Text. Ob alles Vertrauliche abgedeckt ist, prüft sie nicht – bitte das Ergebnis selbst ansehen.“; die Seite zeigt den schwarzen Balken, der Entwurf ist leer.
4. Falls der Ergebnisdialog **Sicherungskopie beim Speichern weglassen…** anbietet: anklicken.
   - Eine Rückfrage mit dem Warntext erscheint; nach **OK** gilt die Auswahl nur für dieses geöffnete Dokument.
   - *Nicht offensichtlich:* Nach **OK** schließt sich der Ergebnisdialog samt Hinweisliste; oben, direkt unter der Werkzeugleiste, erscheint die Meldung „✓ Beim Speichern wird keine Sicherungskopie der Originaldatei angelegt.“

**Erwartet:** Schlägt die Selbstprüfung fehl, erscheint „Schwärzen fehlgeschlagen“ mit Grund – nie stilles Scheitern. *Nicht offensichtlich:* „Selbstprüfung bestanden“ heißt nur, dass der **Aufbau** stimmt (Seitenzahl, geschwärzte Seiten ohne Text); ob jede vertrauliche Stelle von einem Balken getroffen wurde, sehen nur Sie – schauen Sie das Ergebnis an.

---

## MT-S1: Im Original schwärzen (unwiderruflich)

**Beispieldateien:** `Schwaerzen_Beispiel_3_Seiten.pdf`

**Voraussetzungen:** Das Beispiel-PDF ist als Eintrag importiert.

**Schritte:**
1. Eintrag anklicken, Vorschau auf Seite 1, in der Werkzeugleiste **▮ Schwärzen** klicken.
2. Mit der Maus einen Balken über den vertraulichen Text ziehen.
3. **Auf Original anwenden…** klicken und im Bestätigungsdialog **Unwiderruflich schwärzen** klicken.
4. Den Ergebnisdialog mit **Schließen** schließen, dann auf **↶ Rückgängig** klicken.
5. Die Datei speichern, wieder öffnen und Seite 1 ansehen.

**Erwartet:**
- Schritt 3: Seite 1 zeigt an der Stelle einen schwarzen Balken; der Rest der Seite sieht aus wie vorher. Eine Liste mit **Hinweisen** nennt, wo noch ungeschwärzte Fassungen liegen können – hier mindestens „Name und Schlagwörter des Eintrags werden nicht geschwärzt …“. *Nicht offensichtlich:* Sicherungsdateien, DATEV oder weitere Fenster stehen nur dort, wenn sie zutreffen; in diesem Aufbau (ein Fenster, kein DATEV, noch nicht gespeichert) fehlen sie zu Recht.
- Schritt 4: *Nicht offensichtlich:* **Rückgängig** ist ausgegraut bzw. ändert nichts – die Schwärzung lässt sich nicht zurücknehmen, und frühere Schritte des Dokuments ebenfalls nicht.
- Schritt 5: Der Balken ist noch da. Im PDF-Tool (siehe Einleitung) lässt sich auf Seite 1 kein Text mehr markieren oder suchen (Seite 1 ist ein Bild); Seite 2 behält ihren auswählbaren Text.

## MT-S2: Als Kopie schwärzen

**Beispieldateien:** `Schwaerzen_Beispiel_3_Seiten.pdf`

**Voraussetzungen:** wie MT-S1.

**Schritte:**
1. Balken ziehen. Im Bereich „Schwärzen: …“ über der Vorschau den Hinweis mit „⚠ „Als Kopie schwärzen“: …“ lesen (er steht schon vor dem Klick dort), dann **Als Kopie schwärzen** wählen.
2. Den Ergebnisdialog mit **Schließen** schließen, dann auf **↶ Rückgängig** klicken, danach auf **↷ Wiederholen**.

**Erwartet:**
- Schritt 1: Direkt unter dem Original erscheint ein neuer Eintrag „… (geschwärzt)“, er ist angeklickt und der Schwärzen-Modus ist beendet – **ohne** Rückfrage „Trotzdem verwerfen?“ (die Balken sind ja angewendet). Ein Ergebnisdialog sagt „Unter „…“ steht jetzt die geschwärzte Kopie. Das Original ist unverändert.“ und enthält den Hinweis „⚠ „Als Kopie schwärzen“: Das ungeschwärzte Original bleibt im Dokument und geht beim Speichern, beim Export und bei der Ablage nach DATEV mit, solange Sie es nicht löschen.“ Das Original ist unverändert und zeigt den Text noch.
- Schritt 2: Rückgängig entfernt die Kopie, Wiederholen bringt sie zurück.
- *Nicht offensichtlich:* „Original ist unverändert“ heißt auch: Es liegt weiter im Dokument. Wer das Dokument weitergibt, muss das Original vorher selbst löschen.
- *Nicht offensichtlich:* Name und Schlagwörter der Kopie sind die des Originals (ergänzt um „(geschwärzt)“) und werden nicht geschwärzt.

## MT-S3: Ungültige Auswahl

**Beispieldateien:** `Schwaerzen_Beispiel_3_Seiten.pdf`

**Schritte:**
1. **▮ Schwärzen** wählen, ohne einen Balken gezogen zu haben.
2. Einen Balken so klein ziehen, dass er kaum sichtbar ist.

**Erwartet:**
- Schritt 1: Die Schaltflächen **Auf Original anwenden…** und **Als Kopie schwärzen** sind blass dargestellt und ohne Balken nicht anklickbar (**Auf Original anwenden…** bleibt dabei blassrot); nichts wird verändert.
- Schritt 2: Der zu kleine Balken wird nicht angelegt; Hinweis „Der Balken war zu klein und wurde nicht angelegt.“ (siehe MT-S0).

## MT-S4: Eintrag wird gerade im PDF-Tool bearbeitet

**Beispieldateien:** `Schwaerzen_Beispiel_3_Seiten.pdf`

**Schritte:**
1. Eintrag per Rechtsklick **Im PDF-Tool öffnen**.
2. Im Hauptfenster versuchen zu schwärzen.

**Erwartet:** Die Schwärzung wird mit dem Hinweis verweigert, dass der Eintrag im PDF-Tool bearbeitet wird; nach Schließen des PDF-Tools funktioniert sie.

## MT-S5: Ganze Datei rastern

**Beispieldateien:** `Schwaerzen_Beispiel_3_Seiten.pdf`

**Schritte:**
1. **▮ Schwärzen** klicken, einen Balken auf Seite 1 ziehen, das Kästchen **Ganze Datei rastern (auch Seiten ohne Balken werden zu Bildern)** anhaken, **Auf Original anwenden…** und **Unwiderruflich schwärzen** klicken.
2. Den Ergebnisdialog mit **Schließen** schließen, dann Seite 2 im PDF-Tool prüfen (siehe Einleitung).

**Erwartet:** Auch Seite 2 ist jetzt ein Bild (im PDF-Tool kein Text mehr markierbar, siehe Einleitung).

## MT-S6: Sicherungskopie der Originaldatei nach dem Schwärzen

**Beispieldateien:** `Teil_A_1_Seite.pdf`

**Voraussetzungen:** Eine einseitige PDF-Datei (`Teil_A_1_Seite.pdf`) wurde im Hauptfenster über **📂 Öffnen** geöffnet (nicht als .belegtool, nicht per Doppelklick – ein einseitiges PDF öffnet dann im PDF-Tool, das nicht schwärzt) und darin wie in MT-S1 Schritte 1–3 im Original geschwärzt; der Ergebnisdialog ist noch offen (MT-S1 Schritte 4–5 hier nicht ausführen – sonst ist schon gespeichert).

**Schritte:**
1. In der Hinweisliste den Eintrag zur Sicherungskopie lesen (nennt `<Datei>.original.bak`).
2. Den Ergebnisdialog mit **Schließen** schließen, dann **💾 Speichern** wählen und die Frage „Originaldatei überschreiben?“ bestätigen.
3. Im Ordner der Datei nachsehen, ob eine `.original.bak`-Datei entstanden ist.
4. Eine **frische Kopie** von `Teil_A_1_Seite.pdf` aus dem Testpaket in einen leeren Ordner legen (die gespeicherte Datei aus Schritt 2 ist jetzt eine BelegTool-Datei, für sie gibt es keine Sicherungskopie). Diese Kopie über **📂 Öffnen** öffnen, schwärzen, im Ergebnisdialog des Schwärzens **Sicherungskopie beim Speichern weglassen…** wählen und die Warnung bestätigen, dann speichern und die Frage „Originaldatei überschreiben?“ bestätigen.

**Erwartet:** Nach Schritt 3 liegt die `.original.bak` mit der **ungeschwärzten** Fassung neben der Datei – sie muss selbst gelöscht werden. In Schritt 4 schließt sich der Ergebnisdialog nach dem Bestätigen, oben, direkt unter der Werkzeugleiste, erscheint die Meldung „✓ Beim Speichern wird keine Sicherungskopie der Originaldatei angelegt.“ Die Frage beim Speichern sagt „Es wird keine Sicherungskopie angelegt.“ Nach dem Speichern liegt neben der frischen Kopie keine `.original.bak`; die ungeschwärzte Fassung ist danach nicht mehr wiederherstellbar. Die Auswahl gilt nur für diese geöffnete Datei und wird beim erneuten Öffnen vergessen.

## MT-S7: Beschädigter Seitenbaum

**Beispieldateien:** `Schwaerzen_Seitenbaum_defekt.pdf`

**Schritte:**
1. Eine PDF-Datei mit beschädigtem Seitenbaum (dieselbe Seite doppelt eingetragen) öffnen und eine Seite schwärzen.

**Erwartet:** Die Schwärzung wird mit der Meldung „Der Seitenbaum des PDFs ist fehlerhaft … Es wurde nichts geschwärzt.“ abgelehnt; es entsteht weder eine geschwärzte Fassung noch eine Änderung am Dokument.

---

## MT-S9: Mehrseitiges PDF direkt geöffnet, dann geschwärzt und gespeichert

**Beispieldateien:** `Schwaerzen_Beispiel_3_Seiten.pdf`

**Voraussetzungen:** Das 3-seitige Beispiel-PDF wird per **Öffnen mit** / Doppelklick direkt geöffnet (es erscheint als neues, noch nicht gespeichertes Dokument).

**Schritte:**
1. Auf Seite 1 einen Balken über den Text ziehen und im Original schwärzen.
2. Die Hinweisliste lesen.
3. Den Ergebnisdialog mit **Schließen** schließen, dann **💾 Speichern** wählen, als Namen die Originaldatei wählen und das Überschreiben bestätigen.
4. Im Ordner der Datei nachsehen.

**Erwartet:**
- Schritt 2: *Nicht offensichtlich:* Obwohl das Dokument „neu“ ist, steht in den Hinweisen, dass beim Speichern über die Originaldatei eine Sicherungskopie `<Datei>.original.bak` mit der **ungeschwärzten** Fassung entsteht (mit vollem Pfad), und dass die Originaldatei bis dahin noch ungeschwärzt ist. Es gibt die Möglichkeit, die Sicherung wegzulassen.
- Schritt 4: Ohne Verzicht liegt die `.original.bak` neben der Datei. Mit Verzicht (nur nach Bestätigung, die Originalfassung ist dann unwiederbringlich weg) gibt es keine.
- Wurde die geöffnete Datei aus einer Teilansicht oder Reparatur-Kopie geschwärzt, steht dort der Hinweis auf die weiteren Fenster; die temporäre Datei der Ansicht wird nach dem Schwärzen gelöscht.
- Ein zweites Schwärzen derselben Seite (weiterer Balken) funktioniert; der erste Balken bleibt.


---

## MT-S10: Mustersuche findet IBAN, E-Mail, Telefon und Geburtsdatum

**Beispieldateien:** `Schwaerzen_Mustersuche.pdf`

**Voraussetzungen:** `Schwaerzen_Mustersuche.pdf` (ein Text-PDF, kein Scan, mit erfundenen Daten) ist als Eintrag importiert: „IBAN DE89 3704 0044 0532 0130 00“, eine E-Mail-Adresse, „Telefon (0721) 1234-0 / (0721) 1234-99“ und „geb. 12.03.1980“. Zusätzlich eine Rechnungsnummer und ein Rechnungsdatum ohne „geb.“.

**Schritte:**
1. Den Eintrag anklicken, dann **▮ Schwärzen**.
   - Im Bereich „Schwärzen: …“ über der Vorschau steht „Text suchen nach“ mit angehakten Mustern und der Satz „Treffer sind Vorschläge ohne Gewähr auf Vollständigkeit …“.
2. **Treffer suchen** klicken.
   - Liste mit IBAN, E-Mail, Telefonnummer (**ein** Treffer über beide Nummern, vollständig bis „-99“) und Geburtsdatum, alle angehakt. Rechnungsnummer und Rechnungsdatum stehen **nicht** darin.
3. Die Vorschau ansehen.
   - Jeder Treffer hat einen **gelblich durchscheinenden, gestrichelten** Balken (anders als die schwarzen, selbst gezogenen), genau über dem Text und nicht über der Nachbarzeile.
4. Bei einem Treffer den Haken entfernen.
   - Sein Balken verschwindet; darunter steht „Nicht angehakte Treffer werden nicht geschwärzt.“.
5. Den Haken wieder setzen.
   - Der Balken ist wieder da.
6. Bei einem Treffer weiter unten **Anzeigen** klicken.
   - Die Vorschau springt zu seinem Balken.
7. **Auf Original anwenden…** klicken.
   - Der Dialog nennt „Balken aus der Mustersuche: … Die Suche kann Stellen übersehen haben.“. Noch ist nichts geschwärzt.
8. **Unwiderruflich schwärzen** klicken.
   - An allen angehakten Stellen ist ein schwarzer Balken; die Seite ist ein Bild.
9. Den Ergebnisdialog mit **Schließen** schließen, dann **Treffer suchen** erneut klicken.
   - „Keine Treffer gefunden.“ und der Hinweis, dass die Seite keinen Text hat (keine Texterkennung). Das ist richtig.

**Erwartet:** Die Mustersuche liefert Vorschläge; erst die Bestätigung schwärzt. *Nicht offensichtlich:* Nach dem Schwärzen ist die Seite ein Bild, deshalb findet eine zweite Suche nichts mehr.

## MT-S11: Gedrehte, beschnittene und umbrochene Seiten

**Beispieldateien:** `Schwaerzen_gedreht.pdf`, `Schwaerzen_beschnitten.pdf`, `Schwaerzen_umbrochen.pdf`

**Voraussetzungen:** Drei PDFs mit derselben IBAN: Seite um 90° gedreht, Seite mit kleinerem Ausschnitt (CropBox), IBAN über einen Zeilenumbruch auf zwei Zeilen verteilt.

**Schritte:**
1. Jedes PDF importieren und die Mustersuche starten.
2. Je Treffer die Stelle in der Vorschau ansehen.

**Erwartet:**
- Der Balken sitzt auf der **angezeigten** Seite genau über der IBAN (gedreht und beschnitten wie angezeigt).
- Die umbrochene IBAN ist **ein** Treffer mit **zwei** Balken (je Zeile einer); beim Schwärzen werden beide schwarz.

## MT-S12: Gescannte Seiten (keine Texterkennung)

**Beispieldateien:** `Schwaerzen_Text_und_Scan.pdf`

**Voraussetzungen:** Ein PDF mit 2 Seiten: Seite 1 mit Text und einer IBAN, Seite 2 ein Scan (nur ein Bild) mit einer IBAN darauf.

**Schritte:**
1. Eintrag auswählen und die Mustersuche starten.
2. Den Hinweis lesen.

**Erwartet:**
- Nur die IBAN auf Seite 1 wird gefunden.
- Ein Hinweis nennt **Seite 2** als „ohne Textebene“: dort wurde kein Text gefunden, und es gibt **keine Texterkennung (OCR)**; diese Seite muss von Hand geschwärzt werden. *Nicht offensichtlich:* Der Hinweis erscheint auch dann, wenn auf der Seite für das Auge eine IBAN zu sehen ist.

## MT-S13: Suche bei unlesbarer oder riesiger Datei

**Beispieldateien:** `Rechnung_mit_Vorspann.pdf`, `Grosses_Dokument_120_Seiten.pdf`

**Voraussetzungen:** Ein beschädigtes PDF (`Rechnung_mit_Vorspann.pdf`, nach Reparatur-Angebot geöffnet) oder ein langes PDF (`Grosses_Dokument_120_Seiten.pdf`; für das Zeitlimit braucht es eines mit mehreren hundert Seiten, das liegt nicht im Testpaket).

**Schritte:**
1. Mustersuche starten.

**Erwartet:**
- Entweder die Treffer kommen, oder es erscheint eine **sichtbare Fehlermeldung mit Grund** (nicht lesbar, Zeitlimit, zu viele Treffer). *Nicht offensichtlich:* Bei Zeitlimit oder zu vielen Treffern gibt es bewusst **keine** Teilergebnisse, damit niemand eine unvollständige Liste für vollständig hält; die Suche lässt sich auf einzelne Muster einschränken.
- Nichts im Dokument ändert sich durch die Suche (kein Rückgängig-Schritt, nicht „geändert“ markiert).

## MT-S14: IBAN mit ungewöhnlichen Trennzeichen, Kleinschreibung und Tippfehler

**Beispieldateien:** `Schwaerzen_IBAN_Varianten.pdf`

**Voraussetzungen:** Ein Text-PDF mit erfundenen Daten, auf getrennten Zeilen: (a) die IBAN „DE89 3704 0044 0532 0130 00“ mit Bindestrichen zwischen den Gruppen (schmale Leerzeichen, aus Word kopiert, wirken genauso), (b) dieselbe IBAN in Kleinbuchstaben „de89 …“, (c) eine IBAN mit absichtlich falscher letzter Ziffer „DE89 3704 0044 0532 0130 01“, danach „Tel 0721 1234567“, (d) „IBAN DE89 3704 0044 0532 0130 00 Tel 0721 1234567“.

**Schritte:**
1. Eintrag auswählen und die Mustersuche starten (alle Muster).
2. Die Trefferliste ansehen.

**Erwartet:**
- (a), (b) und (d): Die IBAN steht in der Liste, jeweils als **ein** Treffer über die ganze Zeichenfolge. In (d) steht die Telefonnummer **zusätzlich** als eigener Treffer.
- (c): *Nicht offensichtlich:* Die IBAN mit falscher Prüfziffer wird **nicht** vorgeschlagen (sie ist keine gültige IBAN) und ihre Ziffern erscheinen auch **nicht** als „Telefonnummer“; die Telefonnummer dahinter steht aber in der Liste. Ein Tippfehler in einer IBAN muss deshalb von Hand gefunden werden.
- Auch Punkte oder Schrägstriche als Trennzeichen und „DE 89 …“ werden erkannt. Nicht erkannt werden (bekannte Grenzen): IBAN in Vollbreiten-Schrift, auf Tabellenspalten mit anderem Text dazwischen verteilt, Länder, die nicht in der IBAN-Tabelle stehen.

## MT-S15: Treffer außerhalb der sichtbaren Seitenfläche

**Beispieldateien:** `Schwaerzen_IBAN_ausserhalb.pdf`, `Schwaerzen_IBAN_halb_sichtbar.pdf`

**Voraussetzungen:** Ein PDF, dessen Seite so beschnitten ist (CropBox), dass die IBAN-Zeile außerhalb des angezeigten Ausschnitts liegt (in der Vorschau nicht zu sehen), und ein zweites PDF, bei dem nur die halbe IBAN-Zeile sichtbar ist.

**Schritte:**
1. Erstes PDF: Mustersuche starten.
2. Zweites PDF: Mustersuche starten und den Treffer ansehen.

**Erwartet:**
- Erstes PDF: Es gibt **keinen** Treffer zum Schwärzen; stattdessen erscheint ein Hinweis, dass ein Treffer außerhalb der sichtbaren Seitenfläche liegt und nicht abgedeckt werden kann (mit der Seitenzahl). *Nicht offensichtlich:* Der Text steckt weiter in der Datei und gilt **nicht** als geschwärzt, solange die Seite nicht in ein Bild umgewandelt wird.
- Zweites PDF: Der Balken deckt den sichtbaren Teil ab und ragt nicht über den Seitenrand hinaus.

## MT-S16: Grenzen der Suche (viele Treffer, riesige Seite)

**Voraussetzungen:** *Diese Dateien liegen nicht im Testpaket (sehr groß bzw. absichtlich schädlich).* (a) Ein PDF mit mehr als 2000 Telefonnummern oder E-Mail-Adressen auf einer Seite, (b) ein PDF mit mehreren tausend elfstelligen Rechnungsnummern und einer gültigen Steuer-ID ganz am Ende, (c) ein PDF mit einer extrem aufgeblähten Seite (sehr großer Seiteninhalt, z. B. eine Testdatei „Dekompressionsbombe“).

**Schritte:**
1. Jede Datei auswählen und die Mustersuche starten.

**Erwartet:**
- (a): Sichtbare Fehlermeldung „Zu viele Treffer …“ (keine Teilliste); die Suche mit nur einem Muster funktioniert, wenn dessen Treffer unter dem Limit liegen.
- (b): Die Steuer-ID am Ende wird **gefunden**; die Rechnungsnummern verstopfen die Suche nicht (frühere Fassung hat nach 5000 Kandidaten stillschweigend aufgehört).
- (c): Die Suche meldet **schnell** (wenige Sekunden) „Eine Seite enthält zu viel entpackten Inhalt …“; die Anwendung bleibt bedienbar (die Vorschau anderer Einträge hängt nicht).

## MT-S17: Ausgefülltes Formular und Textanmerkung

**Beispieldateien:** `Schwaerzen_Formular_IBAN.pdf`, `Teil_A_1_Seite.pdf`

**Voraussetzungen:** Ein PDF mit ausgefülltem Formularfeld (`Schwaerzen_Formular_IBAN.pdf`, erfundene IBAN) und eines mit einer IBAN, die im PDF-Tool mit „✎ Text“ hinzugefügt wurde (dazu `Teil_A_1_Seite.pdf` importieren, per Rechtsklick **Im PDF-Tool öffnen**, mit „✎ Text“ „IBAN DE89 3704 0044 0532 0130 00“ schreiben, speichern und **das PDF-Tool-Fenster schließen** – solange es offen ist, lehnt das Hauptfenster das Schwärzen ab, siehe MT-S4).

**Schritte:**
1. `Schwaerzen_Formular_IBAN.pdf` importieren (`Teil_A_1_Seite.pdf` ist schon da).
2. Den Eintrag `Schwaerzen_Formular_IBAN.pdf` anklicken, **▮ Schwärzen**, **Treffer suchen**, dann **Auf Original anwenden…** und **Unwiderruflich schwärzen** klicken.
3. Den Ergebnisdialog mit **Schließen** schließen, dann den Eintrag `Teil_A_1_Seite.pdf` anklicken und dort dieselben Klicks wiederholen: **▮ Schwärzen**, **Treffer suchen**, **Auf Original anwenden…**, **Unwiderruflich schwärzen**.
4. Den Ergebnisdialog mit **Schließen** schließen.

**Erwartet:**
- Die IBAN wird in beiden Fällen gefunden, der Balken liegt über dem Feld bzw. dem Text.
- Nach dem Schwärzen ist der Wert weg (die Seite ist ein Bild; im PDF-Tool lässt sich das Feld nicht mehr anklicken, siehe Einleitung).

## MT-S18: Scan mit Seitenzahl, Stempel

**Beispieldateien:** `Schwaerzen_Scan_mit_Seitenzahl.pdf`, `Schwaerzen_Stempel.pdf`

**Voraussetzungen:** Ein Scan-PDF, bei dem nur eine Seitenzahl als echter Text darauf liegt, und ein PDF mit einer Stempel-Anmerkung.

**Schritte:**
1. Jedes PDF importieren und die Mustersuche starten.
2. Die Hinweise lesen.

**Erwartet:**
- Beim Scan nennt ein Hinweis die Seite wegen des großflächigen Bildes; sie gilt **nicht** als durchsucht.
- Beim Stempel nennt ein Hinweis die Seite, weil die Anmerkung nicht durchsucht werden kann.


## MT-S19: Beschriftung neben einem Formularfeld

**Beispieldateien:** `Schwaerzen_Formular_Geburtsdatum.pdf`

**Voraussetzungen:** Ein PDF-Formular, bei dem „Geburtsdatum:“ als normaler Text links neben einem ausgefüllten Feld steht (erfundenes Datum).

**Schritte:**
1. Das PDF importieren und die Mustersuche starten.
2. Treffer und Hinweise lesen.

**Erwartet:**
- Das Geburtsdatum im Feld wird als Treffer angeboten.
- Zusätzlich nennt ein Hinweis die Seite, weil Geburtsdatum, BIC und Steuernummer in Feldern nur mit erkennbarer Beschriftung gefunden werden. Die Seite selbst prüfen.

## MT-S20: Muster auswählen, nur mit der Tastatur

**Beispieldateien:** `Schwaerzen_Mustersuche.pdf`

**Voraussetzungen:** wie MT-S10, Schwärzen-Modus an, noch nicht gesucht.

**Schritte:**
1. Mit **Tab** zu den Mustern gehen und mit der **Leertaste** alle abwählen.
   - „Treffer suchen“ ist grau, daneben „Kein Muster ausgewählt.“.
2. Nur „IBAN“ mit der Leertaste anhaken, mit **Tab** zu **Treffer suchen**, **Enter**.
   - Nur die IBAN wird gefunden.
3. Mit **Tab** zum Haken des Treffers, **Leertaste**.
   - Der Balken verschwindet und kommt beim nächsten Druck wieder.

**Erwartet:** Die ganze Mustersuche ist ohne Maus bedienbar.

## MT-S21: Dokument ändert sich nach der Suche

**Beispieldateien:** `Schwaerzen_Mustersuche.pdf`, `Teil_A_1_Seite.pdf`

**Voraussetzungen:** wie MT-S10, zusätzlich ist `Teil_A_1_Seite.pdf` als zweiter Eintrag importiert; den Eintrag `Schwaerzen_Mustersuche.pdf` **vor** dem Schwärzen-Modus einmal drehen (damit es einen Schritt zum Rückgängigmachen gibt); dann **▮ Schwärzen**, **Treffer suchen**, Treffer stehen in der Liste.

**Schritte:**
1. **Alle Treffer abwählen** klicken.
   - Die Balken sind weg, die Trefferliste bleibt; **↶ Rückgängig** in der Werkzeugleiste ist jetzt wieder anklickbar (solange Balken liegen, ist es grau).
2. In der Werkzeugleiste **↶ Rückgängig** klicken.
   - Der Eintrag dreht sich zurück; die Trefferliste ist weg; „Der Beleg wurde geändert – das Suchergebnis wurde verworfen. Bitte erneut suchen.“.
3. Erneut **Treffer suchen**, dann sofort einen anderen Eintrag anklicken.
   - Kommt die Rückfrage „… Trotzdem verwerfen?“ (die Suche war schon fertig, ihre Treffer liegen als Balken), mit **OK** beantworten. Der Schwärzen-Modus endet; beim anderen Eintrag erscheinen keine fremden Balken.

**Erwartet:** Ein veralteter Suchlauf wird verworfen, nie auf ein geändertes Dokument angewendet.

## MT-S22: Schrift ohne Zeichenzuordnung

**Voraussetzungen:** *Nicht im Testpaket (eine solche Schrift lässt sich hier nicht erzeugen).* Ein PDF, in dem sich sichtbarer Text nicht markieren und kopieren lässt, ohne dass Zeichensalat entsteht (Schrift ohne ToUnicode).

**Schritte:**
1. Mustersuche starten.
   - Ein Hinweis „Ein Teil der Schrift lässt sich nicht in Text übersetzen …“ mit der Seitenzahl, auch wenn „Keine Treffer gefunden.“ dasteht.

**Erwartet:** *Nicht offensichtlich:* „Keine Treffer“ heißt hier nicht „nichts Vertrauliches“; der Hinweis zur Schrift ist maßgeblich.

## MT-S23: Noch einmal suchen behält die Auswahl

**Beispieldateien:** `Schwaerzen_Mustersuche.pdf`

**Voraussetzungen:** wie MT-S10, Treffer stehen in der Liste.

**Schritte:**
1. Beim IBAN-Treffer den Haken entfernen.
   - Sein Balken verschwindet.
2. Den Balken eines anderen Treffers mit der Maus verschieben.
   - Er bleibt an der neuen Stelle.
3. Bei den Mustern alles außer „IBAN“ abwählen, **Treffer suchen**.
   - Die anderen Treffer und ihre Balken stehen noch da (der verschobene bleibt verschoben); die IBAN ist weiterhin **nicht** angehakt.
4. **Auf Original anwenden…** klicken.
   - Der Dialog zeigt unter „Hinweise der Mustersuche“ dieselben Hinweise wie die Leiste (bei einem Dokument mit Hinweisen).
5. **Abbrechen** klicken.
   - Nichts ist geschwärzt.

**Erwartet:** Eine neue Suche überschreibt Ihre Auswahl nicht; sie fügt nur hinzu.

## MT-S24: Die Kopie trägt das Original mit (Speichern und Export)

**Beispieldateien:** `Schwaerzen_Beispiel_3_Seiten.pdf`

**Voraussetzungen:** wie MT-S1, ein Balken liegt auf Seite 1; **Als Kopie schwärzen** wurde ausgeführt (siehe MT-S2), das Dokument hat jetzt das Original und „… (geschwärzt)“.

**Schritte:**
1. **💾 Speichern** wählen, einen Namen vergeben (nur zur Ansicht, die Datei nicht weitergeben).
   - Die Datei wird gespeichert.
2. Die gespeicherte Datei erneut öffnen und beide Einträge ansehen.
   - Beide sind da: das Original zeigt den Text, die Kopie den schwarzen Balken.
3. Den Eintrag „… (geschwärzt)“ markieren, **⬇ Export PDF** wählen und die exportierte PDF öffnen.
   - Nur die Kopie ist darin, mit Balken.

**Erwartet:** *Nicht offensichtlich:* Das ungeschwärzte Original bleibt als eigener Eintrag im Dokument und geht beim Speichern, beim Export **des ganzen Dokuments** und bei der Ablage nach DATEV mit. Wer die Datei weitergibt, muss das Original vorher selbst löschen. Erst ein Export nur der markierten Kopie (Schritt 3) lässt es weg.

## MT-S25: Warnung bei „Als Kopie schwärzen“ (Hinweistext)

**Beispieldateien:** `Schwaerzen_Beispiel_3_Seiten.pdf`

**Voraussetzungen:** wie MT-S1, ein Balken liegt auf Seite 1.

**Schritte:**
1. Im Bereich „Schwärzen: …“ über der Vorschau den Hinweis mit „⚠“ lesen.
   - Er sagt, dass das ungeschwärzte **Original im Dokument bleibt**, auch beim Speichern, beim Export und bei der Ablage nach DATEV.
2. **Als Kopie schwärzen** wählen.
   - Der Ergebnisdialog zeigt denselben Hinweis noch einmal.

**Erwartet:** *Nicht offensichtlich:* Das Original bleibt als eigener Eintrag im Dokument und geht beim Speichern, beim Export und bei der Ablage in DATEV mit. Wer die Datei weitergibt, muss das Original vorher selbst löschen.

## MT-S26: Wortlaut nach dem Schwärzen („Selbstprüfung“)

**Beispieldateien:** `Schwaerzen_Beispiel_3_Seiten.pdf`

**Voraussetzungen:** wie MT-S1.

**Schritte:**
1. Einen Balken über den vertraulichen Text ziehen, aber **absichtlich daneben** (der Text bleibt zum Teil sichtbar).
2. **Auf Original anwenden…**, dann **Unwiderruflich schwärzen** klicken.
   - Die Meldung lautet „… wurde im Original geschwärzt. Die Selbstprüfung des Aufbaus hat bestanden: Die geschwärzten Seiten sind reine Bilder ohne Text. Ob alles Vertrauliche abgedeckt ist, prüft sie nicht – bitte das Ergebnis selbst ansehen.“
3. Den Ergebnisdialog mit **Schließen** schließen, dann Seite 1 ansehen.
   - Der danebenliegende Teil des Textes ist weiterhin lesbar.

**Erwartet:** *Nicht offensichtlich:* Die Meldung „Selbstprüfung bestanden“ erscheint trotzdem. Die Selbstprüfung prüft nur die Struktur der Ergebnisdatei (Seitenzahl, Bildseiten ohne Text), nicht, ob ein bestimmter Inhalt weg ist. Der Text darf nicht den Eindruck einer inhaltlichen Prüfung erwecken.
