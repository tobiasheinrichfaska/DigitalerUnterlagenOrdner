import { describe, it, expect } from 'vitest'
import { readFileSync } from 'fs'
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
    // failed export slices, preview render error) = 218, PLUS the 2 AGPL §13 licence/source strings of the Help modal = 220, MINUS the dead key 'Mandantennummer für die DATEV-Ablage' (no t() call; removed, audit r1 F9) = 219, PLUS 2 audit r2 error strings (R2-C2 no-smaller-version, R2-08 session gone) = 221, PLUS 1 audit r4 error string (R4-PT1 multi-sheet document refused by the PDF-Tool save) = 222, PLUS 28 audit r4 backend strings (R4-I18N-1/-2/-3: load warnings, PDF-Tool/DATEV/export errors, import/converter/save errors, generic per-file fallback) = 250, PLUS 1 audit r5 command error (R5-F2 duplicate new_id) = 251, PLUS 2 audit r6 strings (R5N-1: duplicate-uid load warning + cyclic-tree command error) = 253, PLUS 3 audit r7 command errors (R7-M1 page-count mismatch, R7-L3 single page, R7-L2 no pages) = 256, PLUS 8 audit r7 DATEV filing strings (D1/D2/D3 backend errors, D7 three backend sentences + 'Nicht abgelegt', D5 Belegdatum) = 264, PLUS 1 audit r8 command error (R8-H15 part size >= page count) = 265.
    // If a string is added, bump this deliberately — and add it to every full-coverage language (or PENDING).
    expect(Object.keys(en).length).toBe(266)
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
    // AGPL §13 licence & source footer of the Help modal — de + en only, batch-translated later
    'Lizenz & Quelltext',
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
  const files = ['App.jsx', 'Tree.jsx', 'ContextMenu.jsx', 'PreviewControls.jsx', 'Preview.jsx',
                 'Toolbar.jsx', 'SaveSplitButton.jsx', 'TagEditor.jsx', 'TagViewBar.jsx', 'ExportDialog.jsx',
                 'HelpModal.jsx', 'PreviewPane.jsx', 'SaveDialog.jsx', 'StatusBar.jsx', 'DatevBar.jsx',
                 'DatevFileDialog.jsx', 'lib/status.js']
  const re = /\bt\(\s*(['"])((?:\\.|(?!\1).)*)\1/g

  // Resolve from THIS file's location (src/i18n/) → src/, not process.cwd(), so the
  // scan is invocation-independent (F-6).
  const srcDir = resolve(dirname(fileURLToPath(import.meta.url)), '..')
  const used = new Set()
  for (const f of files) {
    try {
      const src = readFileSync(resolve(srcDir, f), 'utf8')
      let m
      while ((m = re.exec(src))) used.add(m[2])
    } catch {
      // file not found — skip silently (keeps the list optional)
    }
  }

  it('found a meaningful number of literal t() calls', () => {
    expect(used.size).toBeGreaterThan(30)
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
