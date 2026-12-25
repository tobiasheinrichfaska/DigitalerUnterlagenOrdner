// Injects a stub `window.pywebview.api` before the app loads, so the React SPA runs
// in a plain browser with no Python host. Every call is recorded on `window.__beleg.calls`
// so tests can assert what the UI dispatched. Canned data: a small tree plus a
// multi-page leaf whose pages render as a 1×1 PNG (enough for layout/virtualization).
export async function installBridge(page, { pageCount = 30, pageCounts = {}, more = 0 } = {}) {
  await page.addInitScript(({ pageCount, pageCounts, more }) => {
    const pagesOf = (id) => pageCounts[id] ?? pageCount
    const leaf = (id, name) => ({ id, name, is_folder: false, pdf_length: pagesOf(id), has_source: true, children: [] })
    const TREE = {
      id: 'root', name: 'Dok', is_folder: true,
      children: [leaf('A', 'alpha'), leaf('B', 'beta'), leaf('C', 'gamma'),
        ...Array.from({ length: more }, (_, i) => leaf(`M${i}`, `mehr ${i}`))],
    }
    const calls = []
    window.__beleg = { calls }
    const PX = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=='
    const base = {
      config: () => ({ ok: true, dev: false, default_dpi: 150 }),
      open: () => ({ ok: true, session: 's', tree: TREE, can_undo: false, can_redo: false }),
      dispatch: () => ({ ok: true, session: 's', tree: TREE, can_undo: true, can_redo: false }),
      set_dirty: () => ({ ok: true }),
      page_count: (s, id) => ({ ok: true, count: pagesOf(id) }),
      page_dims: (s, id) => ({ ok: true, dims: Array.from({ length: pagesOf(id) }, () => [595, 842]) }),
      render_window: (s, id, first, count) => ({ ok: true, pages: Array.from({ length: count }, () => PX) }),
      // redaction: the first replace call asks for a confirmation (token + warnings), the repeat succeeds
      redact: (s, id, regions, mode, all, token) => (mode === 'copy' || token
        ? { ok: true, session: 's', tree: TREE, mode, node_id: id, warnings: [], can_undo: true, can_redo: false }
        : { ok: false, code: 'needs_confirmation', confirmation: 'tok-e2e', error: 'x',
          warnings: [{ code: 'saved_file', text: 'Die gespeicherte Datei enthält noch die ungeschwärzte Fassung, bis Sie speichern.', details: [] }] }),
      redaction_patterns: () => ({ ok: true, patterns: [{ id: 'iban', label: 'IBAN' }] }),
      find_redaction_matches: (s, id) => ({ ok: true, session: 's', node: id, warnings: [], outside_visible: [],
        matches: [{ match: 0, page: 2, pattern: 'iban', label: 'IBAN', text: 'DE89 3704', confidence: 'validated', partial: false,
          region: { page: 2, x0: 0.2, y0: 0.3, x1: 0.7, y1: 0.34 } }] }),
      render_stats: () => ({ ok: true, cache_used: 0, cache_budget: 200 * 1024 * 1024, cache_free: 200 * 1024 * 1024, cache_pages: 0, prefetch_active: false }),
    }
    const api = new Proxy({}, {
      get(_t, prop) {
        if (typeof prop !== 'string' || prop === 'then') return undefined
        return (...args) => { calls.push({ method: prop, args }); return (base[prop] || (() => ({ ok: true })))(...args) }
      },
    })
    window.pywebview = { api }
  }, { pageCount, pageCounts, more })
}
