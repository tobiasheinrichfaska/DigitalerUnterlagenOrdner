// Stand-in for window.pywebview.api in App tests (no Python host, no vi.mock): every call is recorded
// as { method, args } and answered from `answers`, else from the defaults, else with { ok: true }.
export const leaf = (id, name, extra = {}) => (
  { id, name, is_folder: false, pdf_length: 1, has_source: true, tags: [], children: [], ...extra })
export const folder = (id, name, children, extra = {}) => (
  { id, name, is_folder: true, collapsed: false, tags: [], children, ...extra })
export const root = (...children) => ({ id: 'root', name: 'Dok', is_folder: true, children })

export function installBridge(tree, answers = {}) {
  const calls = []
  const doc = () => ({ ok: true, session: 's', tree, can_undo: false, can_redo: false })
  const base = {
    config: () => ({ ok: true, dev: false, default_dpi: 150 }),
    open: doc, dispatch: doc, import_bytes: () => ({ ...doc(), imported: 1 }),
    page_count: () => ({ ok: true, count: 0 }), page_dims: () => ({ ok: true, dims: [] }),
    render_window: () => ({ ok: true, pages: [] }), save_info: () => ({ ok: true, has_alternatives: false }),
    ...answers,
  }
  window.pywebview = { api: new Proxy({}, { get(_t, prop) {
    if (typeof prop !== 'string' || prop === 'then') return undefined
    return (...args) => { calls.push({ method: prop, args }); return (base[prop] || (() => ({ ok: true })))(...args) }
  } }) }
  return calls
}
export const callsOf = (calls, method) => calls.filter((c) => c.method === method)
export const dispatched = (calls) => callsOf(calls, 'dispatch').map((c) => c.args[1])
export const settle = (ms = 120) => new Promise((r) => { setTimeout(r, ms) })
