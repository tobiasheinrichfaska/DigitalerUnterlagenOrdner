// R4-PT2: the host calls window.__belegRefresh() after a PDF-Tool save-back changed a node
// behind the organizer's back; the organizer must re-read the document (tree + dirty flag).
import { describe, it, expect, afterEach, beforeEach } from 'vitest'
import { render, screen, waitFor, act } from '@testing-library/react'
import App from './App'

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
