import { describe, it, expect } from 'vitest'
import { readFileSync } from 'fs'
import { dirname, resolve } from 'path'
import { fileURLToPath } from 'url'
import { HELP, helpFor } from './content'
import { translate } from '../i18n'
import { en as EN } from '../i18n/en'

// labels of the context menu, read from its source: t('…') keys without placeholders
const menuLabels = () => {
  const src = readFileSync(resolve(dirname(fileURLToPath(import.meta.url)), '..', 'ContextMenu.jsx'), 'utf8')
  return [...src.matchAll(/t\('([^']+)'/g)].map((m) => m[1].replace(/\{[^}]*\}|[()→…]|\d+ PDF/g, '').trim())
}

describe('help content', () => {
  it('authored languages exist and share the same section set', () => {
    expect(Object.keys(HELP)).toEqual(expect.arrayContaining(['de', 'en', 'fr', 'es']))
    const titlesOf = (l) => HELP[l].map((s) => s.t).length
    expect(titlesOf('en')).toBe(titlesOf('de'))
    // R8: only de + en are kept in step; the other authored languages lag behind
    // (new sections DATEV/PDF-Tool/Rechtsklick-Menü are not translated yet) — never ahead.
    expect(titlesOf('fr')).toBeLessThanOrEqual(titlesOf('de'))
    expect(titlesOf('es')).toBeLessThanOrEqual(titlesOf('de'))
  })

  it('section count per language is pinned (R9) — shrinking OR growing must be a conscious change', () => {
    // Snapshot of the EXPECTED count. de + en are authoritative (14); the other languages lag
    // (DATEV / PDF-Tool / Rechtsklick sections not translated yet, R8N-4). Translating a language
    // raises its number HERE; a silent drop (section deleted by accident) turns this red.
    const counts = Object.fromEntries(Object.keys(HELP).map((l) => [l, HELP[l].length]))
    expect(counts).toEqual({
      de: 14, en: 14, 'en-US': 14, 'en-GB': 14, fr: 10, es: 10,
      ca: 9, ru: 9, uk: 9, hr: 9, ko: 9, la: 9, bar: 9, nds: 9, vie: 9, cy: 9, ga: 9, gd: 9, yi: 9, tlh: 9, mnn: 9,
      qya: 8, sjn: 5,
    })
  })

  it('explains redaction in both authoritative languages (audit 2026-12-24 round 17)', () => {
    const text = (l, title) => HELP[l].find((s) => s.t === title)?.items.join(' ') || ''
    for (const [l, title, menu, word] of [['de', 'Schwärzen', 'Rechtsklick-Menü', 'Schwärzen'], ['en', 'Redaction', 'Right-click menu', 'redact']]) {
      const body = text(l, title)
      expect(body, l).toContain('▮')
      expect(body, l).toMatch(l === 'de' ? /Als Kopie schwärzen/ : /Redact as copy/)
      expect(body, l).toMatch(l === 'de' ? /Auf Original anwenden/ : /Apply to original/)
      expect(text(l, menu).toLowerCase(), l).toContain(word.toLowerCase())
    }
  })

  it('the right-click help names only entries the context menu really has (audit round 21)', () => {
    const labels = menuLabels().filter(Boolean)
    const line = HELP.de.find((s) => s.t === 'Rechtsklick-Menü').items[0]
    const entries = line.replace(/\([^)]*\)/g, '').split(',').map((e) => e.replace(/[.…]+$/, '').trim())
    for (const entry of entries) {
      expect(labels.some((l) => entry.startsWith(l) || l.startsWith(entry)), entry).toBe(true)
    }
    const en = HELP.en.find((s) => s.t === 'Right-click menu').items[0]
    expect(en.replace(/\([^)]*\)/g, '').split(',')).toHaveLength(entries.length)
    expect(en.toLowerCase()).not.toContain('rotate')
  })

  it('every section has a title and at least one item', () => {
    for (const l of Object.keys(HELP)) {
      for (const s of HELP[l]) {
        expect(s.t).toBeTruthy()
        expect(s.items.length).toBeGreaterThan(0)
      }
    }
  })

  it('falls back to English for an unknown language code', () => {
    expect(helpFor('xx')).toBe(HELP.en)
    expect(helpFor('de')).toBe(HELP.de)
    expect(helpFor('tlh')[0]).toEqual(HELP.tlh[0])   // authored (best-effort)
    expect(helpFor('qya')[0]).toEqual(HELP.qya[0])   // Quenya authored (best-effort)
    expect(helpFor('en-GB')).toBe(HELP.en)  // regional English → English help
  })

  it('names the buttons as the window shows them, and adds in English what is not translated (audit round 67)', () => {
    for (const lang of Object.keys(HELP).filter((l) => !['de', 'en', 'en-US', 'en-GB'].includes(l))) {
      const help = helpFor(lang)
      const text = help.flatMap((s) => s.items).join(' ')
      const label = translate(lang, 'Lesbarkeit geprüft')
      if (HELP[lang].some((s) => s.items.join().includes('Lesbarkeit geprüft'))) expect(text, lang).toContain(label)
      if (label !== 'Lesbarkeit geprüft') expect(text, lang).not.toContain('Lesbarkeit geprüft')
      expect(text, lang).not.toContain('💾…')
      expect(help.map((s) => s.t), lang).toEqual(expect.arrayContaining(['DATEV mode', 'PDF tool', 'Redaction']))
    }
  })

  it('names states and the quoted buttons as the window shows them (audit round 72)', () => {
    for (const lang of Object.keys(HELP).filter((l) => !['de', 'en', 'en-US', 'en-GB', 'qya', 'sjn'].includes(l))) {
      const help = helpFor(lang)
      const text = help.flatMap((s) => s.items).join(' ')
      const names = ['Als Kopie schwärzen', 'Auf Original anwenden…', 'Nach DATEV ablegen', 'Nach DATEV zurückschreiben', 'Im PDF-Tool öffnen', 'Treffer suchen']
      names.push('Zu erfassen', 'Erfasst', 'Vorjahr', 'Kein Status')
      for (const name of names) expect(text, lang).toContain(translate(lang, name))
      expect(text, lang).not.toMatch(/\{|"(Redact as copy|Find hits|File to DATEV|Rasterize the whole file)"/)
    }
    const fr = helpFor('fr').flatMap((s) => s.items).join(' ')
    expect(fr).toContain('"Ganze Datei rastern"') // shortened quotes stay short
    expect(fr).toContain('"<name> (geschwärzt)"')
    expect(fr).toContain('"DATEV" toggle') // audit round 73: a name is no shortened sentence
  })

  it('the English help quotes its buttons as they are (audit round 73)', () => {
    const quotes = HELP.en.flatMap((s) => s.items).join(' ').match(/"[^"]+"/g)
      .map((q) => q.slice(1, -1).replace(/ …$/, '')).filter((q) => q.length > 8)
    const shown = Object.values(EN)
    for (const q of quotes) expect(shown.some((v) => v.includes(q)) || q === '<name> (geschwärzt)', q).toBe(true)
  })

  it('has an entry for every authored language', () => {
    // de + en + en-US/en-GB + 17 others (incl. qya/sjn best-effort Elvish) = 23
    expect(Object.keys(HELP)).toHaveLength(23)
    expect(Object.keys(HELP)).toEqual(expect.arrayContaining(['en-US', 'en-GB', 'qya', 'sjn']))
  })
})
