import { describe, it, expect } from 'vitest'
import { readFileSync } from 'fs'
import { dirname, resolve } from 'path'
import { fileURLToPath } from 'url'
import { localizeMessage, MESSAGE_TEMPLATES } from './messages'
import { translate } from '../i18n/index'
import { en } from '../i18n/en'

const t = (key, vars) => translate('en-US', key, vars)

describe('localizeMessage (host-level backend messages)', () => {
  it('localizes static backend strings via the plain t() lookup', () => {
    expect(localizeMessage(t, 'nichts zu exportieren')).toBe('nothing to export')
    expect(localizeMessage(t,
      'Diese Datei wird bereits bearbeitet und kann nur von einer Person gleichzeitig geöffnet werden.'))
      .toBe('This file is already being edited and can only be opened by one person at a time.')
  })

  it('keeps the dynamic part of "ungültige Daten: …"', () => {
    expect(localizeMessage(t, 'ungültige Daten: Incorrect padding'))
      .toBe('invalid data: Incorrect padding')
  })

  it('localizes the per-file import errors, filename and extension surviving', () => {
    expect(localizeMessage(t, 'scan.xyz: Dateityp .xyz wird nicht unterstützt'))
      .toBe('scan.xyz: file type .xyz is not supported')
    expect(localizeMessage(t, 'geheim.pdf: Datei ist passwortgeschützt'))
      .toBe('geheim.pdf: file is password-protected')
    expect(localizeMessage(t, 'kaputt.zip: Archiv/E-Mail konnte nicht gelesen werden (Bad magic number)'))
      .toBe('kaputt.zip: archive/email could not be read (Bad magic number)')
    expect(localizeMessage(t, 'alt.doc: Office-Programm zum Konvertieren nicht verfügbar (Word/Excel/PowerPoint erforderlich)'))
      .toBe('alt.doc: Office program for conversion not available (Word/Excel/PowerPoint required)')
    expect(localizeMessage(t, 'müll.pdf: beschädigte oder ungültige Datei'))
      .toBe('müll.pdf: damaged or invalid file')
    expect(localizeMessage(t, 'brief.docx: Dokument verweist auf eine externe Vorlage/Quelle und wird aus Sicherheitsgründen nicht importiert'))
      .toBe('brief.docx: document references an external template/source and was not imported for security reasons')
  })

  it('localizes a "; "-joined multi-file warning part by part', () => {
    expect(localizeMessage(t, 'a.pdf: Datei ist passwortgeschützt; b.xyz: Dateityp .xyz wird nicht unterstützt'))
      .toBe('a.pdf: file is password-protected; b.xyz: file type .xyz is not supported')
  })

  it('localizes the composite "Teilweise importiert — …" including the nested warning', () => {
    expect(localizeMessage(t, 'Teilweise importiert — geheim.pdf: Datei ist passwortgeschützt'))
      .toBe('Partially imported — geheim.pdf: file is password-protected')
  })

  it('localizes the export skip warning with the names intact', () => {
    expect(localizeMessage(t, 'Ohne Seiten übersprungen: Leer 1, Leer 2'))
      .toBe('Skipped (no pages): Leer 1, Leer 2')
  })

  it('passes unknown messages through unchanged (German source fallback)', () => {
    expect(localizeMessage(t, 'Völlig unbekannter Fehler: xyz')).toBe('Völlig unbekannter Fehler: xyz')
    expect(localizeMessage(t, '')).toBe('')
    expect(localizeMessage(t, null)).toBe(null)
  })

  it('every template is a key in en.js (translation exists)', () => {
    for (const { tpl } of MESSAGE_TEMPLATES) {
      expect(typeof en[tpl], tpl).toBe('string')
    }
  })

  it('templates match what the backend actually formats (drift lock)', () => {
    // The static fragments of each template must appear verbatim in the source
    // that produces the message (core/api.py, formats/pdf_storage.py and
    // formats/toc_export.py for the load/export degradations, or App.jsx for the
    // composites). Resolve from THIS file's location (src/lib/), not process.cwd(),
    // so the test is invocation-independent (F-6).
    const here = dirname(fileURLToPath(import.meta.url))
    const src = readFileSync(resolve(here, '..', '..', '..', 'core', 'api.py'), 'utf8')
      + readFileSync(resolve(here, '..', '..', '..', 'formats', 'pdf_storage.py'), 'utf8')
      + readFileSync(resolve(here, '..', '..', '..', 'formats', 'toc_export.py'), 'utf8')
      + readFileSync(resolve(here, '..', 'App.jsx'), 'utf8')
      + readFileSync(resolve(here, '..', '..', '..', 'universal_importer', 'importer.py'), 'utf8')
      + readFileSync(resolve(here, '..', '..', '..', 'universal_importer', 'converters.py'), 'utf8')
      + readFileSync(resolve(here, '..', '..', '..', 'infra', 'file_lock.py'), 'utf8')
    for (const { tpl } of MESSAGE_TEMPLATES) {
      for (const frag of tpl.split(/\{\w+\}/).filter((f) => f.trim().length > 3)) {
        expect(src.includes(frag), `${tpl} :: missing fragment "${frag}"`).toBe(true)
      }
    }
  })
})

