// The patterns the search offers come from the core (redaction_patterns.json); which of them are
// switched off is remembered only while the window lives.
import { useState, useCallback } from 'react'
import { core } from '../lib/core'

export function usePatternCatalog() {
  const [catalog, setCatalog] = useState({ status: 'idle', list: [], error: '' })
  const [off, setOff] = useState(() => new Set())

  const load = useCallback(async () => {
    setCatalog((c) => (c.status === 'ok' ? c : { status: 'loading', list: [], error: '' }))
    const resp = await core.redactionPatterns().catch((e) => ({ ok: false, error: String(e?.message || e) }))
    setCatalog(resp?.ok && Array.isArray(resp.patterns)
      ? { status: 'ok', list: resp.patterns, error: '' }
      : { status: 'error', list: [], error: String(resp?.error ?? '') })
  }, [])

  const toggle = useCallback((id) => setOff((prev) => {
    const next = new Set(prev)
    if (!next.delete(id)) next.add(id)
    return next
  }), [])

  const chosen = catalog.list.map((p) => p.id).filter((id) => !off.has(id))
  return { ...catalog, chosen, toggle, load }
}
