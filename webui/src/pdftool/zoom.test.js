import { describe, it, expect } from 'vitest'
import {
  ZOOM_MIN, ZOOM_MAX, ZOOM_STEPS, clampZoom, zoomIn, zoomOut, wheelFactor, fitWidthScale, zoomLabel,
  parseZoomPercent, clampPage, parsePageInput, pageForKey, pageIndicator, zoomForKey,
} from './zoom.js'

describe('zoom steps', () => {
  it('clamps into range and repairs garbage', () => {
    expect(clampZoom(0.01)).toBe(ZOOM_MIN)
    expect(clampZoom(99)).toBe(ZOOM_MAX)
    expect(clampZoom(NaN)).toBe(1)
    expect(clampZoom(-3)).toBe(1)
    expect(clampZoom('1.5')).toBe(1.5)
  })
  it('steps to the next preset, also from an off-preset scale', () => {
    expect(zoomIn(1)).toBe(1.25)
    expect(zoomIn(1.1)).toBe(1.25)
    expect(zoomOut(1)).toBe(0.75)
    expect(zoomOut(1.1)).toBe(1)
    expect(zoomIn(ZOOM_MAX)).toBe(ZOOM_MAX)
    expect(zoomOut(ZOOM_MIN)).toBe(ZOOM_MIN)
  })
  it('labels as a percentage', () => {
    expect(zoomLabel(1)).toBe('100 %')
    expect(zoomLabel(1.26)).toBe('126 %')
  })
  it('parses typed percentages', () => {
    expect(parseZoomPercent('150')).toBe(1.5)
    expect(parseZoomPercent(' 75 % ')).toBe(0.75)
    expect(parseZoomPercent('12,5%')).toBe(ZOOM_MIN)   // 0.125 → clamped
    expect(parseZoomPercent('abc')).toBeNull()
    expect(parseZoomPercent('0')).toBeNull()
    expect(parseZoomPercent('')).toBeNull()
  })
})

describe('Ctrl+wheel', () => {
  it('wheel up zooms in, wheel down zooms out', () => {
    expect(wheelFactor(1, -100)).toBeGreaterThan(1)
    expect(wheelFactor(1, 100)).toBeLessThan(1)
    expect(wheelFactor(1, 0)).toBe(1)
  })
  it('never leaves the allowed range', () => {
    expect(1 * wheelFactor(1, -1e6)).toBeLessThanOrEqual(ZOOM_MAX)
    expect(wheelFactor(ZOOM_MAX, -100)).toBe(1)
    expect(wheelFactor(ZOOM_MIN, 100)).toBe(1)
    expect(ZOOM_MIN * wheelFactor(ZOOM_MIN, -100000)).toBeLessThanOrEqual(ZOOM_MAX)
  })
  it('treats line-mode wheels like larger pixel deltas', () => {
    expect(wheelFactor(1, -3, 1)).toBeGreaterThan(wheelFactor(1, -3, 0))
  })
})

describe('fit width', () => {
  it('fills the container minus margins', () => {
    expect(fitWidthScale(824, 400, 12)).toBeCloseTo(2, 5)
    expect(fitWidthScale(0, 400)).toBe(1)
    expect(fitWidthScale(800, 0)).toBe(1)
    expect(fitWidthScale(100000, 100)).toBe(ZOOM_MAX)
  })
})

