import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, screen, fireEvent, act } from '@testing-library/react'
import { LanguageProvider, useT } from './LanguageProvider'
import { ContextMenu } from '../ContextMenu'

const leaf = { id: 'L', name: 'doc', is_folder: false, pdf_length: 3, status: 'zu erfassen' }
const spies = () => ({
  dispatch: vi.fn(), onClose: vi.fn(), onExport: vi.fn(),
  onSetCollapsed: vi.fn(), onExpandAll: vi.fn(), onCollapseAll: vi.fn(),
})

function renderMenu() {
  return render(
    <LanguageProvider>
      <ContextMenu menu={{ x: 10, y: 10, node: leaf }} statuses={['erfasst', 'zu erfassen', 'vorjahreswert']} {...spies()} />
    </LanguageProvider>,
  )
}

describe('LanguageProvider drives component language', () => {
  // jsdom's navigator.language is en-US, so set the language explicitly to test
  // deterministically (the real app picks navigator/localStorage at runtime).
  beforeEach(() => { localStorage.clear() })

  it('renders German when the stored language is "de"', () => {
    localStorage.setItem('beleg.lang', 'de')
    renderMenu()
    expect(screen.getByText('Löschen')).toBeInTheDocument()
    expect(screen.getByText('Erfasst')).toBeInTheDocument()        // status.erfasst → 'Erfasst'
    expect(screen.getByText(/Aufteilen/)).toBeInTheDocument()
  })

  it('renders English when the stored language is "en"', () => {
    localStorage.setItem('beleg.lang', 'en')
    renderMenu()
    expect(screen.getByText('Delete')).toBeInTheDocument()
    expect(screen.getByText('Recorded')).toBeInTheDocument()        // status.erfasst → 'Recorded'
    expect(screen.getByText(/Split/)).toBeInTheDocument()
    expect(screen.queryByText('Löschen')).toBeNull()
  })

  it('setLang switches language live and persists it', () => {
    localStorage.setItem('beleg.lang', 'de')
    function Probe() {
      const { lang, setLang, t } = useT()
      return (
        <div>
          <span data-testid="label">{t('Löschen')}</span>
          <button onClick={() => setLang('en-US')}>to-en</button>
          <span data-testid="lang">{lang}</span>
        </div>
      )
    }
    render(<LanguageProvider><Probe /></LanguageProvider>)
    expect(screen.getByTestId('label').textContent).toBe('Löschen')
    fireEvent.click(screen.getByText('to-en'))
    expect(screen.getByTestId('label').textContent).toBe('Delete')
    expect(screen.getByTestId('lang').textContent).toBe('en-US')
    expect(localStorage.getItem('beleg.lang')).toBe('en-US')
  })
})

describe('R10-5: document.lang is a valid BCP-47 tag for every selectable language', () => {
  it('maps every SUPPORTED code, and never leaves Vietnamese for Weanerisch', async () => {
    const { SUPPORTED } = await import('./index')
    const { htmlLang } = await import('./LanguageProvider')
    const valid = /^(?:[a-z]{2,3}(?:-[A-Za-z]{2})?(?:-x-[a-z0-9]{1,8})?|x-[a-z0-9]{1,8}|en-(?:US|GB))$/
    for (const code of SUPPORTED) {
      const tag = htmlLang(code)
      expect(tag, code).toMatch(valid)
    }
    expect(htmlLang('vie')).not.toBe('vie')
    expect(htmlLang('vie').startsWith('de')).toBe(true)
    expect(htmlLang('mnn')).toBe('x-mnn')
  })
})

describe('Yiddish: only TEXT is right-to-left, the layout is not mirrored', () => {
  beforeEach(() => { localStorage.clear(); delete document.documentElement.dataset.textDir })

  it('sets the text-direction hook for yi but never <html dir>', async () => {
    const { isRtlText } = await import('./index')
    expect(isRtlText('yi')).toBe(true)
    expect(isRtlText('de')).toBe(false)
    localStorage.setItem('beleg.lang', 'yi')
    renderMenu()
    expect(document.documentElement.dataset.textDir).toBe('rtl')
    expect(document.documentElement.getAttribute('dir')).toBeNull()   // no whole-layout mirroring
    expect(document.documentElement.lang).toBe('yi')
  })

  it('leaves no hook for LTR languages', () => {
    localStorage.setItem('beleg.lang', 'de')
    renderMenu()
    expect(document.documentElement.dataset.textDir).toBeUndefined()
  })

  it('tells the host the UI language (for native dialogs) when a bridge exists', () => {
    const set_language = vi.fn(() => Promise.resolve({ ok: true }))
    window.pywebview = { api: { set_language } }
    try {
      localStorage.setItem('beleg.lang', 'en-GB')
      renderMenu()
      expect(set_language).toHaveBeenCalledWith('en-GB')
    } finally { delete window.pywebview }
  })
})

