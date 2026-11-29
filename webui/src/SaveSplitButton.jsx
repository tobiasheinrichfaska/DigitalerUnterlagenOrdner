// Save split-button (#3): the main part saves in place; a caret opens a small
// dropdown menu with "Speichern unter…". Replaces the two separate Save / Save-as
// toolbar buttons. Accessible: the caret has aria-haspopup/aria-expanded, the
// dropdown is role=menu with a role=menuitem; it closes on Escape and on an
// outside click, and focus moves to the menu item when it opens.
import { useEffect, useRef, useState } from 'react'
import { useT } from './i18n/LanguageProvider'
import { useMenuDismiss, rovingFocusKeydown } from './hooks/useMenu'

export function SaveSplitButton({ onSave, onSaveAs, dirty = false }) {
  const { t } = useT()
  const [open, setOpen] = useState(false)
  const wrapRef = useRef(null)
  const itemRef = useRef(null)
  const caretRef = useRef(null)
  const wasOpen = useRef(false)

  // Shared close-on-Escape / outside-click (#10).
  useMenuDismiss(wrapRef, open, () => setOpen(false))

  // Move focus into the menu when it opens (so keyboard users land on the action).
  useEffect(() => { if (open) itemRef.current?.focus() }, [open])
  // R6-A2: after the menu closes, hand focus back to the caret (unless focus went elsewhere on purpose).
  useEffect(() => {
    if (wasOpen.current && !open) {
      const ae = document.activeElement
      if (!ae || ae === document.body) caretRef.current?.focus()
    }
    wasOpen.current = open
  }, [open])

  const chooseSaveAs = () => { setOpen(false); onSaveAs() }

  return (
    <span className="save-split" ref={wrapRef}>
      <button className="save-main tb-btn" onClick={onSave} title={t('Speichern')} aria-label={t('Speichern')}>
        💾{dirty ? <span className="dirty-dot" aria-hidden="true">•</span> : ''}
      </button>
      <button ref={caretRef} className="save-caret" aria-haspopup="menu" aria-expanded={open}
        title={t('Weitere Speicheroptionen')} aria-label={t('Weitere Speicheroptionen')}
        onClick={() => setOpen((o) => !o)}>▾</button>
      {open && (
        <div className="save-menu" role="menu" onKeyDown={(e) => {
          // AX-10: Escape returns focus to the caret (the menu unmounts, focus would drop to <body>)
          if (e.key === 'Escape') caretRef.current?.focus()
          else rovingFocusKeydown(e.currentTarget, e)
        }}>
          <button ref={itemRef} role="menuitem" className="save-menu-item" onClick={chooseSaveAs}>
            {t('Speichern unter…')}
          </button>
        </div>
      )}
    </span>
  )
}
