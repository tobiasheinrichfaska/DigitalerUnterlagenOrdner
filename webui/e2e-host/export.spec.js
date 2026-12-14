// Manual cases 04 MT-14 and 04 MT-15: the files export and save really write.
import { test, expect } from './fixture.js'
import {
  importSamples, leaves, menu, openSample, rename, row, saveAs, saveDocument, select, start, title, undo,
} from './helpers.js'

const TAGGED = 'Beispielmappe_mit_Tags.belegtool'
const dialog = (page) => page.getByRole('dialog', { name: 'PDF exportieren' })
const text = (file) => file.pages.map((p) => p.text).join('\n')

async function exportAs(host, page, name, adjust = async () => {}) {
  await host.chooseFiles([name])
  await expect(dialog(page)).toBeVisible()
  await adjust(dialog(page))
  // the notice of an earlier export is still shown: wait for this one's answer
  const answered = page.waitForResponse((r) => r.url().endsWith('/api/export_dialog'))
  await dialog(page).getByRole('button', { name: 'Exportieren' }).click()
  await (await answered).finished()
  await expect(dialog(page)).toHaveCount(0)
  await expect(page.locator('.notice')).toContainText('PDF exportiert')
}

test('04 MT-14: export writes contents, index, links and bookmarks', async ({ host }) => {
  const page = await start(host)
  await openSample(host, page, TAGGED)
  const source = await host.inspect(TAGGED)
  const docs = leaves(source)
  const open = () => page.getByRole('button', { name: 'Export PDF' }).click()

  await open()
  for (const label of ['Inhaltsverzeichnis', 'Stichwortverzeichnis (nach Tags)', 'PDF-Lesezeichen (Seitenleiste)']) {
    await expect(dialog(page).getByRole('checkbox', { name: label })).toBeChecked()
  }
  await exportAs(host, page, 'export.pdf')
  await expect(page.locator('.notice')).toContainText(/PDF exportiert \(\d+ Einträge\)/)
  expect((await host.dialogs()).at(-1).save_filename).toBe('Beispielmappe_mit_Tags.pdf')

  const out = await host.inspect('export.pdf')
  const front = out.pages.length - 18
  expect(front, 'contents and index in front').toBeGreaterThanOrEqual(2)
  expect(out.pages.slice(front).map((p) => p.text)).toEqual(source.pages.map((p) => p.text))
  expect(out.pages[0].text).toContain('Inhaltsverzeichnis')
  expect(out.pages.slice(0, front).map((p) => p.text).join('\n')).toContain('Stichwortverzeichnis')

  // every document starts on a page some link and some bookmark point to
  let next = front
  const firstPages = docs.map((d) => { const at = next; next += d.pdf_length; return [d.name, at] })
  const links = out.pages.slice(0, front).flatMap((p) => p.links)
  for (const [name, at] of firstPages) {
    expect(links, `link to ${name}`).toContain(at)
    expect(out.outline.filter(([, label]) => label.includes(name)).map(([, , p]) => p), `bookmark ${name}`)
      .toContain(at)
  }
  expect(links.every((p) => p >= front && p < out.pages.length)).toBe(true)

  // a selection: only these entries, and the count on the button
  await select(page, 'Telefon_2025', 'Deckblatt')
  await expect(page.locator('.export-btn .count-badge')).toHaveText('2')
  await menu(page, 'Deckblatt', 'Auswahl als PDF exportieren (2)')
  await exportAs(host, page, 'auswahl.pdf')
  const part = await host.inspect('auswahl.pdf')
  const wanted = docs.filter((d) => ['Telefon_2025-01.pdf', 'Deckblatt.pdf'].includes(d.name)).flatMap((d) => d.pages)
  expect(part.pages.slice(-wanted.length).map((p) => p.text)).toEqual(wanted.map((p) => p.text))
  expect(text(part)).not.toContain('Tilgungsplan')
})

