// Localizes backend (CoreApi) messages that carry DYNAMIC parts. Static German
// strings localize via a plain t(msg) lookup; the messages below are formatted by
// the Python host (filename, exception text, skipped names baked in), so an exact
// dictionary hit is impossible. Each template here is the exact German wording the
// backend produces (and a key in en.js): reverse-match the raw message back to
// template + variables, then re-emit through t(template, vars) — the static wording
// translates while the dynamic values survive. Pure, UI-free, data-driven.
//
// Keep in sync with core/api.py (_friendly_import_error + the export/import
// warnings), formats/pdf_storage.py + formats/toc_export.py (the load/export
// integrity warnings) and App.jsx's composites ("Teilweise importiert",
// "Datei beschädigt geladen") — messages.test.js locks the static fragments
// against all four sources.

export const MESSAGE_TEMPLATES = [
  // whole  = the dynamic tail may itself contain '; ' → match BEFORE the '; ' split.
  // nested = variables that are themselves backend messages → localize recursively.
  { tpl: 'Teilweise importiert — {warning}', nested: ['warning'], whole: true },
  // degraded .belegtool load (H-1/M-3, 2026-11-04) — composed in App.jsx, parts from pdf_storage
  { tpl: 'Datei beschädigt geladen: {warning} — Speichern legt eine neue Datei an.', nested: ['warning'], whole: true },
  { tpl: '{name}: Datei beschädigt – nicht importiert: {warning}', nested: ['warning'], whole: true },
  { tpl: '{name}: beginnt hinter dem Seitenende – übersprungen' },
  { tpl: '{name}: ragt über das Seitenende hinaus – gekürzt' },
  { tpl: '{name}: ungültige Seitenanzahl ({value})' },
  { tpl: '{name}: beschädigte Seiten fehlen (Anzahl: {n})' },
  { tpl: '{name}: alle Seiten beschädigt – übersprungen' },
  { tpl: '{name}: beschädigte Seiten sind leer (Anzahl: {n}) – Originaldatei aufbewahren' },
  { tpl: 'Zu viele Einträge im Dokument (höchstens {max}) – bitte auf mehrere Dokumente verteilen' },
  { tpl: '{n} Seiten mehr als die Struktur beschreibt – nicht zugeordnet' },
  { tpl: 'In der Datei beschädigte Seiten fehlen (Anzahl: {n})' },
  { tpl: '{name}: Seiten fehlen im Export (Quelldaten beschädigt oder Seitenzahl falsch)' },
  { tpl: 'ungültige Daten: {error}', whole: true },
  // another document was opened while the import ran (core/api.py import_paths)
  { tpl: 'Import abgebrochen, weil inzwischen ein anderes Dokument geöffnet wurde. Nicht importiert: {names}', whole: true },
  { tpl: 'Ohne Seiten übersprungen: {names}', whole: true },
  // audit r7 D7: split export → DATEV partial failure (core/api.py datev_export)
  { tpl: 'Zu viele Teile ({n}, höchstens {max}) – bitte größere Seitenzahl wählen' },
  { tpl: '{name}: Office-Programm zum Konvertieren nicht verfügbar (Word/Excel/PowerPoint erforderlich)' },
  { tpl: 'Nicht unterstützter Dateityp: {ext}' },
  { tpl: '{name}: Dateityp {ext} wird nicht unterstützt' },
  { tpl: '{name}: Datei ist passwortgeschützt' },
  { tpl: '{name}: enthält eingebettete Dateien ({files}), die beim Speichern und Exportieren entfallen – Originaldatei aufbewahren' },
  { tpl: '{name}: verschlüsseltes PDF – Einschränkungen des Eigentümers (Drucken/Kopieren) gehen beim Bearbeiten verloren' },
  { tpl: '{name}: Datei enthält keine lesbaren Seiten' },
  // content check + repair (core/sniff.py via core/api.py)
  { tpl: '{name}: nicht lesbar – bei einem Ordner bitte die Dateien darin ablegen' },
  { tpl: '{name}: Datei ist leer' },
  { tpl: '{name}: Datei ist zugleich PDF und ZIP-Archiv' },
  { tpl: '{name}: zusätzliche Daten vor dem PDF-Anfang' },
  { tpl: '{name}: Datei ist unvollständig (PDF-Ende fehlt)' },
  { tpl: '{name}: Endung passt nicht zum Inhalt – als PDF importiert' },
  { tpl: '{name}: Endung passt nicht zum Inhalt – als ZIP-Archiv importiert' },
  { tpl: '{name}: Endung passt nicht zum Inhalt – als E-Mail importiert' },
  { tpl: '{name}: Archiv oder E-Mail – bitte über „Importieren“ hinzufügen' },
  { tpl: '{name}: Reparatur fehlgeschlagen ({reason})', nested: ['reason'] },
  { tpl: '{name}: Archiv/E-Mail konnte nicht gelesen werden ({msg})' },
  { tpl: '{name}: beschädigte oder ungültige Datei' },
  { tpl: '{name}: Dokument verweist auf eine externe Vorlage/Quelle und wird aus Sicherheitsgründen nicht importiert' },
  // overwriting an opened plain PDF: the backup failed (core/api.py)
  { tpl: 'Die Sicherungskopie konnte nicht angelegt werden – die Originaldatei wurde nicht überschrieben: {reason}', nested: ['reason'], whole: true },
  // audit r4: load warnings (formats/pdf_storage.py)
  { tpl: '{name}: Tags ungültig – verworfen' },
  { tpl: '{name}: ungültige Tags verworfen' },
  { tpl: '{name}: Knoten-ID ungültig – neu vergeben' },
  { tpl: '{name}: Status ungültig – verworfen' },
  { tpl: 'Knoten-ID doppelt – {n} neu vergeben' },
  { tpl: 'Baumtiefe überschreitet das Limit von {n} Ebenen.' },
  { tpl: "Knotenname ungültig ({value}) – ersetzt durch 'unnamed'" },
  { tpl: 'Fehler beim Laden des PDFs: {error}', whole: true },
  // audit r4: importer / save errors
  { tpl: '{reason} (vorherige Fassung: {file})', nested: ['reason'], whole: true },
  { tpl: '{name}: Datei ist in einem anderen Programm geöffnet oder schreibgeschützt – bitte dort schließen oder einen anderen Namen wählen' },
  { tpl: '{name}: Im Zielordner darf nicht geschrieben werden – bitte einen anderen Ort wählen' },
  { tpl: '{name}: Pfad ist zu lang – bitte einen kürzeren Namen oder anderen Ort wählen' },
  { tpl: '{name}: Zielordner nicht gefunden – bitte einen anderen Ort wählen' },
  { tpl: '{name}: Auf dem Laufwerk ist kein Platz mehr frei' },
  { tpl: "Unerwarteter Inhalt für '{name}': die Datei beginnt nicht wie ein {ext}." },
  { tpl: "'{name}' sieht aus wie {label}, nicht wie {ext} – abgelehnt.", nested: ['label'] },
  { tpl: 'Ungültige PDF-Daten erzeugt für: {name}' },
  { tpl: 'Ungültige PDF-Daten erzeugt aus Datei: {path}', whole: true },
  { tpl: 'Unvollständig geschrieben: {written} von {total} Bytes' },
  { tpl: 'Konnte die vorhandene Datei vor dem Speichern nicht sichern: {path}', whole: true },
  // TX-1..4 (audit x2): import/load/DATEV/archive messages with dynamic parts
  { tpl: '{name}: Textdatei zu groß' },
  { tpl: '{name}: Bild zu groß (mehr als 100 Megapixel)' },
  { tpl: '{name}: HTML-Datei zu groß' },
  { tpl: '{name}: HTML-Datei zu komplex (zu groß)' },
  { tpl: '{name}: HTML-Datei zu tief verschachtelt (zu groß)' },
  { tpl: '{name}: Fehler beim Laden des PDFs: {error}' },
  { tpl: '{name}: Baumtiefe überschreitet das Limit von {n} Ebenen.' },
  { tpl: "{name}: Unerwarteter Inhalt für '{file}': die Datei beginnt nicht wie ein {ext}." },
  { tpl: "{name}: '{file}' sieht aus wie {label}, nicht wie {ext} – abgelehnt.", nested: ['label'] },
  { tpl: '{name}: Ungültige PDF-Daten erzeugt für: {file}' },
  { tpl: '{name}: Ungültige PDF-Daten erzeugt aus Datei: {file}' },
  { tpl: 'Nichts nach DATEV abgelegt: {detail}', nested: ['detail'], whole: true },
  { tpl: 'Nur {done} von {total} Teil(en) nach DATEV abgelegt — die bereits abgelegten bleiben in DATEV.' },
  { tpl: 'Nur {done} von {total} Teil(en) nach DATEV abgelegt, {unlinked} weitere in DATEV angelegt, aber nicht verknüpft — NICHT erneut exportieren, bitte zuerst in DATEV prüfen.' },
  { tpl: 'Nur {done} von {total} Teil(en) nach DATEV abgelegt, {unlinked} weitere in DATEV angelegt, aber nicht verknüpft, {maybe} möglicherweise angelegt — NICHT erneut exportieren, bitte zuerst in DATEV prüfen.' },
  { tpl: 'Nur {done} von {total} Teil(en) nach DATEV abgelegt, {maybe} weitere möglicherweise in DATEV angelegt — NICHT erneut exportieren, bitte zuerst in DATEV prüfen.' },
  { tpl: 'Ungültiger Befehl: {error}', whole: true },
  { tpl: 'Datei nicht importierbar: {error}', whole: true },
  { tpl: 'Unvollständig geschrieben: {written} von {n} Bytes' },
  { tpl: '{name} – nicht importierbar ({reason})', nested: ['name', 'reason'] },
  { tpl: '{name} – nicht importierbar', nested: ['name'] },
  // content lost/changed on import (converters.py, formats/pdf_storage.py)
  { tpl: '{name}: HTML konnte nicht dargestellt werden ({reason}) – nur der Text wurde übernommen, ohne Formatierung und Bilder', nested: ['reason'] },
  { tpl: '{name}: HTML konnte nicht dargestellt werden ({reason})', nested: ['reason'] },
  { tpl: '{name}: Struktur nicht übernommen ({reason}) – als einzelner Beleg importiert', nested: ['reason'] },
  // generic per-file fallback `{name}: {msg}` (api._friendly_import_error): localizes the
  // inner message (e.g. "Bild zu groß (Pixel)"). Tried LAST and never for a message that is
  // itself a static key (e.g. "DATEV: …").
  { tpl: '{name}: {msg}', nested: ['msg'], generic: true },
]