describe('LanguageProvider pushes the language to the host (native dialogs)', () => {
  beforeEach(() => { localStorage.clear(); delete window.pywebview })

  it('pushes once the pywebview api becomes available after mount, and again on change', async () => {
    localStorage.setItem('beleg.lang', 'en')
    const calls = []
    function Probe() { const { setLang } = useT(); return <button onClick={() => setLang('de')}>de</button> }
    render(<LanguageProvider><Probe /></LanguageProvider>)
    expect(calls).toEqual([])
    window.pywebview = { api: { set_language: (l) => { calls.push(l); return Promise.resolve() } } }
    window.dispatchEvent(new Event('pywebviewready'))
    await vi.waitFor(() => expect(calls).toEqual(['en-US']))
    fireEvent.click(screen.getByText('de'))
    await vi.waitFor(() => expect(calls).toEqual(['en-US', 'de']))
    delete window.pywebview
  })
})

function Switcher() {
  const { setLang, lang } = useT()
  return (
    <div>
      <span data-testid="lang">{lang}</span>
      <button onClick={() => setLang('de')}>de</button>
      <button onClick={() => setLang('yi')}>yi</button>
    </div>
  )
}

describe('LanguageProvider effects: switching back, failing host, unmount (audit R20)', () => {
  beforeEach(() => { localStorage.clear(); delete window.pywebview; delete document.documentElement.dataset.textDir })
  afterEach(() => { vi.useRealTimers(); delete window.pywebview })

  it('switching from Yiddish back to a LTR language removes the text-direction hook', () => {
    localStorage.setItem('beleg.lang', 'yi')
    render(<LanguageProvider><Switcher /></LanguageProvider>)
    expect(document.documentElement.dataset.textDir).toBe('rtl')
    fireEvent.click(screen.getByText('de'))
    expect(document.documentElement.dataset.textDir).toBeUndefined()
    fireEvent.click(screen.getByText('yi'))
    expect(document.documentElement.dataset.textDir).toBe('rtl')
  })

  it('a rejected host call never surfaces as an unhandled rejection', async () => {
    const seen = []
    const onRej = (e) => { seen.push(e); e.preventDefault?.() }
    process.on('unhandledRejection', onRej)
    try {
      window.pywebview = { api: { set_language: () => Promise.reject(new Error('host down')) } }
      localStorage.setItem('beleg.lang', 'de')
      render(<LanguageProvider><Switcher /></LanguageProvider>)
      await new Promise((r) => setTimeout(r, 30))
    } finally { process.off('unhandledRejection', onRej) }
    expect(seen).toEqual([])
  })

  it('stops polling for the host API after ~100 tries (5 s)', () => {
    vi.useFakeTimers()
    localStorage.setItem('beleg.lang', 'de')
    render(<LanguageProvider><Switcher /></LanguageProvider>)
    act(() => { vi.advanceTimersByTime(8000) })           // > 100 polls x 50 ms, no host yet
    const set_language = vi.fn(() => Promise.resolve())
    window.pywebview = { api: { set_language } }
    act(() => { vi.advanceTimersByTime(2000) })           // a still-running poll would find it now
    expect(set_language).not.toHaveBeenCalled()
  })

  it('does not push after unmount (listener + timer are released)', () => {
    vi.useFakeTimers()
    localStorage.setItem('beleg.lang', 'de')
    const { unmount } = render(<LanguageProvider><Switcher /></LanguageProvider>)
    unmount()
    const set_language = vi.fn(() => Promise.resolve())
    window.pywebview = { api: { set_language } }
    window.dispatchEvent(new Event('pywebviewready'))
    act(() => { vi.advanceTimersByTime(1000) })
    expect(set_language).not.toHaveBeenCalled()
  })
})