// audit r4 (R4-I18N-1/-2/-3): every user-visible backend string must localize (no German
// left in the en output). Pairs = [backend German, expected en-US].
describe('r4: user-visible backend strings are localized', () => {
  const CASES = [
    // I18N-2 static organizer errors
    ['Dieser Knoten wird gerade im PDF-Tool bearbeitet und kann nicht gleichzeitig geändert werden.',
      'This node is currently being edited in the PDF-Tool and cannot be changed at the same time.'],
    ['Dieser Knoten ist bereits im PDF-Tool geöffnet.', 'This node is already open in the PDF-Tool.'],
    ['Ordner können nicht im PDF-Tool geöffnet werden.', 'Folders cannot be opened in the PDF-Tool.'],
    ['Knoten hat keine PDF-Daten.', 'The node has no PDF data.'],
    ['Export lieferte keine Datei.', 'The export produced no file.'],
    ['Keine Daten zum Zurückschreiben.', 'No data to write back.'],
    ['Dieses Dokument ist nicht (gültig) mit DATEV verknüpft.', 'This document is not (validly) linked to DATEV.'],
    ['Ausgecheckte Datei ist nicht beschreibbar.', 'The checked-out file is not writable.'],
    ['PDF-Tool konnte nicht geöffnet werden.', 'The PDF-Tool could not be opened.'],
    // I18N-1 load warnings (also nested in the degraded-open banner)
    ['Knoten A: Tags ungültig – verworfen', 'Knoten A: invalid tags – discarded'],
    ['Knoten A: ungültige Tags verworfen', 'Knoten A: invalid tags discarded'],
    ['Knoten A: Knoten-ID ungültig – neu vergeben', 'Knoten A: node ID invalid – reassigned'],
    ['Knoten A: Status ungültig – verworfen', 'Knoten A: invalid status – discarded'],
    ['Knoten-ID doppelt – 2 neu vergeben', 'Duplicate node IDs – 2 reassigned'],
    ['Baumtiefe überschreitet das Limit von 200 Ebenen.', 'Tree depth exceeds the limit of 200 levels.'],
    ["Knotenname ungültig (5) – ersetzt durch 'unnamed'", "Invalid node name (5) – replaced by 'unnamed'"],
    ['0 lesbare Seiten trotz Dokumentknoten', '0 readable pages despite document nodes'],
    ['Reparatur ergab 0 Seiten', 'Repair yielded 0 pages'],
    ['Datei beschädigt geladen: Knoten A: Tags ungültig – verworfen — Speichern legt eine neue Datei an.',
      'File loaded damaged: Knoten A: invalid tags – discarded — saving creates a new file.'],
    // I18N-3 import / converter / save errors (generic "{name}: {msg}" fallback + specific)
    ['a.png: Bild zu groß (Pixel)', 'a.png: image too large (pixels)'],
    ['a.txt: Textdatei zu groß', 'a.txt: text file too large'],
    ['a.html: HTML-Datei zu groß', 'a.html: HTML file too large'],
    ["a.pdf: Unerwarteter Inhalt für 'a.pdf': die Datei beginnt nicht wie ein .pdf.",
      "a.pdf: Unexpected content for 'a.pdf': the file does not start like a .pdf."],
    ["a.pdf: 'a.pdf' sieht aus wie a Windows program, nicht wie .pdf – abgelehnt.",
      "a.pdf: 'a.pdf' looks like a Windows program, not like .pdf – rejected."],
    ['a.docx: Ungültige PDF-Daten erzeugt aus Datei: C:\\x\\a.docx', 'a.docx: Invalid PDF data produced from file: C:\\x\\a.docx'],
    ['a.docx: Ungültige PDF-Daten erzeugt für: a.docx', 'a.docx: Invalid PDF data produced for: a.docx'],
    ['a.pdf: Fehler beim Laden des PDFs: boom', 'a.pdf: Error loading the PDF: boom'],
    ['Unvollständig geschrieben: 5 von 9 Bytes', 'Incompletely written: 5 of 9 bytes'],
    ['Konnte die vorhandene Datei vor dem Speichern nicht sichern: C:\\x.belegtool',
      'Could not back up the existing file before saving: C:\\x.belegtool'],
  ]
  it.each(CASES)('%s', (de, en) => {
    expect(localizeMessage(t, de)).toBe(en)
  })

  it('a static key containing ": " is NOT swallowed by the generic "{name}: {msg}" fallback', () => {
    expect(localizeMessage(t, 'DATEV: Das Dokument ist ausgecheckt — nur lokal speichern möglich.'))
      .toBe(t('DATEV: Das Dokument ist ausgecheckt — nur lokal speichern möglich.'))
  })
})


describe('audit r7 D7 — DATEV filing messages', () => {
  it('localizes the split-partial message with its numbers', () => {
    expect(localizeMessage(t, 'Nur 1 von 3 Teil(en) nach DATEV abgelegt — die bereits abgelegten bleiben in DATEV.'))
      .toBe('Only 1 of 3 part(s) filed to DATEV — the ones already filed remain in DATEV.')
  })
  it('localizes the static filing errors', () => {
    expect(localizeMessage(t, 'Kein Mandant angegeben.')).toBe('No client specified.')
    expect(localizeMessage(t, 'Keine Daten zum Ablegen.')).toBe('No data to file.')
    expect(localizeMessage(t, 'Dokument ist bereits mit DATEV verknüpft.')).toBe('Document is already linked to DATEV.')
    expect(localizeMessage(t, 'DATEV-Ablage läuft bereits.')).toBe('A DATEV filing is already running.')
  })
})
