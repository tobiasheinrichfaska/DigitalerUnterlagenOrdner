// Manual cases 02 MT-08, 07 MT-51 and 05 MT-41 (C): folders, deleting with the selection
// moving on, and the structure lock of a filtered view; checked in the saved file.
import { test, expect } from './fixture.js'
import {
  drop, fileDrag, idle, menu, openSample, over, paths, point, rename, row, save, saveDocument, select, selected, start,
  startDrag, title, undo,
} from './helpers.js'

const MAPPE = 'Beispielmappe.belegtool'
const EIN = '01 Eingangsrechnungen/'
const BANK = '02 Bank/'

const tree = async (host, name = MAPPE) => paths(await host.inspect(name))
const folderButton = (page) => page.getByRole('button', { name: 'Ordner', exact: true })

async function newFolder(page, name) {
  page.once('dialog', (d) => (name === null ? d.dismiss() : d.accept(name)))
  await folderButton(page).click()
}

test('02 MT-08: folders follow the selection; rename; delete selects a neighbour', async ({ host }) => {
  const page = await start(host)
  await openSample(host, page, MAPPE)
  const before = await tree(host)

  await newFolder(page, null) // cancelled: nothing
  await newFolder(page, 'Oben') // nothing selected: top level, at the end
  await expect(row(page, 'Oben')).toHaveAttribute('aria-level', '1')
  await select(page, '02 Bank')
  await newFolder(page, 'Drin')
  await expect(row(page, 'Drin')).toHaveAttribute('aria-level', '2')
  await select(page, 'Telefon_2025')
  await newFolder(page, 'Dahinter')
  await expect(row(page, 'Dahinter')).toHaveAttribute('aria-level', '2')
  await menu(page, '03 Vorjahr 2024', 'Ordner anlegen') // no question asked
  await expect(row(page, 'Neuer Ordner')).toHaveAttribute('aria-level', '2')

  await select(page, 'Dahinter')
  await page.keyboard.press('F2')
  await page.getByRole('textbox', { name: 'Umbenennen' }).fill('Umbenannt')
  await page.keyboard.press('Enter')
  await expect(row(page, 'Umbenannt')).toBeVisible()

  await saveDocument(page)
  const created = await tree(host)
  expect(created.filter((p) => !before.includes(p))).toEqual([
    `${EIN}Umbenannt/`, `${BANK}Drin/`, '03 Vorjahr 2024/Neuer Ordner/', 'Oben/'])
  expect(created[created.indexOf(`${EIN}Telefon_2025-01.pdf`) + 1]).toBe(`${EIN}Umbenannt/`)
  expect(created[created.indexOf('03 Vorjahr 2024/') - 1]).toBe(`${BANK}Drin/`)
  expect(created.at(-1)).toBe('Oben/')

  // the selection moves to the next remaining row, so the next Entf needs no click
  await select(page, 'Buerobedarf')
  await page.keyboard.press('Delete')
  await expect(row(page, 'Buerobedarf')).toHaveCount(0)
  await expect(selected(page)).toHaveText(/Sammelrechnung_Wartung/)
  await page.keyboard.press('Delete')
  await expect(row(page, 'Sammelrechnung')).toHaveCount(0)
  await expect(selected(page)).toHaveText(/02 Bank/)

  // nothing behind the deleted row: the previous one
  await select(page, 'Oben')
  await menu(page, 'Oben', 'Löschen')
  await expect(row(page, 'Oben')).toHaveCount(0)
  await expect(selected(page)).toHaveText(/Deckblatt/)

  await saveDocument(page)
  const after = await tree(host)
  expect(created.filter((p) => !after.includes(p))).toEqual(
    [`${EIN}Buerobedarf_Quittung.pdf`, `${EIN}Sammelrechnung_Wartung.pdf`, 'Oben/'])
})

test('07 MT-51: deleting several entries is one undo step and the selection moves on', async ({ host }) => {
  const page = await start(host)
  await openSample(host, page, MAPPE)
  const before = await tree(host)
  const three = [
    `${EIN}Strom_Abschlag_2025-01.pdf`, `${BANK}Darlehen/Zinsbescheinigung_2024.pdf`,
    '03 Vorjahr 2024/Versicherung_2024.pdf']

  await select(page, 'Strom_Abschlag', 'Zinsbescheinigung', 'Versicherung_2024')
  await row(page, 'Zinsbescheinigung').click({ button: 'right' })
  await page.getByRole('menuitem', { name: 'Löschen (3)' }).click()
  await expect(row(page, 'Strom_Abschlag')).toHaveCount(0)
  await expect(selected(page)).toHaveCount(1)
  await expect(selected(page)).toHaveText(/Buerobedarf/)
  await saveDocument(page)
  expect(await tree(host)).toEqual(before.filter((p) => !three.includes(p)))

  await undo(page).click() // one step brings all three back
  await expect(row(page, 'Versicherung_2024')).toBeVisible()
  await saveDocument(page)
  expect(await tree(host)).toEqual(before)

  await select(page, 'Strom_Abschlag', 'Zinsbescheinigung', 'Versicherung_2024')
  await page.keyboard.press('Delete')
  await expect(row(page, 'Versicherung_2024')).toHaveCount(0)
  await expect(selected(page)).toHaveText(/Buerobedarf/)
  await page.keyboard.press('Delete') // no further click needed
  await expect(row(page, 'Buerobedarf')).toHaveCount(0)
})

