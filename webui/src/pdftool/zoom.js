// Pure zoom + page-navigation logic of the PDF-Tool surface (no DOM, no PDF.js) — unit-tested in
// zoom.test.js. main.js feeds the results to PDF.js' PDFViewer (currentScale / currentPageNumber /
// updateScale), which re-lays-out the canvas, the text layer and the form/annotation layers with
// ONE scale, so they can never drift apart.

export const ZOOM_MIN = 0.25
export const ZOOM_MAX = 5
export const ZOOM_STEPS = [0.25, 0.5, 0.75, 1, 1.25, 1.5, 2, 3, 4, 5]
const EPS = 1e-6

export const clampZoom = (z) => {
  const n = Number(z)
  if (!Number.isFinite(n) || n <= 0) return 1
  return Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, Math.round(n * 1000) / 1000))
}

/** The next preset above `z` (or ZOOM_MAX). */
export function zoomIn(z) {
  const cur = clampZoom(z)
  return ZOOM_STEPS.find((s) => s > cur + EPS) ?? ZOOM_MAX
}

/** The next preset below `z` (or ZOOM_MIN). */
export function zoomOut(z) {
  const cur = clampZoom(z)
  for (let i = ZOOM_STEPS.length - 1; i >= 0; i--) if (ZOOM_STEPS[i] < cur - EPS) return ZOOM_STEPS[i]
  return ZOOM_MIN
}

/** Multiplicative factor for one Ctrl+wheel tick (deltaY > 0 = wheel down = zoom out), limited so
 *  the resulting scale stays inside [ZOOM_MIN, ZOOM_MAX]. Returns 1 when already at the limit. */
export function wheelFactor(z, deltaY, deltaMode = 0) {
  const cur = clampZoom(z)
  const dy = Number(deltaY)
  if (!Number.isFinite(dy) || dy === 0) return 1
  const px = deltaMode === 1 ? dy * 16 : deltaMode === 2 ? dy * 100 : dy   // line / page units → px
  const raw = Math.exp(-Math.max(-200, Math.min(200, px)) * 0.0015)
  const next = Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, cur * raw))
  return next / cur
}

/** Fit-to-width scale: the page (at scale 1) fills the container minus the side margins. */
export function fitWidthScale(containerWidth, pageWidthAtScale1, margin = 24) {
  const w = Number(containerWidth) - 2 * margin
  const p = Number(pageWidthAtScale1)
  if (!(w > 0) || !(p > 0)) return 1
  return clampZoom(w / p)
}

export const zoomLabel = (z) => `${Math.round(clampZoom(z) * 100)} %`

/** "150", "150 %", "150%" → 1.5; anything unparsable → null. */
export function parseZoomPercent(text) {
  const m = /^\s*(\d{1,4}(?:[.,]\d+)?)\s*%?\s*$/.exec(String(text ?? ''))
  if (!m) return null
  const pct = Number(m[1].replace(',', '.'))
  return pct > 0 ? clampZoom(pct / 100) : null
}

/** Clamp a page number into 1..total (0 pages → 0). */
export function clampPage(n, total) {
  const t = Math.max(0, Math.floor(Number(total) || 0))
  if (t === 0) return 0
  const v = Math.floor(Number(n))
  if (!Number.isFinite(v)) return 1
  return Math.min(t, Math.max(1, v))
}

/** The page typed into the jump box → a valid page number, or null when it is not a number. */
export function parsePageInput(text, total) {
  const s = String(text ?? '').trim()
  if (!/^\d{1,7}$/.test(s)) return null
  const p = clampPage(Number(s), total)
  return p === 0 ? null : p
}

/** PageDown/PageUp (and plain arrows are left to the browser) → target page, or null for other keys. */
export function pageForKey(key, current, total) {
  if (key === 'PageDown') return clampPage(current + 1, total)
  if (key === 'PageUp') return clampPage(current - 1, total)
  return null
}

/** "n / m" indicator text parts. */
export const pageIndicator = (current, total) => ({ current: clampPage(current, total), total: Math.max(0, Math.floor(Number(total) || 0)) })

/** Keyboard zoom: Ctrl/Cmd + '+' / '=' / '-' / '0' → next scale, or null when the key is not a zoom key. */
export function zoomForKey(e, z) {
  if (!(e.ctrlKey || e.metaKey) || e.altKey) return null
  if (e.key === '+' || e.key === '=') return zoomIn(z)
  if (e.key === '-' || e.key === '_') return zoomOut(z)
  if (e.key === '0') return 1
  return null
}
