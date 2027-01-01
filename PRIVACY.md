<!--
Entwurf 2026-11-29 – Eigentümer prüft final.
Aussagen nur soweit im Code belegt (Audit R6-P7). Bewusst weggelassen: Aussagen zu
WebView2-Daten (unter Windows nicht verifiziert) sowie zu automatischer Bereinigung von
Backups/Temp-Dateien. Datum und beide Sprachfassungen gemeinsam ändern.
-->

# Privacy Policy — BelegTool / DigitalerUnterlagenOrdner

_Last updated / Stand: 2026-11-29 (Entwurf)_

**Responsible:** Tobias Heinrich · tobias.a.w.heinrich@gmail.com

---

## Deutsch

BelegTool ("die App") ist eine **Windows-Desktop-Anwendung**, die Ihre Dokumente
(PDFs, Scans, Fotos, Office-Dateien, E-Mails) **auf Ihrem Gerät** verarbeitet.

- **Keine Datenerhebung durch den Anbieter:** Die App überträgt keine Daten an Server
  des Anbieters. Es gibt **keine Benutzerkonten, keine Telemetrie, keine
  Analyse-/Tracking-Dienste und keine Werbung**.
- **Dateizugriff:** Die App liest und schreibt die Dateien und Ordner, die Sie selbst
  auswählen (einschließlich Netzlaufwerken/Netzwerkfreigaben), um ihre Funktion zu
  erfüllen (Importieren, Ordnen, Komprimieren, Exportieren, Speichern). Beim Speichern
  können neben der Zieldatei Hilfsdateien (`.bak`, `.wip`, `.tmp-…`) entstehen.
- **Sicherungskopie des Originals (`<Datei>.original.bak`):** Überschreiben Sie eine
  direkt geöffnete einfache PDF-Datei (keine `.belegtool`-Datei, kein DATEV-Checkout)
  beim Speichern oder Exportieren, kopiert die App nach Ihrer Bestätigung zuvor die
  bisherige Fassung als `<Datei>.original.bak` (bei weiteren Sicherungen `.original-2.bak`
  usw.) in **denselben Ordner** (auch auf Netzlaufwerken). Haben Sie die Datei vorher
  **geschwärzt**, enthält diese Sicherung die **ungeschwärzte** Fassung. Die App löscht
  diese Dateien nie selbst; Sie müssen sie von Hand löschen oder weitergeben. Die
  Sicherung kann nach einer Schwärzung für die geöffnete Datei ausdrücklich weggelassen
  werden (dann ist die ungeschwärzte Fassung nicht wiederherstellbar). Weitere Kopien
  ungeschwärzter Inhalte können in älteren Sicherungen, im Arbeitsspeicher, bei DATEV
  (die dort abgelegte Fassung, `datev_backups`) und bei „Als Kopie schwärzen“ im selben Dokument
  (dort bleibt das Original bis zum Löschen erhalten) liegen.
- **Lokale Programmdateien:** Die App legt in Ihrem Benutzerprofil Einstellungen ab
  (`%APPDATA%\DigitalerUnterlagenOrdner\settings.json`, `window.json`, z. B.
  Fenstergröße und Einstellungen wie der DATEV-Modus). Für Import, Export und Vorschau
  legt sie vorübergehend Dateien im Windows-Temp-Ordner an; nach einem Programmabsturz
  können solche Dateien liegen bleiben. Bei der Version aus dem Microsoft Store legt
  Windows die Ordner des Benutzerprofils in der Regel unter
  `%LOCALAPPDATA%\Packages\<Ordner der App>\LocalCache` ab.
- **Diagnosedateien:** Zur Fehleranalyse schreibt die App kleine Textprotokolle
  (`belegtool_startup.log`, `belegtool_diag.log`, neben der Programmdatei oder in Ihrem
  Benutzerprofil bzw. im Temp-Ordner). Sie können Dateipfade und, bei DATEV-Nutzung,
  Benutzer-/Computernamen und Kennungen enthalten. Sie werden nicht automatisch
  übertragen und können von Ihnen jederzeit gelöscht werden. Ein ausführlicheres
  Protokoll (`%LOCALAPPDATA%\PDF-Storage\pdf_tool.log`) wird nur geschrieben, wenn die
  Umgebungsvariable `PDF_TOOL_LOG_LEVEL` gesetzt ist.
- **Optionaler DATEV-Modus (standardmäßig aus):** Wenn Sie ihn aktivieren, verbindet
  sich die App mit dem in `datev.config.json` konfigurierten DATEVconnect-Server
  (Anmeldung über Windows-SSO), liest die Mandantenliste und legt Dokumente dort ab
  bzw. überschreibt sie, nur auf Ihre Aktion hin. Vor dem Zurückschreiben wird eine
  Sicherungskopie des Serverdokuments lokal in Ihrem Benutzerprofil
  (`datev_backups`) abgelegt. Für diesen Server und die dort gespeicherten Daten sind
  Ihre Organisation bzw. DATEV verantwortlich, nicht der Anbieter der App.