// Linear matcher (R11-1): a template is split into its fixed literals; the variables are the
// non-empty gaps between them. Literals are located left-to-right with indexOf (the first
// after the previous one) and the last literal must be a suffix — the same captures the old
// lazy `([\s\S]+?)` regex produced, but without any backtracking (no regex at all).
const COMPILED = MESSAGE_TEMPLATES.map(({ tpl, nested = [], whole = false, generic = false }) => {
  const names = []
  const lits = ['']
  for (const part of tpl.split(/(\{\w+\})/)) {
    const m = /^\{(\w+)\}$/.exec(part)
    if (m) { names.push(m[1]); lits.push('') } else lits[lits.length - 1] += part
  }
  return { tpl, nested, whole, generic, names, lits }
})

function matchLiterals(msg, lits) {
  const k = lits.length - 1
  if (k === 0) return msg === lits[0] ? [] : null
  if (!msg.startsWith(lits[0])) return null
  const end = msg.length - lits[k].length
  if (end < 0 || !msg.endsWith(lits[k])) return null
  const out = []
  let pos = lits[0].length
  for (let i = 1; i < k; i += 1) {
    const idx = msg.indexOf(lits[i], pos + 1)
    if (idx < 0 || idx + lits[i].length > end) return null
    out.push(msg.slice(pos, idx))
    pos = idx + lits[i].length
  }
  if (end < pos + 1) return null
  out.push(msg.slice(pos, end))
  return out
}

