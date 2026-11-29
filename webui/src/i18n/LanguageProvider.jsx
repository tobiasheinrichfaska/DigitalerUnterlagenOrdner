/* eslint-disable react-refresh/only-export-components --
   Deliberately co-locates the LanguageProvider component with its useT() hook
   (a context+hook pair imported by 6 components). Splitting the hook into its
   own file just to satisfy fast-refresh adds indirection for no runtime gain. */
// React binding for the i18n core: a context holding { lang, setLang, t } and a
// useT() hook. The context DEFAULT is a working German `t`, so components rendered
// without a provider (e.g. in unit tests) still translate (to the default language)
// instead of crashing — that keeps the existing German-string tests green.
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import { DEFAULT_LANG, isRtlText, resolveInitialLang, translate } from './index'

const STORAGE_KEY = 'beleg.lang'

// UI language code -> BCP-47 tag for <html lang> (R6-A5 / AX-11): 'vie' would read as Vietnamese,
// 'mnn' is not a registered code -> private-use tags.
// AX-11: internal codes that are not valid BCP-47 language subtags → private-use tags.
// `vie` (Weanerisch) is ISO 639-3 for Vietnamese — it must be Austrian German with a private-use subtag.
const HTML_LANG = { mnn: 'x-mnn', vie: 'de-AT-x-vie' }
export const htmlLang = (lang) => HTML_LANG[lang] ?? lang

const I18nContext = createContext({
  lang: DEFAULT_LANG,
  setLang: () => {},
  t: (key, vars) => translate(DEFAULT_LANG, key, vars),
})

export function LanguageProvider({ children }) {
  const [lang, setLangState] = useState(() => {
    let stored = null
    try { stored = localStorage.getItem(STORAGE_KEY) } catch { /* ignore */ }
    const nav = typeof navigator !== 'undefined' ? navigator.language : ''
    return resolveInitialLang(stored, nav)
  })

  const setLang = useCallback((next) => {
    setLangState(next)
    try { localStorage.setItem(STORAGE_KEY, next) } catch { /* ignore */ }
  }, [])

  useEffect(() => {
    document.documentElement.lang = htmlLang(lang)
    // Right-to-left TEXT only (Yiddish): a data attribute drives the text-only CSS; never
    // `<html dir>`, which would mirror the whole layout.
    if (isRtlText(lang)) document.documentElement.dataset.textDir = 'rtl'
    else delete document.documentElement.dataset.textDir
    // Native dialogs (host.py) follow the UI language. The host API is normally NOT bound yet
    // at mount (pywebviewready fires later; a 2nd window may expose `api` before its methods),
    // so retry on that event and briefly poll; no host (browser / tests) → no-op.
    let cancelled = false
    let timer = null
    let tries = 0
    const push = () => {
      if (cancelled) return true
      try {
        const api = window.pywebview && window.pywebview.api
        if (api && typeof api.set_language === 'function') {
          Promise.resolve(api.set_language(lang)).catch(() => {})
          done()
          return true
        }
      } catch { /* ignore */ }
      return false
    }
    const done = () => { cancelled = true; if (timer) clearTimeout(timer); window.removeEventListener('pywebviewready', onReady) }
    const onReady = () => { push() }
    if (!push()) {
      window.addEventListener('pywebviewready', onReady)
      const poll = () => {
        if (cancelled || ++tries > 100 || push()) return
        timer = setTimeout(poll, 50)
      }
      timer = setTimeout(poll, 50)
    }
    return done
  }, [lang])

  const t = useCallback((key, vars) => translate(lang, key, vars), [lang])
  const value = useMemo(() => ({ lang, setLang, t }), [lang, setLang, t])
  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>
}

export function useT() {
  return useContext(I18nContext)
}
