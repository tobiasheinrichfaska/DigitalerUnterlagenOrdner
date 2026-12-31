// Control strip shown above the preview while the redaction mode is on. Presentational: all state
// and the actions come from useRedaction.
import { useLayoutEffect, useRef, useState } from 'react'
import { useT } from './i18n/LanguageProvider'
import { PatternSearch } from './PatternSearch'
import { CopyKeepsOriginal } from './RedactionDialog'
import { MAX_REGIONS } from './lib/redaction'

const RANGE_ERRORS = {
  empty: 'Bitte Seiten angeben, z. B. 1-3, 5.',
  syntax: 'Seitenangabe nicht lesbar – Beispiel: 1-3, 5.',
  range: 'Seite außerhalb des Belegs.',
  order: 'Bereich rückwärts – von der kleineren zur größeren Seite.',
  nobar: 'Zuerst einen Balken auswählen.',
  limit: 'Mehr als {max} Balken sind nicht möglich – es wurde kein Balken angelegt.',
}

export function RedactionPanel({ rd, pageCount, currentPage, name, onClose }) {
  const { t } = useT()
  const [range, setRange] = useState('')
  // the message belongs to the bars as they were right after copying: any later change drops it
  const [rangeMsg, setRangeMsg] = useState(null) // { text, regions }; regions null = just set
  const { summary, working } = rd
  const none = summary.count === 0
  const { regions } = rd.draft
  if (rangeMsg && rangeMsg.regions !== regions) setRangeMsg(rangeMsg.regions ? null : { ...rangeMsg, regions })

  // The row of buttons stays in sight as long as most of the panel is left beside it.
  const panel = useRef(null)
  useLayoutEffect(() => {
    if (typeof ResizeObserver === 'undefined') return undefined
    const el = panel.current
    const row = el.querySelector('.redact-actions')
    const measure = () => {
      el.classList.toggle('roomy', el.clientHeight >= 3 * row.offsetHeight)
      el.style.setProperty('--row', `${row.offsetHeight + 4}px`)
    }
    const watch = new ResizeObserver(measure)
    watch.observe(el)
    watch.observe(row)
    return () => watch.disconnect()
  }, [])

  const copy = () => {
    if (working) return // the draft is frozen while a redaction runs (Enter in the field has no disabled state)
    const r = rd.copyToRange(range, pageCount)
    const text = r.ok ? t('{count} Balken auf weiteren Seiten angelegt.', { count: r.count }) : t(RANGE_ERRORS[r.error] ?? RANGE_ERRORS.syntax, { max: MAX_REGIONS })
    setRangeMsg({ text, regions: null })
  }

  return (
    <section className="redact-panel" ref={panel} tabIndex={-1} aria-label={t('Schwärzen')} data-testid="redact-panel">
      <h3>{t('Schwärzen: {name}', { name })}</h3>
      <p className="redact-help">
        {t('Mit gedrückter Maustaste Balken über die Vorschau ziehen. Ein Balken lässt sich verschieben (ziehen oder Pfeiltasten), mit Umschalt+Pfeiltasten vergrößern und mit Entf löschen. Nichts wird verändert, bis Sie unten bestätigen.')}
      </p>
      <PatternSearch rd={rd} />
      <div className="redact-row">
        <button onClick={() => rd.addDefaultBar(Math.max(0, (currentPage || 1) - 1))} disabled={working}>{t('Balken hinzufügen')}</button>
        <button onClick={rd.undo} disabled={!rd.canUndo || working}>{t('Balken rückgängig')}</button>
        <button onClick={rd.redo} disabled={!rd.canRedo || working}>{t('Balken wiederholen')}</button>
        <button onClick={() => rd.remove(rd.selectedBar)} disabled={!rd.selectedBar || working}>{t('Ausgewählten Balken löschen')}</button>
        <button onClick={rd.clear} disabled={none || working}>{t('Alle Balken löschen')}</button>
      </div>
      <div className="redact-row">
        <label>
          {t('Ausgewählten Balken auch auf Seiten:')}
          <input type="text" className="redact-range" value={range} placeholder="1-3, 5"
            onChange={(e) => setRange(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); copy() } }} />
        </label>
        <button onClick={copy} disabled={!rd.selectedBar || working}>{t('Übertragen')}</button>
      </div>
      <label className="redact-row">
        {/* frozen while a call runs: the confirmation token is bound to the value it was issued for */}
        <input type="checkbox" checked={rd.rasterizeAll} disabled={working} onChange={(e) => rd.setRasterizeAll(e.target.checked)} />
        {t('Ganze Datei rastern (auch Seiten ohne Balken werden zu Bildern)')}
      </label>
      <p className="redact-summary" aria-live="polite" data-testid="redact-summary">
        {none
          ? t('Noch kein Balken gezogen.')
          : t('{count} Balken, Seiten: {list}', { count: summary.count, list: summary.pageLabel })}
        {rd.hint === 'geometry' ? ` ${t('Die Seitenform hat sich geändert – die Balken wurden verworfen.')}` : ''}
        {rd.hint === 'small' ? ` ${t('Der Balken war zu klein und wurde nicht angelegt.')}` : ''}
        {rd.hint === 'limit' ? ` ${t(RANGE_ERRORS.limit, { max: MAX_REGIONS })}` : ''}
        {rangeMsg ? ` ${rangeMsg.text}` : ''}
      </p>
      <div className="redact-row redact-actions">
        <button className="primary danger" onClick={() => rd.start('replace')} disabled={none || working || rd.searching}
          title={t('Unwiderruflich im Original schwärzen (mit Rückfrage)')}>{t('Auf Original anwenden…')}</button>
        <button onClick={() => rd.start('copy')} disabled={none || working || rd.searching}
          title={t('Eine geschwärzte Kopie unter dem Original anlegen')}>{t('Als Kopie schwärzen')}</button>
        <button onClick={onClose} disabled={working}>{t('Schwärzen beenden')}</button>
        {working && <span className="spinner" title={t('Arbeite…')} />}
      </div>
      <CopyKeepsOriginal />
      <p className="redact-limits">
        {t('Grenzen: Es gibt keine Texterkennung – Text in Scans wird nur durch Ihre Balken entfernt, nicht gefunden. Andere Kopien (Sicherungen, DATEV-Historie, Papierkorb, E-Mails) werden nicht verändert.')}
      </p>
    </section>
  )
}