test('05 MT-41 (C): a filtered view locks the structure, content edits stay possible', async ({ host }) => {
  const name = 'Beispielmappe_mit_Tags.belegtool'
  const page = await start(host)
  await openSample(host, page, name)
  const before = await tree(host, name)

  await page.getByRole('textbox', { name: 'Tags suchen…' }).fill('bank')
  await expect(page.locator('.tvb-hint')).toContainText('Ansicht gefiltert — Umsortieren aus')
  await expect(row(page, 'Telefon_2025')).toHaveCount(0)
  const rows = page.getByRole('treeitem')
  const shown = await rows.allTextContents()
  expect(await rows.evaluateAll((all) => all.map((r) => r.draggable))).toEqual(shown.map(() => false))
  await expect(page.getByRole('button', { name: 'Importieren' })).toBeDisabled()
  await expect(folderButton(page)).toBeDisabled()

  // drag, Insert carry, Entf and a dropped file change nothing
  await select(page, 'Kontoauszug_2025-01')
  const moved = await startDrag(page, 'Kontoauszug_2025-01')
  const spot = await point(page, 'Darlehen', 'into')
  await over(page, 'Darlehen', moved, spot)
  await drop(page, 'Darlehen', moved, spot)
  await page.keyboard.press('Insert')
  await page.keyboard.press('ArrowDown')
  await page.keyboard.press('Insert')
  await select(page, 'Kontoauszug_2025-02')
  await page.keyboard.press('Delete')
  const file = await fileDrag(host, page, ['Notiz.txt'])
  const onRow = await point(page, 'Darlehen', 'into')
  await over(page, 'Darlehen', file, onRow)
  await drop(page, 'Darlehen', file, onRow)
  await page.locator('ul.tree').dispatchEvent('drop', { dataTransfer: file })
  await page.getByRole('heading', { level: 1 }).dispatchEvent('drop', { dataTransfer: file })
  await expect(rows).toHaveText(shown)
  await expect(page.getByRole('button', { name: 'Rückgängig' })).toBeDisabled()

  // the context menu offers no structural entry
  const items = page.getByRole('menuitem')
  const offered = async (target) => {
    await row(page, target).click({ button: 'right' })
    await expect(items.first()).toBeVisible()
    const labels = await items.allTextContents()
    await page.keyboard.press('Escape')
    await expect(items).toHaveCount(0)
    return labels
  }
  await select(page, 'Kontoauszug_2025-01', 'Kontoauszug_2025-02')
  for (const labels of [await offered('Kontoauszug_2025-01'), await offered('Darlehen')]) {
    expect(labels).toContain('Umbenennen')
    for (const gone of ['Löschen', 'Zusammenführen', 'In neuen Ordner', 'Aufteilen', 'Ordner anlegen']) {
      expect(labels.filter((l) => l.includes(gone)), gone).toEqual([])
    }
  }

  // renaming works; nothing else changed in the file
  page.once('dialog', (d) => d.accept('Auszug Januar'))
  await select(page, 'Kontoauszug_2025-01')
  await menu(page, 'Kontoauszug_2025-01', 'Umbenennen')
  await expect(row(page, 'Auszug Januar')).toBeVisible()
  await saveDocument(page)
  expect(await tree(host, name)).toEqual(before.map((p) => p.replace('Kontoauszug_2025-01.pdf', 'Auszug Januar')))
})

test('the name stays readable while renaming an entry with several tags (audit round 53)', async ({ host }) => {
  const page = await start(host)
  await openSample(host, page, 'Beispielmappe_mit_Tags.belegtool')
  await row(page, 'Telefon_2025').click()
  await page.keyboard.press('F2')
  const field = page.getByRole('textbox', { name: 'Umbenennen' })
  expect((await field.boundingBox()).width).toBeGreaterThan(150)
})

