import { describe, it, expect } from 'vitest'
import { readdirSync, readFileSync } from 'fs'
import { dirname, resolve } from 'path'
import { fileURLToPath } from 'url'
import { translate, resolveInitialLang, SUPPORTED, LANGUAGE_NAMES, DEFAULT_LANG, TRANSLATIONS } from './index'
import { en } from './en'

// Lookup maps that use variable-keyed t(MAP[x]) — the literal scanner misses these.
// Import them here and assert each value is a valid en.js key.
import { DOT_LABEL } from '../lib/status'
import { DATEV_VERDICT_KEY } from '../lib/datev'
// STATUS_DE and METHOD_DE are not exported, but their values are known constants:
const STATUS_DE_VALUES = ['Kein Status', 'Erfasst', 'Zu erfassen', 'Vorjahr']
// METHOD_DE values (from PreviewControls.jsx):
const METHOD_DE_VALUES = ['JPEG (Graustufen)', 'JPEG (Farbe)', 'PNG (Graustufen)', 'Struktur (Farbe erhalten)']
// Count plural keys (from App.jsx doExport):
const COUNT_KEYS = ['Eintrag', 'Einträge']
// validateFiling (lib/datevFiling.js) error messages — dynamic t(valid.error) at DatevFileDialog.jsx.
const VALIDATE_FILING_MESSAGES = ['Bitte einen Mandanten wählen.', 'Bitte eine Bezeichnung eingeben.',
  'Monat ohne Jahr ist nicht möglich — bitte ein Jahr wählen.']

describe('translate (source-string keys)', () => {
  it('returns the German source for the default language', () => {
    expect(translate('de', 'Öffnen')).toBe('Öffnen')
    expect(translate('de', 'Seite {page} / {total}', { page: 2, total: 9 })).toBe('Seite 2 / 9')
  })

  it('translates into another language', () => {
    expect(translate('en-US', 'Öffnen')).toBe('Open')
    expect(translate('en-US', 'Seite {page} / {total}', { page: 2, total: 9 })).toBe('Page 2 / 9')
  })

  it('uses the right regional English spelling', () => {
    expect(translate('en-US', 'JPEG (Graustufen)')).toBe('JPEG (grayscale)')
    expect(translate('en-GB', 'JPEG (Graustufen)')).toBe('JPEG (greyscale)')
    expect(translate('en-US', 'Zu Favoriten')).toBe('Add to favorites')
    expect(translate('en-GB', 'Zu Favoriten')).toBe('Add to favourites')
  })

  it('falls back to the German source when a translation is missing', () => {
    expect(translate('en-US', 'Unübersetzt')).toBe('Unübersetzt') // unknown key → source
    expect(translate('xx', 'Öffnen')).toBe('Öffnen')              // unknown lang → source
  })

  it('leaves unknown placeholders untouched', () => {
    expect(translate('en-US', 'PDF exportiert ({count} {entries})', { count: 3 })).toContain('{entries}')
  })

  it('the en base has the full, fixed key set (lock against silent drift)', () => {
    // Canonical key count = 163 (the v3.9 set: UI strings incl. the Tree drag-ghost keys,
    // ContextMenu aria-label, #7 multi-select, #3 Save split-button, #13 export-split labels;
    // + 13 backend command-error messages + 14 host-level error/warning strings) PLUS the 16
    // v3.10.0 DATEV-mode strings (toggle/badge/actions/verdict messages + the export option +
    // the write-back- and file-ok-but-local-save-failed notices) = 181, PLUS the 6 v3.11.0
    // DATEV no-connection guard strings (2 refusal notices + the bar's hint/title strings) = 187,
    // PLUS the 14 v3.11.0 DATEV filing-dialog strings (client search/list, folder/register, dates,
    // Veranlagung year+month, the Ablegen action + 2 validation messages) = 201, PLUS the 3
    // v3.11.0 Bezeichnung/name strings (the field label + placeholder + "enter a name" validation,
    // the "pdf lacks Name" fix) = 204, PLUS the 1 v3.11.0 checked-out-self notice ("saved to the
    // checked-out file — check in via DATEV", for the doc you have checked out) = 205, PLUS the 1
    // write-back verdict "checked-out file could not be saved (locked)" (organizer #2 fix) = 206,
    // PLUS the 12 load/export integrity warnings (QS 2026-11-04: degraded .belegtool open/import,
    // skipped/truncated/invalid-length nodes, missing structure, repaired page tree, extra pages,
    // failed export slices, preview render error) = 218, PLUS the 2 AGPL §13 licence/source strings of the Help modal = 220, PLUS the 5 PDF-Tool open/lock error strings (W-9) = 225, PLUS the PDF-Tool payload refusal (T-4) = 226, PLUS the 2 load-validation warnings (u4 BP-3/BP-7) = 228, PLUS the IM-1 unreadable-PDF refusal = 229, PLUS the 3 accessibility names (W4 AX-1/2/5: Dokumentstruktur, Komprimierungsmethode, Seitenvorschau) = 232, PLUS the union of the audit r4-r8 keys (PR #14) and the PR #12 keys after the 2026-11-29 merge = 379 (counted); the 14 redaction backend messages (feat/redaction-core) bring the total to 433, PLUS the 9 audit-2 redaction strings (backup_on_save, forgo errors, 5 page-tree reasons, page analysis) = 442, PLUS the audit-9 warning reduced_resolution = 443, PLUS the 53 redaction UI strings (P3: panel, dialogs, bar names, range errors, compressed_source warning) = 496, PLUS the singular-page form of the confirmation sentence (audit of PR #64) = 497, PLUS the pattern search strings = 527, PLUS the filled-field context warning = 528, PLUS the 27 pattern search UI strings and the unreadable-font warning = 555, PLUS the bar-limit message and the notes heading of the confirmation = 557, PLUS the redaction UI audit strings (copy keeps the original, discard-draft question, bars gone under the dialog) = 560, PLUS the content_changed refusal of a token for older content = 561, PLUS the two bridge refusals of PR #81 (wire Redact, foreign session) = 563, PLUS the refusal while a redaction call runs (audit round 6) = 564, PLUS the two overwrite questions without a backup (audit round 22) = 566, PLUS the answer for a replaced document and the refused bar at the limit (audit round 24) = 568, PLUS the question about entries a tag view hides (audit round 28) = 569, PLUS the question before unapplied bars leave the program (audit round 29) = 570, PLUS the refusal to send a document with pages missing to DATEV (audit round 33) = 571, PLUS the three notes about text an import could not show (audit round 37) = 574.
    // If a string is added, bump this deliberately — and add it to every full-coverage language (or PENDING).
    // PLUS audit 42: repair of a cut-off PDF, export over the open document = 576; audit 45: damaged pages missing on import, two reasons for a refused member, the question about PDF-Tool edits before opening = 580
    expect(Object.keys(en).length).toBe(641) // audit 83: a page that hides its text; audit 79: filed without a local file; audit round 78: the 35 refusals of the redaction, a failed restore; PDF tool waits for a slow program; audit 58: why writing a file failed; audit 47: embedded files are named, unsupported type inside an archive; 48: PDF tool still open
  })
})

