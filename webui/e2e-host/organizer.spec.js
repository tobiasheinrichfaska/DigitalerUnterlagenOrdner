// Manual cases 05 MT-30, 05 MT-35 and 06 MT-43 against the real Python API.
import { test, expect } from './fixture.js'
import { importSamples, leaves, openSample, rename, row, save, start, title } from './helpers.js'

const MAPPE = 'Beispielmappe.belegtool'

test('05 MT-30: start, open, change, save writes the file', async ({ host }) => {
  const page = await start(host)
  await openSample(host, page, MAPPE)
  const before = await host.inspect(MAPPE)

  await rename(page, 'Deckblatt.pdf', 'Titelblatt')
  await expect(page.locator('.save-main .dirty-dot')).toBeVisible()
  expect((await host.inspect(MAPPE)).sha256, 'nothing written before Speichern').toBe(before.sha256)

  await page.keyboard.press('Control+s')
  await expect(page.locator('.notice')).toContainText('Gespeichert')
  await expect(title(page)).not.toContainText('•')
  await expect(page.locator('.save-main .dirty-dot')).toHaveCount(0)

  const after = await host.inspect(MAPPE)
  const names = leaves(after).map((l) => l.name)
  expect(names).toEqual(leaves(before).map((l) => (l.name === 'Deckblatt.pdf' ? 'Titelblatt' : l.name)))
  expect(after.pages.map((p) => p.text)).toEqual(before.pages.map((p) => p.text))
})

test('05 MT-35: unsaved changes are asked for on Öffnen and on closing the window', async ({ host }) => {
  const page = await start(host)
  await openSample(host, page, MAPPE)
  const before = await host.inspect(MAPPE)
  await rename(page, 'Deckblatt.pdf', 'Titelblatt')
  await expect.poll(async () => (await host.window('w1')).dirty).toBe(true)

  // Öffnen → cancel: no file dialog appears, the document stays
  const asked = []
  page.once('dialog', (d) => { asked.push(d.message()); d.dismiss() })
  await page.getByRole('button', { name: 'Öffnen', exact: true }).click()
  await expect.poll(() => asked.length).toBe(1)
  expect(asked[0]).toBe('Eine andere Datei öffnen und die ungespeicherten Änderungen verwerfen?')
  await expect(row(page, 'Titelblatt')).toBeVisible()
  expect(await host.dialogs()).toHaveLength(1) // only the initial Öffnen

  // closing → cancel: the window stays
  await host.answerConfirm(false)
  expect(await host.close('w1')).toBe(false)
  const confirm = (await host.dialogs()).at(-1)
  expect(confirm.title).toBe('Ungespeicherte Änderungen')
  expect(confirm.message).toBe('Das Fenster schließen und die ungespeicherten Änderungen verwerfen?')
  await expect(row(page, 'Titelblatt')).toBeVisible()
  expect((await host.inspect(MAPPE)).sha256).toBe(before.sha256)

  await save(page).click()
  await expect(page.locator('.notice')).toContainText('Gespeichert')
  await expect.poll(async () => (await host.window('w1')).dirty).toBe(false)
  const dialogs = (await host.dialogs()).length
  expect(await host.close('w1'), 'closes without asking').toBe(true)
  expect(await host.dialogs()).toHaveLength(dialogs)
  expect(leaves(await host.inspect(MAPPE)).map((l) => l.name)).toContain('Titelblatt')
})

test('06 MT-43: the smallest variant is preselected and remembered (up to 5 pages)', async ({ host }) => {
  const page = await start(host)
  await importSamples(host, page, [
    'Farbscan_Rechnung_3_Seiten.pdf', 'Farbscan_Rechnung_6_Seiten.pdf', 'Rechnung_5_Seiten.pdf'])
  const select = page.getByRole('combobox', { name: 'Komprimierungsmethode' })
  const options = select.locator('option')

  await row(page, 'Farbscan_Rechnung_3_Seiten').click()
  await expect(options.filter({ hasText: '· beste' })).toHaveCount(1)
  await expect(select).not.toHaveValue('original')
  const best = await select.inputValue()
  await expect(options.locator('nth=1')).toContainText('· beste')
  await expect(options.locator('nth=1')).toHaveAttribute('value', best)
  await expect(options.locator('nth=0')).toHaveText(/unkomprimierte Fassung — \d+ KB/)

  const other = (await options.evaluateAll((all) => all.map((o) => o.value)))
    .find((v) => v !== best && v !== 'original')
  expect(other, 'a second method to remember').toBeTruthy()
  await select.selectOption(other)
  await row(page, 'Rechnung_5_Seiten').click()
  // a text PDF: nothing smaller than the original
  await expect(options).toHaveCount(1)
  await expect(select).toHaveValue('original')
  await row(page, 'Farbscan_Rechnung_3_Seiten').click()
  await expect(options.filter({ hasText: '· beste' })).toHaveCount(1)
  await expect(select).toHaveValue(other)

  await row(page, 'Farbscan_Rechnung_6_Seiten').click()
  await expect(page.locator('.preview-controls')).toBeVisible()
  await expect(select).toHaveValue('original')
  await expect(options, 'more than 5 pages: nothing computed without opening the list').toHaveCount(1)

  // what was chosen on screen is a preview only: the file keeps the originals plus the variants
  await page.keyboard.press('Control+s')
  await host.chooseFiles(['out.belegtool'])
  await page.getByRole('button', { name: 'Wie geplant speichern' }).click()
  await expect(page.locator('.notice')).toContainText('Gespeichert')

  const file = await host.inspect('out.belegtool')
  const docs = leaves(file)
  expect(docs.map((l) => l.pdf_length)).toEqual([3, 6, 5])
  expect(docs.map((l) => l.is_compressed)).toEqual([false, false, false])
  const sizes = file.variants[docs[0].uid]['150']
  expect(Object.keys(sizes).sort((a, b) => sizes[a] - sizes[b])[0], 'preselected = smallest stored').toBe(best)
  expect(file.variants[docs[1].uid], '6 pages: never computed').toBeUndefined()
  expect(file.variants[docs[2].uid], 'text PDF: nothing smaller').toBeUndefined()
})
