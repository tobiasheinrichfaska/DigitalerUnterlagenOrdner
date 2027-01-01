# 09 — PDF-Tool (Text hinzufügen, Formulare ausfüllen)

Das PDF-Tool ist die zweite Arbeitsfläche: Es öffnet **ein einzelnes PDF** in einem eigenen Fenster – mit markierbarem Text und ausfüllbaren Formularfeldern –, lässt **Text hinzufügen** und speichert das Ergebnis in den Eintrag zurück.

---

## MT-50: Dokument im PDF-Tool öffnen – ein Ordner geht nicht

**Ab Version:** 3.10.0

**Beispieldateien:** `Beispielmappe.belegtool`

**Voraussetzungen:** BelegTool ist gestartet; `Beispielmappe.belegtool` ist geöffnet.

**Schritte:**
1. Rechtsklick auf ein **Dokument**, z. B. `Telefon_2025-01.pdf`.
2. Auf **Im PDF-Tool öffnen** klicken.
3. Im Hauptfenster versuchen, dasselbe Dokument zu drehen (**↻**) oder zu löschen (**Entf**), außerdem **↶ Rückgängig** zu klicken.
4. Das PDF-Tool-Fenster schließen. Rechtsklick auf einen **Ordner**.

**Erwartet:**
- Schritt 2: Ein **neues Fenster** zeigt das PDF; oben stehen die Schaltflächen **✎ Text** und **💾 Speichern**. Der Text lässt sich mit der Maus markieren.
- Schritt 3: Solange das Dokument im PDF-Tool offen ist, ist es im Hauptfenster **gesperrt** – Drehen, Aufteilen, Zusammenführen, Komprimieren und Löschen werden abgelehnt (auch das Löschen/Zusammenführen eines Ordners, der das Dokument enthält). Außerdem sind **↶ Rückgängig** und **↷ Wiederholen** (auch Strg+Z/Strg+Y) für das ganze Fenster gesperrt, bis das PDF-Tool-Fenster geschlossen ist. Die Meldung lautet „Dieser Eintrag wird gerade im PDF-Tool bearbeitet und kann nicht gleichzeitig geändert werden.“
- Schritt 4: Im Kontextmenü eines Ordners **fehlt** der Eintrag **Im PDF-Tool öffnen** – ein Ordner hat kein eigenes PDF. Der Eintrag ist nicht ausgegraut, sondern nicht vorhanden.

---

## MT-51: Text hinzufügen und zurückspeichern

**Ab Version:** 3.10.0

**Beispieldateien:** `Beispielmappe.belegtool`

**Voraussetzungen:** BelegTool ist gestartet; `Beispielmappe.belegtool` ist geöffnet; ein Dokument ist im PDF-Tool geöffnet (wie in MT-50).

**Schritte:**
1. Auf **✎ Text** klicken.
2. Auf die Seite klicken und eine Notiz eintippen, z. B. „Geprüft 27.06.“.
3. Auf **💾 Speichern** klicken (oder **Strg+S** drücken) und den Statustext rechts in der Leiste beobachten.
4. Das PDF-Tool-Fenster schließen und im Hauptfenster das Dokument ansehen.

**Erwartet:**
- Schritt 1: **✎ Text** ist hervorgehoben (aktiv).
- Schritt 2: Der Klick setzt ein Textfeld, das sich beschreiben und verschieben lässt.
- Schritt 3: Der Statustext wechselt von **„Speichern…“** zu **„Gespeichert ✓“**. Erscheint stattdessen eine Fehlermeldung, bitte ihren Wortlaut notieren.
- Schritt 4: Das Hauptfenster zeigt **ungespeicherte Änderungen („•“)** – der Eintrag hat das bearbeitete PDF als neuen Inhalt übernommen. Nach dem Schließen des PDF-Tool-Fensters nimmt **↶ Rückgängig** das zurück; erst **💾** im Hauptfenster schreibt die Änderung in die `.belegtool`-Datei.

---

## MT-52: Hinzugefügten Text später weiterbearbeiten

**Ab Version:** 3.10.0

**Beispieldateien:** `Beispielmappe.belegtool`

**Voraussetzungen:** MT-51 ist durchgeführt: Text wurde hinzugefügt und gespeichert.

**Schritte:**
1. **Dasselbe** Dokument erneut per Rechtsklick → **Im PDF-Tool öffnen** öffnen.
2. Auf **✎ Text** klicken und die frühere Notiz anklicken.

**Erwartet:**
- Der früher hinzugefügte Text steht **weiterhin auf der Seite** und ist **weiter bearbeitbar** – Wortlaut ändern, verschieben oder löschen. Er wurde als echte Textanmerkung gespeichert und nicht ins Seitenbild eingebrannt.

**Hinweis:** Wird das Dokument anschließend im Hauptfenster **komprimiert**, wird die Seite neu als Bild erzeugt – der hinzugefügte Text ist dann Teil des Bildes und nicht mehr bearbeitbar. Text deshalb vor dem Komprimieren fertigstellen.

---

## MT-53: Formularfeld ausfüllen und speichern

**Ab Version:** 3.10.0

**Beispieldateien:** `Formular_Antrag.pdf`

**Voraussetzungen:** BelegTool ist gestartet; `Formular_Antrag.pdf` ist importiert (ausfüllbares Formular mit fünf Textfeldern und einem Kontrollkästchen).

