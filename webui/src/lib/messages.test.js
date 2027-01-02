import { describe, it, expect } from 'vitest'
import { readFileSync } from 'fs'
import { dirname, resolve } from 'path'
import { fileURLToPath } from 'url'
import { localizeMessage, replaceReason, MAX_LOCALIZE_LEN, MESSAGE_TEMPLATES } from './messages'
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

  it('W-9: localizes the PDF-Tool open/lock errors', () => {
    for (const de of [
      'Dieser Eintrag ist bereits im PDF-Tool geöffnet.',
      'Dieser Eintrag wird gerade im PDF-Tool bearbeitet und kann nicht gleichzeitig geändert werden.',
      'Ordner können nicht im PDF-Tool geöffnet werden.',
      'Eintrag hat keine PDF-Daten.',
      'PDF-Tool konnte nicht geöffnet werden.',
    ]) expect(localizeMessage(t, de), de).not.toBe(de)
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
    expect(localizeMessage(t, 'x.pdf: verschlüsseltes PDF – Einschränkungen des Eigentümers (Drucken/Kopieren) gehen beim Bearbeiten verloren'))
      .toBe('x.pdf: encrypted PDF – the owner\'s restrictions (printing/copying) are lost when editing')
    expect(localizeMessage(t, 'r.pdf: enthält eingebettete Dateien (factur-x.xml), die beim Speichern und Exportieren entfallen – Originaldatei aufbewahren'))
      .toBe('r.pdf: contains embedded files (factur-x.xml) that are left out when saving and exporting – keep the original file')
    expect(localizeMessage(t, 'kaputt.zip: Archiv/E-Mail konnte nicht gelesen werden (Bad magic number)'))
      .toBe('kaputt.zip: archive/email could not be read (Bad magic number)')
    expect(localizeMessage(t, 'alt.doc: Office-Programm zum Konvertieren nicht verfügbar (Word/Excel/PowerPoint erforderlich)'))
      .toBe('alt.doc: Office program for conversion not available (Word/Excel/PowerPoint required)')
    expect(localizeMessage(t, 'müll.pdf: beschädigte oder ungültige Datei'))
      .toBe('müll.pdf: damaged or invalid file')
    expect(localizeMessage(t, 'brief.docx: Dokument verweist auf eine externe Vorlage/Quelle und wird aus Sicherheitsgründen nicht importiert'))
      .toBe('brief.docx: document references an external template/source and was not imported for security reasons')
  })

  it('a disguised file is named in the language of the window, alone and in an archive', () => {
    const de = "'r.pdf' sieht aus wie Windows-Programm (EXE/DLL), nicht wie .pdf – abgelehnt."
    const us = "'r.pdf' looks like Windows program (EXE/DLL), not like .pdf – rejected."
    expect(localizeMessage(t, de)).toBe(us)
    expect(localizeMessage(t, `m.eml: ${de}`)).toBe(`m.eml: ${us}`)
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
      + readFileSync(resolve(here, '..', '..', '..', 'core', 'commands.py'), 'utf8')
      + readFileSync(resolve(here, '..', 'App.jsx'), 'utf8')
      + readFileSync(resolve(here, '..', '..', '..', 'universal_importer', 'converters.py'), 'utf8')
      + readFileSync(resolve(here, '..', '..', '..', 'universal_importer', 'importer.py'), 'utf8')
      + readFileSync(resolve(here, '..', '..', '..', 'infra', 'file_lock.py'), 'utf8')
      + readFileSync(resolve(here, '..', '..', '..', 'infra', 'tools.py'), 'utf8')
      + readFileSync(resolve(here, '..', '..', '..', 'core', 'sniff.py'), 'utf8')
    const joined = src.replace(/"\s*\n\s*(f?)"/g, '')  // implicit Python string concatenation
    for (const { tpl } of MESSAGE_TEMPLATES) {
      // produced by the separate belegtool-archives package (not in this repo's sources)
      if (tpl.startsWith('{name} – nicht importierbar')) continue
      for (const frag of tpl.split(/\{\w+\}/).filter((f) => f.trim().length > 3).map((f) => f.replace(/^: /, ''))) {
        expect(joined.includes(frag) || src.includes(frag), `${tpl} :: missing fragment "${frag}"`).toBe(true)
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
    ['Ordner können nicht im PDF-Tool geöffnet werden.', 'Folders cannot be opened in the PDF tool.'],
    ['Knoten hat keine PDF-Daten.', 'The node has no PDF data.'],
    ['Export lieferte keine Datei.', 'The export produced no file.'],
    ['Keine Daten zum Zurückschreiben.', 'No data to write back.'],
    ['Dieses Dokument ist nicht (gültig) mit DATEV verknüpft.', 'This document is not (validly) linked to DATEV.'],
    ['Ausgecheckte Datei ist nicht beschreibbar.', 'The checked-out file is not writable.'],
    ['PDF-Tool konnte nicht geöffnet werden.', 'The PDF tool could not be opened.'],
    // refused PDF inside an archive/mail, and a backup that could not be made
    ['a.pdf – nicht importierbar (Datei ist zugleich PDF und ZIP-Archiv)', 'a.pdf – not importable (file is a PDF and a ZIP archive at once)'],
    ['a.pdf – nicht importierbar (Datei ist unvollständig (PDF-Ende fehlt))', 'a.pdf – not importable (file is incomplete (end of PDF missing))'],
    ['Die Sicherungskopie konnte nicht angelegt werden – die Originaldatei wurde nicht überschrieben: Die Originaldatei ist nicht erreichbar',
      'The backup copy could not be created – the original file was not overwritten: The original file cannot be reached'],
    ['a.pdf – nicht importierbar (Datei enthält keine lesbaren Seiten)', 'a.pdf – not importable (file has no readable pages)'],
    ['a.pdf – nicht importierbar (beschädigte oder ungültige Datei)', 'a.pdf – not importable (damaged or invalid file)'],
    ['a.pdf: In der Datei beschädigte Seiten fehlen (Anzahl: 1)', 'a.pdf: Pages damaged in the file are missing (count: 1)'],
    ['M.belegtool: Auf dem Laufwerk ist kein Platz mehr frei (vorherige Fassung: C:\\A\\M.belegtool.1.bak)',
      'M.belegtool: there is no space left on the drive (previous version: C:\\A\\M.belegtool.1.bak)'],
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
      "a.pdf: unexpected content for 'a.pdf': the file does not start like a .pdf."],
    ["a.pdf: 'a.pdf' sieht aus wie a Windows program, nicht wie .pdf – abgelehnt.",
      "a.pdf: 'a.pdf' looks like a Windows program, not like .pdf – rejected."],
    ['a.docx: Ungültige PDF-Daten erzeugt aus Datei: C:\\x\\a.docx', 'a.docx: invalid PDF data produced from file: C:\\x\\a.docx'],
    ['a.docx: Ungültige PDF-Daten erzeugt für: a.docx', 'a.docx: invalid PDF data produced for: a.docx'],
    ['a.pdf: Fehler beim Laden des PDFs: boom', 'a.pdf: error loading the PDF: boom'],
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
      .toBe('Only 1 of 3 part(s) filed to DATEV — those already filed remain in DATEV.')
  })
  it('localizes the static filing errors', () => {
    expect(localizeMessage(t, 'Kein Mandant angegeben.')).toBe('No client specified.')
    expect(localizeMessage(t, 'Keine Daten zum Ablegen.')).toBe('No data to file.')
    expect(localizeMessage(t, 'Dokument ist bereits mit DATEV verknüpft.')).toBe('Document is already linked to DATEV.')
    expect(localizeMessage(t, 'DATEV-Ablage läuft bereits.')).toBe('A DATEV filing is already running.')
  })
})

