// Tests for Preview: page boxes, late answers, error banners, geometry after an edit.
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, act, waitFor } from '@testing-library/react'
import { Preview } from './Preview'

// Minimal node
const node = { id: 'n1', is_folder: false, pdf_length: 3 }

function installApi(pages = ['data:img/png;base64,AA==']) {
  let renderCallCount = 0
  window.pywebview = {
    api: new Proxy({}, {
      get(_, prop) {
        if (prop === 'then') return undefined
        return () => {
          if (prop === 'page_count') return Promise.resolve({ ok: true, count: 3 })
          if (prop === 'page_dims') return Promise.resolve({ ok: true, dims: [[595, 842], [595, 842], [595, 842]] })
          if (prop === 'render_window') { renderCallCount++; return Promise.resolve({ ok: true, pages }) }
          if (prop === 'render_compressed_window') { renderCallCount++; return Promise.resolve({ ok: true, pages }) }
          return Promise.resolve({ ok: true })
        }
      },
    }),
  }
  return { getRenderCallCount: () => renderCallCount }
}

afterEach(() => {
  delete window.pywebview
  vi.restoreAllMocks()
})

describe('Preview — page boxes', () => {
  it('a page is as wide as the zoom says, also far above 200 %', async () => {
    installApi([])
    render(<Preview session="s1" node={node} zoom={3.5} previewReq={null} onPage={null} />)
    await waitFor(() => expect(document.querySelector('.win-page')).toHaveStyle({ width: '1960px' }))
  })

  it('shows one box per page before images load', async () => {
    installApi([])
    render(<Preview session="s1" node={node} zoom={1} previewReq={null} onPage={null} />)
    await waitFor(() => expect(document.querySelectorAll('.win-page')).toHaveLength(3))
    expect(document.querySelectorAll('.win-page img')).toHaveLength(0)
    expect(document.querySelectorAll('.win-skeleton')).toHaveLength(3)
  })

  it('gives every page its own shape (audit round 87)', async () => {
    installApi([])
    const { api } = window.pywebview
    const dims = [[595, 842], [842, 595], [420, 595]]
    window.pywebview = { api: new Proxy({}, { get: (_, p) => (p === 'page_dims' ? () => Promise.resolve({ ok: true, dims }) : api[p]) }) }
    render(<Preview session="s1" node={{ ...node, id: 'mixed' }} zoom={1} previewReq={null} onPage={null} />)
    await waitFor(() => expect([...document.querySelectorAll('.win-page')].map((el) => el.style.aspectRatio))
      .toEqual(['595 / 842', '842 / 595', '420 / 595']))
  })
})

// A slow answer of the version or document before must never be shown as the one chosen now (audit round 77).
describe('Preview — late answers of what was shown before', () => {
  function installSlowApi() {
    const asked = [] // every open call, answered by the test
    const later = (kind) => (_s, id, ...rest) => new Promise((resolve) => asked.push({ kind, id, rest, resolve }))
    const base = {
      page_count: (_s, id) => Promise.resolve({ ok: true, count: id === 'late' ? 2 : 1 }),
      page_dims: (_s, id) => Promise.resolve({ ok: true, dims: id === 'late' ? [[1, 1], [1, 1]] : [[595, 842]] }),
      render_window: later('orig'),
      render_compressed_window: later('variant'),
    }
    window.pywebview = { api: new Proxy({}, { get: (_, prop) => (prop === 'then' ? undefined : base[prop] || (() => Promise.resolve({ ok: true }))) }) }
    return { asked, base }
  }
  const one = (id) => ({ id, is_folder: false, pdf_length: 1 })
  const shown = () => [...document.querySelectorAll('.win-page img')].map((e) => e.getAttribute('src'))
  const answer = (call, url) => act(async () => { call.resolve({ ok: true, pages: [url] }) })
  const show = (n, previewReq = null) => <Preview session="s1" node={n} zoom={1} previewReq={previewReq} onPage={null} />

  it.each([
    ['version', () => one('v1'), { dpi: 150, method: 'jpg' }, 'variant'],
    ['document', () => one('v2'), null, 'orig'],
  ])('keeps the page of the %s chosen now', async (_what, next, previewReq, kind) => {
    const { asked } = installSlowApi()
    const { rerender } = render(show(one('v1')))
    await waitFor(() => expect(asked).toHaveLength(1))
    rerender(show(next(), previewReq))
    await waitFor(() => expect(asked).toHaveLength(2))
    expect(asked[1].kind).toBe(kind)
    await answer(asked[1], 'data:image/png;base64,bmV1')
    expect(shown()).toEqual(['data:image/png;base64,bmV1'])
    await answer(asked[0], 'data:image/png;base64,YWx0')
    expect(shown()).toEqual(['data:image/png;base64,bmV1'])
  })

  it('takes the pages of the document before away at once', async () => {
    const { asked } = installSlowApi()
    const { rerender } = render(show(one('v3')))
    await waitFor(() => expect(asked).toHaveLength(1))
    await answer(asked[0], 'data:image/png;base64,YWx0')
    expect(shown()).toHaveLength(1)
    rerender(show(one('v4')))
    expect(shown()).toEqual([])
  })

  it('ignores the page sizes of the document before', async () => {
    const { base } = installSlowApi()
    let sizes
    const real = base.page_dims
    base.page_dims = (s, id) => (id === 'late' ? new Promise((resolve) => { sizes = resolve }) : real(s, id))
    const { rerender } = render(show(one('late')))
    await waitFor(() => expect(sizes).toBeTruthy())
    rerender(show(one('v5')))
    await waitFor(() => expect(document.querySelectorAll('.win-page')).toHaveLength(1))
    await act(async () => { sizes({ ok: true, dims: [[1, 1], [1, 1]] }) })
    expect(document.querySelectorAll('.win-page')).toHaveLength(1)
  })
})