**Schritte:**
1. Rechtsklick auf den Eintrag → **Im PDF-Tool öffnen**.
2. In das Feld **Name** klicken und einen Wert eintippen; das Kästchen **Belege liegen bei** anhaken.
3. Auf **💾 Speichern** klicken, das Fenster schließen und den Eintrag erneut im PDF-Tool öffnen.

**Erwartet:**
- Die Felder nehmen Eingaben an.
- Nach Speichern und erneutem Öffnen stehen die Werte **weiterhin in den Feldern** und lassen sich weiter ändern. Der Statustext zeigte **„Gespeichert ✓“**.

## MT-54: Link in einem PDF öffnet den Browser – nie das Programmfenster

Ein Klick auf einen Link im PDF-Tool darf das BelegTool-Fenster nicht verlassen; die Seite öffnet im normalen Browser.

**Ab Version:** 3.11.4

**Beispieldateien:** `Rechnung_mit_Link.pdf`

**Voraussetzungen:** BelegTool ist gestartet; `Rechnung_mit_Link.pdf` ist importiert.

**Schritte:**
1. Rechtsklick auf den Eintrag → **Im PDF-Tool öffnen**.
2. Auf den blauen Link **„Mehr dazu: https://example.com/“** klicken.

**Erwartet:**
- Die Seite öffnet im **Standard-Browser** (neues Browserfenster oder neuer Tab).
- Das PDF-Tool-Fenster zeigt **weiterhin das PDF** – es navigiert nicht zur Internetseite und verliert keine ungespeicherten Eingaben.
- *Nicht offensichtlich:* Das ist eine Sicherheitsmaßnahme. Würde die Internetseite im Programmfenster laden, bekäme sie Zugriff auf die interne Programmschnittstelle. Vor Version 3.11.4 navigierte der Klick das Fenster – bitte als Fehler melden, falls das wieder passiert.

---

## MT-55: Zoom und Seitennavigation im PDF-Tool

**Beispieldateien:** `Rechnung_5_Seiten.pdf`

**Voraussetzungen:** BelegTool ist gestartet; `Rechnung_5_Seiten.pdf` ist importiert und per Rechtsklick → **Im PDF-Tool öffnen** geöffnet.

**Schritte:**
1. Zweimal auf **＋** klicken.
2. Auf **−** klicken.
3. Auf **Seitenbreite** klicken.
4. Mit **Strg + Mausrad** über der Seite zoomen.
5. Auf **▼** klicken, danach auf **▲**.
6. In das Seitenfeld `4` eintippen und **Enter** drücken.

**Erwartet:**
- Schritt 1–2: Die Seite wird größer bzw. kleiner; die Prozentzahl zwischen **−** und **＋** ändert sich mit.
- Schritt 3: Die Seite ist so breit wie das Fenster.
- Schritt 4: Gezoomt wird um die Stelle unter dem Mauszeiger.
- Schritt 5: Es geht eine Seite vor und wieder zurück; das Seitenfeld zeigt die aktuelle Seite, daneben steht **/ 5**.
- Schritt 6: Seite 4 wird angezeigt.
- *Nicht offensichtlich:* Zoomen und Blättern gelten nicht als Änderung – ein Klick auf **💾 Speichern** meldet „Keine Änderungen zu speichern.“

**Hinweis:** Erst in Versionen **nach 3.11.4** enthalten. Mit einer älteren Version bitte „Nicht durchführbar“ ankreuzen.

---

## MT-56: Ausgefüllte Formularfelder bleiben beim Zusammenführen, Aufteilen und Exportieren sichtbar

**Ab Version:** 3.11.4

**Beispieldateien:** `Formular_Antrag.pdf`

**Voraussetzungen:** BelegTool ist gestartet. `Formular_Antrag.pdf` ist **zweimal** importiert.

**Schritte:**
1. Rechtsklick auf den ersten Eintrag → **Im PDF-Tool öffnen**, in das Feld **Name** `Erster Antrag` tippen, **💾 Speichern**, das Fenster schließen.
2. Beim zweiten Eintrag genauso vorgehen, mit `Zweiter Antrag`.
3. Beide Einträge markieren (**Strg + Klick**), Rechtsklick → **Zusammenführen → 1 PDF (2)**.
4. Den neuen Eintrag anklicken und die Vorschau beider Seiten ansehen.
5. Auf **⬇ Export PDF** klicken, **Exportieren** wählen, speichern und die Datei in Microsoft Edge öffnen.
6. In BelegTool den Eintrag per Rechtsklick → **Aufteilen ▸** in einzelne Seiten aufteilen und beide Teile ansehen.

**Erwartet:**
- Schritt 4: Seite 1 zeigt `Erster Antrag`, Seite 2 zeigt `Zweiter Antrag` – kein Feld ist leer und kein Wert wurde auf die andere Seite übertragen.
- Schritt 5: Die exportierte Datei zeigt dieselben Werte.
- Schritt 6: Jeder Teil zeigt seinen eigenen Wert.
- *Nicht offensichtlich:* Gleich benannte Felder der zweiten Datei bekommen intern den Zusatz `_2`, damit beide Werte getrennt bleiben.

**Hinweis:** Erst in Versionen **nach 3.11.4** enthalten. **Komprimieren** brennt die sichtbaren Werte ins Seitenbild ein; danach lassen sich die Felder nicht mehr ändern.
