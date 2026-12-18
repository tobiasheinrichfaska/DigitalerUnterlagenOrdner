// English translations: German source text → English. Keys are the exact German
// strings passed to t(...) in the components. Entries whose value equals the key
// (e.g. 'Status', 'Export PDF') are listed on purpose so coverage is explicit.
export const en = {
  // app shell
  'Kontextmenü': 'Context menu',
  'Verbinde mit Core…': 'Connecting to core…',
  'Arbeite…': 'Working…',
  'Sprache': 'Language',

  // status bar (background activity + cache)
  'Bereit': 'Ready',
  'Komprimiere {n}': 'Compressing {n}',
  'Vorschau lädt {n}': 'Loading preview {n}',
  'Cache füllt': 'Filling cache',
  'Vorschau-Cache · {free} MB frei': 'Preview cache · {free} MB free',
  'Cache {used}/{total} MB · {pages}/{doc} Seiten': 'Cache {used}/{total} MB · {pages}/{doc} pages',
  'Cache vergrößern (+50 MB)': 'Enlarge cache (+50 MB)',
  'Cache verkleinern (−50 MB)': 'Shrink cache (−50 MB)',

  // toolbar
  'Öffnen': 'Open',
  'Neues Fenster': 'New window',
  'Weiteres Dokument in neuem Fenster': 'Another document in a new window',
  'Importieren': 'Import',
  'Speichern': 'Save',
  'Speichern unter…': 'Save as…',
  'Weitere Speicheroptionen': 'More save options',
  'Im PDF-Tool öffnen': 'Open in PDF tool',
  'Export PDF': 'Export PDF',
  // save dialog (compression alternatives)
  'Komprimierungs-Alternativen speichern?': 'Save compression alternatives?',
  '{n} Beleg(e) haben berechnete Komprimierungs-Alternativen.':
    '{n} document(s) have computed compression alternatives.',
  '„Wie geplant" behält die Alternativen in der Datei (größer, beim Öffnen sofort verfügbar). „Original" speichert nur die Basis-Fassung (kleiner; Alternativen werden beim Öffnen neu berechnet).':
    '"As planned" keeps the alternatives in the file (larger, instantly available on reopen). "Original" saves only the base version (smaller; alternatives are recomputed on reopen).',
  'Wie geplant speichern': 'Save as planned',
  'Original speichern': 'Save original',
  'Abbrechen': 'Cancel',
  'Als PDF mit Inhaltsverzeichnis exportieren (Auswahl, sonst das ganze Dokument)':
    'Export as a PDF with table of contents (selection, otherwise the whole document)',
  'Ordner': 'Folder',
  'Rückgängig': 'Undo',
  'Wiederholen': 'Redo',

  // dialogs / notices (frontend)
  'Eine andere Datei öffnen und die ungespeicherten Änderungen verwerfen?':
    'Open another file and discard the unsaved changes?',
  'Gespeichert': 'Saved',
  'PDF exportiert ({count} {entries})': 'PDF exported ({count} {entries})',
  'Eintrag': 'entry',
  'Einträge': 'entries',

  // tree / resize
  'Breite der Baumansicht ziehen': 'Drag to resize the tree pane',

  // preview + zoom
  'Eintrag auswählen für die Vorschau': 'Select a node to preview',
  'Keine Vorschau (Ordner oder leer)': 'No preview (folder or empty)',
  'Seite {page} / {total}': 'Page {page} / {total}',
  '{total} Seiten': '{total} pages',
  'Seite {n}': 'Page {n}',
  'kleiner': 'smaller',
  'größer': 'larger',
  'zurücksetzen': 'reset',

  // OS file-drop overlay
  'Dateien ablegen — auf eine Position im Baum (rein/zwischen) für ein genaues Ziel, sonst in {target}':
    'Drop files — onto a position in the tree (into/between) for a precise target, otherwise into {target}',
  'oberste Ebene': 'top level',

  // drag-ghost (Tree.jsx drop preview)
  'in {target}': 'into {target}',
  '📥 importieren': '📥 import',
  '{n} Einträge': '{n} items',

  // context menu
  'Neuer Ordner': 'New folder',
  'Umbenennen': 'Rename',
  'Neuer Name': 'New name',
  'Aufteilen': 'Split',
  'pro Seite': 'per page',
  'N Seiten pro Eintrag…': 'N pages per node…',
  'pro Seite → neuer Ordner': 'per page → new folder',
  'N Seiten → neuer Ordner…': 'N pages → new folder…',
  'Seiten pro Eintrag:': 'Pages per node:',
  'Ordner anlegen': 'New folder',
  'Aufklappen': 'Expand',
  'Zuklappen': 'Collapse',
  'Alle aufklappen': 'Expand all',
  'Alle zuklappen': 'Collapse all',
  'Status': 'Status',
  'Als PDF exportieren': 'Export as PDF',
  'Auswahl als PDF exportieren ({count})': 'Export selection as PDF ({count})',
  'Löschen': 'Delete',
  'Der Ordner „{name}“ enthält nicht ausgewählte Einträge, die mit einbezogen werden. Fortfahren?':
    'Folder “{name}” contains unselected items that will be included. Continue?',
  '„{name}“: den ganzen Ordner einbeziehen? (Abbrechen = nur die ausgewählten Einträge, Ordner ausschließen)':
    '“{name}”: include the whole folder? (Cancel = only the selected items, exclude the folder)',
  'Nur die ausgewählten Einträge verwenden und „{name}“ ausschließen? (Abbrechen = Vorgang abbrechen)':
    'Use only the selected items and exclude “{name}”? (Cancel = cancel the operation)',
  'Zusammenführen → 1 PDF ({count})': 'Merge → 1 PDF ({count})',
  'In neuen Ordner ({count})': 'Into a new folder ({count})',
  'Name des neuen Ordners': 'Name of the new folder',
  'Neue Gruppe': 'New group',

  // tags
  'Tags': 'Tags',
  'Tags ein-/ausschalten': 'Toggle tags on/off',
  '+ Tag': '+ Tag',
  'Tag entfernen': 'Remove tag',
  'Zu Favoriten': 'Add to favorites',
  'Aus Favoriten entfernen': 'Remove from favorites',
  'Favorit hinzufügen': 'Add favorite',
  '{n} markiert': '{n} selected',
  'nur auf einigen markiert': 'on only some of the selection',

  // tag view bar (search / filtered view / group by tag)
  'Tags suchen…': 'Search tags…',
  'Suche löschen': 'Clear search',
  'Ansicht gefiltert — Umsortieren aus': 'View filtered — restructuring off',
  'Nach Tag gruppieren': 'Group by tag',
  'Nach Tag gruppiert — Umsortieren aus': 'Grouped by tag — restructuring off',
  'Belege nach Tag gruppieren (nur Ansicht)': 'Group documents by tag (view only)',
  'Ohne Tags': 'Untagged',
  'In neuem Fenster öffnen': 'Open in new window',
  'Ansicht in neuem Fenster geöffnet ({count})': 'View opened in a new window ({count})',
  'Ansicht zurücksetzen': 'Reset view',
  'In der gefilterten Ansicht nicht verfügbar': 'Not available in the filtered view',

  // status labels (German display → English; the data keys stay erfasst/…)
  'Erfasst': 'Recorded',
  'Zu erfassen': 'To record',
  'Vorjahr': 'Prior year',
  'Kein Status': 'No status',
  'Status (gesamter Inhalt)': 'Status (entire contents)',
  'Status ({count})': 'Status ({count})',
  'Komprimierung noch nicht entschieden': 'Compression not yet decided',
  'Teils ohne Status': 'Some without status',

  // export dialog
  'PDF exportieren': 'Export PDF',
  'Inhaltsverzeichnis': 'Table of contents',
  'mit anklickbaren Links': 'with clickable links',
  'Stichwortverzeichnis (nach Tags)': 'Tag index',
  'PDF-Lesezeichen (Seitenleiste)': 'PDF bookmarks (sidebar)',
  'In mehrere Dateien aufteilen': 'Split into multiple files',
  'max. Seiten pro Datei': 'max. pages per file',
  'Trennen bei:': 'Break at:',
  'oberste Ordner': 'top-level folders',
  'jeder Ordnergrenze': 'any folder boundary',
  'mitten im Dokument': 'mid-document (by page count)',
  '{n} Dateien': '{n} files',
  'Exportieren': 'Export',
  'Keine Tags im Dokument': 'No tags in the document',

  // help
  'Hilfe': 'Help',
  'Schließen': 'Close',
  'Übersetzungsfehler melden:': 'Report a translation error:',

  // compression controls + method labels
  'JPEG (Graustufen)': 'JPEG (grayscale)',
  'JPEG (Farbe)': 'JPEG (color)',
  'PNG (Graustufen)': 'PNG (grayscale)',
  'Struktur (Farbe erhalten)': 'Structural (color preserved)',
  'Komprimierungs-DPI': 'Compression DPI',
  'Größe der aktuellen Auswahl bei diesem DPI': 'Size of the current choice at this DPI',
  'unkomprimierte Fassung': 'uncompressed version',
  'Komprimierung läuft …': 'Compressing …',
  'bereits komprimiert (keine Quelle)': 'already compressed (no source)',
  'beste': 'best',
  'Lesbarkeit geprüft': 'Readability checked',
  'übernommen': 'applied',
  'Die aktuell angezeigte Komprimierung übernehmen': 'Apply the currently shown compression',
  'rechts drehen': 'rotate right',
  'links drehen': 'rotate left',

  // backend command errors (German is the source; surfaced via t(error) in App.jsx)
  'Eintrag hat keine Daten zum Aufteilen.': 'Node has no data to split.',
  'Der Wurzelknoten kann nicht geteilt werden.': 'The root node cannot be split.',
  'Eintrag hat keine Daten zum Komprimieren.': 'Node has no data to compress.',
  'Eintrag ist als nicht komprimierbar markiert.': 'Node is marked as non-compressible.',
  'Eintrag hat keine Daten zum Drehen.': 'Node has no data to rotate.',
  'Kein Original vorhanden – Zurücksetzen nicht möglich.': 'No original available — reset is not possible.',
  'Gemischte Auswahl: ein Ordner und ein darin liegender Eintrag sind beide ausgewählt.':
    'Mixed selection: a folder and an item inside it are both selected.',
  'Ein Eintrag kann nicht in sich selbst oder seinen eigenen Teilbaum verschoben werden.':
    'A node cannot be moved into itself or its own subtree.',
  'Nichts zu gruppieren.': 'Nothing to group.',
  'Der Name darf nicht leer sein.': 'The name must not be empty.',
  'Nichts zu übernehmen (keine aktuelle/komprimierte Fassung).':
    'Nothing to apply (no current/compressed version).',
  'Zum Zusammenführen sind mindestens zwei Einträge nötig.': 'Merging needs at least two nodes.',
  'Die zusammenzuführenden Einträge müssen denselben übergeordneten Ordner haben.':
    'The nodes to merge must share the same parent folder.',

  // host-level errors/warnings (host.py + core/api.py; dynamic ones via lib/messages.js templates)
  'Fenster nicht gefunden': 'Window not found',
  'Antwort enthält ungültige Werte': 'The response contains invalid values',
  'Diese Datei wird bereits bearbeitet und kann nur von einer Person gleichzeitig geöffnet werden.':
    'This file is already being edited and can only be opened by one person at a time.',
  'nichts zu exportieren': 'nothing to export',
  'nichts angezeigt': 'nothing displayed',
  'nichts importiert': 'nothing imported',
  'Kein gültiger Speicherpfad.': 'No valid save path.',
  'kein an einen Eintrag gebundenes PDF-Tool': 'no PDF tool bound to an entry',
  'Sitzung nicht mehr vorhanden': 'session no longer exists',
  'Zieleintrag nicht mehr vorhanden': 'target entry no longer exists',
  'ungültige Daten': 'invalid data',
  'kein PDF im Dokument': 'no PDF in the document',
  'ungültige Daten: {error}': 'invalid data: {error}',
  'Ohne Seiten übersprungen: {names}': 'Skipped (no pages): {names}',
  'Zu viele Teile ({n}, höchstens {max}) – bitte größere Seitenzahl wählen': 'Too many parts ({n}, at most {max}) – please choose a larger page count',
  'Teilweise importiert — {warning}': 'Partially imported — {warning}',
  '{name}: Office-Programm zum Konvertieren nicht verfügbar (Word/Excel/PowerPoint erforderlich)':
    '{name}: Office program for conversion not available (Word/Excel/PowerPoint required)',
  '{name}: Dateityp {ext} wird nicht unterstützt': '{name}: file type {ext} is not supported',
  '{name}: Datei ist passwortgeschützt': '{name}: file is password-protected',
  '{name}: Datei enthält keine lesbaren Seiten': '{name}: file contains no readable pages',
  '{name}: Archiv/E-Mail konnte nicht gelesen werden ({msg})':
    '{name}: archive/email could not be read ({msg})',
  '{name}: beschädigte oder ungültige Datei': '{name}: damaged or invalid file',
  '{name}: Dokument verweist auf eine externe Vorlage/Quelle und wird aus Sicherheitsgründen nicht importiert': '{name}: document references an external template/source and was not imported for security reasons',

  // load/export integrity warnings (QS 2026-11-04: H-1/M-3/N-3/N-4; formats/pdf_storage.py + toc_export.py)
  'Datei beschädigt geladen: {warning} — Speichern legt eine neue Datei an.':
    'File loaded damaged: {warning} — saving creates a new file.',
  '{name}: Datei beschädigt – nicht importiert: {warning}':
    '{name}: file damaged – not imported: {warning}',
  '{name}: beginnt hinter dem Seitenende – übersprungen':
    '{name}: starts past the end of the pages – skipped',
  '{name}: ragt über das Seitenende hinaus – gekürzt':
    '{name}: extends past the end of the pages – truncated',
  '{name}: ungültige Seitenanzahl ({value})': '{name}: invalid page count ({value})',
  '{name}: Seiten fehlen im Export (Quelldaten beschädigt oder Seitenzahl falsch)':
    '{name}: pages missing from the export (source data damaged or page count wrong)',
  'Dokumentstruktur nicht lesbar – Datei als einzelnes Dokument geladen':
    'Document structure unreadable – file loaded as a single document',
  'Seitenbaum nicht lesbar – Dokumentinhalt konnte nicht geladen werden':
    'Page tree unreadable – document content could not be loaded',
  'Dokumentstruktur fehlt – Datei als einzelnes Dokument geladen':
    'Document structure missing – file loaded as a single document',
  'Seitenbaum repariert – bitte als neue Datei speichern':
    'Page tree repaired – please save as a new file',
  '{n} Seiten mehr als die Struktur beschreibt – nicht zugeordnet':
    '{n} pages beyond what the structure describes – not assigned',
  'Seite konnte nicht geladen werden': 'Page could not be loaded',
  'Ungültige Felder in der Dokumentstruktur – korrigiert':
    'Invalid fields in the document structure – corrected',
  'Ungültige DATEV-Verknüpfung ignoriert': 'Invalid DATEV link ignored',

  // DATEV mode (v3.10.0; DATEV-mode only)
  'DATEV-Modus ein-/ausschalten': 'Toggle DATEV mode',
  'Mit DATEV verknüpft': 'Linked with DATEV',
  'in DATEV ausgecheckt': 'checked out in DATEV',
  'Nach DATEV zurückschreiben': 'Write back to DATEV',
  'Nach DATEV ablegen': 'File to DATEV',
  'Nach DATEV zurückgeschrieben': 'Written back to DATEV',
  'Nach DATEV zurückgeschrieben, aber lokal nicht gespeichert.':
    'Written back to DATEV, but not saved locally.',
  'In die ausgecheckte Datei gespeichert — bitte in DATEV einchecken':
    'Saved to the checked-out file — please check it in via DATEV',
  'In DATEV abgelegt': 'Filed to DATEV',
  'In DATEV abgelegt, aber lokal nicht gespeichert.':
    'Filed to DATEV, but not saved locally.',
  'In DATEV abgelegt ({n} Dokumente)': 'Filed to DATEV ({n} documents)',
  'DATEV: Das Dokument ist ausgecheckt — nur lokal speichern möglich.':
    'DATEV: the document is checked out — only a local save is possible.',
  'DATEV: Das Dokument wurde zwischenzeitlich geändert — bitte lokal speichern.':
    'DATEV: the document was changed in the meantime — please save locally.',
  'DATEV: Der Serverstand weicht vom geöffneten Stand ab — bitte lokal speichern.':
    'DATEV: the server version differs from the opened one — please save locally.',
  'DATEV: Kein Strukturelement gefunden — bitte lokal speichern.':
    'DATEV: no structure item found — please save locally.',
  'DATEV: Sicherung fehlgeschlagen — nichts überschrieben, bitte lokal speichern.':
    'DATEV: backup failed — nothing was overwritten, please save locally.',
  'DATEV: Ausgecheckte Datei konnte nicht gespeichert werden (gesperrt?)':
    'DATEV: the checked-out file could not be saved (locked?)',
  'DATEV-Rückschreiben fehlgeschlagen.': 'Write-back to DATEV failed.',
  'DATEV-Ablage fehlgeschlagen.': 'Filing to DATEV failed.',
  'DATEV-Einstellung konnte nicht gespeichert werden.': 'The DATEV setting could not be saved.',
  'Nach DATEV ablegen (gleicher Mandant)': 'File to DATEV (same client)',
  'Keine Verbindung zur DATEV-Schnittstelle — nicht zurückgeschrieben.':
    'No connection to the DATEV interface — not written back.',
  'Keine Verbindung zur DATEV-Schnittstelle — nicht abgelegt.':
    'No connection to the DATEV interface — not filed.',
  'Keine Verbindung zur DATEV-Schnittstelle': 'No connection to the DATEV interface',
  'Verbindung zur DATEV-Schnittstelle': 'Connection to the DATEV interface',
  'verbinde…': 'connecting…',
  'keine Verbindung': 'no connection',
  // DATEV filing dialog (v3.11.0)
  'Mandanten werden geladen…': 'Loading clients…',
  'Mandantenliste nicht verfügbar': 'Client list unavailable',
  'Keine Mandanten gefunden — DATEV-Ablage nicht möglich.':
    'No clients found — filing to DATEV is not possible.',
  'Mandant': 'Client',
  'Suchen (Nummer oder Name)…': 'Search (number or name)…',
  'Mandant suchen': 'Search client',
  'Register': 'Register',
  '— ohne —': '— none —',
  'Belegdatum': 'Document date',
  'Veranlagungsjahr': 'Assessment year',
  'Veranlagungsmonat': 'Assessment month',
  'Ablegen': 'File',
  'Bezeichnung': 'Name',
  'Name des Dokuments in DATEV': 'Document name in DATEV',
  'Bitte einen Mandanten wählen.': 'Please choose a client.',
  'Bitte eine Bezeichnung eingeben.': 'Please enter a name.',
  'Monat ohne Jahr ist nicht möglich — bitte ein Jahr wählen.':
    'A month without a year is not possible — please choose a year.',
  'Diese Methode liefert bei diesem DPI keine kleinere Fassung.':
    'This method yields no smaller version at this DPI.',
  'Die komprimierte Fassung hat eine andere Seitenzahl und wird verworfen.':
    'The compressed version has a different page count and is discarded.',
  'Das Dokument hat nur eine Seite und kann nicht geteilt werden.':
    'The document has only one page and cannot be split.',
  'Die Teilgröße ist nicht kleiner als die Seitenzahl des Dokuments – es würde nur ein Teil entstehen.':
    'The part size is not smaller than the number of pages – only one part would result.',
  'Das Dokument hat keine Seiten zum Teilen.': 'The document has no pages to split.',
  'Sitzung nicht mehr vorhanden — bitte als Datei speichern':
    'Session no longer exists — please save as a file',
  'Das Dokument hat mehrere Blätter oder eine Struktur — bitte im Organizer öffnen; das PDF-Tool würde nur das erste Blatt speichern.':
    'The document has several sheets or a structure — please open it in the organizer; the PDF-Tool would save only the first sheet.',
  // audit r4 (R4-I18N-1/-2/-3): organizer-visible backend errors / load warnings
  'Dieser Knoten wird gerade im PDF-Tool bearbeitet und kann nicht gleichzeitig geändert werden.':
    'This node is currently being edited in the PDF-Tool and cannot be changed at the same time.',
  'Dieser Knoten ist bereits im PDF-Tool geöffnet.': 'This node is already open in the PDF-Tool.',
  'Knoten hat keine PDF-Daten.': 'The node has no PDF data.',
  // audit r7 (D1/D2/D3/D5/D7) DATEV filing
  'Dokument ist bereits mit DATEV verknüpft.': 'Document is already linked to DATEV.',
  'DATEV-Ablage läuft bereits.': 'A DATEV filing is already running.',
  'Das Dokument wurde während des Ablegens gewechselt – Verknüpfung nicht übernommen.':
    'The document was switched while filing – link not adopted.',
  // another document was opened while a write-back / filing / import ran
  'Das Dokument wurde währenddessen gewechselt – nichts nach DATEV übertragen.':
    'The document was switched meanwhile – nothing was sent to DATEV.',
  'Das Dokument wurde währenddessen gewechselt – lokal nicht gespeichert.':
    'The document was switched meanwhile – not saved locally.',
  'Import abgebrochen, weil inzwischen ein anderes Dokument geöffnet wurde. Nicht importiert: {names}':
    'Import stopped because another document was opened meanwhile. Not imported: {names}',
  'Nur {done} von {n} Teil(en) nach DATEV abgelegt — die bereits abgelegten bleiben in DATEV.':
    'Only {done} of {n} part(s) filed to DATEV — the ones already filed remain in DATEV.',
  'Nicht abgelegt: {names}': 'Not filed: {names}',
  'Bitte ein gültiges Belegdatum wählen.': 'Please choose a valid document date.',
  '{name}: Tags ungültig – verworfen': '{name}: invalid tags – discarded',
  '{name}: ungültige Tags verworfen': '{name}: invalid tags discarded',
  '{name}: Knoten-ID ungültig – neu vergeben': '{name}: node ID invalid – reassigned',
  '{name}: Status ungültig – verworfen': '{name}: invalid status – discarded',
  'Knoten-ID doppelt – {n} neu vergeben': 'Duplicate node IDs – {n} reassigned',
  'Ungültige Baumstruktur: doppelte Knoten-IDs.': 'Invalid tree structure: duplicate node IDs.',
  "Knotenname ungültig ({value}) – ersetzt durch 'unnamed'": "Invalid node name ({value}) – replaced by 'unnamed'",
  '0 lesbare Seiten trotz Dokumentknoten': '0 readable pages despite document nodes',
  'Reparatur ergab 0 Seiten': 'Repair yielded 0 pages',
  'Bild zu groß (Pixel)': 'image too large (pixels)',
  'Textdatei zu groß': 'text file too large',
  'HTML-Datei zu groß': 'HTML file too large',
  "Unerwarteter Inhalt für '{name}': die Datei beginnt nicht wie ein {ext}.":
    "Unexpected content for '{name}': the file does not start like a {ext}.",
  "'{name}' sieht aus wie {label}, nicht wie {ext} – abgelehnt.":
    "'{name}' looks like {label}, not like {ext} – rejected.",
  'Ungültige PDF-Daten erzeugt für: {name}': 'Invalid PDF data produced for: {name}',
  'Ungültige PDF-Daten erzeugt aus Datei: {path}': 'Invalid PDF data produced from file: {path}',
  'Knoten-ID bereits vergeben.': 'Node ID already in use.',
  'Fehler beim Laden des PDFs: {error}': 'Error loading the PDF: {error}',
  'Unvollständig geschrieben: {written} von {total} Bytes': 'Incompletely written: {written} of {total} bytes',
  '{name}: {msg}': '{name}: {msg}',
  'Lizenz & Quelltext': 'License & source code',
  'Freie Software unter AGPL-3.0-or-later; Lizenzen der Bestandteile: THIRD_PARTY_NOTICES.md':
    'Free software under AGPL-3.0-or-later; licenses of the components: THIRD_PARTY_NOTICES.md',
  'Dieser Eintrag ist bereits im PDF-Tool geöffnet.': 'This node is already open in the PDF tool.',
  'Dieser Eintrag wird gerade im PDF-Tool bearbeitet und kann nicht gleichzeitig geändert werden.':
    'This node is currently being edited in the PDF tool and cannot be changed at the same time.',
  'Ordner können nicht im PDF-Tool geöffnet werden.': 'Folders cannot be opened in the PDF tool.',
  'Eintrag hat keine PDF-Daten.': 'The node has no PDF data.',
  'PDF-Tool konnte nicht geöffnet werden.': 'The PDF tool could not be opened.',
  'ungültiges PDF': 'invalid PDF',
  // accessibility names (W4 AX-1/2/5)
  'Dokumentstruktur': 'Document structure',
  'Komprimierungsmethode': 'Compression method',
  'Seitenvorschau': 'Page preview',
  // TX-1..4 (audit x2): previously uncovered backend messages — de + en only, batch-translated later
  '{name}: Textdatei zu groß': '{name}: text file too large',
  '{name}: Bild zu groß (mehr als 100 Megapixel)': '{name}: image too large (more than 100 megapixels)',
  'Der Name ist zu lang.': 'The name is too long.',
  'Zu viele Einträge in der Dokumentstruktur – übrige Einträge übersprungen':
    'Too many entries in the document structure – remaining entries skipped',
  'Seitendaten übersteigen das Speicherlimit – übrige Dokumente übersprungen':
    'Page data exceeds the memory limit – remaining documents skipped',
  '{name}: HTML-Datei zu groß': '{name}: HTML file too large',
  '{name}: HTML-Datei zu komplex (zu groß)': '{name}: HTML file too complex (too large)',
  '{name}: HTML-Datei zu tief verschachtelt (zu groß)': '{name}: HTML file nested too deeply (too large)',
  '{name}: Fehler beim Laden des PDFs: {error}': '{name}: error loading the PDF: {error}',
  '{name}: Baumtiefe überschreitet das Limit von {n} Ebenen.': '{name}: tree depth exceeds the limit of {n} levels.',
  'Baumtiefe überschreitet das Limit von {n} Ebenen.': 'Tree depth exceeds the limit of {n} levels.',
  '{name}: Unerwarteter Inhalt für \'{file}\': die Datei beginnt nicht wie ein {ext}.': '{name}: unexpected content for \'{file}\': the file does not start like a {ext}.',
  '{name}: \'{file}\' sieht aus wie {label}, nicht wie {ext} – abgelehnt.': '{name}: \'{file}\' looks like {label}, not like {ext} – rejected.',
  'Windows-Programm (EXE/DLL)': 'Windows program (EXE/DLL)',
  'ELF-Binärdatei': 'ELF binary',
  'Mach-O-/Java-Binärdatei': 'Mach-O/Java binary',
  'Skript (Shebang)': 'Script (shebang)',
  '{name}: Ungültige PDF-Daten erzeugt für: {file}': '{name}: invalid PDF data produced for: {file}',
  '{name}: Ungültige PDF-Daten erzeugt aus Datei: {file}': '{name}: invalid PDF data produced from file: {file}',
  'DATEV-Modus ist aus.': 'DATEV mode is off.',
  'Dieses Dokument ist nicht (gültig) mit DATEV verknüpft.': 'This document is not (validly) linked to DATEV.',
  'Keine Daten zum Zurückschreiben.': 'No data to write back.',
  'Keine Daten zum Ablegen.': 'No data to file.',
  'Kein Mandant angegeben.': 'No client specified.',
  'Keine Verbindung zur DATEV-Schnittstelle.': 'No connection to the DATEV interface.',
  'Export lieferte keine Datei.': 'The export produced no file.',
  'Kein lokaler Speicherort gebunden.': 'No local save location bound.',
  'Ausgecheckte Datei ist nicht beschreibbar.': 'The checked-out file is not writable.',
  'Nur {done} von {total} Teil(en) nach DATEV abgelegt — die bereits abgelegten bleiben in DATEV.': 'Only {done} of {total} part(s) filed to DATEV — those already filed remain in DATEV.',
  'In DATEV angelegt, aber nicht verknüpft — NICHT erneut ablegen, bitte zuerst in DATEV prüfen.': 'Created in DATEV but not linked — do NOT file again, check in DATEV first.',
  'Dieses Dokument wurde bereits in DATEV angelegt, aber nicht verknüpft — bitte zuerst in DATEV prüfen, bevor es erneut abgelegt wird.': 'This document was already created in DATEV but not linked — check DATEV first before filing it again.',
  'In DATEV möglicherweise angelegt — NICHT erneut ablegen, bitte zuerst in DATEV prüfen.': 'Possibly created in DATEV — do NOT file again, check in DATEV first.',
  'Nur {done} von {total} Teil(en) nach DATEV abgelegt, {unlinked} weitere in DATEV angelegt, aber nicht verknüpft, {maybe} möglicherweise angelegt — NICHT erneut exportieren, bitte zuerst in DATEV prüfen.': 'Only {done} of {total} part(s) filed to DATEV, {unlinked} more created in DATEV but not linked, {maybe} possibly created — do NOT export again, check DATEV first.',
  'Nur {done} von {total} Teil(en) nach DATEV abgelegt, {maybe} weitere möglicherweise in DATEV angelegt — NICHT erneut exportieren, bitte zuerst in DATEV prüfen.': 'Only {done} of {total} part(s) filed to DATEV, {maybe} more possibly created in DATEV — do NOT export again, check DATEV first.',
  'Nur {done} von {total} Teil(en) nach DATEV abgelegt, {unlinked} weitere in DATEV angelegt, aber nicht verknüpft — NICHT erneut exportieren, bitte zuerst in DATEV prüfen.': 'Only {done} of {total} part(s) filed to DATEV, {unlinked} more created in DATEV but not linked — do NOT export again, check DATEV first.',
  'Keine Daten zum Speichern.': 'No data to save.',
  'Ungültiger Befehl: {error}': 'Invalid command: {error}',
  'Datei nicht importierbar: {error}': 'File cannot be imported: {error}',
  'Dieser Pfad darf nicht direkt geöffnet werden': 'This path cannot be opened directly',
  'ungültiger Wert': 'invalid value',
  'Unvollständig geschrieben: {written} von {n} Bytes': 'Incompletely written: {written} of {n} bytes',
  'Konnte die vorhandene Datei vor dem Speichern nicht sichern: {path}': 'Could not back up the existing file before saving: {path}',
  '{name} – nicht importierbar': '{name} – not importable',
  '{name} – nicht importierbar ({reason})': '{name} – not importable ({reason})',
  'zu groß': 'too large',
  'Limit überschritten': 'limit exceeded',
  'zu tief verschachtelt': 'nested too deeply',
  'Weitere Einträge': 'More entries',
  'Weitere Anhänge': 'More attachments',
  'Weitere Teile': 'More parts',
  // PDF-Tool: password prompt + unedited save (audit x4 PT-1/PT-4)
  'Passwort erforderlich': 'Password required',
  'Dieses PDF ist passwortgeschützt. Bitte Passwort eingeben.': 'This PDF is password-protected. Please enter the password.',
  'Falsches Passwort. Bitte erneut versuchen.': 'Wrong password. Please try again.',
  'Passwort': 'Password',
  'Passwort-Eingabe abgebrochen – das Dokument wurde nicht geöffnet.': 'Password entry canceled – the document was not opened.',
  'Keine Änderungen zu speichern.': 'No changes to save.',
  'Dialog konnte nicht geöffnet werden.': 'The dialog could not be opened.',
  // PDF-Tool surface + native host dialogs (owner decision 2026-11-28) — de + en; others pending
  '{message} — lokal: {error}': '{message} — local: {error}',
  'Kein gebundener Beleg': 'No bound document',
  'Speichern…': 'Saving…',
  'Fehler: {error}': 'Error: {error}',
  'unbekannt': 'unknown',
  'Nur lokal gespeichert (nicht in DATEV)': 'Saved locally only (not in DATEV)',
  'Fehler beim lokalen Speichern: {error}': 'Error saving locally: {error}',
  'DATEV: {error}': 'DATEV: {error}',
  'fehlgeschlagen': 'failed',
  '{message} — lokal gesichert': '{message} — saved locally',
  'Ablegen…': 'Filing…',
  'ausgecheckt (💾 Speichern → in DATEV einchecken)': 'checked out (💾 Save → check in via DATEV)',
  'Beleg konnte nicht geladen werden: {error}': 'The document could not be loaded: {error}',
  'Öffnen fehlgeschlagen: {error}': 'Opening failed: {error}',
  '✎ Text': '✎ Text',
  'Textfeld einfügen (Schreibmaschine)': 'Insert text box (typewriter)',
  '💾 Speichern': '💾 Save',
  'Änderungen in den Beleg speichern': 'Save the changes into the document',
  'Zoom': 'Zoom',
  'Verkleinern (Strg + −)': 'Zoom out (Ctrl + −)',
  'Verkleinern': 'Zoom out',
  'Vergrößern (Strg + +)': 'Zoom in (Ctrl + +)',
  'Vergrößern': 'Zoom in',
  'Seitenbreite': 'Page width',
  'An Seitenbreite anpassen': 'Fit to page width',
  'Seitennavigation': 'Page navigation',
  'Vorherige Seite (Bild ↑)': 'Previous page (Page Up)',
  'Vorherige Seite': 'Previous page',
  'Seite': 'Page',
  'Zur Seite springen': 'Jump to page',
  'Nächste Seite (Bild ↓)': 'Next page (Page Down)',
  'Nächste Seite': 'Next page',
  'Mit DATEV verknüpftes Dokument zurückschreiben / ablegen': 'Write back / file a document linked to DATEV',
  'Ungespeicherte Änderungen': 'Unsaved changes',
  'Das Fenster schließen und die ungespeicherten Änderungen verwerfen?': 'Close the window and discard the unsaved changes?',
  'Ein geöffnetes PDF-Tool-Fenster hat ungespeicherte Änderungen. Alle Fenster schließen und die Änderungen verwerfen?': 'An open PDF tool window has unsaved changes. Close all windows and discard the changes?',
  'Dateien überschreiben?': 'Overwrite files?',
  'Diese Dateien existieren bereits und werden überschrieben:': 'These files already exist and will be overwritten:',
  'In DATEV aktualisieren?': 'Update in DATEV?',
  'OK:  Änderungen nach DATEV zurückschreiben (einchecken). DATEV Dokumentenablage behält keine Revision — der alte Stand wird überschrieben; eine lokale Sicherung wird vorher angelegt.': 'OK:  write the changes back to DATEV (check in). DATEV Dokumentenablage keeps no revision — the old version is overwritten; a local backup is made first.',
  'Abbrechen:  nicht nach DATEV schreiben, nur die ausgecheckte Datei lokal speichern — Sie checken später in DATEV ein.': 'Cancel:  do not write to DATEV, only save the checked-out file locally — you check it in via DATEV later.',
  'Alle Dateien (*.*)': 'All files (*.*)',
  'Unterstützte Dateien ({pattern})': 'Supported files ({pattern})',
  '{name}: verschlüsseltes PDF – Einschränkungen des Eigentümers (Drucken/Kopieren) gehen beim Bearbeiten verloren': '{name}: encrypted PDF – the owner\'s restrictions (printing/copying) are lost when editing',
  '{name}: HTML konnte nicht dargestellt werden ({reason}) – nur der Text wurde übernommen, ohne Formatierung und Bilder': '{name}: the HTML view could not be created ({reason}) – only the text was imported, without formatting and images',
  '{name}: HTML konnte nicht dargestellt werden ({reason})': '{name}: the HTML view could not be created ({reason})',
  '{name}: Struktur nicht übernommen ({reason}) – als einzelner Beleg importiert': '{name}: structure not imported ({reason}) – imported as a single document',
  'Inhalt passt nicht auf die Seite': 'content does not fit on the page',
  'Fehler beim Setzen': 'layout error',
  'Datei beschädigt': 'file damaged',
  'Komprimierung fehlgeschlagen.': 'Compression failed.',
  'DATEV hat die Änderung möglicherweise erhalten — bitte in DATEV prüfen, bevor erneut geschrieben wird. Lokal gespeichert.': 'DATEV may have received the change — check in DATEV before writing again. Saved locally.',
  // content check + repair offer
  '„{name}“ kann repariert werden. Die Originaldatei bleibt unverändert, die reparierte Kopie ist noch nicht gespeichert. Jetzt reparieren?': '“{name}” can be repaired. The original file stays unchanged, the repaired copy is not saved yet. Repair now?',
  'Die reparierte Kopie wurde in einem neuen Fenster geöffnet.': 'The repaired copy was opened in a new window.',
  'Reparierte Kopie – noch nicht gespeichert. Die Originaldatei wurde nicht verändert.': 'Repaired copy – not saved yet. The original file was not changed.',
  'Mehrseitiges PDF als neues, noch nicht gespeichertes Dokument geöffnet. Die Originaldatei wurde nicht verändert.': 'Multi-page PDF opened as a new, not yet saved document. The original file was not changed.',
  'Die beschädigte Originaldatei wird nicht überschrieben – bitte einen anderen Namen wählen.': 'The damaged original file will not be overwritten – please choose another name.',
  'Die Datei steht nicht mehr zur Reparatur bereit – bitte erneut öffnen oder importieren.': 'The file is no longer available for repair – please open or import it again.',
  '{name}: Datei ist leer': '{name}: file is empty',
  '{name}: Datei ist zugleich PDF und ZIP-Archiv': '{name}: file is a PDF and a ZIP archive at once',
  '{name}: zusätzliche Daten vor dem PDF-Anfang': '{name}: extra data before the start of the PDF',
  '{name}: Datei ist unvollständig (PDF-Ende fehlt)': '{name}: file is incomplete (end of PDF missing)',
  '{name}: Endung passt nicht zum Inhalt – als PDF importiert': '{name}: extension does not match the content – imported as PDF',
  '{name}: Endung passt nicht zum Inhalt – als ZIP-Archiv importiert': '{name}: extension does not match the content – imported as ZIP archive',
  '{name}: Endung passt nicht zum Inhalt – als E-Mail importiert': '{name}: extension does not match the content – imported as e-mail',
  '{name}: Archiv oder E-Mail – bitte über „Importieren“ hinzufügen': '{name}: archive or e-mail – please add it with “Import”',
  '{name}: Reparatur fehlgeschlagen ({reason})': '{name}: repair failed ({reason})',
  'Datei ist passwortgeschützt': 'File is password-protected',
  'Datei ist zu stark beschädigt': 'File is too badly damaged',
  'keine lesbaren Seiten': 'no readable pages',
  'Ergebnis ist weiterhin kein einwandfreies PDF': 'the result is still not a sound PDF',
  'Ergebnis wäre unverhältnismäßig groß': 'the result would be disproportionately large',
  // overwriting an opened plain PDF (confirm + backup)
  'Originaldatei überschreiben?': 'Overwrite the original file?',
  '„{name}“ wird durch die bearbeitete Fassung ersetzt. Vorher wird die Sicherungskopie „{backup}“ angelegt.': '“{name}” will be replaced by the edited version. The backup copy “{backup}” is created first.',
  'Überschreiben': 'Overwrite',
  'Die Originaldatei wurde nicht überschrieben – zum Überschreiben bitte speichern.': 'The original file was not overwritten – please save to overwrite it.',
  'Die Sicherungskopie konnte nicht angelegt werden – die Originaldatei wurde nicht überschrieben: {reason}': 'The backup copy could not be created – the original file was not overwritten: {reason}',
  'Bitte einen Dateinamen mit der Endung .pdf wählen.': 'Please choose a file name ending in .pdf.',
  // export over an opened original (native dialog) + refused PDFs inside archives/mails
  '„{name}“ wird durch den Export ersetzt. Vorher wird die Sicherungskopie „{backup}“ angelegt.': '“{name}” will be replaced by the export. The backup copy “{backup}” is created first.',
  'Datei ist zugleich PDF und ZIP-Archiv': 'file is a PDF and a ZIP archive at once',
  'zusätzliche Daten vor dem PDF-Anfang': 'extra data before the start of the PDF',
  'Datei ist unvollständig (PDF-Ende fehlt)': 'file is incomplete (end of PDF missing)',
  'Die Originaldatei ist nicht erreichbar': 'The original file cannot be reached',
  // redaction backend messages (Schwärzen)
  'Eintrag hat keine Daten zum Schwärzen.': 'Node has no data to redact.',
  'Die geschwärzte Fassung hat eine andere Seitenzahl und wird verworfen.': 'The redacted version has a different page count and is discarded.',
  'Keine Schwärzungsfläche angegeben.': 'No redaction area given.',
  'Zu viele Schwärzungsflächen.': 'Too many redaction areas.',
  'Keine verwertbare Schwärzungsfläche (leer oder außerhalb der Seite).': 'No usable redaction area (empty or outside the page).',
  'Ungültige Schwärzungsfläche.': 'Invalid redaction area.',
  'Das Schwärzen im Original ist unwiderruflich und muss bestätigt werden.': 'Redacting the original is irreversible and must be confirmed.',
  'Nur ein Beleg kann geschwärzt werden.': 'Only a document can be redacted.',
  'Sicherungskopien der Originaldatei enthalten noch die ungeschwärzte Fassung. Bitte selbst löschen.': 'Backup copies of the original file still contain the unredacted version. Please delete them yourself.',
  'Das Dokument ist mit DATEV verbunden: Die Ablage dort enthält (und der Server behält möglicherweise) die ungeschwärzte Fassung.': 'The document is linked to DATEV: the filing there contains (and the server may keep) the unredacted version.',
  'Lokale DATEV-Sicherungen (Ordner datev_backups, 30 Tage) können die ungeschwärzte Fassung enthalten.': 'Local DATEV backups (folder datev_backups, 30 days) may contain the unredacted version.',
  'Dieselbe Quelle ist noch in einem weiteren Fenster geöffnet: Dort bleibt die ungeschwärzte Fassung sichtbar, bis es geschlossen wird. Auch geöffnete Teilansichten (Tag-Ansicht, Reparatur) halten eine ungeschwärzte Kopie in einem temporären Ordner, bis das Fenster geschlossen wird.': 'The same source is still open in another window: the unredacted version stays visible there until it is closed. Opened partial views (tag view, repair) also keep an unredacted copy in a temporary folder until their window is closed.',
  'Die gespeicherte Datei enthält noch die ungeschwärzte Fassung, bis Sie speichern.': 'The saved file still contains the unredacted version until you save.',
  'Auf sehr großen Seiten wurde die Auflösung unter 200 DPI gesenkt (Speicherbegrenzung); die geschwärzten Seiten sind dort weniger scharf.': 'On very large pages the resolution was lowered below 200 DPI (memory limit); the redacted pages are less sharp there.',
  'Name und Schlagwörter des Eintrags werden nicht geschwärzt – bitte prüfen, ob dort vertrauliche Angaben stehen.': 'The entry\'s name and tags are not redacted – please check whether they contain confidential details.',
  'Beim nächsten Speichern dieser Datei legt BelegTool eine Sicherungskopie der Originaldatei an – darin bleibt die ungeschwärzte Fassung erhalten. Vor dem Speichern kann die Sicherung für diese Datei ausdrücklich weggelassen werden.': 'The next time this file is saved, BelegTool creates a backup copy of the original file – it keeps the unredacted version. Before saving, the backup can be explicitly skipped for this file.',
  'Ohne Sicherungskopie ist die ungeschwärzte Fassung nach dem Speichern unwiederbringlich verloren – bitte bestätigen.': 'Without a backup copy the unredacted version is irrecoverably lost after saving – please confirm.',
  'Die Sicherungskopie kann nur nach einer Schwärzung dieser geöffneten Datei weggelassen werden.': 'The backup copy can only be skipped after a redaction of this opened file.',
  'Der Seitenbaum des PDFs ist fehlerhaft: ein Eintrag ist leer oder keine Seite. Es wurde nichts geschwärzt.': 'The PDF\'s page tree is damaged: an entry is empty or not a page. Nothing was redacted.',
  'Der Seitenbaum des PDFs ist fehlerhaft: dieselbe Seite oder derselbe Knoten kommt mehrfach vor. Es wurde nichts geschwärzt.': 'The PDF\'s page tree is damaged: the same page or node occurs more than once. Nothing was redacted.',
  'Der Seitenbaum des PDFs ist fehlerhaft: die angegebene Seitenzahl stimmt nicht. Es wurde nichts geschwärzt.': 'The PDF\'s page tree is damaged: the stated page count is wrong. Nothing was redacted.',
  'Der Seitenbaum des PDFs ist fehlerhaft: PDF-Programme zählen unterschiedlich viele Seiten. Es wurde nichts geschwärzt.': 'The PDF\'s page tree is damaged: PDF programs count a different number of pages. Nothing was redacted.',
  'Der Seitenbaum des PDFs ist fehlerhaft: zu tief verschachtelt. Es wurde nichts geschwärzt.': 'The PDF\'s page tree is damaged: nested too deeply. Nothing was redacted.',
  'Seitenanalyse fehlgeschlagen.': 'Page analysis failed.',
}