describe('Preview — onPage callback', () => {
  it('calls onPage with 1-based page index', async () => {
    installApi()
    const onPage = vi.fn()
    render(<Preview session="s1" node={node} zoom={1} previewReq={null} onPage={onPage} />)
    await new Promise((r) => setTimeout(r, 50))
    // F5 (audit r1): asserted unconditionally — once the count (3) is known the
    // preview reports its position, page 1 of 3, even without layout in jsdom.
    expect(onPage).toHaveBeenCalled()
    const [page, total] = onPage.mock.calls[onPage.mock.calls.length - 1]
    expect(page).toBeGreaterThanOrEqual(1)
    expect(total).toBe(3)
  })
})

describe('Preview — render failures are visible (N-5, QS 2026-11-04)', () => {
  function installFailingApi({ geomFails = false, geomBreaks = false, renderFails = false, nullPage = false } = {}) {
    window.pywebview = {
      api: new Proxy({}, {
        get(_, prop) {
          if (prop === 'then') return undefined
          return () => {
            if (geomBreaks && prop === 'page_dims') return Promise.reject(new Error('weg'))
            if (prop === 'page_count') {
              return geomFails ? Promise.resolve({ ok: false, error: 'kaputt' })
                : Promise.resolve({ ok: true, count: 2 })
            }
            if (prop === 'page_dims') {
              return geomFails ? Promise.resolve({ ok: false, error: 'kaputt' })
                : Promise.resolve({ ok: true, dims: [[595, 842], [595, 842]] })
            }
            if (prop === 'render_window') {
              if (renderFails) return Promise.resolve({ ok: false, error: 'kaputt' })
              if (nullPage) return Promise.resolve({ ok: true, pages: [null, null] })
              return Promise.resolve({ ok: true, pages: ['data:img/png;base64,AA=='] })
            }
            return Promise.resolve({ ok: true })
          }
        },
      }),
    }
  }

  // waitFor instead of a fixed sleep: on a loaded runner the banner can take longer than any guess
  const bannerShown = () => waitFor(
    () => expect(document.body.textContent).toContain('Seite konnte nicht geladen werden'),
    { timeout: 5000 },
  )

  it.each(['geomFails', 'geomBreaks'])('shows the error instead of "Keine Vorschau" when geometry fails (%s)', async (how) => {
    installFailingApi({ [how]: true })
    render(<Preview session="s1" node={node} zoom={1} previewReq={null} onPage={null} />)
    await bannerShown()
    expect(document.body.textContent).not.toContain('Keine Vorschau')
  })

  it('shows an error banner when the render call reports ok:false', async () => {
    installFailingApi({ renderFails: true })
    render(<Preview session="s1" node={node} zoom={1} previewReq={null} onPage={null} />)
    await bannerShown()
  })

  it('shows an error banner when pages come back null (per-page render failure)', async () => {
    installFailingApi({ nullPage: true })
    render(<Preview session="s1" node={node} zoom={1} previewReq={null} onPage={null} />)
    await bannerShown()
  })

  it('shows an error banner when the call itself breaks off (audit round 87)', async () => {
    installApi()
    const { api } = window.pywebview
    window.pywebview = { api: new Proxy({}, { get: (_, p) => (p === 'render_window' ? () => Promise.reject(new Error('weg')) : api[p]) }) }
    render(<Preview session="s1" node={node} zoom={1} previewReq={null} onPage={null} />)
    await bannerShown()
  })

  it('takes the banner away with the entry it belongs to', async () => {
    installFailingApi({ renderFails: true })
    const { rerender } = render(<Preview session="s1" node={node} zoom={1} previewReq={null} onPage={null} />)
    await bannerShown()
    installApi()
    rerender(<Preview session="s1" node={{ ...node, id: 'n2' }} zoom={1} previewReq={null} onPage={null} />)
    await waitFor(() => expect(document.body.textContent).not.toContain('Seite konnte nicht geladen werden'))
  })

  it('shows no banner on a healthy render', async () => {
    installApi()
    render(<Preview session="s1" node={node} zoom={1} previewReq={null} onPage={null} />)
    await new Promise((r) => setTimeout(r, 50))
    expect(document.body.textContent).not.toContain('Seite konnte nicht geladen werden')
  })
})

