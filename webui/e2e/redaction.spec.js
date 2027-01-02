// Real-Chromium test of the redaction drawing layer: pointer geometry, zoom and scroll — what jsdom
// (no layout) cannot see. The bar must be stored as FRACTIONS of the visible page whatever the zoom.
import { test, expect } from '@playwright/test'
import { installBridge } from './bridge.js'

test.use({ locale: 'de-DE' }) // assertions use the German UI text

const redactCalls = (page) => page.evaluate(() => window.__beleg.calls.filter((c) => c.method === 'redact'))

async function startMode(page, pageCount = 3) {
  await page.setViewportSize({ width: 1400, height: 1500 }) // whole first page visible
  await installBridge(page, { pageCount })
  await page.goto('/')
  await page.getByText('alpha').click()
  await page.getByRole('button', { name: 'Schwärzen', exact: true }).click()
  await expect(page.getByTestId('redact-panel')).toBeVisible()
  await expect(page.locator('.win-page img').first()).toBeVisible() // drawing needs a loaded page image
}

// The panel measures itself after the window has changed (is there room for the row of buttons to stay?) and is
// laid out anew one frame later; what is measured before that stands elsewhere.
async function resize(page, size) {
  await page.setViewportSize(size)
  await page.getByTestId('redact-panel').evaluate(async (el, { width, height }) => {
    const frame = () => new Promise((r) => requestAnimationFrame(r))
    const shape = () => [el.clientHeight, el.scrollHeight, el.getBoundingClientRect().y].join()
    while (innerWidth !== width || innerHeight !== height) await frame()
    for (let same = 0, last = ''; same < 5; last = shape()) {
      await frame()
      same = shape() === last ? same + 1 : 0
    }
  }, size)
}

async function drag(page, overlay, from, to) {
  const b = await overlay.boundingBox()
  await page.mouse.move(b.x + b.width * from[0], b.y + b.height * from[1])
  await page.mouse.down()
  await page.mouse.move(b.x + b.width * ((from[0] + to[0]) / 2), b.y + b.height * ((from[1] + to[1]) / 2), { steps: 3 })
  await page.mouse.move(b.x + b.width * to[0], b.y + b.height * to[1], { steps: 3 })
  await page.mouse.up()
}

// Audit round 70: the panel shared the height with ALL pages of the entry; with 30 pages 30 px were left of it.
for (const [width, height] of [[1280, 720], [1920, 1000]]) {
  test(`the panel keeps its height however many pages the entry has (${width}x${height})`, async ({ page }) => {
    const heights = []
    for (const pageCount of [1, 30]) {
      await startMode(page, pageCount)
      await resize(page, { width, height })
      heights.push(await page.getByTestId('redact-panel').evaluate((el) => el.clientHeight))
      expect(await page.locator('.win-preview').evaluate((el) => el.clientHeight)).toBeGreaterThan(150)
      for (const name of ['Auf Original anwenden…', 'Als Kopie schwärzen', 'Schwärzen beenden']) { // without scrolling the panel
        await expect(page.getByRole('button', { name })).toBeInViewport({ ratio: 1 })
      }
    }
    expect(heights[1]).toBe(heights[0])
    expect(heights[1]).toBeGreaterThan(200)
  })
}

// Audit round 71: in a small window the row of buttons that stays in sight covered everything else in the panel.
for (const [width, height] of [[853, 480], [911, 440], [683, 384], [640, 400], [960, 600], [1093, 614]]) {
  test(`every control of the panel can be reached (${width}x${height})`, async ({ page }) => {
    await startMode(page)
    await resize(page, { width, height })
    const controls = page.locator('.redact-panel button, .redact-panel input')
    const count = await controls.count()
    expect(count).toBeGreaterThan(8)
    const hidden = []
    for (let i = 0; i < count; i++) {
      const name = await controls.nth(i).evaluate(async (el) => {
        el.scrollIntoView({ block: 'center' })
        await new Promise((r) => requestAnimationFrame(r))
        const { x, y, width: w, height: h } = el.getBoundingClientRect()
        const hit = document.elementFromPoint(x + w / 2, y + h / 2)
        return hit === el || el.contains(hit) || hit?.contains(el) && hit.tagName === 'LABEL' ? '' : el.textContent || el.type
      })
      if (name) hidden.push(name)
    }
    expect(hidden).toEqual([])
  })
}

