// R20 mutation audit: pins the literal values the existing zoom tests only check through the exported constants.
import { describe, it, expect } from 'vitest'
import {
  ZOOM_MIN, ZOOM_MAX, ZOOM_STEPS, clampZoom, zoomIn, wheelFactor, fitWidthScale,
  parseZoomPercent, parsePageInput, zoomForKey,
} from './zoom.js'

describe('zoom literals', () => {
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
