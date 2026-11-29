// R20 mutation audit: LanguageProvider side effects the existing tests never switch/clean up.
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, screen, fireEvent, act } from '@testing-library/react'
import { LanguageProvider, useT } from './LanguageProvider'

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

describe('LanguageProvider effects', () => {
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
