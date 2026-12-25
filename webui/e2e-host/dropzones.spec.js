// Manual cases 05 MT-31, 02 MT-09 and 02 MT-09b: every drop zone (into, between rows,
// bottom of a level) for files and for tree rows, checked in the saved .belegtool.
import { test, expect } from './fixture.js'
import {
  drop, dragTo, fileDrag, leaves, openSample, over, paths, point, row, saveDocument, select, selected,
  start, startDrag, undo,
} from './helpers.js'

const MAPPE = 'Beispielmappe.belegtool'
const RECHNUNG = 'Rechnung_5_Seiten.pdf'
const EIN = '01 Eingangsrechnungen/'
const BANK = '02 Bank/'
const DARLEHEN = '02 Bank/Darlehen/'
const VJ = '03 Vorjahr 2024/'

const ghost = (page) => page.locator('.drop-ghost')
const where = (page) => page.locator('.drop-ghost-where')
const tree = async (host) => paths(await host.inspect(MAPPE))
// position of the entry whose path starts like this (an imported name may drop its extension)
const at = (list, prefix) => list.findIndex((p) => p.startsWith(prefix))

async function openMappe(host) {
  const page = await start(host)
  await openSample(host, page, MAPPE)
  return page
}

test('05 MT-31: Importieren takes several files, in order, as one undo step', async ({ host }) => {
  const page = await openMappe(host)
  const before = await tree(host)
  const names = [RECHNUNG, 'Foto_Kassenbon.jpg', 'Notiz.txt']
  for (const name of names) await host.sample(name)
  await host.chooseFiles(names)
  await page.getByRole('button', { name: 'Importieren' }).click()
  for (const name of ['Rechnung_5_Seiten', 'Foto_Kassenbon', 'Notiz']) await expect(row(page, name)).toBeVisible()

  await undo(page).click()
  await expect(row(page, 'Notiz')).toHaveCount(0)
  await expect(row(page, 'Rechnung_5_Seiten')).toHaveCount(0)
  await page.getByRole('button', { name: 'Wiederholen' }).click()
  await expect(row(page, 'Notiz')).toBeVisible()

  await saveDocument(page)
  const after = await tree(host)
  expect(after.slice(0, before.length)).toEqual(before)
  expect(after.slice(before.length)).toEqual(['Rechnung_5_Seiten', 'Foto_Kassenbon.jpg.pdf', 'Notiz.pdf'])
})

test('05 MT-31: a file dropped on the window lands in the selected folder, else at the top', async ({ host }) => {
  const page = await openMappe(host)
  const before = await tree(host)
  const header = page.getByRole('heading', { level: 1 })
  const dropOnWindow = async (name, target) => {
    const transfer = await fileDrag(host, page, [name])
    await header.dispatchEvent('dragover', { dataTransfer: transfer })
    await expect(page.locator('.drop-overlay-badge')).toContainText(`sonst in ${target}`)
    await header.dispatchEvent('drop', { dataTransfer: transfer })
  }

  await select(page, '02 Bank')
  await dropOnWindow(RECHNUNG, '02 Bank')
  await expect(row(page, 'Rechnung_5_Seiten')).toHaveAttribute('aria-level', '2')

  await select(page, 'Deckblatt')
  await dropOnWindow('Notiz.txt', 'oberste Ebene')
  await expect(row(page, 'Notiz')).toHaveAttribute('aria-level', '1')

  await saveDocument(page)
  const after = await tree(host)
  expect(after).toHaveLength(before.length + 2)
  expect(at(after, `${BANK}Rechnung_5_Seiten`), 'last entry of 02 Bank').toBe(at(after, VJ) - 1)
  expect(at(after, 'Notiz'), 'last top-level entry').toBe(after.length - 1)
  leaves(await host.inspect(MAPPE)) // every entry kept its pages
})