// Audit round 81: with a high zoom the panel shrank to a strip of 16 px.
for (const [width, height] of [[853, 480], [683, 384]]) {
  test(`the panel stays readable in a low window (${width}x${height})`, async ({ page }) => {
    await startMode(page)
    await resize(page, { width, height })
    expect((await page.getByTestId('redact-panel').boundingBox()).height).toBeGreaterThanOrEqual(140)
  })
}

// Audit round 72: the test above scrolls each control to the middle; the Tab key scrolls only as far as needed.
for (const [width, height] of [[960, 600], [1024, 700], [1280, 720], [1366, 768]]) {
  test(`what the Tab key reaches in the panel is seen (${width}x${height})`, async ({ page }) => {
    await startMode(page)
    await resize(page, { width, height })
    await page.getByRole('button', { name: 'Tags', exact: false }).first().click() // the tag line takes room as well
    for (let i = 0; i < 3; i++) await page.getByRole('button', { name: 'Balken hinzufügen' }).click()
    await page.getByTestId('redact-panel').focus()
    const seen = []
    const hidden = []
    for (let i = 0; i < 40; i++) {
      await page.keyboard.press('Tab')
      const at = await page.evaluate(() => {
        const el = document.activeElement
        if (!el.closest('.redact-panel')) return null
        const { x, y, width: w, height: h } = el.getBoundingClientRect()
        const hit = document.elementFromPoint(x + w / 2, y + h / 2)
        return { name: el.textContent || el.type, ok: hit === el || el.contains(hit) || (hit?.tagName === 'LABEL' && hit.contains(el)) }
      })
      if (!at) break
      seen.push(at.name)
      if (!at.ok) hidden.push(at.name)
    }
    expect(seen.length).toBeGreaterThan(8)
    expect(hidden).toEqual([])
    const free = await page.getByTestId('redact-panel').evaluate((el) => {
      const row = el.querySelector('.redact-actions')
      return getComputedStyle(row).position === 'sticky' ? 1 - row.offsetHeight / el.clientHeight : 1
    })
    expect(free).toBeGreaterThan(0.6)
  })
}

test('a bar the keyboard reaches lies above a long message', async ({ page }) => {
  await startMode(page)
  await page.setViewportSize({ width: 1280, height: 720 })
  for (let i = 0; i < 2; i++) await page.getByRole('button', { name: 'Balken hinzufügen' }).click()
  await page.locator('p.error').evaluate((el) => { el.textContent = 'Film.mp4: Dateityp nicht unterstützt; '.repeat(60) })
  await expect.poll(() => page.evaluate(() => parseInt(document.documentElement.style.getPropertyValue('--message-cover'), 10))).toBeGreaterThan(50)
  const bar = page.locator('.redact-bar').last()
  await page.locator('.win-preview').evaluate((el) => { el.scrollTop = 0 })
  await bar.evaluate((el) => { el.blur(); el.focus() })
  const [end, top] = [(await bar.boundingBox()), await page.locator('.messages-box').boundingBox()]
  expect(end.y + end.height).toBeLessThanOrEqual(top.y + 1)
})

test('a bar never covers the message that a page could not be loaded', async ({ page }) => {
  await startMode(page)
  await drag(page, page.getByTestId('redact-overlay').first(), [0.1, 0.02], [0.9, 0.3])
  await page.locator('.win-preview').evaluate((el) => {
    el.insertAdjacentHTML('afterbegin', '<p class="error">Seite konnte nicht geladen werden</p>')
    el.scrollTop = 120
  })
  const top = await page.locator('.win-preview > .error').evaluate((el) => {
    const { x, y, width, height } = el.getBoundingClientRect()
    el.style.pointerEvents = 'auto'
    return document.elementFromPoint(x + width / 2, y + height / 2) === el
  })
  expect(top).toBe(true)
})