describe('TX-1..4: previously uncovered backend messages localize', () => {
  const CASES = [
    ['a.txt: Textdatei zu groß', 'a.txt: text file too large'],
    ['a.png: Bild zu groß (mehr als 100 Megapixel)', 'a.png: image too large (more than 100 megapixels)'],
    ['a.html: HTML-Datei zu groß', 'a.html: HTML file too large'],
    ['a.html: HTML-Datei zu komplex (zu groß)', 'a.html: HTML file too complex (too large)'],
    ['a.html: HTML-Datei zu tief verschachtelt (zu groß)', 'a.html: HTML file nested too deeply (too large)'],
    ['a.pdf: Fehler beim Laden des PDFs: boom', 'a.pdf: error loading the PDF: boom'],
    ['a.belegtool: Baumtiefe überschreitet das Limit von 200 Ebenen.', 'a.belegtool: tree depth exceeds the limit of 200 levels.'],
    ['Baumtiefe überschreitet das Limit von 200 Ebenen.', 'Tree depth exceeds the limit of 200 levels.'],
    ["a.docx: Unerwarteter Inhalt für 'a.docx': die Datei beginnt nicht wie ein .docx.",
      "a.docx: unexpected content for 'a.docx': the file does not start like a .docx."],
    ["a.pdf: 'a.pdf' sieht aus wie ELF-Binärdatei, nicht wie .pdf – abgelehnt.",
      "a.pdf: 'a.pdf' looks like ELF binary, not like .pdf – rejected."],
    ['a.png: Ungültige PDF-Daten erzeugt für: a.png', 'a.png: invalid PDF data produced for: a.png'],
    ['a.png: Ungültige PDF-Daten erzeugt aus Datei: C:\\x\\a.png', 'a.png: invalid PDF data produced from file: C:\\x\\a.png'],
    ['DATEV-Modus ist aus.', 'DATEV mode is off.'],
    ['Dieses Dokument ist nicht (gültig) mit DATEV verknüpft.', 'This document is not (validly) linked to DATEV.'],
    ['Keine Daten zum Zurückschreiben.', 'No data to write back.'],
    ['Keine Daten zum Ablegen.', 'No data to file.'],
    ['Kein Mandant angegeben.', 'No client specified.'],
    ['Keine Verbindung zur DATEV-Schnittstelle.', 'No connection to the DATEV interface.'],
    ['Export lieferte keine Datei.', 'The export produced no file.'],
    ['Kein lokaler Speicherort gebunden.', 'No local save location bound.'],
    ['Ausgecheckte Datei ist nicht beschreibbar.', 'The checked-out file is not writable.'],
    ['Nur 1 von 3 Teil(en) nach DATEV abgelegt — die bereits abgelegten bleiben in DATEV.',
      'Only 1 of 3 part(s) filed to DATEV — those already filed remain in DATEV.'],
    ['Nichts nach DATEV abgelegt: Kein gültiger DATEV-Benutzer gefunden.', 'Nothing filed to DATEV: No valid DATEV user found.'],
    ['Keine Daten zum Speichern.', 'No data to save.'],
    ['Nur 1 von 3 Teil(en) nach DATEV abgelegt, 2 weitere in DATEV angelegt, aber nicht verknüpft — NICHT erneut exportieren, bitte zuerst in DATEV prüfen.',
      'Only 1 of 3 part(s) filed to DATEV, 2 more created in DATEV but not linked — do NOT export again, check DATEV first.'],
    ['Nur 1 von 3 Teil(en) nach DATEV abgelegt, 2 weitere möglicherweise in DATEV angelegt — NICHT erneut exportieren, bitte zuerst in DATEV prüfen.',
      'Only 1 of 3 part(s) filed to DATEV, 2 more possibly created in DATEV — do NOT export again, check DATEV first.'],
    ['Nur 1 von 3 Teil(en) nach DATEV abgelegt, 1 weitere in DATEV angelegt, aber nicht verknüpft, 1 möglicherweise angelegt — NICHT erneut exportieren, bitte zuerst in DATEV prüfen.',
      'Only 1 of 3 part(s) filed to DATEV, 1 more created in DATEV but not linked, 1 possibly created — do NOT export again, check DATEV first.'],
    ['In DATEV möglicherweise angelegt — NICHT erneut ablegen, bitte zuerst in DATEV prüfen.',
      'Possibly created in DATEV — do NOT file again, check in DATEV first.'],
    ['In DATEV angelegt, aber nicht verknüpft — NICHT erneut ablegen, bitte zuerst in DATEV prüfen.',
      'Created in DATEV but not linked — do NOT file again, check in DATEV first.'],
    ['Ungültiger Befehl: x; y', 'Invalid command: x; y'],
    ['Datei nicht importierbar: kaputt', 'File cannot be imported: kaputt'],
    ['Dieser Pfad darf nicht direkt geöffnet werden', 'This path cannot be opened directly'],
    ['ungültiger Wert', 'invalid value'],
    ['Unvollständig geschrieben: 5 von 9 Bytes', 'Incompletely written: 5 of 9 bytes'],
    ['Konnte die vorhandene Datei vor dem Speichern nicht sichern: C:\\a.belegtool',
      'Could not back up the existing file before saving: C:\\a.belegtool'],
    ['x.pdf – nicht importierbar', 'x.pdf – not importable'],
    ['x.pdf – nicht importierbar (zu groß)', 'x.pdf – not importable (too large)'],
    ['x.pdf – nicht importierbar (Limit überschritten)', 'x.pdf – not importable (limit exceeded)'],
    ['x.zip – nicht importierbar (zu tief verschachtelt)', 'x.zip – not importable (nested too deeply)'],
    ['Weitere Einträge – nicht importierbar (Limit überschritten)', 'More entries – not importable (limit exceeded)'],
    ['Weitere Anhänge – nicht importierbar (Limit überschritten)', 'More attachments – not importable (limit exceeded)'],
    ['Weitere Teile – nicht importierbar (Limit überschritten)', 'More parts – not importable (limit exceeded)'],
  ]
  for (const [de, enText] of CASES) {
    it(de, () => { expect(localizeMessage(t, de)).toBe(enText) })
  }
})

