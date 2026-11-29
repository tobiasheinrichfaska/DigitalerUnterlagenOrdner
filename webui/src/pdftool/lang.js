// Translator for the vanilla-DOM PDF-Tool surface: same source-string i18n and the same stored
// language choice as the organizer (localStorage 'beleg.lang', else the browser locale).
import { translate, resolveInitialLang, isRtlText } from '../i18n/index.js'

export function currentLang() {
  let stored = null
  try { stored = localStorage.getItem('beleg.lang') } catch { /* blocked storage */ }
  return resolveInitialLang(stored, typeof navigator !== 'undefined' ? navigator.language : '')
}

export const toolT = (text, vars) => translate(currentLang(), text, vars)

// BCP-47 mapping identical to the organizer's (LanguageProvider.htmlLang).
const HTML_LANG = { mnn: 'x-mnn', vie: 'de-AT-x-vie' }

/** Translate the static markup (data-i18n = text, data-i18n-title = tooltip, data-i18n-aria =
 *  aria-label), set <html lang> and the text-only RTL hook (never <html dir>). Idempotent. */
export function applyStaticText(doc = document) {
  const lang = currentLang()
  doc.documentElement.lang = HTML_LANG[lang] ?? lang
  if (isRtlText(lang)) doc.documentElement.dataset.textDir = 'rtl'
  else delete doc.documentElement.dataset.textDir
  const tr = (text) => translate(lang, text)
  for (const el of doc.querySelectorAll('[data-i18n]')) el.textContent = tr(el.getAttribute('data-i18n'))
  for (const el of doc.querySelectorAll('[data-i18n-title]')) el.title = tr(el.getAttribute('data-i18n-title'))
  for (const el of doc.querySelectorAll('[data-i18n-aria]')) el.setAttribute('aria-label', tr(el.getAttribute('data-i18n-aria')))
  return lang
}
