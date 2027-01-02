// How-to-use Help. Opens in the current UI language (falling back to English where
// not yet translated); the 🇩🇪 / 🇬🇧 flags switch to the authoritative German / English
// text. Footer offers two ways to report translation corrections: a pre-filled GitHub
// issue (preferred) and a mailto fallback (no account needed).
import { useState } from 'react'
import { useT } from './i18n/LanguageProvider'
import { helpFor } from './help/content'
import { useBackdrop, useModal } from './hooks/useModal'

const REPO = 'https://github.com/tobiasheinrichfaska/DigitalerUnterlagenOrdner'
const EMAIL = 'tobias.a.w.heinrich@gmail.com'

export function HelpModal({ lang, onClose }) {
  const { t } = useT()
  const [view, setView] = useState(helpFor(lang) === helpFor('en') && lang !== 'en' ? 'en' : lang)
  const sections = helpFor(view)

  // Focus management: focus first element on open, trap Tab, close on Esc, restore focus on unmount.
  // (Replaces the manual Esc-only useEffect that was here before.)
  const dialogRef = useModal({ onClose })
  const backdrop = useBackdrop(onClose)

  const subject = `[Übersetzung/Translation] ${lang}`
  const body = `Sprache / language: ${lang}\n\nKorrektur / correction:\n`
  const ghUrl = `${REPO}/issues/new?title=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`
  const mailUrl = `mailto:${EMAIL}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`

  return (
    <>
      <div className="cm-backdrop" {...backdrop} />
      <div ref={dialogRef} className="help-modal" role="dialog" aria-modal="true" aria-label={t('Hilfe')}>
        <div className="help-head">
          <h2>❓ {t('Hilfe')}</h2>
          <div className="help-flags">
            <button className={view === 'de' ? 'on' : ''} title="Deutsch"
              onClick={() => setView('de')} aria-pressed={view === 'de'}>🇩🇪</button>
            <button className={view === 'en' ? 'on' : ''} title="English"
              onClick={() => setView('en')} aria-pressed={view === 'en'}>🇬🇧</button>
          </div>
          <button className="help-close" onClick={onClose} aria-label={t('Schließen')}>✕</button>
        </div>

        <div className="help-body" tabIndex={0} role="region" aria-label={t('Hilfe')}>
          {sections.map((s) => (
            <section key={s.t}>
              <h3>{s.t}</h3>
              <ul>{s.items.map((it, i) => <li key={i}>{it}</li>)}</ul>
            </section>
          ))}
        </div>

        <div className="help-foot help-licence">
          <a href={REPO} target="_blank" rel="noreferrer">{t('Lizenz & Quelltext')}</a>
          <span>{t('Freie Software unter AGPL-3.0-or-later; Lizenzen der Bestandteile: THIRD_PARTY_NOTICES.md')}</span>
        </div>

        <div className="help-foot">
          <span>{t('Übersetzungsfehler melden:')}</span>
          <a href={ghUrl} target="_blank" rel="noreferrer">▸ GitHub</a>
          <a href={mailUrl}>✉ E-Mail</a>
        </div>
      </div>
    </>
  )
}