// R11-1: every template must be linear on adversarial input (no polynomial backtracking).
describe('localizeMessage is linear (R11-1)', () => {
  const tt = (key, vars) => translate('en-US', key, vars)
  const adversarial = (tpl, n) => {
    const lits = tpl.split(/\{\w+\}/).filter(Boolean)
    const unit = lits.map((l) => l.slice(0, -1)).join('')  // near-miss: every literal minus its last char
    return unit.repeat(Math.ceil(n / Math.max(unit.length, 1))).slice(0, n)
  }
  for (const n of [5000, 50000]) {
    it(`all templates answer ${n}-char adversarial inputs in < 50 ms total`, () => {
      const once = () => {
        const t0 = performance.now()
        for (const { tpl } of MESSAGE_TEMPLATES) {
          localizeMessage(tt, adversarial(tpl, n))
          localizeMessage(tt, tpl.replace(/\{\w+\}/g, 'x'.repeat(n / 4)).slice(0, n))
          localizeMessage(tt, ': \'a\' sieht aus wie '.repeat(n / 20) + ', nicht wie '.repeat(n / 12) + ' – abgelehn')
        }
        return performance.now() - t0
      }
      // the best of several: other work on the computer only ever adds time
      expect(Math.min(...Array.from({ length: 8 }, once))).toBeLessThan(50)
    })
  }
  it('bounded input below the cap still matches the 4-variable template', () => {
    expect(localizeMessage(tt, "a.pdf: 'x.bin' sieht aus wie EXE, nicht wie PDF – abgelehnt.")).toContain('x.bin')
  })
})

