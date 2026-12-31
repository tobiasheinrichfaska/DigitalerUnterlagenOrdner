// R4-PT2: the host calls window.__belegRefresh() after a PDF-Tool save-back changed a node
// behind the organizer's back; the organizer must re-read the document (tree + dirty flag).
// The same when its window gets the focus back.
import { describe, it, expect, afterEach, beforeEach } from 'vitest'
import { render, screen, waitFor, act } from '@testing-library/react'
import App from './App'
import { callsOf, installBridge } from './test-bridge'

const mk = (name) => ({ id: 'root', name: 'Dok', is_folder: true,
  children: [{ id: 'L', name, is_folder: false, pdf_length: 1, has_source: true, children: [] }] })

beforeEach(() => { localStorage.setItem('beleg.lang', 'de') })
afterEach(() => { delete window.pywebview; delete window.__belegRefresh; localStorage.clear() })

describe('organizer refresh after PDF-Tool save-back', () => {
  it('re-reads doc_state and shows the new tree + dirty', async () => {
    const calls = []
    const base = {
      config: () => ({ ok: true, dev: false, default_dpi: 150 }),
      open: () => ({ ok: true, session: 's', tree: mk('alt'), can_undo: false, can_redo: false, dirty: false }),
      doc_state: () => ({ ok: true, session: 's', tree: mk('neu'), can_undo: true, can_redo: false, dirty: true }),
      page_count: () => ({ ok: true, count: 1 }),
      page_dims: () => ({ ok: true, dims: [] }),
      render_window: () => ({ ok: true, pages: [] }),
      compress_options: () => ({ ok: true, options: [], original_size: 100 }),
    }
    window.pywebview = { api: new Proxy({}, { get(_t, p) {
      if (typeof p !== 'string' || p === 'then') return undefined
      return (...a) => { calls.push(p); return (base[p] || (() => ({ ok: true })))(...a) }
    } }) }
    render(<App />)
    await screen.findByText(/alt/)
    await waitFor(() => expect(typeof window.__belegRefresh).toBe('function'))
    await act(async () => { window.__belegRefresh() })
    await screen.findByText(/neu/)
    expect(calls).toContain('doc_state')
    await waitFor(() => expect(calls.filter((c) => c === 'set_dirty').length).toBeGreaterThan(1))
  })
})

describe('organizer refreshes when the window regains focus (audit v4, W-1)', () => {
  it('re-fetches the state on focus and shows the dirty dot + pushes set_dirty(true)', async () => {
    const calls = installBridge(mk('alt'), {
      get_state: () => ({ ok: true, session: 's', tree: mk('neu-aus-pdftool'), can_undo: true, can_redo: false, dirty: true }),
    })
    render(<App />)
    await screen.findByText(/alt/)
    expect(screen.queryByText(/neu-aus-pdftool/)).toBeNull()
    // The handler deliberately ignores focus while the app is busy (an initial operation may still
    // be running on a slow runner): re-fire focus until get_state was actually requested.
    await waitFor(() => {
      act(() => { window.dispatchEvent(new Event('focus')) })
      expect(callsOf(calls, 'get_state').length).toBeGreaterThan(0)
    }, { timeout: 8000 })
    // explicit timeouts: the default 1000 ms is too tight on a loaded CI runner
    expect(await screen.findByText(/neu-aus-pdftool/, {}, { timeout: 8000 })).toBeInTheDocument()
    expect(document.querySelector('header h1').textContent).toContain('•')
    await waitFor(() => expect(callsOf(calls, 'set_dirty').some((c) => c.args[0] === true)).toBe(true), { timeout: 8000 })
  })

  it('an unsupported/failed state fetch is ignored', async () => {
    installBridge(mk('alt'), { get_state: () => ({ ok: false, error: 'x' }) })
    render(<App />)
    await screen.findByText(/alt/)
    await act(async () => { window.dispatchEvent(new Event('focus')) })
    expect(screen.getByText(/alt/)).toBeInTheDocument()
    expect(document.querySelector('p.error')?.textContent || '').toBe('')
  })
})
