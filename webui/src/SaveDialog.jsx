// Save-time choice when the document has computed-but-unapplied compression
// alternatives: embed them (bigger file, instant on reopen) or save just the
// base version (smaller, recompute on reopen). Committed ("Lesbarkeit geprüft")
// nodes have no alternatives, so this only appears when there's something to embed.
import { useId } from 'react'
import { useT } from './i18n/LanguageProvider'
import { useBackdrop, useModal } from './hooks/useModal'

export function SaveDialog({ count, onChoose, onCancel }) {
  const { t } = useT()
  const titleId = useId()
  // Focus management: focus first element on open, trap Tab, close on Esc, restore focus on unmount.
  const dialogRef = useModal({ onClose: onCancel })
  const backdrop = useBackdrop(onCancel)
  return (
    <div className="modal-backdrop" {...backdrop}>
      <div ref={dialogRef} className="modal" role="dialog" aria-modal="true" aria-labelledby={titleId} onClick={(e) => e.stopPropagation()}>
        <h2 id={titleId}>{t('Komprimierungs-Alternativen speichern?')}</h2>
        <p>{t('{n} Beleg(e) haben berechnete Komprimierungs-Alternativen.', { n: count })}</p>
        <p className="muted">
          {t('„Wie geplant" behält die Alternativen in der Datei (größer, beim Öffnen sofort verfügbar). „Original" speichert nur die Basis-Fassung (kleiner; Alternativen werden beim Öffnen neu berechnet).')}
        </p>
        <div className="modal-actions">
          <button className="primary" onClick={() => onChoose(true)}>{t('Wie geplant speichern')}</button>
          <button onClick={() => onChoose(false)}>{t('Original speichern')}</button>
          <button onClick={onCancel}>{t('Abbrechen')}</button>
        </div>
      </div>
    </div>
  )
}