describe('R17 export part cap message', () => {
  it('localizes the dynamic "Zu viele Teile" message to English', () => {
    expect(localizeMessage(t, 'Zu viele Teile (600, höchstens 500) – bitte größere Seitenzahl wählen'))
      .toBe('Too many parts (600, at most 500) – please choose a larger page count')
  })
})

describe('localizeMessage boundaries (audit R20)', () => {
  it('a message longer than the hard cap is returned untouched, even if it would match a template', () => {
    const long = 'a'.repeat(MAX_LOCALIZE_LEN) + ': Datei ist passwortgeschützt'
    expect(long.length).toBeGreaterThan(MAX_LOCALIZE_LEN)
    expect(localizeMessage(t, long)).toBe(long)
    const ok = 'a'.repeat(MAX_LOCALIZE_LEN - 40) + ': Datei ist passwortgeschützt'
    expect(localizeMessage(t, ok)).toBe(ok.replace(': Datei ist passwortgeschützt', ': file is password-protected'))
  })
  it('a list about 30 refused files is still translated (audit round 96)', () => {
    const list = Array.from({ length: 30 }, (_, i) => `Beleg ${i}.pdf: Datei ist passwortgeschützt`).join('; ')
    expect(localizeMessage(t, list)).toBe(list.replaceAll('Datei ist passwortgeschützt', 'file is password-protected'))
  })
  it('a variable is never matched by an EMPTY capture (last position)', () => {
    const m = ': Datei ist passwortgeschützt'
    expect(localizeMessage(t, m)).toBe(m)
  })
  it('a variable is never matched by an EMPTY capture (middle position)', () => {
    const m = 'Zu viele Teile (, höchstens 5) – bitte größere Seitenzahl wählen'
    expect(localizeMessage(t, m)).toBe(m)
  })
})