test('05 MT-31: a file dropped on a folder, between rows or at a chosen level', async ({ host }) => {
  const page = await openMappe(host)

  // on a folder row: highlighted, lands inside
  let transfer = await fileDrag(host, page, ['Notiz.txt'])
  let spot = await point(page, '03 Vorjahr 2024', 'into')
  await over(page, '03 Vorjahr 2024', transfer, spot)
  await expect(row(page, '03 Vorjahr 2024')).toHaveClass(/drop-into/)
  await drop(page, '03 Vorjahr 2024', transfer, spot)
  await expect(row(page, 'Notiz')).toHaveAttribute('aria-level', '2')

  // between two rows: a line, lands exactly there
  transfer = await fileDrag(host, page, ['Foto_Kassenbon.jpg'])
  spot = await point(page, 'Strom_Abschlag', 'before')
  await over(page, 'Strom_Abschlag', transfer, spot)
  await expect(row(page, 'Strom_Abschlag')).toHaveClass(/drop-before/)
  await drop(page, 'Strom_Abschlag', transfer, spot)
  await expect(row(page, 'Foto_Kassenbon')).toBeVisible()

  // bottom of the deepest folder: the ghost changes level with the pointer
  transfer = await fileDrag(host, page, [RECHNUNG])
  const hover = async (level) => over(page, 'Tilgungsplan', transfer, await point(page, 'Tilgungsplan', 'after', level))
  await hover(2)
  await expect(ghost(page)).toContainText('📥 importieren')
  await expect(where(page)).toHaveText('in Darlehen')
  await hover(1)
  await expect(where(page)).toHaveText('in 02 Bank')
  await hover(0)
  await expect(where(page)).toHaveText('oberste Ebene')
  await drop(page, 'Tilgungsplan', transfer, await point(page, 'Tilgungsplan', 'after', 0))
  await expect(row(page, 'Rechnung_5_Seiten')).toHaveAttribute('aria-level', '1')

  await saveDocument(page)
  const after = await tree(host)
  expect(at(after, `${EIN}Foto_Kassenbon`)).toBe(at(after, `${EIN}Strom_Abschlag`) - 1)
  expect(at(after, `${VJ}Notiz`)).toBe(at(after, `${VJ}Versicherung`) + 1)
  expect(at(after, 'Rechnung_5_Seiten'), 'between 02 Bank and 03 Vorjahr').toBe(at(after, VJ) - 1)
  leaves(await host.inspect(MAPPE))
})

test('02 MT-09: rows move into a folder, between rows and to a chosen level', async ({ host }) => {
  const page = await openMappe(host)
  const before = await tree(host)

  // into a folder (highlighted while hovering)
  let transfer = await startDrag(page, 'Deckblatt')
  let spot = await point(page, '03 Vorjahr 2024', 'into')
  await over(page, '03 Vorjahr 2024', transfer, spot)
  await expect(row(page, '03 Vorjahr 2024')).toHaveClass(/drop-into/)
  await drop(page, '03 Vorjahr 2024', transfer, spot)
  await expect(row(page, 'Deckblatt')).toHaveAttribute('aria-level', '2')

  // before a row, then after a row in the middle of a folder
  await dragTo(page, 'Versicherung_2024', 'Telefon_2025', 'before')
  await expect(row(page, 'Versicherung_2024')).toHaveAttribute('aria-level', '2')
  transfer = await startDrag(page, 'Telefon_2025')
  spot = await point(page, 'Buerobedarf', 'after')
  await over(page, 'Buerobedarf', transfer, spot)
  await expect(row(page, 'Buerobedarf')).toHaveClass(/drop-after/)
  await drop(page, 'Buerobedarf', transfer, spot)

  // bottom of the deepest folder: the ghost names the target and follows the pointer
  transfer = await startDrag(page, 'Miete_2024')
  const hover = async (level) => over(page, 'Tilgungsplan', transfer, await point(page, 'Tilgungsplan', 'after', level))
  await hover(2)
  await expect(where(page)).toHaveText('in Darlehen')
  await expect(ghost(page)).toContainText('Miete_2024')
  await hover(0)
  await expect(where(page)).toHaveText('oberste Ebene')
  await hover(1)
  await expect(where(page)).toHaveText('in 02 Bank')
  await drop(page, 'Tilgungsplan', transfer, await point(page, 'Tilgungsplan', 'after', 1))
  await expect(where(page)).toHaveCount(0)

  await saveDocument(page)
  const moved = [
    EIN, `${EIN}Versicherung_2024.pdf`, `${EIN}Strom_Abschlag_2025-01.pdf`, `${EIN}Buerobedarf_Quittung.pdf`,
    `${EIN}Telefon_2025-01.pdf`, `${EIN}Sammelrechnung_Wartung.pdf`,
    BANK, `${BANK}Kontoauszug_2025-01.pdf`, `${BANK}Kontoauszug_2025-02.pdf`, DARLEHEN,
    `${DARLEHEN}Zinsbescheinigung_2024.pdf`, `${DARLEHEN}Tilgungsplan.pdf`, `${BANK}Miete_2024-12.pdf`,
    VJ, `${VJ}Deckblatt.pdf`,
  ]
  expect(await tree(host)).toEqual(moved)
  const names = leaves(await host.inspect(MAPPE)).map((l) => l.name)
  expect(new Set(names).size, 'no duplicated or ghost entries').toBe(names.length)

  // each move is one undo step
  for (let i = 0; i < 4; i++) await undo(page).click()
  await expect(row(page, 'Deckblatt')).toHaveAttribute('aria-level', '1')
  await saveDocument(page)
  expect(await tree(host)).toEqual(before)
})

