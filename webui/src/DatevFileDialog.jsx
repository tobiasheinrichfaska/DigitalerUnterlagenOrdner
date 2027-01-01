// DATEV filing dialog (v3.11.0): pick the Mandant (searchable), optional folder + register,
// the document date (Belegdatum) and the Veranlagungszeitraum (year + month). Prop-driven —
// the bridge calls (datev_clients/datev_placements/datev_file) live in the caller — so it
// renders deterministically in tests. No client data ⇒ filing is disabled (the user's rule:
// without a connection / client list there is no safe DATEV target).
import { useId, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { useT } from './i18n/LanguageProvider'
import { useBackdrop, useModal } from './hooks/useModal'
import { localizeMessage } from './lib/messages'
import { filterClients, registersFor, MONTHS, yearChoices, validateFiling, buildFileOpts, soleClientGuid } from './lib/datevFiling'

export function DatevFileDialog({ clients, placements = [], loading, error, currentYear,
                                  defaultName = '', onSubmit, onCancel }) {
  const { t } = useT()
  const titleId = useId()
  const dialogRef = useModal({ onClose: onCancel })
  const backdrop = useBackdrop(onCancel)
  const [query, setQuery] = useState('')
  const [clientGuid, setClientGuid] = useState('')
  const [description, setDescription] = useState(defaultName)  // the DATEV document NAME
  const [folderId, setFolderId] = useState('')
  const [registerId, setRegisterId] = useState('')
  const [documentDate, setDocumentDate] = useState('')
  const [dateBad, setDateBad] = useState(false) // see validateFiling
  const [fiscalYear, setFiscalYear] = useState('')
  const [fiscalMonth, setFiscalMonth] = useState('')

  const filtered = useMemo(() => filterClients(clients || [], query), [clients, query])
  // A SOLE client is chosen without a click (a 1-option listbox doesn't fire change on click in WebView2).
  const effectiveClientGuid = clientGuid || soleClientGuid(filtered) || ''
  // Typing takes the sole match as the choice and drops one it hides: clearing the search neither
  // brings back an earlier client nor files to one that could not be seen.
  const search = (text) => {
    const matches = filterClients(clients || [], text)
    setQuery(text)
    setClientGuid((cur) => soleClientGuid(matches) || (matches.some((c) => c.guid === cur) ? cur : ''))
  }
  // An incomplete date is no change for the browser as long as the value stays empty: ask after each key too.
  const takeDate = (e) => { setDocumentDate(e.target.value); setDateBad(e.target.validity.badInput) }
  // Without a choice a browser listbox must show none: React marks the first client, and a click on an
  // already marked one is no change, so the first client could not be chosen.
  const clientList = useRef(null)
  useLayoutEffect(() => {
    if (!effectiveClientGuid && clientList.current) clientList.current.selectedIndex = -1
  })
  // A refilled list stands at its top: setting the choice once more scrolls it into view, as it is filed to.
  useLayoutEffect(() => {
    if (effectiveClientGuid && clientList.current) clientList.current.value = effectiveClientGuid
  }, [filtered, effectiveClientGuid])
  const registers = useMemo(() => registersFor(placements, folderId), [placements, folderId])
  const years = useMemo(() => yearChoices(currentYear), [currentYear])
  const state = { clientGuid: effectiveClientGuid, description, folderId, registerId, documentDate, dateBad, fiscalYear, fiscalMonth }
  const valid = validateFiling(state)
  const noClients = !loading && !error && (clients || []).length === 0
  const canSubmit = !loading && !error && !noClients && valid.ok

  return (
    <div className="modal-backdrop" {...backdrop}>
      <div ref={dialogRef} className="modal datev-file-dialog" role="dialog" aria-modal="true" aria-labelledby={titleId}
        onClick={(e) => e.stopPropagation()}>
        <h2 id={titleId}>{t('Nach DATEV ablegen')}</h2>

        {loading && <p className="status">{t('Mandanten werden geladen…')}</p>}
        {error && <p className="error" role="alert">{t('Mandantenliste nicht verfügbar')}: {localizeMessage(t, error)}</p>}
        {noClients && <p className="error" role="alert">{t('Keine Mandanten gefunden — DATEV-Ablage nicht möglich.')}</p>}

        {!loading && !error && !noClients && (
          <>
            <div className="field">
              <span className="field-label">{t('Mandant')}</span>
              <input type="search" value={query} placeholder={t('Suchen (Nummer oder Name)…')}
                onChange={(e) => search(e.target.value)} aria-label={t('Mandant suchen')} />
              <select ref={clientList} className="datev-client-list" size={6} value={effectiveClientGuid}
                onChange={(e) => setClientGuid(e.target.value)} aria-label={t('Mandant')}>
                {filtered.map((c) => (
                  <option key={c.guid} value={c.guid} title={`${c.number ? `${c.number} — ` : ''}${c.name}`}>
                    {c.number ? `${c.number} — ` : ''}{c.name}
                  </option>
                ))}
              </select>
            </div>

            <label className="field">
              <span>{t('Bezeichnung')}</span>
              <input type="text" value={description} onChange={(e) => setDescription(e.target.value)}
                placeholder={t('Name des Dokuments in DATEV')} aria-label={t('Bezeichnung')} />
            </label>

            <div className="field-row">
              <label className="field">
                <span>{t('Ordner')}</span>
                <select value={folderId} onChange={(e) => { setFolderId(e.target.value); setRegisterId('') }}>
                  <option value="">{t('— ohne —')}</option>
                  {placements.map((f) => <option key={f.id} value={f.id}>{f.name || f.id}</option>)}
                </select>
              </label>
              <label className="field">
                <span>{t('Register')}</span>
                <select value={registerId} onChange={(e) => setRegisterId(e.target.value)}
                  disabled={!registers.length}>
                  <option value="">{t('— ohne —')}</option>
                  {registers.map((r) => <option key={r.id} value={r.id}>{r.name || r.id}</option>)}
                </select>
              </label>
            </div>

            <div className="field-row">
              <label className="field">
                <span>{t('Belegdatum')}</span>
                <input type="date" value={documentDate} onChange={takeDate} onKeyUp={takeDate} onBlur={takeDate} />
              </label>
              <label className="field">
                <span>{t('Veranlagungsjahr')}</span>
                <select value={fiscalYear} onChange={(e) => setFiscalYear(e.target.value)}>
                  <option value="">{t('— ohne —')}</option>
                  {years.map((y) => <option key={y} value={y}>{y}</option>)}
                </select>
              </label>
              <label className="field">
                <span>{t('Veranlagungsmonat')}</span>
                <select value={fiscalMonth} onChange={(e) => setFiscalMonth(e.target.value)}>
                  <option value="">{t('— ohne —')}</option>
                  {MONTHS.map((m) => <option key={m} value={m}>{m}</option>)}
                </select>
              </label>
            </div>

            {!valid.ok && <p className="muted">{t(valid.error)}</p>}
          </>
        )}

        <div className="modal-actions">
          <button className="primary" disabled={!canSubmit}
            onClick={() => onSubmit(buildFileOpts(state))}>{t('Ablegen')}</button>
          <button onClick={onCancel}>{t('Abbrechen')}</button>
        </div>
      </div>
    </div>
  )
}