describe('Preview — geometry follows an edit that keeps the node id (F1, audit r1)', () => {
  it('re-reads page_dims when the node object changes (rotate keeps the id)', async () => {
    let dims = [[595, 842]]
    window.pywebview = {
      api: new Proxy({}, {
        get(_, prop) {
          if (prop === 'then') return undefined
          return () => {
            if (prop === 'page_count') return Promise.resolve({ ok: true, count: 1 })
            if (prop === 'page_dims') return Promise.resolve({ ok: true, dims })
            if (prop === 'render_window') return Promise.resolve({ ok: true, pages: [] })
            return Promise.resolve({ ok: true })
          }
        },
      }),
    }
    const n1 = { id: 'zz1', is_folder: false, pdf_length: 1 }
    const { rerender } = render(<Preview session="s1" node={n1} zoom={1} previewReq={null} onPage={null} />)
    await waitFor(() => expect(document.querySelector('.win-page').style.aspectRatio).toBe('595 / 842'))
    dims = [[842, 595]] // ↻ rotate: same id, new geometry
    rerender(<Preview session="s1" node={{ ...n1 }} zoom={1} previewReq={null} onPage={null} />)
    await waitFor(() => expect(document.querySelector('.win-page').style.aspectRatio).toBe('842 / 595'))
  })
})

describe('Preview — W-4 geometry refreshes when the node object changes (rotate keeps the id)', () => {
  it('re-reads page_dims for the same node id after an edit', async () => {
    let dims = [[595, 842]]
    window.pywebview = { api: new Proxy({}, { get(_, prop) {
      if (prop === 'then') return undefined
      return () => {
        if (prop === 'page_count') return Promise.resolve({ ok: true, count: 1 })
        if (prop === 'page_dims') return Promise.resolve({ ok: true, dims })
        if (prop === 'render_window') return Promise.resolve({ ok: true, pages: [] })
        return Promise.resolve({ ok: true })
      }
    } }) }
    const n1 = { id: 'rot-node', is_folder: false, pdf_length: 1 }
    const { container, rerender } = render(<Preview session="s1" node={n1} zoom={1} previewReq={null} onPage={null} />)
    await act(async () => { await new Promise((r) => setTimeout(r, 30)) })
    const ratio = () => container.querySelector('.win-page')?.style.aspectRatio
    const before = ratio()
    expect(before).toBeTruthy()
    dims = [[842, 595]]  // rotated 90°: same id, new object
    rerender(<Preview session="s1" node={{ ...n1 }} zoom={1} previewReq={null} onPage={null} />)
    await act(async () => { await new Promise((r) => setTimeout(r, 30)) })
    expect(ratio()).not.toBe(before)
  })
})
