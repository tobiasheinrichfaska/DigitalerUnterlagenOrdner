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
  { tpl: '{n} Seiten mehr als die Struktur beschreibt – nicht zugeordnet' },
  { tpl: '{name}: Seiten fehlen im Export (Quelldaten beschädigt oder Seitenzahl falsch)' },
  { tpl: 'ungültige Daten: {error}', whole: true },
  { tpl: 'Ohne Seiten übersprungen: {names}', whole: true },
  // audit r7 D7: split export → DATEV partial failure (core/api.py datev_export)
  { tpl: 'Nur {done} von {n} Teil(en) nach DATEV abgelegt — die bereits abgelegten bleiben in DATEV.' },
  { tpl: '{name}: Office-Programm zum Konvertieren nicht verfügbar (Word/Excel/PowerPoint erforderlich)' },
  { tpl: '{name}: Dateityp {ext} wird nicht unterstützt' },
  { tpl: '{name}: Datei ist passwortgeschützt' },
  { tpl: '{name}: Archiv/E-Mail konnte nicht gelesen werden ({msg})' },
  { tpl: '{name}: beschädigte oder ungültige Datei' },
  { tpl: '{name}: Dokument verweist auf eine externe Vorlage/Quelle und wird aus Sicherheitsgründen nicht importiert' },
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
  { tpl: "Unerwarteter Inhalt für '{name}': die Datei beginnt nicht wie ein {ext}." },
  { tpl: "'{name}' sieht aus wie {label}, nicht wie {ext} – abgelehnt." },
  { tpl: 'Ungültige PDF-Daten erzeugt für: {name}' },
  { tpl: 'Ungültige PDF-Daten erzeugt aus Datei: {path}', whole: true },
  { tpl: 'Unvollständig geschrieben: {written} von {total} Bytes' },
  { tpl: 'Konnte die vorhandene Datei vor dem Speichern nicht sichern: {path}', whole: true },
  // generic per-file fallback `{name}: {msg}` (api._friendly_import_error): localizes the
  // inner message (e.g. "Bild zu groß (Pixel)"). Tried LAST and never for a message that is
  // itself a static key (e.g. "DATEV: …").
  { tpl: '{name}: {msg}', nested: ['msg'], generic: true },
]

const esc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

const COMPILED = MESSAGE_TEMPLATES.map(({ tpl, nested = [], whole = false, generic = false }) => {
  const names = []
  const src = tpl.split(/(\{\w+\})/).map((part) => {
    const m = /^\{(\w+)\}$/.exec(part)
    if (m) { names.push(m[1]); return '([\\s\\S]+?)' }
    return esc(part)
  }).join('')
  return { tpl, nested, whole, generic, names, re: new RegExp(`^${src}$`) }
})

function matchTemplates(t, msg, wholeOnly, genericPass = false) {
  for (const { tpl, nested, whole, generic, names, re } of COMPILED) {
    if (generic !== genericPass) continue
    if (!genericPass && whole !== wholeOnly) continue
    const m = re.exec(msg)
    if (m) {
      const vars = {}
      names.forEach((n, i) => { vars[n] = nested.includes(n) ? localizeMessage(t, m[i + 1]) : m[i + 1] })
      return t(tpl, vars)
    }
  }
  return null
}

/** Localize a backend message: whole-message templates (their tail may contain
 *  '; ') → '; '-joined per-file list (localize each part) → per-part templates
 *  (dynamic filename/ext survive) → plain t() lookup. */
export function localizeMessage(t, msg) {
  if (typeof msg !== 'string' || !msg) return msg
  const whole = matchTemplates(t, msg, true)
  if (whole !== null) return whole
  if (msg.includes('; ')) return msg.split('; ').map((p) => localizeMessage(t, p)).join('; ')
  const specific = matchTemplates(t, msg, false)
  if (specific !== null) return specific
  const direct = t(msg)
  if (direct !== msg) return direct
  return matchTemplates(t, msg, false, true) ?? msg
}