describe('full-coverage languages', () => {
  // Intentional partials (only attested words; the rest falls back to German).
  const PARTIAL = ['tlh', 'qya', 'sjn']
  const FULL = Object.keys(TRANSLATIONS).filter((c) => !PARTIAL.includes(c))

  // Batch-translate policy (CLAUDE.md i18n): a NEW UI string ships in de + en only;
  // the other full-coverage languages are translated later in one batch. A key listed
  // here MUST exist in en.js (still enforced below) but is exempt from the
  // full-coverage assertion until translated. It falls back to German meanwhile.
  // Empty = nothing pending. Add new UI keys here; the batch pass empties the set.
  const PENDING_TRANSLATIONS = new Set([
    'verbunden',
  '{name}: nicht lesbar – bei einem Ordner bitte die Dateien darin ablegen',
  'lokal noch nicht gespeichert',
  'Das Programm antwortet noch nicht – bitte warten.',
  '{name}: beschädigte Seiten sind leer (Anzahl: {n}) – Originaldatei aufbewahren',
  '{name}: beschädigte Seiten fehlen (Anzahl: {n})',
  '{name}: alle Seiten beschädigt – übersprungen',
  'Seiten fehlen, die Zuordnung ist unsicher – bitte jeden Eintrag prüfen',
  'Zu viele Einträge im Dokument (höchstens {max}) – bitte auf mehrere Dokumente verteilen',
    'Das PDF kann nicht gelesen werden (beschädigt, verschlüsselt oder fehlerhaft aufgebaut). Es wurde nichts geschwärzt.',
    'Datei nicht unterstützt: Die Sichtbarkeitsbedingung einer Ebene (OCMD /VE) ist ungültig oder zu komplex. Es wurde nichts geschwärzt.',
    'Datei nicht unterstützt: Die Struktur der Seiten (Ressourcen, Anmerkungen oder Ebenen) ist ungültig oder ungewöhnlich und kann nicht sicher übernommen werden. Es wurde nichts geschwärzt.',
    'Datei zu groß: Das PDF hat mehr als 20000 Seiten und kann nicht sicher geschwärzt werden. Es wurde nichts geschwärzt.',
    'Datei zu komplex: Das PDF hat mehr als 50000 Anmerkungen auf den unveränderten Seiten und kann nicht sicher geschwärzt werden. Es wurde nichts geschwärzt; mit „Ganze Datei rastern“ oder in Teilen ist es möglich.',
    'Datei zu komplex: Der Inhalt der Datei ist entpackt zu groß für die Selbstprüfung. Es wurde nichts geschwärzt.',
    'Datei zu komplex: Der Inhalt der Datei ist entpackt zu groß, um ihn sicher zu schwärzen. Es wurde nichts geschwärzt.',
    'Datei zu komplex: Der Inhalt ist zu tief verschachtelt, um ihn sicher zu schwärzen. Es wurde nichts geschwärzt.',
    'Datei zu komplex: Die Struktur der PDF-Datei ist zu umfangreich oder zu stark verschachtelt, um sie sicher zu schwärzen. Es wurde nichts geschwärzt.',
    'Die Datei konnte nicht geschwärzt werden (unerwarteter Fehler beim Verarbeiten der PDF-Struktur). Es wurde nichts geschwärzt.',
    'Die Hinweise zu verbleibenden Kopien konnten nicht ermittelt werden – es wurde nichts geschwärzt.',
    'Die Seiten des PDFs können nicht dargestellt werden. Es wurde nichts geschwärzt.',
    'Eine Seite kann nicht dargestellt werden. Es wurde nichts geschwärzt.',
    'Interner Fehler: PNG nicht einbettbar.',
    'Keine PDF-Daten.',
    'Wiederherstellung aus der Sicherungskopie (.bak) fehlgeschlagen – die Datei wird nicht geöffnet.',
    'Seiten konnten nicht übernommen werden (unerwarteter Fehler in der PDF-Struktur).',
    'Selbstprüfung: Dasselbe Formularfeld erscheint auf einer geschwärzten und einer behaltenen Seite und hätte seinen Wert behalten. Es wurde nichts geschwärzt; mit „Ganze Datei rastern“ ist es möglich.',
    'Selbstprüfung: Inhalt eines Formulars nicht auswertbar.',
    'Selbstprüfung: Seiteninhalt nicht auswertbar.',
    'Selbstprüfung: Seitenzahl weicht ab.',
    'Selbstprüfung: ein Datenstrom, den nur eine geschwärzte Seite hatte, ist noch in der Datei.',
    'Selbstprüfung: ein Lesezeichen trägt eine Aktion.',
    'Selbstprüfung: ein Lesezeichen verweist auf eine geschwärzte Seite.',
    'Selbstprüfung: ein Lesezeichen-Titel gehört zu einem entfernten Eintrag.',
    'Selbstprüfung: ein Objekt, das nur eine geschwärzte Seite erreicht, wurde kopiert.',
    'Selbstprüfung: ein zu schwärzender Text ist noch in der Datei enthalten.',
    'Selbstprüfung: eine Anmerkung, die auch auf einer geschwärzten Seite steht, behielt ihren Wert oder Text. Es wurde nichts geschwärzt; mit „Ganze Datei rastern“ ist es möglich.',
    'Selbstprüfung: eine Ebene (OCG), die nur eine geschwärzte Seite selbst nutzt, wurde mit Namen kopiert.',
    'Ungültige Schwärzungsfläche (Felder fehlen).',
    'Ungültige Schwärzungsfläche (Seitennummer).',
    'Ungültige Schwärzungsfläche (Zahl erwartet).',
    'Ungültige Schwärzungsfläche (keine endliche Zahl).',
    'Ungültige oder zu viele Schwärzungsflächen.',
    'Zeitlimit überschritten: Die Datei ist zu umfangreich, um sie in angemessener Zeit sicher zu schwärzen. Es wurde nichts geschwärzt.',
    'Zu viele Seiten für eine Schwärzung (mehr als 1000 Seiten oder zu viele Bildpunkte): bitte die Datei in Teilen schwärzen. Es wurde nichts geschwärzt.',
    'Bilder aus eigenen Dateien fehlen – die Seite bei Bedarf im Browser als PDF drucken und importieren',
    'Kein gültiger DATEV-Benutzer gefunden.',
    'Nichts nach DATEV abgelegt: {detail}',
    'Diese Datei ist bereits in einem anderen Fenster geöffnet. Bitte nur in einem Fenster ändern: Wer zuletzt speichert, ersetzt den Stand des anderen.',
    'Diese Datei ist in einem anderen Fenster geöffnet. Bitte einen anderen Namen wählen.',
    '{name}: Datei ist in einem anderen Programm geöffnet oder schreibgeschützt – bitte dort schließen oder einen anderen Namen wählen',
    '{name}: Im Zielordner darf nicht geschrieben werden – bitte einen anderen Ort wählen',
    '{name}: Pfad ist zu lang – bitte einen kürzeren Namen oder anderen Ort wählen',
    '{reason} (vorherige Fassung: {file})',
    '{name}: Zielordner nicht gefunden – bitte einen anderen Ort wählen',
    '{name}: Auf dem Laufwerk ist kein Platz mehr frei',
    'PDF-Tool noch offen',
    'Zu diesem Dokument ist noch ein PDF-Tool-Fenster geöffnet. Beim Schließen gehen dessen ungespeicherte Änderungen verloren. Trotzdem schließen?',
    'Nicht unterstützter Dateityp: {ext}',
    '{name}: enthält eingebettete Dateien ({files}), die beim Speichern und Exportieren entfallen – Originaldatei aufbewahren',
    'Datei war abgeschnitten – Seiten können fehlen oder leer sein',
    'In der Datei beschädigte Seiten fehlen (Anzahl: {n})',
    'Ein geöffnetes PDF-Tool-Fenster hat ungespeicherte Änderungen. Das Fenster schließen und die Änderungen verwerfen?',
    'Datei enthält keine lesbaren Seiten',
    'beschädigte oder ungültige Datei',
    'Diese Datei ist das geöffnete Dokument – der Export würde Ordner und Namen verwerfen. Bitte einen anderen Namen wählen.',
    'Die gezogenen Schwärzbalken sind noch nicht angewendet: Die Datei enthält den Beleg ungeschwärzt. Trotzdem fortfahren?',
    'Das betrifft auch in dieser Tag-Ansicht nicht sichtbare Belege: {n}. Trotzdem fortfahren?',
    // redaction backend messages — de + en only, batch-translated later
    'Eintrag hat keine Daten zum Schwärzen.',
    'Die geschwärzte Fassung hat eine andere Seitenzahl und wird verworfen.',
    'Keine Schwärzungsfläche angegeben.',
    'Zu viele Schwärzungsflächen.',
    'Keine verwertbare Schwärzungsfläche (leer oder außerhalb der Seite).',
    'Ungültige Schwärzungsfläche.',
    'Das Schwärzen im Original ist unwiderruflich und muss bestätigt werden.',
    'Nur ein Beleg kann geschwärzt werden.',
    'Sicherungskopien der Originaldatei enthalten noch die ungeschwärzte Fassung. Bitte selbst löschen.',
    'Das Dokument ist mit DATEV verbunden: Die Ablage dort enthält (und der Server behält möglicherweise) die ungeschwärzte Fassung.',
    'Lokale DATEV-Sicherungen (Ordner datev_backups, 30 Tage) können die ungeschwärzte Fassung enthalten.',
    'Dieselbe Quelle ist noch in einem weiteren Fenster geöffnet: Dort bleibt die ungeschwärzte Fassung sichtbar, bis es geschlossen wird. Auch geöffnete Teilansichten (Tag-Ansicht, Reparatur) halten eine ungeschwärzte Kopie in einem temporären Ordner, bis das Fenster geschlossen wird.',
    'Die gespeicherte Datei enthält noch die ungeschwärzte Fassung, bis Sie speichern.',
    'Auf sehr großen Seiten wurde die Auflösung unter 200 DPI gesenkt (Speicherbegrenzung); die geschwärzten Seiten sind dort weniger scharf.',
    'Name und Schlagwörter des Eintrags werden nicht geschwärzt – bitte prüfen, ob dort vertrauliche Angaben stehen.',
    'Beim nächsten Speichern dieser Datei legt BelegTool eine Sicherungskopie der Originaldatei an – darin bleibt die ungeschwärzte Fassung erhalten. Vor dem Speichern kann die Sicherung für diese Datei ausdrücklich weggelassen werden.',
    'Ohne Sicherungskopie ist die ungeschwärzte Fassung nach dem Speichern unwiederbringlich verloren – bitte bestätigen.',
    'Die Sicherungskopie kann nur nach einer Schwärzung dieser geöffneten Datei weggelassen werden.',
    'Der Seitenbaum des PDFs ist fehlerhaft: ein Eintrag ist leer oder keine Seite. Es wurde nichts geschwärzt.',
    'Der Seitenbaum des PDFs ist fehlerhaft: dieselbe Seite oder derselbe Knoten kommt mehrfach vor. Es wurde nichts geschwärzt.',
    'Der Seitenbaum des PDFs ist fehlerhaft: die angegebene Seitenzahl stimmt nicht. Es wurde nichts geschwärzt.',
    'Der Seitenbaum des PDFs ist fehlerhaft: PDF-Programme zählen unterschiedlich viele Seiten. Es wurde nichts geschwärzt.',
    'Der Seitenbaum des PDFs ist fehlerhaft: zu tief verschachtelt. Es wurde nichts geschwärzt.',
    'Seitenanalyse fehlgeschlagen.',
    // pattern search of the redaction — de + en only, batch-translated later
    'Auf Seiten ohne Textebene (Scan) wurde kein Text gefunden. Es gibt keine Texterkennung (OCR): Diese Seiten müssen von Hand geschwärzt werden.',
    'Nur ein Beleg kann durchsucht werden.',
    'Unbekanntes Suchmuster.',
    'Schwärzen läuft nur über den eigenen Schwärzen-Aufruf.',
    'Diese Sitzung gehört nicht zu diesem Fenster.',
    'Ungültige Musterliste.',
    'Das PDF kann nicht gelesen werden (beschädigt oder verschlüsselt).',
    'Zu viele Seiten für die Mustersuche.',
    'Zu viele Treffer für eine Schwärzung – bitte die Suche auf einzelne Muster einschränken.',
    'Zeitlimit der Mustersuche überschritten. Es wurde nichts übernommen.',
    'Die Seiten des PDFs können nicht auf Text untersucht werden.',
    'Eine Seite enthält zu viel Text für die Mustersuche.',
    'Die Mustersuche ist nicht verfügbar.',
    'Mindestens ein Treffer liegt außerhalb der sichtbaren Seitenfläche oder in unsichtbarem Text und kann nicht mit einer Fläche abgedeckt werden. Dieser Text bleibt in der Datei, solange die Seite nicht in ein Bild umgewandelt wird.',
    'Die Datei kann nicht geprüft werden und wird deshalb nicht durchsucht.',
    'Die Datei kann nicht geprüft werden (fehlerhaftes Formular) und wird deshalb nicht durchsucht.',
    'Die Datei kann nicht geprüft werden (fehlerhafter Seitenbaum) und wird deshalb nicht durchsucht.',
    'Die Datei kann nicht geprüft werden (Formulare rufen sich selbst auf oder sind zu tief verschachtelt) und wird deshalb nicht durchsucht.',
    'Die Datei enthält zu viel entpackten Inhalt für die Mustersuche.',
    'Eine Seite hat zu viele Anmerkungen für die Mustersuche.',
    'Die Anmerkungen enthalten zu viel Text für die Mustersuche.',
    'Es liegen mehr Treffer außerhalb der sichtbaren Seitenfläche vor, als aufgelistet werden. Aufgelistet sind nur die ersten 200.',
    'Seiten mit großflächigem Bild (z. B. Scan): Text im Bild wird nicht durchsucht. Bitte diese Seiten selbst prüfen.',
    'Mindestens eine Anmerkung oder ein Formularfeld (z. B. Stempel, Unterschrift, Zeichnung) kann nicht durchsucht werden. Bitte diese Seiten selbst prüfen.',
    'Mindestens ein Treffer geht möglicherweise in der Zeile davor oder danach weiter. Bitte die Stelle prüfen.',
    'Ausgefüllte Formularfelder oder Anmerkungen: Geburtsdatum, BIC und Steuernummer werden dort nur mit erkennbarer Beschriftung gefunden. Bitte diese Seiten selbst prüfen.',
    'Eine Seite enthält zu viel entpackten Inhalt für die Mustersuche.',
    'Das Dokument wurde währenddessen geändert.',
    'Steuer-ID',
    'USt-IdNr',
    'Steuernummer',
    'Geburtsdatum',
    'Telefonnummer',
    // pattern search UI of the redaction — de + en only, batch-translated later
    'Ein Teil der Schrift lässt sich nicht in Text übersetzen (Schrift ohne Zeichenzuordnung). Sichtbarer Text kann dort unbemerkt nicht gefunden werden. Bitte diese Seiten selbst prüfen.',
    'Vorschlagsbalken {n} auf Seite {page}',
    'Balken aus der Mustersuche: {count}. Die Suche kann Stellen übersehen haben.',
    'Prüfziffer bzw. Datum geprüft',
    'nur an der Form erkannt',
    'möglicherweise unvollständig',
    'Treffer auf Seite {page} anzeigen: {text}',
    'Anzeigen',
    'Die Suchmuster konnten nicht geladen werden.',
    'Erneut versuchen',
    'Text suchen nach',
    'Treffer suchen',
    'Kein Muster ausgewählt.',
    'Treffer sind Vorschläge ohne Gewähr auf Vollständigkeit. Bitte jede Seite selbst prüfen.',
    'Suche läuft…',
    'Der Beleg wurde geändert – das Suchergebnis wurde verworfen. Bitte erneut suchen.',
    'Suche fehlgeschlagen:',
    'Unbekannter Fehler.',
    'Die Liste unten stammt aus der vorherigen Suche.',
    '{count} Treffer gefunden.',
    'Keine Treffer gefunden.',
    'Nicht angehakte Treffer werden nicht geschwärzt.',
    'Seiten: {list}',
    'Nicht abdeckbare Treffer:',
    'Alle Treffer anhaken',
    'Alle Treffer abwählen',
    'Gefundene Treffer',
    'Mehr als {max} Balken sind nicht möglich – nicht alle Treffer sind angehakt. Bitte zuerst schwärzen oder Balken entfernen.',
    'Hinweise der Mustersuche',
    // redaction UI (P3) — de + en only, batch-translated later
    '{count} Balken auf weiteren Seiten angelegt.',
    'Schwärzen',
    'Schwärzen: {name}',
    'Mit gedrückter Maustaste Balken über die Vorschau ziehen. Ein Balken lässt sich verschieben (ziehen oder Pfeiltasten), mit Umschalt+Pfeiltasten vergrößern und mit Entf löschen. Nichts wird verändert, bis Sie unten bestätigen.',
    'Balken hinzufügen',
    'Balken rückgängig',
    'Balken wiederholen',
    'Ausgewählten Balken löschen',
    'Alle Balken löschen',
    'Ausgewählten Balken auch auf Seiten:',
    'Übertragen',
    'Ganze Datei rastern (auch Seiten ohne Balken werden zu Bildern)',
    'Noch kein Balken gezogen.',
    '{count} Balken, Seiten: {list}',
    'Die Seitenform hat sich geändert – die Balken wurden verworfen.',
    'Der Balken war zu klein und wurde nicht angelegt.',
    'Unwiderruflich im Original schwärzen (mit Rückfrage)',
    'Auf Original anwenden…',
    'Eine geschwärzte Kopie unter dem Original anlegen',
    'Als Kopie schwärzen',
    'Schwärzen beenden',
    'Grenzen: Es gibt keine Texterkennung – Text in Scans wird nur durch Ihre Balken entfernt, nicht gefunden. Andere Kopien (Sicherungen, DATEV-Historie, Papierkorb, E-Mails) werden nicht verändert.',
    'Im Original schwärzen?',
    '{count} Balken auf den Seiten {list} von „{name}“ werden unwiderruflich eingebrannt.',
    '{count} Balken auf Seite {list} von „{name}“ werden unwiderruflich eingebrannt.',
    'Das lässt sich nicht rückgängig machen',
    'auch nicht mit „Rückgängig“, und frühere Schritte dieses Dokuments ebenfalls nicht.',
    'Die ganze Datei wird in Bilder umgewandelt: Text, Suche und Formularfelder gehen auf allen Seiten verloren.',
    'Nur die Seiten mit Balken werden zu Bildern (200 DPI): Text, Suche und Formularfelder gehen auf diesen Seiten verloren.',
    'Ersetzen schwärzt die angezeigte komprimierte Fassung.',
    'Es gibt keine Texterkennung: Text in Scans wird nur durch Ihre Balken entfernt.',
    'Hier können noch ungeschwärzte Kopien liegen',
    'Kopien außerhalb dieses Fensters (Papierkorb, E-Mails, Sicherungen anderer Programme, DATEV-Historie) kann BelegTool nicht erfassen.',
    'Unwiderruflich schwärzen',
    'Geschwärzte Kopie angelegt',
    'Geschwärzt',
    'Schwärzen fehlgeschlagen',
    'Unter „{name}“ steht jetzt die geschwärzte Kopie. Das Original ist unverändert.',
    '„{name}“ wurde im Original geschwärzt. Die Selbstprüfung des Aufbaus hat bestanden: Die geschwärzten Seiten sind reine Bilder ohne Text. Ob alles Vertrauliche abgedeckt ist, prüft sie nicht – bitte das Ergebnis selbst ansehen.',
    '„Als Kopie schwärzen“: Das ungeschwärzte Original bleibt im Dokument und geht beim Speichern, beim Export und bei der Ablage nach DATEV mit, solange Sie es nicht löschen.',
    'Die gezogenen Schwärzbalken sind noch nicht angewendet und gehen verloren. Trotzdem verwerfen?',
    'Schwärzen läuft – bitte warten.',
    'Inzwischen wurde ein anderes Dokument geöffnet – die Schwärzung wurde nicht übernommen.',
    'Mehr als {max} Balken sind nicht möglich – es wurde kein Balken angelegt.',
    'Der Eintrag hat sich seit der Rückfrage geändert – es wurde nichts geschwärzt. Bitte erneut auf „Auf Original anwenden…“ klicken.',
    'Der Beleg hat sich geändert, die Balken wurden verworfen – es wurde nichts geschwärzt. Bitte die Balken neu ziehen.',
    'Sicherungskopie beim Speichern weglassen…',
    'Unbekannter Fehler – es wurde nichts geschwärzt.',
    'Das Dokument wurde nicht verändert. Die Balken bleiben stehen, Sie können es erneut versuchen.',
    'Schwärzbalken {n} auf Seite {page}',
    'Schwärzfläche Seite {n}',
    'Beim Speichern wird keine Sicherungskopie der Originaldatei angelegt.',
    'Beleg schwärzen (Balken über die Vorschau ziehen)',
    'Schwärzen…',
    'Bitte Seiten angeben, z. B. 1-3, 5.',
    'Seitenangabe nicht lesbar – Beispiel: 1-3, 5.',
    'Seite außerhalb des Belegs.',
    'Bereich rückwärts – von der kleineren zur größeren Seite.',
    'Zuerst einen Balken auswählen.',
    'Die Bestätigung ist abgelaufen – bitte noch einmal auf „Auf Original anwenden…“ klicken.',
    'Geschwärzt wird die angezeigte Fassung (die komprimierte, falls Sie komprimiert haben): Sie wird die neue Quelle, die unkomprimierte Qualität der übrigen Seiten ist danach nicht mehr verfügbar.',
    // another document opened during a write-back / import — de + en only, batch-translated later
    'Das Dokument wurde währenddessen gewechselt – nichts nach DATEV übertragen.',
    'Das Dokument wurde währenddessen gewechselt – lokal nicht gespeichert.',
    'Import abgebrochen, weil inzwischen ein anderes Dokument geöffnet wurde. Nicht importiert: {names}',
    // audit 2 import warnings — de + en only, batch-translated later
    '{name}: HTML konnte nicht dargestellt werden ({reason}) – nur der Text wurde übernommen, ohne Formatierung und Bilder',
    '{name}: HTML konnte nicht dargestellt werden ({reason})',
    '{name}: Struktur nicht übernommen ({reason}) – als einzelner Beleg importiert',
    'Inhalt passt nicht auf die Seite',
    'Fehler beim Setzen',
    'die Seite blendet ihren ganzen Text aus',
    'Einige Zeichen sind im PDF nicht darstellbar und erscheinen als „?“',
    'Text gekürzt – die Datei ist zu lang für den Import',
    'Ein Teil des Textes ist nicht lesbar – bitte mit der Originaldatei vergleichen',
    'Datei beschädigt',
    // overwriting an opened plain PDF — de + en only, batch-translated later
    'Originaldatei überschreiben?',
    '„{name}“ wird durch die bearbeitete Fassung ersetzt. Vorher wird die Sicherungskopie „{backup}“ angelegt.',
    'Überschreiben',
    'Die Originaldatei wurde nicht überschrieben – zum Überschreiben bitte speichern.',
    'Die Sicherungskopie konnte nicht angelegt werden – die Originaldatei wurde nicht überschrieben: {reason}',
    'Bitte einen Dateinamen mit der Endung .pdf wählen.',
    // content check + repair offer — de + en only, batch-translated later
    '„{name}“ kann repariert werden. Die Originaldatei bleibt unverändert, die reparierte Kopie ist noch nicht gespeichert. Jetzt reparieren?',
    'Die reparierte Kopie wurde in einem neuen Fenster geöffnet.',
    'Reparierte Kopie – noch nicht gespeichert. Die Originaldatei wurde nicht verändert.',
    'Mehrseitiges PDF als neues, noch nicht gespeichertes Dokument geöffnet. Die Originaldatei wurde nicht verändert.',
    'Die beschädigte Originaldatei wird nicht überschrieben – bitte einen anderen Namen wählen.',
    'Die Datei steht nicht mehr zur Reparatur bereit – bitte erneut öffnen oder importieren.',
    '{name}: Datei ist leer',
    '{name}: Datei ist zugleich PDF und ZIP-Archiv',
    '{name}: zusätzliche Daten vor dem PDF-Anfang',
    '{name}: Datei ist unvollständig (PDF-Ende fehlt)',
    '{name}: Endung passt nicht zum Inhalt – als PDF importiert',
    '{name}: Endung passt nicht zum Inhalt – als ZIP-Archiv importiert',
    '{name}: Endung passt nicht zum Inhalt – als E-Mail importiert',
    '{name}: Archiv oder E-Mail – bitte über „Importieren“ hinzufügen',
    '{name}: Reparatur fehlgeschlagen ({reason})',
    'Datei ist passwortgeschützt',
    'Datei ist zu stark beschädigt',
    'keine lesbaren Seiten',
    'Ergebnis ist weiterhin kein einwandfreies PDF',
    'Ergebnis wäre unverhältnismäßig groß',
    // audit r4 (R4-I18N-1/-2/-3) backend strings — de + en only, batch-translated later
    'Dieser Knoten wird gerade im PDF-Tool bearbeitet und kann nicht gleichzeitig geändert werden.',
    'Dieser Knoten ist bereits im PDF-Tool geöffnet.',
    'Antwort enthält ungültige Werte',
    'Ordner können nicht im PDF-Tool geöffnet werden.',
    'Knoten hat keine PDF-Daten.',
    'Knoten-ID bereits vergeben.',
    'Knoten-ID doppelt – {n} neu vergeben',
    'Ungültige Baumstruktur: doppelte Knoten-IDs.',
    'Export lieferte keine Datei.',
    'Keine Daten zum Zurückschreiben.',
    'Dieses Dokument ist nicht (gültig) mit DATEV verknüpft.',
    'Ausgecheckte Datei ist nicht beschreibbar.',
    'PDF-Tool konnte nicht geöffnet werden.',
    '{name}: Tags ungültig – verworfen',
    '{name}: ungültige Tags verworfen',
    '{name}: Knoten-ID ungültig – neu vergeben',
    '{name}: Status ungültig – verworfen',
    'Baumtiefe überschreitet das Limit von {n} Ebenen.',
    "Knotenname ungültig ({value}) – ersetzt durch 'unnamed'",
    '0 lesbare Seiten trotz Dokumentknoten',
    'Reparatur ergab 0 Seiten',
    'Bild zu groß (Pixel)',
    'Textdatei zu groß',
    'HTML-Datei zu groß',
    "Unerwarteter Inhalt für '{name}': die Datei beginnt nicht wie ein {ext}.",
    "'{name}' sieht aus wie {label}, nicht wie {ext} – abgelehnt.",
    'Ungültige PDF-Daten erzeugt für: {name}',
    'Ungültige PDF-Daten erzeugt aus Datei: {path}',
    'Fehler beim Laden des PDFs: {error}',
    'Unvollständig geschrieben: {written} von {total} Bytes',
    'Konnte die vorhandene Datei vor dem Speichern nicht sichern: {path}',
    '{name}: {msg}',
    'Im PDF-Tool öffnen',
    // audit r2 (R2-C2, R2-08) error strings — de + en only, batch-translated later
    'Diese Methode liefert bei diesem DPI keine kleinere Fassung.',
    // audit r7 (D1/D2/D3/D5/D7) DATEV filing strings
    'Dokument ist bereits mit DATEV verknüpft.', 'DATEV-Ablage läuft bereits.',
    'Das Dokument wurde während des Ablegens gewechselt – Verknüpfung nicht übernommen.',
    'Kein Mandant angegeben.', 'Keine Daten zum Ablegen.',
    'Nur {done} von {n} Teil(en) nach DATEV abgelegt — die bereits abgelegten bleiben in DATEV.',
    'Nicht abgelegt: {names}', 'Bitte ein gültiges Belegdatum wählen.',
    // audit r7 (R7-M1/L2/L3) command errors
    'Die komprimierte Fassung hat eine andere Seitenzahl und wird verworfen.',
    'Das Dokument hat nur eine Seite und kann nicht geteilt werden.',
    'Die Teilgröße ist nicht kleiner als die Seitenzahl des Dokuments – es würde nur ein Teil entstehen.',
    'Das Dokument hat keine Seiten zum Teilen.',
    'Sitzung nicht mehr vorhanden — bitte als Datei speichern',
    'Das Dokument hat mehrere Blätter oder eine Struktur — bitte im Organizer öffnen; das PDF-Tool würde nur das erste Blatt speichern.',
    'DATEV hat die Änderung möglicherweise erhalten — bitte in DATEV prüfen, bevor erneut geschrieben wird.', // maybe_written
    'In DATEV möglicherweise angelegt — NICHT erneut ablegen, bitte zuerst in DATEV prüfen.',
    'Nur {done} von {total} Teil(en) nach DATEV abgelegt, {unlinked} weitere in DATEV angelegt, aber nicht verknüpft, {maybe} möglicherweise angelegt — NICHT erneut exportieren, bitte zuerst in DATEV prüfen.',
    'Nur {done} von {total} Teil(en) nach DATEV abgelegt, {maybe} weitere möglicherweise in DATEV angelegt — NICHT erneut exportieren, bitte zuerst in DATEV prüfen.', // maybe_created
    'In DATEV angelegt, aber nicht verknüpft — NICHT erneut ablegen, bitte zuerst in DATEV prüfen.', // R2-2
    'Dieses Dokument wurde bereits in DATEV angelegt, aber nicht verknüpft — bitte zuerst in DATEV prüfen, bevor es erneut abgelegt wird.', // R2-2
    'Nur {done} von {total} Teil(en) nach DATEV abgelegt, {unlinked} weitere in DATEV angelegt, aber nicht verknüpft — NICHT erneut exportieren, bitte zuerst in DATEV prüfen.', // R2-2
    'Zu viele Teile ({n}, höchstens {max}) – bitte größere Seitenzahl wählen', // R17 export part cap
    'Kein gültiger Speicherpfad.', // R16-2 backend error
    'kein an einen Eintrag gebundenes PDF-Tool', // R16-2 backend error
    'Sitzung nicht mehr vorhanden', // R16-2 backend error
    'Zieleintrag nicht mehr vorhanden', // R16-2 backend error
    'ungültige Daten', // R16-2 backend error
    'kein PDF im Dokument', // R16-2 backend error
    '{name}: verschlüsseltes PDF – Einschränkungen des Eigentümers (Drucken/Kopieren) gehen beim Bearbeiten verloren', // 5b (encrypted PDF import notice)
    'Komprimierung fehlgeschlagen.', // CP-4 (compress_options failure)
    'Dialog konnte nicht geöffnet werden.', // R14-2 (native dialog failure)
    'DATEV-Einstellung konnte nicht gespeichert werden.', // IO-6 (set_datev_mode write failure)
    'DATEV: Sicherung fehlgeschlagen — nichts überschrieben, bitte lokal speichern.', // IO-4 backup_failed
    // TX-1..4 (audit x2) — de + en only, batch-translated later
    '{name}: Textdatei zu groß',
    '{name}: Bild zu groß (mehr als 100 Megapixel)', // S-2 (r20)
    'Der Name ist zu lang.', // S-3 (r20)
    'Zu viele Einträge in der Dokumentstruktur – übrige Einträge übersprungen', // S-4 (r20)
    'Seitendaten übersteigen das Speicherlimit – übrige Dokumente übersprungen', // S-1 (r20)
    '{name}: HTML-Datei zu groß',
    '{name}: HTML-Datei zu komplex (zu groß)',
    '{name}: HTML-Datei zu tief verschachtelt (zu groß)',
    '{name}: Fehler beim Laden des PDFs: {error}',
    '{name}: Baumtiefe überschreitet das Limit von {n} Ebenen.',
    'Baumtiefe überschreitet das Limit von {n} Ebenen.',
    '{name}: Unerwarteter Inhalt für \'{file}\': die Datei beginnt nicht wie ein {ext}.',
    '{name}: \'{file}\' sieht aus wie {label}, nicht wie {ext} – abgelehnt.',
    'Windows-Programm (EXE/DLL)',
    'ELF-Binärdatei',
    'Mach-O-/Java-Binärdatei',
    'Skript (Shebang)',
    '{name}: Ungültige PDF-Daten erzeugt für: {file}',
    '{name}: Ungültige PDF-Daten erzeugt aus Datei: {file}',
    'DATEV-Modus ist aus.',
    'Dieses Dokument ist nicht (gültig) mit DATEV verknüpft.',
    'Keine Daten zum Zurückschreiben.',
    'Keine Daten zum Ablegen.',
    'Nicht alle Seiten konnten übernommen werden – nichts nach DATEV gesendet.',
    'Kein Mandant angegeben.',
    'Keine Verbindung zur DATEV-Schnittstelle.',
    'Export lieferte keine Datei.',
    'Kein lokaler Speicherort gebunden.',
    'Ausgecheckte Datei ist nicht beschreibbar.',
    'Nur {done} von {total} Teil(en) nach DATEV abgelegt — die bereits abgelegten bleiben in DATEV.',
    'Keine Daten zum Speichern.',
    'Ungültiger Befehl: {error}',
    'Datei nicht importierbar: {error}',
    'Dieser Pfad darf nicht direkt geöffnet werden',
    'ungültiger Wert',
    'Unvollständig geschrieben: {written} von {n} Bytes',
    'Konnte die vorhandene Datei vor dem Speichern nicht sichern: {path}',
    '{name} – nicht importierbar',
    '{name} – nicht importierbar ({reason})',
    'zu groß',
    'Limit überschritten',
    'zu tief verschachtelt',
    'Weitere Einträge',
    'Weitere Anhänge',
    'Weitere Teile',
    '{name}: Datei enthält keine lesbaren Seiten', // IM-1
    'Im PDF-Tool öffnen',
    'ungültiges PDF', // T-4 save payload refusal
    // PDF-Tool open/lock errors (W-9, audit v4) — de + en only, batch-translated later
    'Dieser Eintrag ist bereits im PDF-Tool geöffnet.',
    'Dieser Eintrag wird gerade im PDF-Tool bearbeitet und kann nicht gleichzeitig geändert werden.',
    'Ordner können nicht im PDF-Tool geöffnet werden.', 'Eintrag hat keine PDF-Daten.',
    'PDF-Tool konnte nicht geöffnet werden.',
    // AGPL §13 licence & source footer of the Help modal — de + en only, batch-translated later
    'Lizenz & Quelltext',
    // accessibility names (W4 AX-1/2/5) — de + en only, batch-translated later
    'Dokumentstruktur', 'Komprimierungsmethode', 'Seitenvorschau',
    // PDF-Tool password prompt + unedited save (audit x4) — de + en only, batch-translated later
    'Passwort erforderlich', 'Dieses PDF ist passwortgeschützt. Bitte Passwort eingeben.',
    'Falsches Passwort. Bitte erneut versuchen.', 'Passwort',
    'Passwort-Eingabe abgebrochen – das Dokument wurde nicht geöffnet.', 'Keine Änderungen zu speichern.',
    'Freie Software unter AGPL-3.0-or-later; Lizenzen der Bestandteile: THIRD_PARTY_NOTICES.md',
    // DATEV mode (v3.10.0) — de + en only for now, batch-translated later
    'DATEV-Modus ein-/ausschalten', 'Mit DATEV verknüpft', 'in DATEV ausgecheckt',
    'Nach DATEV zurückschreiben', 'Nach DATEV ablegen',
    'Nach DATEV zurückgeschrieben', 'Nach DATEV zurückgeschrieben, aber lokal nicht gespeichert.',
    'In die ausgecheckte Datei gespeichert — bitte in DATEV einchecken',
    'In DATEV abgelegt', 'In DATEV abgelegt, aber lokal nicht gespeichert.',
    'In DATEV abgelegt ({n} Dokumente)',
    'DATEV: Das Dokument ist ausgecheckt — nur lokal speichern möglich.',
    'DATEV: Das Dokument wurde zwischenzeitlich geändert — bitte lokal speichern.',
    'DATEV: Der Serverstand weicht vom geöffneten Stand ab — bitte lokal speichern.',
    'DATEV: Kein Strukturelement gefunden — bitte lokal speichern.',
    'DATEV: Ausgecheckte Datei konnte nicht gespeichert werden (gesperrt?)',
    'DATEV-Rückschreiben fehlgeschlagen.', 'DATEV-Ablage fehlgeschlagen.',
    'Nach DATEV ablegen (gleicher Mandant)',
    // DATEV no-connection guard (v3.11.0) — de + en only for now
    'Keine Verbindung zur DATEV-Schnittstelle — nicht zurückgeschrieben.',
    'Keine Verbindung zur DATEV-Schnittstelle — nicht abgelegt.',
    'Keine Verbindung zur DATEV-Schnittstelle', 'Verbindung zur DATEV-Schnittstelle',
    'verbinde…', 'keine Verbindung',
    // DATEV filing dialog (v3.11.0) — de + en only for now
    'Mandanten werden geladen…', 'Mandantenliste nicht verfügbar',
    'Keine Mandanten gefunden — DATEV-Ablage nicht möglich.', 'Mandant',
    'Suchen (Nummer oder Name)…', 'Mandant suchen', 'Register', '— ohne —', 'Belegdatum',
    'Veranlagungsjahr', 'Veranlagungsmonat', 'Ablegen', 'Bitte einen Mandanten wählen.',
    'Monat ohne Jahr ist nicht möglich — bitte ein Jahr wählen.',
    // DATEV filing dialog — Bezeichnung/name (v3.11.0 "pdf lacks Name" fix) — de + en only for now
    'Bezeichnung', 'Name des Dokuments in DATEV', 'Bitte eine Bezeichnung eingeben.',
    // load/export integrity warnings (QS 2026-11-04) — de + en only for now
    'Datei beschädigt geladen: {warning} — Speichern legt eine neue Datei an.',
    '{name}: Datei beschädigt – nicht importiert: {warning}',
    '{name}: beginnt hinter dem Seitenende – übersprungen',
    '{name}: ragt über das Seitenende hinaus – gekürzt',
    '{name}: ungültige Seitenanzahl ({value})',
    '{name}: Seiten fehlen im Export (Quelldaten beschädigt oder Seitenzahl falsch)',
    'Dokumentstruktur nicht lesbar – Datei als einzelnes Dokument geladen',
    'Seitenbaum nicht lesbar – Dokumentinhalt konnte nicht geladen werden',
    'Dokumentstruktur fehlt – Datei als einzelnes Dokument geladen',
    'Seitenbaum repariert – bitte als neue Datei speichern',
    '{n} Seiten mehr als die Struktur beschreibt – nicht zugeordnet',
    'Seite konnte nicht geladen werden',
    'Ungültige Felder in der Dokumentstruktur – korrigiert',
    'Ungültige DATEV-Verknüpfung ignoriert',
    // PDF-Tool surface + native host dialogs (2026-11-28) — de + en only, batch-translated later
    '{message} — lokal: {error}',
    'Kein gebundener Beleg',
    'Speichern…',
    'Fehler: {error}',
    'unbekannt',
    'Nur lokal gespeichert (nicht in DATEV)',
    'Fehler beim lokalen Speichern: {error}',
    'DATEV: {error}',
    'fehlgeschlagen',
    '{message} — lokal gesichert',
    'Ablegen…',
    'ausgecheckt (💾 Speichern → in DATEV einchecken)',
    'Beleg konnte nicht geladen werden: {error}',
    'Öffnen fehlgeschlagen: {error}',
    '✎ Text',
    'Textfeld einfügen (Schreibmaschine)',
    '💾 Speichern',
    'Änderungen in den Beleg speichern',
    'Zoom',
    'Verkleinern (Strg + −)',
    'Verkleinern',
    'Vergrößern (Strg + +)',
    'Vergrößern',
    'Seitenbreite',
    'An Seitenbreite anpassen',
    'Seitennavigation',
    'Vorherige Seite (Bild ↑)',
    'Vorherige Seite',
    'Seite',
    'Zur Seite springen',
    'Nächste Seite (Bild ↓)',
    'Nächste Seite',
    'Mit DATEV verknüpftes Dokument zurückschreiben / ablegen',
    'Ungespeicherte Änderungen',
    'Das Fenster schließen und die ungespeicherten Änderungen verwerfen?',
    'Ein geöffnetes PDF-Tool-Fenster hat ungespeicherte Änderungen. Alle Fenster schließen und die Änderungen verwerfen?',
    'Dateien überschreiben?',
    'Diese Dateien existieren bereits und werden überschrieben:',
    'In DATEV aktualisieren?',
    'OK:  Änderungen nach DATEV zurückschreiben (einchecken). DATEV Dokumentenablage behält keine Revision — der alte Stand wird überschrieben; eine lokale Sicherung wird vorher angelegt.',
    'Abbrechen:  nicht nach DATEV schreiben, nur die ausgecheckte Datei lokal speichern — Sie checken später in DATEV ein.',
    'Alle Dateien (*.*)',
    'Unterstützte Dateien ({pattern})',
    '„{name}“ wird durch den Export ersetzt. Vorher wird die Sicherungskopie „{backup}“ angelegt.',
    '„{name}“ wird durch den Export ersetzt. Es wird keine Sicherungskopie angelegt.',
    '„{name}“ wird durch die bearbeitete Fassung ersetzt. Es wird keine Sicherungskopie angelegt.',
    'Datei ist zugleich PDF und ZIP-Archiv',
    'zusätzliche Daten vor dem PDF-Anfang',
    'Datei ist unvollständig (PDF-Ende fehlt)',
    'Die Originaldatei ist nicht erreichbar',
  ])

  it.each(FULL)('"%s" has the en key set (minus pending-translation keys)', (code) => {
    // Locks the "n languages = full key set" claim per language — a key silently
    // missing from one map would otherwise just fall back to German unnoticed.
    const keys = new Set(Object.keys(TRANSLATIONS[code]))
    const missing = Object.keys(en).filter((k) => !keys.has(k) && !PENDING_TRANSLATIONS.has(k))
    const extra = [...keys].filter((k) => !(k in en))
    expect(missing, `missing in ${code}`).toEqual([])
    expect(extra, `extra in ${code} (not in en)`).toEqual([])
  })

  it('every PENDING_TRANSLATIONS key still exists in the en base', () => {
    // A pending key may skip the other languages, but must never be untranslated in en
    // (that would ship a raw German t() string in English) — guards misuse of the set.
    const notInEn = [...PENDING_TRANSLATIONS].filter((k) => !(k in en))
    expect(notInEn, 'pending keys must be present in en.js').toEqual([])
  })
})