- **Keine Übertragung Ihrer Inhalte an den Anbieter oder Dritte**, außer im DATEV-Modus
  an den von Ihnen konfigurierten Server. Links in der Hilfe (z. B. zu GitHub/E-Mail)
  öffnen nur dann Ihren Browser/Ihr Mailprogramm, wenn **Sie** sie anklicken.
- **Installation über den Microsoft Store:** Bei Installation/Nutzung über den Microsoft
  Store kann **Microsoft** standardmäßige Installations-/Nutzungsdaten erheben. Das
  unterliegt der [Microsoft-Datenschutzerklärung](https://privacy.microsoft.com/privacystatement)
  und nicht dem Anbieter dieser App.
- **Kinder:** Die App richtet sich nicht an Kinder und erhebt wissentlich keine Daten
  von Kindern.
- **Änderungen:** Diese Erklärung kann aktualisiert werden; das Datum oben weist die
  jeweils gültige Fassung aus.

Fragen zum Datenschutz: **tobias.a.w.heinrich@gmail.com**

---

## English

BelegTool ("the app") is a **Windows desktop application** that processes your documents
(PDFs, scans, photos, Office files, e-mails) **on your device**.

- **No data collection by the provider:** the app does not transmit data to the
  provider's servers. There are **no user accounts, no telemetry, no analytics/tracking,
  and no advertising**.
- **File access:** the app reads and writes the files and folders you choose (including
  network shares) to perform its function (import, organise, compress, export, save).
  When saving, helper files (`.bak`, `.wip`, `.tmp-…`) may be created next to the target
  file.
- **Backup of the original (`<file>.original.bak`):** if you overwrite a directly
  opened plain PDF (not a `.belegtool` file, not a DATEV checkout) when saving or
  exporting, the app first copies the previous version, after your confirmation, as
  `<file>.original.bak` (`.original-2.bak` etc. for further backups) into the **same
  folder** (also on network shares). If you **redacted** the file beforehand, this backup
  holds the **unredacted** version. The app never deletes these files itself; delete or
  hand them on deliberately. After a redaction the backup can explicitly be skipped for
  the opened file (the unredacted version is then not recoverable). Other copies of
  unredacted content may exist in older backups, in memory, at DATEV (the version filed
  there, `datev_backups`) and, with "Redact as copy", in the same document (the original stays
  there until you delete it).
- **Local program files:** the app stores settings in your user profile
  (`%APPDATA%\DigitalerUnterlagenOrdner\settings.json`, `window.json`, e.g. window
  geometry and settings such as DATEV mode). For import, export and preview it
  temporarily creates files in the Windows temp folder; after a crash such files may
  remain. For the version from the Microsoft Store, Windows usually keeps the user
  profile folders under `%LOCALAPPDATA%\Packages\<folder of the app>\LocalCache`.
- **Diagnostic files:** for troubleshooting the app writes small text logs
  (`belegtool_startup.log`, `belegtool_diag.log`, next to the program file or in your
  user profile / temp folder). They may contain file paths and, when DATEV is used, user
  and computer names and identifiers. They are not transmitted automatically and you may
  delete them at any time. A more detailed log
  (`%LOCALAPPDATA%\PDF-Storage\pdf_tool.log`) is written only if the environment
  variable `PDF_TOOL_LOG_LEVEL` is set.
- **Optional DATEV mode (off by default):** if you enable it, the app connects to the
  DATEVconnect server configured in `datev.config.json` (Windows SSO sign-in), reads the
  client list, and files or overwrites documents there, only on your action. Before
  writing back, a local backup of the server document is stored in your user profile
  (`datev_backups`). Your organisation or DATEV, not the app's provider, is responsible
  for that server and the data stored on it.
- **No transmission of your content to the provider or third parties**, except in DATEV
  mode to the server you configured. Help links (e.g. GitHub/e-mail) open your
  browser/mail client only if **you** click them.
- **Microsoft Store installs:** when installed/used via the Microsoft Store, **Microsoft**
  may collect standard install/usage data, governed by the
  [Microsoft Privacy Statement](https://privacy.microsoft.com/privacystatement), not by
  the app's provider.
- **Children:** the app is not directed at children and does not knowingly collect data
  from children.
- **Changes:** this policy may be updated; the date above indicates the current version.

Privacy questions: **tobias.a.w.heinrich@gmail.com**
