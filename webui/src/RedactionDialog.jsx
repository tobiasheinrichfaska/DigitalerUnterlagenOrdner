// Two modal dialogs of the redaction flow: the confirmation of the irreversible "Auf Original
// anwenden" (with every warning the core reports BEFORE the user agrees) and the result
// (success with the warnings that still apply, or the failure WITH its reason — never silent).
import { useId } from 'react'
import { useT } from './i18n/LanguageProvider'
import { useModal } from './hooks/useModal'
import { localizeMessage } from './lib/messages'
import { hasWarning } from './lib/redaction'
import { SearchNotes } from './PatternSearch'

function Warnings({ warnings }) {
  const { t } = useT()
  if (!warnings?.length) return null
  return (
    <ul className="redact-warnings" data-testid="redact-warnings">
      {warnings.map((w) => (
        <li key={w.code} data-code={w.code}>
          {t(w.text)}
          {w.details?.length ? <span className="redact-details"> {w.details.join(', ')}</span> : null}
        </li>
      ))}
    </ul>
  )
}

// Where focus goes when the opener (a panel button) is disabled or gone after the dialog closed: the
// redaction panel while it is still open, otherwise the selected tree row (the copy was selected).
function redactionFocusTarget() {
  return document.querySelector('[data-testid="redact-panel"]')
    ?? document.querySelector('[role="tree"] [role="treeitem"][aria-selected="true"]')
}

export function RedactionConfirmDialog({ name, summary, rasterizeAll, warnings, searchWarnings, working, onConfirm, onCancel }) {
  const { t } = useT()
  const titleId = useId()
  const dialogRef = useModal({ onClose: working ? () => {} : onCancel, restoreFocus: redactionFocusTarget })
  return (
    <div className="modal-backdrop" onClick={working ? undefined : onCancel}>
      <div ref={dialogRef} className="modal redact-modal" role="alertdialog" aria-modal="true" aria-labelledby={titleId} onClick={(e) => e.stopPropagation()}>
        <h2 id={titleId}>{t('Im Original schwärzen?')}</h2>
        <p>
          {t(summary.pages.length === 1
            ? '{count} Balken auf Seite {list} von „{name}“ werden unwiderruflich eingebrannt.'
            : '{count} Balken auf den Seiten {list} von „{name}“ werden unwiderruflich eingebrannt.', { count: summary.count, list: summary.pageLabel, name })}
        </p>
        <ul className="redact-facts">
          <li><strong>{t('Das lässt sich nicht rückgängig machen')}</strong> – {t('auch nicht mit „Rückgängig“, und frühere Schritte dieses Dokuments ebenfalls nicht.')}</li>
          <li>{rasterizeAll
            ? t('Die ganze Datei wird in Bilder umgewandelt: Text, Suche und Formularfelder gehen auf allen Seiten verloren.')
            : t('Nur die Seiten mit Balken werden zu Bildern (200 DPI): Text, Suche und Formularfelder gehen auf diesen Seiten verloren.')}</li>
          {hasWarning(warnings, 'compressed_source') && (
            <li>{t('Ersetzen schwärzt die angezeigte komprimierte Fassung.')}</li>
          )}
          <li>{t('Es gibt keine Texterkennung: Text in Scans wird nur durch Ihre Balken entfernt.')}</li>
          {summary.pattern > 0 && (
            <li>{t('Balken aus der Mustersuche: {count}. Die Suche kann Stellen übersehen haben.', { count: summary.pattern })}</li>
          )}
        </ul>
        {searchWarnings?.length > 0 && <h3>{t('Hinweise der Mustersuche')}</h3>}
        <SearchNotes warnings={searchWarnings} testid="confirm-search-warnings" />
        {warnings?.length > 0 && <h3>{t('Hier können noch ungeschwärzte Kopien liegen')}</h3>}
        <Warnings warnings={warnings} />
        <p className="muted">{t('Kopien außerhalb dieses Fensters (Papierkorb, E-Mails, Sicherungen anderer Programme, DATEV-Historie) kann BelegTool nicht erfassen.')}</p>
        <div className="modal-actions">
          {/* first = focused on open: Enter never destroys anything */}
          <button onClick={onCancel} disabled={working}>{t('Abbrechen')}</button>
          <button className="primary danger" onClick={onConfirm} disabled={working}>{t('Unwiderruflich schwärzen')}</button>
        </div>
      </div>
    </div>
  )
}