describe('language registry', () => {
  it('supports de + regional English with display names', () => {
    expect(SUPPORTED).toContain('de')
    expect(SUPPORTED).toContain('en-US')
    expect(SUPPORTED).toContain('en-GB')
    for (const code of SUPPORTED) expect(typeof LANGUAGE_NAMES[code]).toBe('string')
  })

  it.each(Object.keys(TRANSLATIONS))('"%s" values are non-empty strings with matching {placeholders}', (code) => {
    const ph = (s) => (s.match(/\{(\w+)\}/g) || []).sort().join(',')
    for (const [src, val] of Object.entries(TRANSLATIONS[code])) {
      expect(typeof val, src).toBe('string')
      expect(val.length, src).toBeGreaterThan(0)
      expect(ph(val), src).toBe(ph(src)) // translation keeps the source's placeholders
    }
  })
})

describe('translation coverage', () => {
  // Scan the components for literal t('…') / t("…") calls and require an English
  // entry for each — so a newly-added German string can't ship untranslated.
  // Every non-test source file under src/ (outside i18n/) is scanned — a fixed list missed the
  // redaction components (audit 2026-12-24 round 15).
  const srcDir = resolve(dirname(fileURLToPath(import.meta.url)), '..')
  const sources = (dir) => readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const p = resolve(dir, e.name)
    if (e.isDirectory()) return e.name === 'i18n' ? [] : sources(p)
    return /\.jsx?$/.test(e.name) && !/\.test\.jsx?$/.test(e.name) ? [p] : []
  })
  const files = sources(srcDir)
  const re = /\bt\(\s*(['"])((?:\\.|(?!\1).)*)\1/g
  const used = new Set()
  for (const f of files) {
    const src = readFileSync(f, 'utf8')
    let m
    while ((m = re.exec(src))) used.add(m[2])
  }

  it('scans the redaction components too', () => {
    const names = files.map((f) => f.replace(/\\/g, '/').split('/').pop())
    for (const f of ['RedactionPanel.jsx', 'RedactionDialog.jsx', 'RedactionOverlay.jsx', 'PatternSearch.jsx', 'App.jsx', 'status.js']) {
      expect(names).toContain(f)
    }
  })

  it('found a meaningful number of literal t() calls', () => {
    expect(used.size).toBeGreaterThan(30)
  })

  it('every toolT("German") literal of the PDF-Tool surface + its static markup has an English translation', () => {
    const toolRe = /\btoolT\(\s*(['"])((?:\\.|(?!\1).)*)\1/g
    const keys = new Set()
    for (const f of ['pdftool/main.js', 'pdftool/fileDialog.js', 'pdftool/passwordDialog.js', 'pdftool/overwriteDialog.js']) {
      const src = readFileSync(resolve(srcDir, f), 'utf8')
      let m
      while ((m = toolRe.exec(src))) keys.add(m[2].replace(/\\'/g, "'"))
    }
    const html = readFileSync(resolve(srcDir, '..', 'pdf-tool.html'), 'utf8')
    for (const m of html.matchAll(/data-i18n(?:-title|-aria)?="([^"]*)"/g)) keys.add(m[1])
    expect(keys.size).toBeGreaterThan(30)
    expect([...keys].filter((g) => !(g in en))).toEqual([])
  })

  it('every t("German") literal has an English translation', () => {
    const missing = [...used].filter((g) => !(g in en))
    expect(missing).toEqual([])
  })
})

describe('i18n — variable-keyed lookup maps are fully covered', () => {
  // DOT_LABEL values (Tree.jsx uses t(DOT_LABEL[c]))
  it('every DOT_LABEL value is a key in en.js', () => {
    const missing = Object.values(DOT_LABEL).filter((v) => !(v in en))
    expect(missing, 'DOT_LABEL values missing from en.js').toEqual([])
  })

  // STATUS_DE values (ContextMenu.jsx uses t(STATUS_DE[key]))
  it('every STATUS_DE display value is a key in en.js', () => {
    const missing = STATUS_DE_VALUES.filter((v) => !(v in en))
    expect(missing, 'STATUS_DE values missing from en.js').toEqual([])
  })

  // METHOD_DE values (PreviewControls.jsx uses t(METHOD_DE[m]))
  it('every METHOD_DE display value is a key in en.js', () => {
    const missing = METHOD_DE_VALUES.filter((v) => !(v in en))
    expect(missing, 'METHOD_DE values missing from en.js').toEqual([])
  })

  // Count plural keys (App.jsx uses t(resp.count === 1 ? 'Eintrag' : 'Einträge'))
  it('count plural keys (Eintrag / Einträge) are present in en.js', () => {
    const missing = COUNT_KEYS.filter((v) => !(v in en))
    expect(missing, 'count plural keys missing from en.js').toEqual([])
  })

  // DATEV_VERDICT_KEY values (App.jsx / pdftool use t(datevVerdictKey(verdict)))
  it('every DATEV_VERDICT_KEY value is a key in en.js', () => {
    const missing = Object.values(DATEV_VERDICT_KEY).filter((v) => !(v in en))
    expect(missing, 'DATEV_VERDICT_KEY values missing from en.js').toEqual([])
  })

  // validateFiling error messages (DatevFileDialog.jsx uses t(valid.error))
  it('every validateFiling error message is a key in en.js', () => {
    const missing = VALIDATE_FILING_MESSAGES.filter((v) => !(v in en))
    expect(missing, 'validateFiling messages missing from en.js').toEqual([])
  })
})

describe('resolveInitialLang', () => {
  it('prefers a valid stored choice', () => expect(resolveInitialLang('en-GB', 'de-DE')).toBe('en-GB'))
  it('maps a legacy/generic English choice to en-US', () => {
    expect(resolveInitialLang('en', 'de-DE')).toBe('en-US')
    expect(resolveInitialLang(null, 'en')).toBe('en-US')
  })
  it('matches the exact browser locale, else the 2-letter language', () => {
    expect(resolveInitialLang(null, 'en-US')).toBe('en-US')
    expect(resolveInitialLang(null, 'en-GB')).toBe('en-GB')
    expect(resolveInitialLang('xx', 'de-AT')).toBe('de')
  })
  it('defaults when nothing matches', () => expect(resolveInitialLang(null, 'it-IT')).toBe(DEFAULT_LANG))
})