test('02 MT-09b: a multi-selection moves as one block; folder plus its content asks', async ({ host }) => {
  const page = await openMappe(host)
  const before = await tree(host)

  await select(page, 'Telefon_2025', 'Strom_Abschlag')
  const transfer = await startDrag(page, 'Telefon_2025')
  const spot = await point(page, 'Versicherung_2024', 'after', 1)
  await over(page, 'Versicherung_2024', transfer, spot)
  await expect(ghost(page)).toContainText('2 Einträge')
  await drop(page, 'Versicherung_2024', transfer, spot)
  await expect(ghost(page)).toHaveCount(0)
  await saveDocument(page)
  expect((await tree(host)).filter((p) => p.startsWith(VJ))).toEqual([
    VJ, `${VJ}Miete_2024-12.pdf`, `${VJ}Versicherung_2024.pdf`,
    `${VJ}Telefon_2025-01.pdf`, `${VJ}Strom_Abschlag_2025-01.pdf`])
  await undo(page).click() // one step brings both back
  await saveDocument(page)
  expect(await tree(host)).toEqual(before)

  const asked = []
  const answerWith = (answers) => {
    page.removeAllListeners('dialog')
    asked.length = 0
    page.on('dialog', (d) => { asked.push(d.message()); return answers.shift() ? d.accept() : d.dismiss() })
  }
  const QUESTION = '„02 Bank“: den ganzen Ordner einbeziehen? (Abbrechen = nur die ausgewählten Einträge, Ordner ausschließen)'
  const moveOnto = async () => {
    await select(page, '02 Bank', 'Kontoauszug_2025-01')
    await dragTo(page, '02 Bank', '01 Eingangsrechnungen', 'into')
  }

  // OK: the whole folder moves
  answerWith([true])
  await moveOnto()
  await expect(row(page, '02 Bank')).toHaveAttribute('aria-level', '2')
  expect(asked).toEqual([QUESTION])
  await saveDocument(page)
  expect(await tree(host)).toContain(`${EIN}02 Bank/Darlehen/Tilgungsplan.pdf`)
  await undo(page).click()
  await expect(row(page, '02 Bank')).toHaveAttribute('aria-level', '1')

  // Cancel, then OK: only the selected entry moves, the folder stays
  await select(page, 'Deckblatt')
  answerWith([false, true])
  await moveOnto()
  await expect.poll(() => asked.length).toBe(2)
  await expect(row(page, 'Kontoauszug_2025-01')).toHaveAttribute('aria-level', '2')
  await expect(selected(page)).not.toHaveCount(0)
  await saveDocument(page)
  const excluded = await tree(host)
  expect(excluded).toContain(`${EIN}Kontoauszug_2025-01.pdf`)
  expect(excluded).toContain(`${BANK}Kontoauszug_2025-02.pdf`)
  expect(excluded).not.toContain(`${EIN}02 Bank/`)
})