// „Als Kopie schwärzen“ leaves the unredacted original in the same document — it travels with every
// save, export and DATEV filing of the whole document. Shown before and after the copy is made.
export function CopyKeepsOriginal() {
  const { t } = useT()
  return (
    <p className="redact-copy-warning" role="note" data-testid="redact-copy-warning">
      ⚠ {t('„Als Kopie schwärzen“: Das ungeschwärzte Original bleibt im Dokument und geht beim Speichern, beim Export und bei der Ablage nach DATEV mit, solange Sie es nicht löschen.')}
    </p>
  )
}

const FAIL_TITLES = {
  expired: 'Die Bestätigung ist abgelaufen – bitte noch einmal auf „Auf Original anwenden…“ klicken.',
  node_locked: 'Dieser Eintrag wird gerade im PDF-Tool bearbeitet und kann nicht gleichzeitig geändert werden.',
  content_changed: 'Der Eintrag hat sich seit der Rückfrage geändert – es wurde nichts geschwärzt. Bitte erneut auf „Auf Original anwenden…“ klicken.',
  draft_gone: 'Der Beleg hat sich geändert, die Balken wurden verworfen – es wurde nichts geschwärzt. Bitte die Balken neu ziehen.',
}

export function RedactionResultDialog({ result, name: current, canForgoBackup, forgoBusy, onForgoBackup, onClose }) {
  const { t } = useT()
  const name = result.name ?? current
  const titleId = useId()
  const dialogRef = useModal({ onClose, restoreFocus: redactionFocusTarget })
  const ok = !!result.ok
  const reason = result.code && FAIL_TITLES[result.code] ? t(FAIL_TITLES[result.code]) : (result.message ? localizeMessage(t, result.message) : '')
  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div ref={dialogRef} className="modal redact-modal" role={ok ? 'dialog' : 'alertdialog'} aria-modal="true" aria-labelledby={titleId} onClick={(e) => e.stopPropagation()}>
        <h2 id={titleId}>{ok ? (result.mode === 'copy' ? t('Geschwärzte Kopie angelegt') : t('Geschwärzt')) : t('Schwärzen fehlgeschlagen')}</h2>
        {ok ? (
          <>
            <p>{result.mode === 'copy'
              ? t('Unter „{name}“ steht jetzt die geschwärzte Kopie. Das Original ist unverändert.', { name })
              : t('„{name}“ wurde im Original geschwärzt. Die Selbstprüfung des Aufbaus hat bestanden: Die geschwärzten Seiten sind reine Bilder ohne Text. Ob alles Vertrauliche abgedeckt ist, prüft sie nicht – bitte das Ergebnis selbst ansehen.', { name })}</p>
            {result.mode === 'copy' && <CopyKeepsOriginal />}
            {result.warnings?.length > 0 && <h3>{t('Hier können noch ungeschwärzte Kopien liegen')}</h3>}
            <Warnings warnings={result.warnings} />
            {canForgoBackup && result.mode !== 'copy' && hasWarning(result.warnings, 'backup_on_save') && (
              <p>
                <button onClick={onForgoBackup} disabled={forgoBusy}>{t('Sicherungskopie beim Speichern weglassen…')}</button>
              </p>
            )}
          </>
        ) : (
          <>
            <p className="error" role="alert">⚠ {reason || t('Unbekannter Fehler – es wurde nichts geschwärzt.')}</p>
            {result.code !== 'draft_gone' && (
              <p className="muted">{t('Das Dokument wurde nicht verändert. Die Balken bleiben stehen, Sie können es erneut versuchen.')}</p>
            )}
          </>
        )}
        <div className="modal-actions">
          <button className="primary" onClick={onClose}>{t('Schließen')}</button>
        </div>
      </div>
    </div>
  )
}
