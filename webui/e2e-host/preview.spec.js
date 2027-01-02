// Manual cases 03 MT-11, 05 MT-39, 06 MT-46 and 06 MT-47: compression list, windowed
// preview and what survives save and a second app start, with the real renderer.
import { test, expect } from './fixture.js'
import {
  dragTo, importSamples, leaves, openSample, paths, row, saveAs, saveDocument, start, title, undo,
} from './helpers.js'

const combo = (page) => page.getByRole('combobox', { name: 'Komprimierungsmethode' })
const best = (page) => combo(page).locator('option').filter({ hasText: '· beste' })
const requests = (page, method) => {
  const seen = []
  page.on('request', (r) => { if (r.url().endsWith(`/api/${method}`)) seen.push(r.postDataJSON()) })
  return seen
}

async function reopen(host, name) {
  const page = await host.restart()
  await host.chooseFiles([name])
  await page.getByRole('button', { name: 'Öffnen', exact: true }).click()
  await expect(title(page)).toContainText(name.replace('.belegtool', ''))
  return page
}

test('03 MT-11: more than 5 pages compute only on request; trying a method changes nothing', async ({ host }) => {
  const page = await start(host)
  await importSamples(host, page, ['Farbscan_Rechnung_6_Seiten.pdf'])
  const computed = requests(page, 'compress_options')
  const changes = requests(page, 'dispatch')
  let release
  const held = new Promise((resolve) => { release = resolve })
  await page.route('**/api/compress_options', async (route) => { await held; await route.continue() })

  await row(page, 'Farbscan_Rechnung_6').click()
  await expect(combo(page)).toHaveValue('original')
  await expect(combo(page).locator('option')).toHaveText(['unkomprimierte Fassung'])
  await expect(page.locator('.win-page img').first()).toBeVisible()
  expect(computed).toHaveLength(0)

  await combo(page).focus() // opening the list
  await expect(combo(page).locator('option')).toHaveText(['Komprimierung läuft …'])
  release()
  await expect(best(page)).toHaveCount(1)
  const labels = await combo(page).locator('option').allTextContents()
  const kb = (text) => Number(/(\d+) KB/.exec(text)[1])
  expect(labels[0]).toMatch(/^unkomprimierte Fassung — \d+ KB$/)
  expect(labels.slice(1).map((l) => l.split(' — ')[0]).sort()).toEqual(['JPEG (Farbe)', 'JPEG (Graustufen)'])
  expect(labels[1]).toMatch(/· beste$/)
  for (const l of labels.slice(1)) expect(kb(l), l).toBeLessThan(kb(labels[0]))

  const shown = page.locator('.win-page img').first()
  const original = await shown.getAttribute('src')
  const values = await combo(page).locator('option').evaluateAll((all) => all.map((o) => o.value))
  await combo(page).selectOption(values[1])
  await expect(shown).not.toHaveAttribute('src', original)
  await combo(page).selectOption(values[2])
  const slider = page.locator('.preview-controls input[type="range"]')
  await expect(slider).toHaveAttribute('min', '50')
  await expect(slider).toHaveAttribute('max', '300')
  await slider.fill('100')
  await slider.dispatchEvent('mouseup')
  await expect.poll(() => computed.at(-1)?.args[2]).toBe(100)
  await expect(best(page)).toHaveCount(1)
  await combo(page).selectOption('original')
  await expect(shown).toBeVisible()

  expect(changes, 'previews only: the document was not touched').toHaveLength(0)
  await undo(page).click() // the only step in the history is the import
  await expect(row(page, 'Farbscan_Rechnung_6')).toHaveCount(0)
  await expect(undo(page)).toBeDisabled()
})

