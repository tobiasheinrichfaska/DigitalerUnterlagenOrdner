// Real-Chromium test for the windowed preview's scroll virtualization — the one
// thing jsdom cannot exercise (it has no layout, so offsetTop/scrollTop are 0 and
// the binary-search visibleRange never advances). Here, scrolling the container
// must fetch and render pages that were NOT in the initial window.
import { test, expect } from '@playwright/test'
import { installBridge } from './bridge.js'

const renderedFirsts = (page) =>
  page.evaluate(() =>
    window.__beleg.calls.filter((c) => c.method === 'render_window').map((c) => c.args[2])) // `first` page index

test.describe('windowed preview virtualization', () => {
  test('initially fetches only the top pages, not the whole document', async ({ page }) => {
    await installBridge(page, { pageCount: 60 })
    await page.goto('/')
    await page.getByText('alpha').click()
    await expect(page.locator('.win-preview')).toBeVisible()
    // it must NOT have requested all 60 pages up front
    await expect.poll(async () => (await renderedFirsts(page)).length).toBeGreaterThan(0)
    const firsts = await renderedFirsts(page)
    expect(Math.max(...firsts)).toBeLessThan(20) // only near the top
    // and only a handful of page placeholders carry a real <img> so far
    expect(await page.locator('.win-preview img').count()).toBeLessThan(60)
  })

  test('scrolling to the bottom fetches and renders later pages', async ({ page }) => {
    await installBridge(page, { pageCount: 60 })
    await page.goto('/')
    await page.getByText('alpha').click()
    const scroller = page.locator('.win-preview')
    await expect(scroller).toBeVisible()

    await scroller.evaluate((el) => { el.scrollTop = el.scrollHeight })

    // a high page index gets requested only because real layout put it in view
    await expect.poll(async () => Math.max(0, ...(await renderedFirsts(page)))).toBeGreaterThan(30)
    // the last page box now shows a rendered image (was a skeleton before)
    await expect(page.locator('.win-preview .win-page').last().locator('img')).toBeVisible()
  })

  // MT-39: each node keeps its own position, also across a much shorter document.
  test('the scroll position survives a visit to a shorter document', async ({ page }) => {
    await installBridge(page, { pageCount: 60, pageCounts: { B: 3 } })
    await page.goto('/')
    const scroller = page.locator('.win-preview')
    const top = () => scroller.evaluate((el) => el.scrollTop)
    // two frames: a pending scroll event (which stores the position) has run by then
    const settle = () => page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))))
    await page.getByText('alpha').click()
    await expect(scroller.locator('.win-page')).toHaveCount(60)
    await scroller.locator('[data-page="30"]').evaluate((el) => { el.parentElement.scrollTop = el.offsetTop })
    await expect(scroller.locator('[data-page="30"] img')).toBeVisible()
    const position = await top()
    // In the real app a frame can fall between a position write and the next render, so
    // its scroll event sees that render. Make that happen on every write.
    await scroller.evaluate((el) => {
      const own = Object.getOwnPropertyDescriptor(Element.prototype, 'scrollTop')
      Object.defineProperty(el, 'scrollTop', {
        get: () => own.get.call(el),
        set: (v) => { own.set.call(el, v); el.dispatchEvent(new Event('scroll')) },
      })
    })

    for (const visit of [1, 2]) { // second round: the geometry of both is cached
      await page.getByText('beta').click()
      await expect(scroller.locator('.win-page')).toHaveCount(3)
      await settle()
      expect(await top(), `visit ${visit}: the short document starts at its own position`).toBe(0)
      await page.getByText('alpha').click()
      await expect(scroller.locator('.win-page')).toHaveCount(60)
      await settle()
      expect(await top(), `visit ${visit}: back where it was`).toBe(position)
    }
  })

  // Audit round 30: at the top nothing scrolls when more pages come into view, so only a scroll fetched them.
  for (const [name, height, reveal] of [
    ['zooming out', 1000, async (page) => { for (let i = 0; i < 3; i++) await page.locator('.zoom-bar button').first().click() }],
    ['a taller window', 600, (page) => page.setViewportSize({ width: 1280, height: 2600 })],
  ]) {
    test(`${name} at the top loads the pages that come into view`, async ({ page }) => {
      await page.setViewportSize({ width: 1280, height })
      await installBridge(page, { pageCount: 60 })
      await page.goto('/')
      await page.getByText('alpha').click()
      await expect(page.locator('[data-page="0"] img')).toBeVisible()
      await page.waitForTimeout(300)
      await reveal(page)
      const missing = () => page.locator('.win-preview').evaluate((root) => {
        const box = root.getBoundingClientRect()
        const seen = [...root.querySelectorAll('.win-page')].filter((el) => el.getBoundingClientRect().top < box.bottom - 5)
        return { seen: seen.length, missing: seen.filter((el) => !el.querySelector('img')).length }
      })
      await expect.poll(async () => (await missing()).missing).toBe(0)
      expect((await missing()).seen).toBeGreaterThan(2)
      expect(await page.locator('.win-preview').evaluate((el) => el.scrollTop)).toBe(0)
    })
  }
})