// Audit round 60: after the drop the old tree showed for a moment, and the list stayed where that
// had scrolled to: the entry just dropped was out of sight.
test('an entry dropped with the keyboard stays in view', async ({ host }) => {
  const page = await start(host)
  await page.setViewportSize({ width: 1280, height: 500 })
  await openSample(host, page, 'Viele_kleine_Belege.belegtool')
  await row(page, 'Beleg_01').click()
  await page.keyboard.press('Insert')
  for (let i = 0; i < 11; i += 1) await page.keyboard.press('ArrowDown')
  await page.keyboard.press('Insert')
  await idle(page)
  await expect(page.locator('.row.grabbed')).toHaveCount(0)
  await page.waitForTimeout(300)
  expect(await page.locator('.tree-pane').evaluate((pane) => {
    const [r, p] = [pane.querySelector('.row.primary').getBoundingClientRect(), pane.getBoundingClientRect()]
    return r.top >= p.top && r.bottom <= p.bottom
  })).toBe(true)
})

// Audit round 61: saved while an entry was still carried, the window said "Gespeichert" and showed
// an order that was not in the file. A command button now drops the entry where it is shown.
for (const [how, act] of [
  ['the save button', (page) => save(page).click()],
  ['Ctrl+S', (page) => page.keyboard.press('Control+s')],
]) {
  test(`an entry still carried is dropped by ${how}`, async ({ host }) => {
    const page = await start(host)
    await openSample(host, page, MAPPE)
    const top = async () => (await tree(host)).filter((p) => !p.replace(/\/$/, '').includes('/'))
    const before = await top()
    await row(page, 'Deckblatt').click()
    await page.keyboard.press('Insert')
    for (let i = 0; i < before.length - 1; i += 1) await page.keyboard.press('ArrowUp')
    await act(page)
    await expect(page.locator('p.notice')).toContainText('Gespeichert')
    await expect(page.locator('.row.grabbed')).toHaveCount(0)
    expect(await top()).toEqual([before.at(-1), ...before.slice(0, -1)])
    await expect(title(page)).not.toContainText('•')
  })
}

// Audit round 62: the drop came at the press already. The answer cleared the notice line, the button
// moved away under the pointer and the click was lost; a button pressed by key used the old order.
test('a button pressed while an entry is carried acts after the drop', async ({ host }) => {
  const page = await start(host)
  await openSample(host, page, MAPPE)
  await rename(page, 'Deckblatt', 'Titelblatt')
  await saveDocument(page)
  await expect(page.locator('p.notice')).toContainText('Gespeichert')
  const carryUp = async () => {
    await row(page, 'Titelblatt').click()
    await page.keyboard.press('Insert')
    await page.keyboard.press('ArrowUp')
  }
  const sent = []
  page.on('request', (r) => { if (r.url().includes('/api/dispatch')) sent.push(r.postDataJSON().args[1].type) })
  await carryUp()
  await page.getByRole('button', { name: 'rechts drehen' }).click({ delay: 150 })
  await expect.poll(() => sent.filter((c) => c !== 'SetNoGain')).toEqual(['Move', 'Rotate'])
  await idle(page)

  await carryUp()
  page.once('dialog', (d) => d.accept('Dahinter'))
  await folderButton(page).focus()
  await page.keyboard.press('Enter')
  await expect(row(page, 'Dahinter')).toBeVisible()
  await saveDocument(page)
  const top = (await tree(host)).filter((p) => !p.replace(/\/$/, '').includes('/'))
  expect(top.indexOf('Dahinter/')).toBe(top.indexOf('Titelblatt') + 1)
})

test('exporting a folder from its menu takes the entry carried into it along', async ({ host }) => {
  const page = await start(host)
  await openSample(host, page, MAPPE)
  await row(page, 'Deckblatt').click()
  await page.keyboard.press('Insert')
  await page.keyboard.press('ArrowRight')
  await host.chooseFiles(['Ordner.pdf'])
  await menu(page, '03 Vorjahr', 'Als PDF exportieren')
  await page.getByRole('dialog', { name: 'PDF exportieren' }).getByRole('button', { name: 'Exportieren' }).click()
  await expect(page.locator('p.notice')).toContainText('PDF exportiert')
  await expect(page.locator('.row.grabbed')).toHaveCount(0)
  expect((await host.inspect('Ordner.pdf')).pages.length).toBe(4) // contents, cover sheet, two documents
})