describe('localizeMessage — tails with "; " stay verbatim for whole templates (audit x3, MU-26)', () => {
  it('"ungültige Daten: …" keeps an exception text that contains "; " and looks like a message', () => {
    const tail = 'bad; a.pdf: Datei ist passwortgeschützt'
    expect(localizeMessage(t, `ungültige Daten: ${tail}`)).toBe(`invalid data: ${tail}`)
  })
  it('"Ohne Seiten übersprungen: …" keeps a name list containing "; "', () => {
    const names = 'x; a.pdf: Datei ist passwortgeschützt'
    expect(localizeMessage(t, `Ohne Seiten übersprungen: ${names}`))
      .toBe(t('Ohne Seiten übersprungen: {names}', { names }))
    expect(localizeMessage(t, `Ohne Seiten übersprungen: ${names}`)).not.toContain('password-protected')
  })
  it('an export warning with both kinds of notes is translated completely (audit round 38)', () => {
    expect(localizeMessage(t, 'X: Seiten fehlen im Export (Quelldaten beschädigt oder Seitenzahl falsch); Ohne Seiten übersprungen: a; b'))
      .toBe(`${t('{name}: Seiten fehlen im Export (Quelldaten beschädigt oder Seitenzahl falsch)', { name: 'X' })}; ${t('Ohne Seiten übersprungen: {names}', { names: 'a; b' })}`)
  })
  it('non-string / empty input is returned untouched and never throws', () => {
    expect(localizeMessage(t, 42)).toBe(42)
    expect(localizeMessage(t, null)).toBe(null)
    expect(localizeMessage(t, undefined)).toBe(undefined)
    expect(localizeMessage(t, '')).toBe('')
    expect(localizeMessage(t, { a: 1 })).toEqual({ a: 1 })
  })
})

describe('whole strings first (audit round 79)', () => {
  it('every string without a placeholder is translated as it stands, also with „; “ in it', () => {
    const plain = Object.keys(en).filter((k) => !/\{\w+\}/.test(k))
    expect(plain.filter((k) => k.includes('; ')).length).toBeGreaterThan(3)
    for (const k of plain) expect(localizeMessage(t, k), k).toBe(t(k))
  })
})

describe('a list of reasons, one for each file (audit round 95)', () => {
  const CUT = 'h1.pdf: Datei ist unvollständig (PDF-Ende fehlt)'
  const BAD = 'k.belegtool: Datei beschädigt – nicht importiert: Dokumentstruktur fehlt'

  it('the message of the file before is translated on its own', () => {
    expect(localizeMessage(t, `${CUT}; ${BAD}`)).toBe(`${localizeMessage(t, CUT)}; ${localizeMessage(t, BAD)}`)
    expect(localizeMessage(t, CUT)).not.toBe(CUT)
  })

  it.each([
    [CUT, CUT, '', ''],
    [`x: 1; ${CUT}; y: 2`, CUT, '', 'x: 1; y: 2'],
    [`${CUT}; y: 2`, CUT, 'neu $&', 'neu $&; y: 2'],
    [`Teilweise importiert — ${CUT}; y: 2`, CUT, 'neu', 'Teilweise importiert — neu; y: 2'],
    [`gr${CUT}; ${CUT}`, CUT, 'neu', `gr${CUT}; neu`], // the end of another name
    ['x; a; b: 1', 'a; b: 1', '', 'x'],
    ['x: 1', CUT, 'neu', null],
    ['x: 1', undefined, 'neu', null],
  ])('replaceReason(%j, %j, %j) is %j', (message, reason, next, result) => {
    expect(replaceReason(message, reason, next)).toBe(result)
  })
})
