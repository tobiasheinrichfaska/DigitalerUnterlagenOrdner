// Pattern search inside the redaction panel: which patterns, the result with every note of the core,
// and the hits as a list of proposals. Presentational: state and actions come from useRedaction.
import { useT } from './i18n/LanguageProvider'
import { localizeMessage } from './lib/messages'
import { hitState } from './lib/redactionSearch'
import { formatPages, MAX_REGIONS } from './lib/redaction'

const CONFIDENCE = { validated: 'Prüfziffer bzw. Datum geprüft', format: 'nur an der Form erkannt' }
const pageList = (details) => formatPages(details.map((d) => Number(d) - 1))

function Hit({ hit, rd }) {
  const { t } = useT()
  const state = hitState(rd.draft.regions, hit)
  const bar = rd.draft.regions.find((r) => r.match === hit.key)
  return (
    <li data-testid="search-hit">
      <label>
        <input type="checkbox" checked={state === 'all'} ref={(el) => { if (el) el.indeterminate = state === 'some' }}
          onChange={() => rd.toggleHit(hit, state !== 'all')} disabled={rd.working} />
        {' '}{t('Seite {n}', { n: hit.page + 1 })} · {t(hit.label)}: <span className="redact-hit-text" dir="auto">{hit.text}</span>
        <span className="redact-details"> ({t(CONFIDENCE[hit.confidence] ?? CONFIDENCE.format)}{hit.partial ? `, ${t('möglicherweise unvollständig')}` : ''})</span>
      </label>
      <button onClick={() => rd.showBar(bar.id)} disabled={!bar || rd.working}
        aria-label={t('Treffer auf Seite {page} anzeigen: {text}', { page: hit.page + 1, text: hit.text })}>{t('Anzeigen')}</button>
    </li>
  )
}

// Every note of the core about what the search could not see; also shown in the confirmation dialog.
export function SearchNotes({ warnings, testid }) {
  const { t } = useT()
  if (!warnings?.length) return null
  return (
    <ul className="redact-warnings" data-testid={testid}>
      {warnings.map((w) => (
        <li key={w.code} data-code={w.code}>
          {t(w.text)}
          {w.details?.length ? <span className="redact-details"> {t('Seiten: {list}', { list: pageList(w.details) })}</span> : null}
        </li>
      ))}
    </ul>
  )
}

export function PatternSearch({ rd }) {
  const { t } = useT()
  const { catalog, search } = rd
  const running = search.status === 'running'
  const shown = search.status === 'done' || search.hits.length > 0 || search.outside.length > 0
  return (
    <div className="redact-search" data-testid="redact-search">
      {catalog.status === 'error' && (
        <p className="error" role="alert">
          ⚠ {t('Die Suchmuster konnten nicht geladen werden.')} {catalog.error ? localizeMessage(t, catalog.error) : ''}{' '}
          <button onClick={catalog.load}>{t('Erneut versuchen')}</button>
        </p>
      )}
      {catalog.status === 'ok' && (
        <fieldset className="redact-patterns" disabled={running || rd.working}>
          <legend>{t('Text suchen nach')}</legend>
          {catalog.list.map((p) => (
            <label key={p.id}>
              <input type="checkbox" checked={catalog.chosen.includes(p.id)} onChange={() => catalog.toggle(p.id)} />
              {t(p.label)}
            </label>
          ))}
          <button type="button" onClick={rd.startSearch} disabled={!catalog.chosen.length}>{t('Treffer suchen')}</button>
          {!catalog.chosen.length && <span className="redact-details">{t('Kein Muster ausgewählt.')}</span>}
        </fieldset>
      )}
      <p className="redact-help">{t('Treffer sind Vorschläge ohne Gewähr auf Vollständigkeit. Bitte jede Seite selbst prüfen.')}</p>
      <div aria-live="polite" data-testid="search-status">
        {running && <p><span className="spinner" /> {t('Suche läuft…')}</p>}
        {search.status === 'stale' && (
          <p className="error">⚠ {t('Der Beleg wurde geändert – das Suchergebnis wurde verworfen. Bitte erneut suchen.')}</p>
        )}
        {search.status === 'error' && (
          <p className="error">⚠ {t('Suche fehlgeschlagen:')} {search.error ? localizeMessage(t, search.error) : t('Unbekannter Fehler.')}
            {search.hits.length > 0 ? ` ${t('Die Liste unten stammt aus der vorherigen Suche.')}` : ''}</p>
        )}
        {search.status === 'done' && (
          <p>{search.hits.length ? t('{count} Treffer gefunden.', { count: search.hits.length }) : t('Keine Treffer gefunden.')}</p>
        )}
        {search.status === 'done' && search.hits.some((h) => hitState(rd.draft.regions, h) !== 'all') && (
          <p className="redact-details">{t('Nicht angehakte Treffer werden nicht geschwärzt.')}</p>
        )}
        {search.limited && (
          <p className="error">⚠ {t('Mehr als {max} Balken sind nicht möglich – nicht alle Treffer sind angehakt. Bitte zuerst schwärzen oder Balken entfernen.', { max: MAX_REGIONS })}</p>
        )}
      </div>
      {shown && <SearchNotes warnings={search.warnings} testid="search-warnings" />}
      {search.outside.length > 0 && (
        <>
          <p className="redact-help"><strong>{t('Nicht abdeckbare Treffer:')}</strong></p>
          <ul className="redact-hits" data-testid="search-outside">
            {search.outside.map((o, i) => (
              <li key={i}>{t('Seite {n}', { n: o.page + 1 })} · {t(o.label)}: <span className="redact-hit-text" dir="auto">{o.text}</span></li>
            ))}
          </ul>
        </>
      )}
      {search.hits.length > 0 && (
        <>
          <div className="redact-row">
            <button onClick={() => rd.toggleAllHits(true)} disabled={rd.working}>{t('Alle Treffer anhaken')}</button>
            <button onClick={() => rd.toggleAllHits(false)} disabled={rd.working}>{t('Alle Treffer abwählen')}</button>
          </div>
          <ul className="redact-hits" aria-label={t('Gefundene Treffer')}>
            {search.hits.map((h) => <Hit key={h.key} hit={h} rd={rd} />)}
          </ul>
        </>
      )}
    </div>
  )
}