// Audit round 63: the drop came before the click reached its row, which had moved: no menu opened.
for (const [where, prepare, target] of [
  ['the carried row in its new folder', async () => {}, 'Deckblatt'],
  ['a row of a folder that closes again', async (page) => {
    await row(page, '02 Bank').click()
    await page.keyboard.press('ArrowLeft')
    await expect(row(page, 'Kontoauszug_2025-01')).toHaveCount(0) // an answer that comes later ends the carry
  }, 'Kontoauszug_2025-01'],
]) {
  test(`the menu opens while an entry is carried: ${where}`, async ({ host }) => {
    const page = await start(host)
    await openSample(host, page, MAPPE)
    await prepare(page)
    await row(page, 'Deckblatt').click()
    await page.keyboard.press('Insert')
    await page.keyboard.press('ArrowRight')
    await row(page, target).click({ button: 'right' })
    await expect(page.getByRole('menuitem', { name: 'Umbenennen' })).toBeVisible()
    await expect(page.locator('.row.grabbed')).toHaveCount(0)
    await page.keyboard.press('Escape')
    await saveDocument(page)
    expect((await tree(host)).filter((p) => p.includes('Deckblatt'))).toEqual(['03 Vorjahr 2024/Deckblatt.pdf'])
  })
}

// Audit round 64: 200 % scaling leaves a low window; the menu ran out of it and could not be scrolled.
test('every item of the menu can be reached in a low window', async ({ host }) => {
  const page = await start(host)
  await openSample(host, page, MAPPE)
  await page.setViewportSize({ width: 960, height: 410 })
  const items = page.getByRole('menuitem')
  await row(page, 'Kontoauszug_2025-01').click({ button: 'right' })
  await page.keyboard.press('End')
  await expect(items.filter({ hasText: 'Löschen' })).toBeInViewport({ ratio: 1 })
  await items.filter({ hasText: 'Aufteilen' }).click()
  await page.getByText('N Seiten pro Eintrag…').click({ trial: true })
  await items.filter({ hasText: 'Löschen' }).click()
  await expect(row(page, 'Kontoauszug_2025-01')).toHaveCount(0)
})

// Audit round 66: the first click moved the menu, the second one split the entry without asking.
test('a double click on "Aufteilen" does not split in a low window', async ({ host }) => {
  const page = await start(host)
  await openSample(host, page, MAPPE)
  await page.setViewportSize({ width: 960, height: 520 })
  const rows = await page.getByRole('treeitem').count()
  await row(page, 'Kontoauszug_2025-01').click({ button: 'right' })
  const box = await page.getByRole('menuitem').filter({ hasText: 'Aufteilen' }).boundingBox()
  await page.mouse.dblclick(box.x + 30, box.y + box.height / 2, { delay: 60 })
  await expect(page.getByText('N Seiten pro Eintrag…')).toBeVisible()
  await page.waitForTimeout(300)
  await expect(page.getByRole('treeitem')).toHaveCount(rows)
})

// Audit round 65: passing over "Aufteilen" opened it inside the menu and moved the item aimed at.
test('moving over the menu of a low window does not move its items', async ({ host }) => {
  const page = await start(host)
  await openSample(host, page, MAPPE)
  await page.setViewportSize({ width: 960, height: 540 })
  await row(page, 'Kontoauszug_2025-01').click({ button: 'right' })
  const items = page.getByRole('menuitem')
  const aim = items.filter({ hasText: 'Alle zuklappen' })
  const before = await aim.boundingBox()
  await items.filter({ hasText: 'Aufteilen' }).hover()
  await page.waitForTimeout(200)
  expect(await aim.boundingBox()).toEqual(before)
  await page.keyboard.press('Escape')
  await row(page, 'Kontoauszug_2025-01').click({ button: 'right' })
  await items.filter({ hasText: 'Aufteilen' }).click()
  await page.keyboard.press('End') // the grown menu is moved back into the window
  await expect(items.filter({ hasText: 'Löschen' })).toBeInViewport({ ratio: 1 })
})

test('an entry found by its tag: back in the whole tree its closed folder is chosen and in sight (audit round 74)', async ({ host }) => {
  const page = await start(host)
  await page.setViewportSize({ width: 1100, height: 420 })
  await openSample(host, page, 'Beispielmappe_mit_Tags.belegtool')
  await menu(page, '01 Eingang', 'Alle zuklappen')
  await idle(page)
  const search = page.getByRole('textbox', { name: 'Tags suchen…' })
  await search.fill('bank')
  await page.getByRole('treeitem').filter({ hasText: '.pdf' }).first().click()
  await page.getByRole('button', { name: 'Ansicht zurücksetzen' }).click()
  await expect(selected(page)).toHaveCount(1)
  await expect(selected(page)).toContainText('02 Bank')
  await expect(selected(page)).toBeInViewport()
})