test('05 MT-39: a large PDF shows pages at once, loads more on scroll, keeps the position', async ({ host }) => {
  const page = await start(host)
  await importSamples(host, page, ['Grosses_Dokument_120_Seiten.pdf', 'Rechnung_5_Seiten.pdf'])
  const view = page.locator('.win-preview')
  const images = view.locator('img')
  const sheet = (n) => view.locator(`[data-page="${n}"]`)
  const height = () => view.evaluate((el) => el.scrollHeight)

  await row(page, 'Grosses_Dokument').click()
  await expect(images.first()).toBeVisible({ timeout: 15_000 }) // rough bound, not a benchmark
  await expect(view.locator('.win-page')).toHaveCount(120)
  expect(await images.count(), 'only the pages near the viewport').toBeLessThan(10)
  const full = await height()

  const target = await sheet(60).evaluate((el) => el.offsetTop)
  await view.evaluate((el, top) => { el.scrollTop = top }, target)
  await expect(sheet(60).locator('img')).toBeVisible({ timeout: 15_000 })
  await expect(page.locator('.page-info')).toHaveText(/Seite 6[01] \/ 120/)
  expect(await height(), 'placeholders have the size of the page').toBe(full)
  expect(await images.count()).toBeLessThan(20)
})

test('after a turn every page in view shows its new picture, without scrolling (audit round 93)', async ({ host }) => {
  const page = await start(host)
  await page.setViewportSize({ width: 1920, height: 1080 })
  await importSamples(host, page, ['Grosses_Dokument_120_Seiten.pdf'])
  await row(page, 'Grosses_Dokument').click()
  for (let i = 0; i < 3; i++) await page.getByRole('button', { name: 'kleiner', exact: true }).click()
  const inView = () => page.locator('.win-preview').evaluate((root) => {
    const box = root.getBoundingClientRect()
    return [...root.querySelectorAll('.win-page')].filter((el) => {
      const b = el.getBoundingClientRect()
      return b.bottom > box.top + 1 && b.top < box.bottom - 1
    }).map((el) => { const img = el.querySelector('img'); return !img?.naturalWidth ? 'grey' : img.naturalWidth > img.naturalHeight ? 'wide' : 'tall' })
  })
  const shape = (pages) => [...new Set(pages)].join()
  await expect.poll(async () => shape(await inView())).toBe('tall')
  const before = (await inView()).length
  await page.getByRole('button', { name: 'rechts drehen', exact: true }).click()
  await expect.poll(async () => shape(await inView())).toBe('wide')
  expect((await inView()).length, 'the lower pages let more of them into view').toBeGreaterThan(before)
})

test('05 MT-39: returning from a shorter document keeps the scroll position', async ({ host }) => {
  const page = await start(host)
  await importSamples(host, page, ['Grosses_Dokument_120_Seiten.pdf', 'Rechnung_5_Seiten.pdf'])
  const view = page.locator('.win-preview')
  await row(page, 'Grosses_Dokument').click()
  await expect(view.locator('img').first()).toBeVisible()
  const target = await view.locator('[data-page="60"]').evaluate((el) => el.offsetTop)
  await view.evaluate((el, top) => { el.scrollTop = top }, target)
  await expect(view.locator('[data-page="60"] img')).toBeVisible()
  await expect(page.locator('.page-info')).toHaveText(/Seite 6[01] \/ 120/)
  const position = await view.evaluate((el) => el.scrollTop)

  await row(page, 'Rechnung_5').click()
  await expect(view.locator('.win-page')).toHaveCount(5)
  await row(page, 'Grosses_Dokument').click()
  await expect(view.locator('.win-page')).toHaveCount(120)
  await expect(view.locator('img').first()).toBeVisible()

  await expect.poll(() => view.evaluate((el) => el.scrollTop), { timeout: 5000 }).toBe(position)
})

test('06 MT-46: computed variants are saved and not computed again after a restart', async ({ host }) => {
  const scan = 'Farbscan_Rechnung_3_Seiten.pdf'
  const page = await start(host)
  await importSamples(host, page, [scan])
  await row(page, 'Farbscan_Rechnung_3').click()
  await expect(best(page)).toHaveCount(1)
  const labels = await combo(page).locator('option').allTextContents()
  await saveAs(host, page, 'fassungen.belegtool')

  const file = await host.inspect('fassungen.belegtool')
  expect(file.pages, 'variants are attachments, not pages').toHaveLength(3)
  expect(leaves(file)[0].is_compressed).toBe(false)
  expect(Object.keys(file.variants[leaves(file)[0].uid]['150'])).toHaveLength(labels.length - 1)

  const runs = await host.compressions()
  expect(runs).toBeGreaterThan(0)
  const again = await reopen(host, 'fassungen.belegtool')
  await row(again, 'Farbscan_Rechnung_3').click()
  await expect(best(again)).toHaveCount(1)
  await expect(combo(again).locator('option')).toHaveText(labels)
  await expect(again.locator('.win-page img').first()).toBeVisible()
  expect(await host.compressions(), 'taken from the file').toBe(runs)
})

