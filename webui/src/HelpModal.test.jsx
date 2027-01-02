// Component tests for the Help modal: initial language (with EN fallback for an
// untranslated UI language), the 🇩🇪/🇬🇧 authoritative-text toggle, the pre-filled
// correction links, and close (button + Esc). German source strings (no provider).
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, fireEvent, cleanup } from '@testing-library/react'
import { HelpModal } from './HelpModal'
import { helpFor } from './help/content'

afterEach(cleanup)

const flag = (label) => screen.getByTitle(label) // "Deutsch" / "English"
const pressed = (el) => el.getAttribute('aria-pressed') === 'true'

describe('HelpModal — language', () => {
  it('opens in the UI language when that language has its own help text', () => {
    render(<HelpModal lang="de" onClose={() => {}} />)
    expect(pressed(flag('Deutsch'))).toBe(true)
    expect(pressed(flag('English'))).toBe(false)
  })

  it('falls back to English for a UI language with no authored help', () => {
    // an untranslated lang resolves to the EN fallback in helpFor → opens on EN
    expect(helpFor('zz')).toBe(helpFor('en')) // guard the assumption this test rests on
    render(<HelpModal lang="zz" onClose={() => {}} />)
    expect(pressed(flag('English'))).toBe(true)
  })

  it('the flags switch the authoritative text', () => {
    render(<HelpModal lang="de" onClose={() => {}} />)
    fireEvent.click(flag('English'))
    expect(pressed(flag('English'))).toBe(true)
    expect(pressed(flag('Deutsch'))).toBe(false)
  })
})

describe('HelpModal — click beside it', () => {
  it('closes, but not by the second click of the double click that opened it (audit round 88)', () => {
    const onClose = vi.fn()
    const { container } = render(<HelpModal lang="de" onClose={onClose} />)
    const beside = container.querySelector('.cm-backdrop')
    fireEvent.click(beside, { detail: 2 })
    expect(onClose).not.toHaveBeenCalled()
    fireEvent.click(beside, { detail: 1 })
    expect(onClose).toHaveBeenCalledTimes(1)
  })
})

describe('HelpModal — correction links', () => {
  it('pre-fills a GitHub issue and a mailto with the current language', () => {
    render(<HelpModal lang="fr" onClose={() => {}} />)
    const gh = screen.getByText('▸ GitHub').closest('a')
    const mail = screen.getByText('✉ E-Mail').closest('a')
    expect(gh.getAttribute('href')).toContain('/issues/new?')
    expect(gh.getAttribute('href')).toContain(encodeURIComponent('[Übersetzung/Translation] fr'))
    expect(mail.getAttribute('href')).toMatch(/^mailto:/)
    expect(mail.getAttribute('href')).toContain(encodeURIComponent('fr'))
  })
})

describe('HelpModal — licence & source (AGPL §13)', () => {
  it('footer links to the source repository and names THIRD_PARTY_NOTICES.md', () => {
    render(<HelpModal lang="de" onClose={() => {}} />)
    const a = screen.getByRole('link', { name: 'Lizenz & Quelltext' })
    expect(a.getAttribute('href')).toBe('https://github.com/tobiasheinrichfaska/DigitalerUnterlagenOrdner')
    expect(screen.getByText(/Freie Software unter AGPL-3\.0-or-later/)).toBeTruthy()
    expect(screen.getByText(/Bestandteile: THIRD_PARTY_NOTICES\.md/)).toBeTruthy()
  })

  it('the authoritative DE and EN help each carry a licence section incl. the DATEV non-affiliation sentence', () => {
    for (const lang of ['de', 'en']) {
      const sec = helpFor(lang).find((s) => /Lizenz|Licen[cs]e/.test(s.t))
      expect(sec, `licence section in ${lang}`).toBeTruthy()
      const txt = sec.items.join(' ')
      expect(txt).toContain('github.com/tobiasheinrichfaska/DigitalerUnterlagenOrdner')
      expect(txt).toContain('THIRD_PARTY_NOTICES.md')
      expect(txt).toMatch(/DATEV eG/)
    }
  })
})

describe('HelpModal — close', () => {
  it('the ✕ button closes', () => {
    const onClose = vi.fn()
    render(<HelpModal lang="de" onClose={onClose} />)
    fireEvent.click(screen.getByLabelText('Schließen'))
    expect(onClose).toHaveBeenCalled()
  })

  it('Esc closes (useModal)', () => {
    const onClose = vi.fn()
    render(<HelpModal lang="de" onClose={onClose} />)
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(onClose).toHaveBeenCalled()
  })
})