test('04 MT-14 (split): the three break levels write 3, 4 and 3 files', async ({ host }) => {
  const page = await start(host)
  await openSample(host, page, TAGGED)
  const split = async (level, stem) => {
    await page.getByRole('button', { name: 'Export PDF' }).click()
    await exportAs(host, page, `${stem}.pdf`, async (d) => {
      await d.getByRole('checkbox', { name: 'In mehrere Dateien aufteilen' }).check()
      await d.getByRole('spinbutton').fill('6')
      await d.getByRole('combobox').selectOption({ label: level })
      await expect(d.getByRole('checkbox', { name: 'PDF-Lesezeichen (Seitenleiste)' })).toBeDisabled()
      await expect(d.getByRole('checkbox', { name: 'Stichwortverzeichnis (nach Tags)' })).toBeDisabled()
    })
    const names = (await host.files()).filter((n) => n.startsWith(`${stem}_`) || n === `${stem}.pdf`)
    await expect(page.locator('.notice')).toContainText(`— ${names.length} Dateien`)
    const parts = []
    for (const n of names) parts.push(await host.inspect(n))
    for (const part of parts) expect(part.pages[0].text).toContain('In dieser Datei')
    return { names, parts }
  }

  for (const [level, stem, count] of [['oberste Ordner', 'oben', 3], ['jeder Ordnergrenze', 'ordner', 4],
    ['mitten im Dokument', 'mitten', 3]]) {
    const { names, parts } = await split(level, stem)
    expect(names, level).toEqual(Array.from({ length: count }, (_, i) => `${stem}_Teil_${i + 1}.pdf`))
    for (const part of parts) expect(part.pages.map((p) => p.text).join(' ')).toContain('In anderen Dateien')
    if (stem === 'mitten') {
      expect(text(parts[0])).toContain('Sammelrechnung_Wartung.pdf (S. 1–3)')
      expect(text(parts[1])).toContain('Sammelrechnung_Wartung.pdf (S. 4–4)')
    }
  }
})

test('04 MT-15: save in place, save as and reopen bring the same tree back', async ({ host }) => {
  const name = 'Beispielmappe_mit_Status.belegtool'
  const page = await start(host)
  await openSample(host, page, name)
  await importSamples(host, page, ['Farbscan_Rechnung_3_Seiten.pdf'])
  await row(page, 'Farbscan_Rechnung').click()
  await expect(page.locator('.csize')).toContainText('beste')
  await page.getByRole('button', { name: '❓ Lesbarkeit geprüft' }).click()
  await expect(page.getByRole('button', { name: '✓ übernommen' })).toBeVisible()
  await row(page, '02 Bank').getByRole('button', { name: 'Zuklappen' }).click()
  await expect(row(page, 'Tilgungsplan')).toHaveCount(0)
  await rename(page, 'Deckblatt', 'Titelblatt')
  const shown = await page.getByRole('treeitem').allInnerTexts()

  const dialogs = (await host.dialogs()).length
  await page.keyboard.press('Control+s')
  await expect(page.locator('.notice')).toContainText('Gespeichert')
  await expect(title(page)).not.toContainText('•')
  expect(await host.dialogs(), 'a saved document is written in place').toHaveLength(dialogs)
  const saved = await host.inspect(name)

  await rename(page, 'Titelblatt', 'Anders')
  await undo(page).click() // back to the saved state: no unsaved marker
  await expect(title(page)).not.toContainText('•')

  await saveAs(host, page, 'kopie.belegtool')
  expect(await host.close('w1'), 'nothing unsaved').toBe(true)
  const copy = await host.inspect('kopie.belegtool')
  expect(copy.tree.children).toEqual(saved.tree.children)

  const docs = leaves(copy)
  const scan = docs.find((l) => l.name.startsWith('Farbscan'))
  expect(scan.is_compressed).toBe(true)
  expect(copy.variants[scan.uid], 'a committed entry keeps no variants').toBeUndefined()
  expect(copy.tree.children.find((c) => c.name === '02 Bank').collapsed).toBe(true)
  expect(docs.filter((l) => l.status).length).toBeGreaterThan(0)

  const again = await host.restart()
  await host.chooseFiles(['kopie.belegtool'])
  await again.getByRole('button', { name: 'Öffnen', exact: true }).click()
  await expect(title(again)).toContainText('kopie')
  await expect(again.getByRole('treeitem')).toHaveText(shown.map((s) => new RegExp(s.split('\n')[0].trim()
    .replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))))
  await expect(row(again, 'Tilgungsplan')).toHaveCount(0)
  await row(again, 'Farbscan_Rechnung').click()
  await expect(again.getByRole('combobox', { name: 'Komprimierungsmethode' }).locator('option').first())
    .toHaveText('bereits komprimiert (keine Quelle)')
  await expect(again.locator('.win-page img').first()).toBeVisible()
  await saveDocument(again)
  expect((await host.inspect('kopie.belegtool')).tree.children).toEqual(saved.tree.children)
})
