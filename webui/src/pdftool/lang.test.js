import { describe, it, expect, beforeEach } from 'vitest'
import { applyStaticText, toolT, currentLang } from './lang.js'

describe('PDF-Tool language (shared with the organizer via localStorage "beleg.lang")', () => {
  beforeEach(() => {
    localStorage.clear()
    delete document.documentElement.dataset.textDir
    document.body.innerHTML = `
      <button id="s" data-i18n="💾 Speichern" data-i18n-title="Änderungen in den Beleg speichern">💾 Speichern</button>
      <button id="z" data-i18n-aria="Vergrößern" aria-label="Vergrößern">＋</button>`
  })

  it('stays German for "de"', () => {
    localStorage.setItem('beleg.lang', 'de')
    expect(currentLang()).toBe('de')
    applyStaticText()
    expect(document.getElementById('s').textContent).toBe('💾 Speichern')
    expect(toolT('Fehler: {error}', { error: 'x' })).toBe('Fehler: x')
  })

  it('translates static markup, tooltips, aria labels and dynamic messages for English', () => {
    localStorage.setItem('beleg.lang', 'en-GB')
    applyStaticText()
    expect(document.getElementById('s').textContent).toBe('💾 Save')
    expect(document.getElementById('s').title).toBe('Save the changes into the document')
    expect(document.getElementById('z').getAttribute('aria-label')).toBe('Zoom in')
    expect(document.documentElement.lang).toBe('en-GB')
    expect(toolT('Fehler: {error}', { error: 'boom' })).toBe('Error: boom')
  })

  it('Yiddish sets the text-only RTL hook, never <html dir>', () => {
    localStorage.setItem('beleg.lang', 'yi')
    applyStaticText()
    expect(document.documentElement.dataset.textDir).toBe('rtl')
    expect(document.documentElement.getAttribute('dir')).toBeNull()
  })
})