describe('page navigation', () => {
  it('clamps page numbers', () => {
    expect(clampPage(0, 5)).toBe(1)
    expect(clampPage(9, 5)).toBe(5)
    expect(clampPage(3.7, 5)).toBe(3)
    expect(clampPage(2, 0)).toBe(0)
    expect(clampPage('x', 5)).toBe(1)
  })
  it('parses the jump box', () => {
    expect(parsePageInput('3', 10)).toBe(3)
    expect(parsePageInput(' 42 ', 10)).toBe(10)
    expect(parsePageInput('0', 10)).toBe(1)
    expect(parsePageInput('abc', 10)).toBeNull()
    expect(parsePageInput('-1', 10)).toBeNull()
    expect(parsePageInput('', 10)).toBeNull()
    expect(parsePageInput('2', 0)).toBeNull()
  })
  it('PgUp/PgDn move one page and stop at the ends', () => {
    expect(pageForKey('PageDown', 2, 5)).toBe(3)
    expect(pageForKey('PageUp', 4, 5)).toBe(3)
    expect(pageForKey('PageUp', 2, 5)).toBe(1)
    expect(pageForKey('PageUp', 1, 5)).toBe(1)
    expect(pageForKey('PageDown', 5, 5)).toBe(5)
    expect(pageForKey('Enter', 2, 5)).toBeNull()
  })
  it('builds the "n / m" parts', () => {
    expect(pageIndicator(3, 10)).toEqual({ current: 3, total: 10 })
    expect(pageIndicator(0, 0)).toEqual({ current: 0, total: 0 })
  })
})

describe('keyboard zoom', () => {
  const k = (key, extra = {}) => ({ key, ctrlKey: true, ...extra })
  it('maps Ctrl+= / + / - / 0', () => {
    expect(zoomForKey(k('+'), 1)).toBe(1.25)
    expect(zoomForKey(k('='), 1)).toBe(1.25)
    expect(zoomForKey(k('-'), 1)).toBe(0.75)
    expect(zoomForKey(k('0'), 2)).toBe(1)
  })
  it('ignores plain keys and Alt combos', () => {
    expect(zoomForKey({ key: '+' }, 1)).toBeNull()
    expect(zoomForKey(k('+', { altKey: true }), 1)).toBeNull()
    expect(zoomForKey(k('a'), 1)).toBeNull()
  })
})

describe('zoom literals (audit R20)', () => {
  it('limits are 25 % .. 500 %', () => {
    expect(ZOOM_MIN).toBe(0.25)
    expect(ZOOM_MAX).toBe(5)
    expect(ZOOM_STEPS[ZOOM_STEPS.length - 1]).toBe(5)
    expect(clampZoom(99)).toBe(5)
    expect(zoomIn(4)).toBe(5)
    expect(zoomIn(5)).toBe(5)
  })
  it('page-mode and line-mode wheel deltas use 100 px / 16 px per unit', () => {
    expect(wheelFactor(1, -1, 2)).toBeCloseTo(Math.exp(100 * 0.0015), 6)
    expect(wheelFactor(1, -1, 1)).toBeCloseTo(Math.exp(16 * 0.0015), 6)
    expect(wheelFactor(1, 1, 0)).toBeCloseTo(Math.exp(-0.0015), 6)
  })
  it('a huge wheel delta is clamped to +-200 px (one tick never jumps more than e^0.3)', () => {
    expect(wheelFactor(1, -1e6)).toBeCloseTo(Math.exp(0.3), 6)
    expect(wheelFactor(2, 1e6)).toBeCloseTo(Math.exp(-0.3), 6)
  })
  it('fit-width default margin is 24 px per side', () => {
    expect(fitWidthScale(448, 400)).toBeCloseTo(1, 6)
    expect(fitWidthScale(848, 400)).toBeCloseTo(2, 6)
  })
  it('typed percentage is at most 4 integer digits', () => {
    expect(parseZoomPercent('9999')).toBe(5)
    expect(parseZoomPercent('12345')).toBeNull()
  })
  it('page jump box accepts at most 7 digits', () => {
    expect(parsePageInput('1234567', 99999999)).toBe(1234567)
    expect(parsePageInput('12345678', 99999999)).toBeNull()
  })
  it('Ctrl+_ (shifted minus on some layouts) zooms out', () => {
    expect(zoomForKey({ key: '_', ctrlKey: true }, 1)).toBe(0.75)
  })
})