test('02 MT-09: the same below the last folder of a level, and with that folder marked too', async ({ host }) => {
  const page = await openMappe(host)
  await dragTo(page, 'Deckblatt', 'Darlehen', 'after')
  await expect(ghost(page)).toHaveCount(0)
  await expect(row(page, 'Deckblatt')).toHaveAttribute('aria-level', '3')
  // the folder goes along: it cannot be the target, the block lands behind it
  await select(page, '02 Bank', 'Telefon_2025')
  await dragTo(page, 'Telefon_2025', '02 Bank', 'after')
  await expect(row(page, 'Telefon_2025')).toHaveAttribute('aria-level', '1')
  await expect(page.locator('.error')).toBeEmpty()
})

test('02 MT-09: below the header of an open folder the line and the entry are inside it', async ({ host }) => {
  const page = await openMappe(host)
  const transfer = await startDrag(page, 'Deckblatt')
  const spot = await point(page, '02 Bank', 'after')
  await over(page, '02 Bank', transfer, spot)
  await expect(row(page, '02 Bank')).toHaveClass(/drop-after/)
  await drop(page, '02 Bank', transfer, spot)
  await expect(row(page, 'Deckblatt')).toHaveAttribute('aria-level', '2')
  const names = await page.getByRole('treeitem').allTextContents()
  const folder = names.findIndex((n) => n.includes('02 Bank'))
  expect(names[folder + 1]).toContain('Deckblatt') // exactly where the line was
})

// every import takes a moment, like a real conversion
const slowImports = (page) => page.evaluate(() => {
  const { api } = window.pywebview
  const real = api.import_bytes
  api.import_bytes = async (...a) => { await new Promise((r) => setTimeout(r, 700)); return real(...a) }
})
const dropFiles = async (host, page, names, target) => {
  const transfer = await fileDrag(host, page, names)
  const spot = await point(page, target, 'before')
  await over(page, target, transfer, spot)
  await row(page, target).dispatchEvent('drop', { dataTransfer: transfer, ...spot })
}

test('05 MT-31: dropped files stay together while the tree changes under them (audit round 50)', async ({ host }) => {
  const page = await openMappe(host)
  for (const name of ['Notiz.txt', 'Foto_Kassenbon.jpg', RECHNUNG, 'Kontoauszug_8_Seiten.pdf']) await host.sample(name)
  await slowImports(page)
  await dropFiles(host, page, ['Notiz.txt', 'Foto_Kassenbon.jpg', RECHNUNG], '02 Bank')
  await expect(page.locator('.row:not(.pending)', { hasText: 'Notiz' })).toHaveCount(1)
  // meanwhile an entry above goes away and another drop lands above
  page.on('dialog', (d) => d.accept())
  await select(page, 'Deckblatt')
  await page.keyboard.press('Delete')
  await dropFiles(host, page, ['Kontoauszug_8_Seiten.pdf'], '01 Eingangsrechnungen')
  await expect(page.locator('.row.pending')).toHaveCount(0, { timeout: 15000 })
  await saveDocument(page)
  const top = (await tree(host)).filter((p) => !p.replace(/\/$/, '').includes('/')).map((p) => p.slice(0, 12))
  expect(top).toEqual(['Kontoauszug_', '01 Eingangsr', 'Notiz.pdf', 'Foto_Kassenb', 'Rechnung_5_S', '02 Bank/', '03 Vorjahr 2'])
})

test('05 MT-31: several files dropped between two rows land there, in order (audit round 49)', async ({ host }) => {
  const page = await openMappe(host)
  const names = [RECHNUNG, 'Belege_mit_Unterordnern.zip', 'Notiz.txt']
  const transfer = await fileDrag(host, page, names)
  const spot = await point(page, '02 Bank', 'before')
  await over(page, '02 Bank', transfer, spot)
  await drop(page, '02 Bank', transfer, spot)
  await expect(row(page, 'Notiz')).toBeVisible()
  await saveDocument(page)
  const top = (await tree(host)).filter((p) => !p.replace(/\/$/, '').includes('/'))
  const bank = top.indexOf(BANK)
  const first = at(top, 'Rechnung_5_Seiten')
  expect(top[0]).not.toContain('Rechnung')
  expect(first).toBeGreaterThan(top.indexOf(EIN))
  expect(at(top, 'Notiz')).toBe(bank - 1)
  expect(top.slice(first, bank).length).toBeGreaterThanOrEqual(3)
})
