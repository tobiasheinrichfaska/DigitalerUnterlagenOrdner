// R20 mutation audit: boundaries of the literal-matcher in messages.js.
import { describe, it, expect } from 'vitest'
import { localizeMessage, MAX_LOCALIZE_LEN } from './messages'
import { translate } from '../i18n/index'

const t = (key, vars) => translate('en-US', key, vars)

describe('localizeMessage boundaries', () => {
  it('a message longer than the hard cap is returned untouched, even if it would match a template', () => {
    const long = 'a'.repeat(MAX_LOCALIZE_LEN) + ': Datei ist passwortgeschützt'
    expect(long.length).toBeGreaterThan(MAX_LOCALIZE_LEN)
    expect(localizeMessage(t, long)).toBe(long)
    const ok = 'a'.repeat(MAX_LOCALIZE_LEN - 40) + ': Datei ist passwortgeschützt'
    expect(localizeMessage(t, ok)).toBe(ok.replace(': Datei ist passwortgeschützt', ': file is password-protected'))
  })
  it('a variable is never matched by an EMPTY capture (last position)', () => {
    const m = ': Datei ist passwortgeschützt'
    expect(localizeMessage(t, m)).toBe(m)
  })
  it('a variable is never matched by an EMPTY capture (middle position)', () => {
    const m = 'Zu viele Teile (, höchstens 5) – bitte größere Seitenzahl wählen'
    expect(localizeMessage(t, m)).toBe(m)
  })
})
