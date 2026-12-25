// Audit round 42: a running keyboard carry ends with a delete or a tag search; undo keeps a
// primary entry while others stay selected; a folder has no controls of a sheet.
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import App from './App'

const leaf = (id, name, tags = []) => ({ id, name, tags, is_folder: false, pdf_length: 1, has_source: true, children: [] })
const root = (...children) => ({ id: 'root', name: 'Dok', is_folder: true, children })
const [A, B, C] = [leaf('A', 'alpha', ['bank']), leaf('B', 'beta'), leaf('C', 'gamma')]
const G = { id: 'G', name: 'Gruppe', is_folder: true, collapsed: false, children: [leaf('D', 'delta')] }

function installApi() {
  const answer = (tree, extra) => ({ ok: true, session: 's', tree, can_undo: true, can_redo: false, ...extra })
  const base = {
    config: () => ({ ok: true, dev: false, default_dpi: 150 }),
    open: () => answer(root(A, B, C, G)),
    dispatch: (_s, cmd) => answer(cmd.type === 'DeleteMany' ? root(A, C, G) : root(A, B, C, G)),
    undo: () => answer(root(A, B, G), { can_undo: false }),
    page_count: () => ({ ok: true, count: 0 }),
    page_dims: () => ({ ok: true, dims: [] }),
    render_window: () => ({ ok: true, pages: [] }),
  }
  window.pywebview = { api: new Proxy({}, {
    get: (_t, prop) => (typeof prop !== 'string' || prop === 'then' ? undefined
      : (...args) => (base[prop] || (() => ({ ok: true })))(...args)),
  }) }
}

const row = (name) => screen.queryByText(new RegExp(name))?.closest('[role="treeitem"]')

beforeEach(async () => {
  vi.spyOn(window, 'confirm').mockReturnValue(true)
  installApi()
  render(<App />)
  await screen.findByText(/alpha/)
})
afterEach(() => { delete window.pywebview; vi.restoreAllMocks() })

describe('keyboard carry', () => {
  const carry = (name) => {
    fireEvent.click(screen.getByText(new RegExp(name)))
    fireEvent.keyDown(window, { key: 'Insert' })
    fireEvent.keyDown(window, { key: 'ArrowDown' })
    expect(document.querySelector('.row.grabbed')).not.toBeNull()
  }

  it('ends when the carried entry is deleted', async () => {
    carry('beta')
    fireEvent.contextMenu(row('beta'))
    fireEvent.click(await screen.findByRole('menuitem', { name: /Löschen/ }))
    await waitFor(() => expect(row('beta')).toBeFalsy())
    expect(document.querySelector('.row.grabbed')).toBeNull()
  })

  it('ends when a tag search starts, so the search filters', async () => {
    carry('beta')
    fireEvent.change(screen.getByPlaceholderText(/Tags suchen/), { target: { value: 'bank' } })
    await waitFor(() => expect(row('beta')).toBeFalsy())
    expect(row('alpha')).toBeTruthy()
  })
})

it('undo that removes the primary entry hands over to one that is still selected', async () => {
  fireEvent.click(screen.getByText(/alpha/))
  fireEvent.click(screen.getByText(/gamma/), { ctrlKey: true })
  fireEvent.click(screen.getByRole('button', { name: /Rückgängig/ }))
  await waitFor(() => expect(row('gamma')).toBeFalsy())
  expect(document.querySelector('.row.primary')?.textContent).toMatch(/alpha/)
})

it('a folder shows no compression or rotation controls', () => {
  fireEvent.click(screen.getByText(/Gruppe/))
  expect(document.querySelector('.preview-controls')).toBeNull()
  fireEvent.click(screen.getByText(/alpha/))
  expect(document.querySelector('.preview-controls')).not.toBeNull()
})