test('06 MT-47: the red dot stays away after moving and reopening', async ({ host }) => {
  const name = 'Viele_kleine_Belege.belegtool'
  const page = await start(host)
  let answered = 0
  page.on('requestfinished', (r) => { if (r.url().endsWith('/api/compress_options')) answered += 1 })
  await openSample(host, page, name)
  const receipts = page.getByRole('treeitem').filter({ hasText: 'Beleg_' })
  const scans = page.getByRole('treeitem').filter({ hasText: 'Scan_Kassenbon' })
  await expect(receipts).toHaveCount(24)
  await expect(receipts.locator('.alt-dot')).toHaveCount(0, { timeout: 90_000 })
  await expect(scans.locator('.alt-dot')).toHaveCount(2)
  // the scans keep their dot before and after they are computed: wait for the answers, not the dots
  await expect.poll(() => answered, { timeout: 90_000 }).toBe(26)

  await dragTo(page, 'Beleg_01', 'Ausgang', 'into')
  await expect.poll(async () => (await receipts.allTextContents()).at(-1)).toContain('Beleg_01')
  await expect(title(page)).toContainText('•')
  await expect(receipts.locator('.alt-dot')).toHaveCount(0)
  await saveDocument(page)
  await saveAs(host, page, 'entschieden.belegtool')
  const saved = await host.inspect('entschieden.belegtool')
  expect(paths(saved)).toContain('Ausgang/Beleg_01.pdf')
  const scanned = leaves(saved).filter((leaf) => leaf.name.startsWith('Scan_Kassenbon'))
  expect(scanned.filter((leaf) => saved.variants[leaf.uid]), 'both scans carry their variants').toHaveLength(2)

  const runs = await host.compressions()
  await host.restart().then(async (again) => {
    const computed = requests(again, 'compress_options')
    await host.chooseFiles(['entschieden.belegtool'])
    await again.getByRole('button', { name: 'Öffnen', exact: true }).click()
    const rows = again.getByRole('treeitem').filter({ hasText: 'Beleg_' })
    await expect(rows).toHaveCount(24)
    await expect(rows.locator('.alt-dot')).toHaveCount(0)
    await expect(again.getByRole('treeitem').filter({ hasText: 'Scan_Kassenbon' }).locator('.alt-dot')).toHaveCount(2)
    await expect.poll(() => computed.length, 'only the two scans are asked about').toBe(2)
  })
  expect(await host.compressions(), 'and both come from the file').toBe(runs)
})

// Audit 43: when undo removes the previewed entry, one that is still selected takes over. The
// compressed preview asked for the vanished entry must not be shown for it.
test('an entry taking over after undo is shown as it is stored', async ({ host }) => {
  const page = await start(host)
  await importSamples(host, page, ['Farbscan_Rechnung_6_Seiten.pdf'])
  await importSamples(host, page, ['Farbscan_Rechnung_3_Seiten.pdf'])
  await row(page, 'Farbscan_Rechnung_6').click()
  await row(page, 'Farbscan_Rechnung_3').click({ modifiers: ['Control'] })
  await expect(combo(page)).not.toHaveValue('original') // chosen on its own: 3 pages
  await expect(page.locator('.win-page img').first()).toBeVisible()
  const plain = requests(page, 'render_window')
  const compressed = requests(page, 'render_compressed_window')
  await undo(page).click()
  await expect(row(page, 'Farbscan_Rechnung_3')).toHaveCount(0)
  await expect(combo(page)).toHaveValue('original')
  await expect.poll(() => plain.length).toBeGreaterThan(0)
  await expect(page.locator('.win-page img').first()).toBeVisible()
  // the neighbour pages of the entry that went may still be asked for (audit round 96: seen under load)
  const taken = plain[0].args[1]
  expect(compressed.filter(({ args }) => args[1] === taken)).toHaveLength(0)
})