test.describe('redaction bars', () => {
  test('a mouse drag creates a bar that covers exactly the dragged area', async ({ page }) => {
    await startMode(page)
    const overlay = page.getByTestId('redact-overlay').first()
    await drag(page, overlay, [0.2, 0.3], [0.6, 0.4])
    const bar = page.getByTestId('redact-bar')
    await expect(bar).toHaveCount(1)
    const o = await overlay.boundingBox()
    const b = await bar.boundingBox()
    expect((b.x - o.x) / o.width).toBeCloseTo(0.2, 1)
    expect((b.y - o.y) / o.height).toBeCloseTo(0.3, 1)
    expect(b.width / o.width).toBeCloseTo(0.4, 1)
    expect(b.height / o.height).toBeCloseTo(0.1, 1)
  })

  // audit round 87
  test('the bar is seen while it is drawn and moved, and letting go beside the page ends the drag', async ({ page }) => {
    await startMode(page)
    const overlay = page.getByTestId('redact-overlay').first()
    const o = await overlay.boundingBox()
    const at = (x, y) => [o.x + o.width * x, o.y + o.height * y]
    await page.mouse.move(...at(0.2, 0.3))
    await page.mouse.down()
    await page.mouse.move(...at(0.6, 0.4), { steps: 3 })
    const ghost = await page.locator('.redact-bar').boundingBox()
    expect(ghost.width / o.width).toBeCloseTo(0.4, 1)
    await page.mouse.move(...at(1.05, 0.4), { steps: 3 })
    await page.mouse.up()
    const bar = page.getByTestId('redact-bar')
    await expect(bar).toHaveCount(1)
    await expect(page.locator('.redact-bar.ghost')).toHaveCount(0)
    const drawn = await bar.boundingBox()
    expect((drawn.x + drawn.width - o.x) / o.width).toBeCloseTo(1, 1)
    await page.mouse.move(...at(0.5, 0.35))
    await page.mouse.down()
    await page.mouse.move(...at(0.5, 0.55), { steps: 3 })
    expect(((await bar.boundingBox()).y - drawn.y) / o.height).toBeCloseTo(0.2, 1)
    await page.mouse.move(...at(1.1, 0.55), { steps: 3 })
    await page.mouse.up()
    const left = await bar.boundingBox() // audit round 95: let go beside the page, the bar stays on it
    expect(left.x + left.width).toBeLessThanOrEqual(o.x + o.width + 1)
    expect(left.width).toBeCloseTo(drawn.width, 0)
  })

  test('arrow keys move the bar, not the page below it, and the chosen bar stays marked (audit round 95)', async ({ page }) => {
    await startMode(page)
    await page.setViewportSize({ width: 1400, height: 700 })
    await drag(page, page.getByTestId('redact-overlay').first(), [0.2, 0.1], [0.5, 0.2])
    const bar = page.getByTestId('redact-bar')
    await bar.focus()
    const where = () => page.locator('.win-preview').evaluate((el) => el.scrollTop)
    const [before, top] = [await bar.boundingBox(), await where()]
    for (let i = 0; i < 3; i++) await page.keyboard.press('ArrowDown')
    await expect.poll(async () => (await bar.boundingBox()).y).toBeGreaterThan(before.y + 1)
    await page.waitForTimeout(300) // a page would roll by now
    expect(await where()).toBe(top)
    await page.getByRole('button', { name: 'Balken rückgängig' }).focus()
    expect(await bar.evaluate((el) => getComputedStyle(el).outlineStyle)).toBe('solid') // "copy to pages" means this one
  })

  test('zoom does not move the bar relative to the page, and the stored fractions are zoom independent', async ({ page }) => {
    await startMode(page)
    await drag(page, page.getByTestId('redact-overlay').first(), [0.25, 0.5], [0.75, 0.6])
    await page.getByRole('button', { name: 'größer', exact: true }).click()
    await page.getByRole('button', { name: 'größer', exact: true }).click()
    const overlay = page.getByTestId('redact-overlay').first()
    const o = await overlay.boundingBox()
    const b = await page.getByTestId('redact-bar').boundingBox()
    expect((b.x - o.x) / o.width).toBeCloseTo(0.25, 1)
    expect(b.width / o.width).toBeCloseTo(0.5, 1)
    // a second bar drawn at the NEW zoom lands where the same fractions say
    await drag(page, overlay, [0.1, 0.1], [0.3, 0.15])
    await page.getByRole('button', { name: 'Als Kopie schwärzen' }).click()
    const [call] = await redactCalls(page)
    const regions = call.args[2]
    expect(regions).toHaveLength(2)
    expect(regions[0][1]).toBeCloseTo(0.25, 1)
    expect(regions[0][3]).toBeCloseTo(0.75, 1)
    expect(regions[1][1]).toBeCloseTo(0.1, 1)
    expect(regions[1][3]).toBeCloseTo(0.3, 1)
  })

  test('a bar drawn on a later page, after scrolling, belongs to that page', async ({ page }) => {
    await startMode(page, 3)
    const scroller = page.locator('.win-preview')
    await scroller.evaluate((el) => { el.scrollTop = el.querySelector('[data-page="2"]').offsetTop })
    const third = page.getByTestId('redact-overlay').nth(2)
    await expect(third).toBeInViewport()
    await drag(page, third, [0.2, 0.2], [0.8, 0.3])
    await expect(page.locator('.page-info')).toHaveText(/3 \/ 3/)
    await page.getByRole('button', { name: 'Balken hinzufügen' }).click() // goes to the page shown, too
    await page.getByRole('button', { name: 'Als Kopie schwärzen' }).click()
    const [call] = await redactCalls(page)
    expect(call.args[2].map((region) => region[0])).toEqual([2, 2])
    expect(call.args[2][0][2]).toBeCloseTo(0.2, 1)
  })

  for (const kind of ['draw', 'move']) {
    test(`turning the wheel while dragging (${kind}) keeps the bar under the pointer`, async ({ page }) => {
      await startMode(page)
      await page.setViewportSize({ width: 1400, height: 1000 })
      const overlay = page.getByTestId('redact-overlay').first()
      const bar = page.getByTestId('redact-bar').first()
      const o = await overlay.boundingBox()
      const at = { x: o.x + 100, y: o.y + 250 }
      if (kind === 'move') await drag(page, overlay, [60 / o.width, 220 / o.height], [200 / o.width, 280 / o.height])
      const start = kind === 'move' ? await bar.boundingBox() : null
      await page.mouse.move(at.x, at.y)
      await page.mouse.down()
      await page.mouse.move(at.x + 100, at.y + 60, { steps: 3 })
      await page.mouse.wheel(0, 150)
      await expect.poll(async () => o.y - (await overlay.boundingBox()).y).toBeGreaterThan(100)
      const scrolled = o.y - (await overlay.boundingBox()).y
      await page.mouse.up() // without another move
      const b = await bar.boundingBox()
      if (kind === 'draw') {
        expect(Math.abs(b.y - (at.y - scrolled))).toBeLessThan(4)
        expect(Math.abs(b.y + b.height - (at.y + 60))).toBeLessThan(4)
      } else {
        expect(Math.abs(b.y - (start.y + 60))).toBeLessThan(4)
        expect(Math.abs(b.x - (start.x + 100))).toBeLessThan(4)
      }
    })
  }

  test('dragging a bar moves it, dragging empty page draws; the bar can be deleted with the keyboard', async ({ page }) => {
    await startMode(page)
    const overlay = page.getByTestId('redact-overlay').first()
    await drag(page, overlay, [0.2, 0.3], [0.5, 0.4])
    const bar = page.getByTestId('redact-bar')
    const before = await bar.boundingBox()
    const o = await overlay.boundingBox()
    await page.mouse.move(before.x + before.width / 2, before.y + before.height / 2)
    await page.mouse.down()
    await page.mouse.move(before.x + before.width / 2 + o.width * 0.2, before.y + before.height / 2, { steps: 4 })
    await page.mouse.up()
    await expect(bar).toHaveCount(1)
    const after = await bar.boundingBox()
    expect((after.x - before.x) / o.width).toBeCloseTo(0.2, 1)
    expect(after.y).toBeCloseTo(before.y, 0)
    await bar.focus()
    await page.keyboard.press('Delete')
    await expect(bar).toHaveCount(0)
  })

  test('a real click on a bar focuses it, so Delete removes exactly that bar (MT-S0 step 4)', async ({ page }) => {
    await startMode(page)
    const overlay = page.getByTestId('redact-overlay').first()
    await drag(page, overlay, [0.1, 0.1], [0.4, 0.2])
    await drag(page, overlay, [0.5, 0.5], [0.8, 0.6])
    const bars = page.getByTestId('redact-bar')
    await expect(bars).toHaveCount(2)
    const ids = await bars.evaluateAll((els) => els.map((el) => el.dataset.regionId))
    const first = bars.nth(0)
    const box = await first.boundingBox()
    await page.locator('h3').first().click() // focus elsewhere first
    await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2)
    await expect(first).toBeFocused()
    await page.keyboard.press('Delete')
    await expect(bars).toHaveCount(1)
    expect(await bars.first().getAttribute('data-region-id')).toBe(ids[1])
  })

  test('the confirmation dialog lists the core warnings and the token round trip burns nothing before the click', async ({ page }) => {
    await startMode(page)
    await drag(page, page.getByTestId('redact-overlay').first(), [0.2, 0.3], [0.6, 0.4])
    await page.getByRole('button', { name: 'Auf Original anwenden…' }).click()
    const dlg = page.getByRole('alertdialog', { name: 'Im Original schwärzen?' })
    await expect(dlg).toBeVisible()
    await expect(dlg).toContainText('ungeschwärzte Fassung')
    await expect(dlg.getByRole('button', { name: 'Abbrechen' })).toBeFocused()
    expect(await redactCalls(page)).toHaveLength(1) // only the question so far
    await dlg.getByRole('button', { name: 'Unwiderruflich schwärzen' }).click()
    await expect(page.getByRole('dialog', { name: 'Geschwärzt' })).toBeVisible()
    const calls = await redactCalls(page)
    expect(calls).toHaveLength(2)
    expect(calls[1].args[5]).toBe('tok-e2e')
  })

  test('the buttons of the confirmation dialog stay reachable in a small window (audit round 56)', async ({ page }) => {
    await startMode(page)
    await drag(page, page.getByTestId('redact-overlay').first(), [0.2, 0.3], [0.6, 0.4])
    await page.getByRole('button', { name: /Auf Original anwenden/ }).click()
    const dialog = page.getByRole('alertdialog')
    await expect(dialog).toBeVisible()
    await page.setViewportSize({ width: 884, height: 300 })
    await expect(dialog.getByRole('button', { name: 'Unwiderruflich schwärzen' })).toBeInViewport({ ratio: 1 })
    await expect(dialog.getByRole('button', { name: 'Abbrechen' })).toBeInViewport({ ratio: 1 })
    const box = await dialog.boundingBox()
    expect(box.y).toBeGreaterThanOrEqual(0)
    expect(box.y + box.height).toBeLessThanOrEqual(300)
    // the last line of the text is not hidden behind them
    const last = dialog.locator('li, p').last()
    await dialog.evaluate((el) => { el.scrollTop = el.scrollHeight })
    const [text, buttons] = [await last.boundingBox(), await dialog.locator('.modal-actions').boundingBox()]
    expect(text.y + text.height).toBeLessThanOrEqual(buttons.y + 1)
  })

  test('a search proposal sits on its place, "Anzeigen" scrolls to it and the list unticks it (keyboard)', async ({ page }) => {
    await startMode(page, 3)
    await page.setViewportSize({ width: 1400, height: 900 })
    await page.getByRole('button', { name: 'Treffer suchen' }).click()
    const bar = page.getByTestId('redact-bar')
    await expect(bar).toHaveClass(/pattern/)
    await page.getByRole('button', { name: 'Treffer auf Seite 3 anzeigen: DE89 3704' }).click()
    await expect(bar).toBeInViewport()
    await expect(bar).toBeFocused()
    const o = await page.getByTestId('redact-overlay').nth(2).boundingBox()
    const b = await bar.boundingBox()
    expect((b.x - o.x) / o.width).toBeCloseTo(0.2, 1)
    expect((b.y - o.y) / o.height).toBeCloseTo(0.3, 1)
    const tick = page.getByTestId('search-hit').getByRole('checkbox')
    await tick.focus()
    await page.keyboard.press('Space')
    await expect(bar).toHaveCount(0)
    await page.keyboard.press('Delete') // on the checkbox: must not delete the entry of the tree
    await expect(page.getByTestId('redact-panel')).toBeVisible()
    await page.keyboard.press('Space')
    await expect(bar).toHaveCount(1)
    expect(await redactCalls(page)).toHaveLength(0)
  })

  // Audit round 99: with a high zoom the bar stayed cut off at the side; a second click counts as well.
  test('the view follows a bar moved with the arrow keys (audit round 100)', async ({ page }) => {
    await startMode(page, 3)
    await resize(page, { width: 1280, height: 780 })
    await page.getByRole('button', { name: 'Balken hinzufügen' }).click()
    const bar = page.getByTestId('redact-bar')
    await expect(bar).toBeFocused()
    for (const [key, times] of [['ArrowDown', 40], ['ArrowUp', 40], ['Shift+ArrowDown', 30]]) {
      for (let i = 0; i < times; i++) await page.keyboard.press(key)
      await expect.poll(async () => {
        const [b, v] = [await bar.boundingBox(), await page.locator('.win-preview').boundingBox()]
        return b.height < v.height ? Math.max(v.y - b.y, b.y + b.height - v.y - v.height) : 0
      }).toBeLessThanOrEqual(1)
    }
  })

  test('"Anzeigen" shows the whole bar, also when a piece of it stands in the view already', async ({ page }) => {
    await startMode(page, 3)
    await resize(page, { width: 1700, height: 900 })
    await page.getByRole('button', { name: 'Treffer suchen' }).click()
    for (let i = 0; i < 20; i++) {
      const more = page.getByRole('button', { name: 'größer', exact: true })
      if (await more.isDisabled()) break
      await more.click()
    }
    const show = page.getByRole('button', { name: 'Treffer auf Seite 3 anzeigen: DE89 3704' })
    const scroller = page.locator('.win-preview')
    const bar = page.getByTestId('redact-bar')
    await show.click()
    for (const side of ['right', 'left', 'away']) {
      await bar.evaluate((el, where) => {
        const pane = el.closest('.win-preview')
        const [b, v] = [el.getBoundingClientRect(), pane.getBoundingClientRect()]
        if (where === 'away') pane.scrollTop = 0
        else pane.scrollLeft += where === 'right' ? b.right - v.left - 30 : b.left - v.right + 50
      }, side)
      const gap = async () => {
        const [b, v] = [await bar.boundingBox(), await scroller.boundingBox()]
        return Math.max(v.x - b.x, b.x + b.width - v.x - v.width, v.y - b.y, b.y + b.height - v.y - v.height)
      }
      expect(await gap()).toBeGreaterThan(20)
      await show.click()
      await expect.poll(gap).toBeLessThanOrEqual(1)
    }
  })
})