/** Hard input cap: longer strings are returned as-is (never regex/scan-processed). */
export const MAX_LOCALIZE_LEN = 2000

function matchTemplates(t, msg, wholeOnly, genericPass = false) {
  for (const { tpl, nested, whole, generic, names, lits } of COMPILED) {
    if (generic !== genericPass) continue
    if (!genericPass && whole !== wholeOnly) continue
    const m = matchLiterals(msg, lits)
    // a list: the message about another file before it is no part of this file's name
    if (m && !(whole && names[0] === 'name' && m[0].includes('; '))) {
      const vars = {}
      names.forEach((n, i) => { vars[n] = nested.includes(n) ? localizeMessage(t, m[i]) : m[i] })
      return t(tpl, vars)
    }
  }
  return null
}

/** Localize a backend message: plain t() lookup of the whole text (it may contain '; ') → whole-message templates (their tail may contain
 *  '; ') → '; '-joined per-file list (localize each part) → per-part templates
 *  (dynamic filename/ext survive). */
export function localizeMessage(t, msg) {
  if (typeof msg !== 'string' || !msg || msg.length > MAX_LOCALIZE_LEN) return msg
  const direct = t(msg)
  if (direct !== msg) return direct
  const whole = matchTemplates(t, msg, true)
  if (whole !== null) return whole
  if (msg.includes('; ')) return msg.split('; ').map((p) => localizeMessage(t, p)).join('; ')
  const specific = matchTemplates(t, msg, false)
  if (specific !== null) return specific
  return matchTemplates(t, msg, false, true) ?? msg
}

/** `message` is a '; '-joined list of reasons: the same with `next` in place of `reason` (without it if `next` is empty);
 *  null if that reason does not stand in it. A file name may contain '; ' itself, so the list is never taken apart. */
export function replaceReason(message, reason, next = '') {
  const list = `; ${message}; `
  for (const before of ['; ', ' — ']) { // the second one: "Teilweise importiert — …"
    const at = list.indexOf(`${before}${reason}; `)
    if (reason && at >= 0) {
      const from = at + before.length
      return (list.slice(0, from) + (next && `${next}; `) + list.slice(from + reason.length + 2)).slice(2, -2)
    }
  }
  return null
}
