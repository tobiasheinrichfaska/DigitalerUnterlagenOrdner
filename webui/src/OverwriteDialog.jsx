// Shown when the core refuses to replace an opened plain PDF without the user's consent.
// Which files that are, and the backup, are decided in core/save_policy.py.
import { useId } from 'react'
import { useT } from './i18n/LanguageProvider'
import { useBackdrop, useModal } from './hooks/useModal'

export function OverwriteDialog({ name, backup, onOverwrite, onSaveAs, onCancel }) {
  const { t } = useT()
  const titleId = useId()
  const dialogRef = useModal({ onClose: onCancel })
  const backdrop = useBackdrop(onCancel)
  return (
    <div className="modal-backdrop" {...backdrop}>
      <div ref={dialogRef} className="modal" role="dialog" aria-modal="true" aria-labelledby={titleId} onClick={(e) => e.stopPropagation()}>
        <h2 id={titleId}>{t('Originaldatei überschreiben?')}</h2>
        <p>{backup
          ? t('„{name}“ wird durch die bearbeitete Fassung ersetzt. Vorher wird die Sicherungskopie „{backup}“ angelegt.', { name, backup })
          : t('„{name}“ wird durch die bearbeitete Fassung ersetzt. Es wird keine Sicherungskopie angelegt.', { name })}</p>
        <div className="modal-actions">
          {/* first = focused on open: Enter never overwrites by accident */}
          <button className="primary" onClick={onSaveAs}>{t('Speichern unter…')}</button>
          <button onClick={onOverwrite}>{t('Überschreiben')}</button>
          <button onClick={onCancel}>{t('Abbrechen')}</button>
        </div>
      </div>
    </div>
  )
}
