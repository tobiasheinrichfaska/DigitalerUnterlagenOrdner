// Accessibility regressions (audits W4, AX-1..AX-12, and r6, A1..A8). jsdom can express roles, names,
// tabindex and focus; colour/contrast items are CSS and covered by the axe scan.
// No vi.mock — real components against the default (German) i18n context.
import { describe, it, expect, vi, afterEach, beforeEach } from 'vitest'
import { render, screen, fireEvent, cleanup, within, waitFor, act } from '@testing-library/react'
import { readFileSync } from 'node:fs'
import { Tree } from './Tree'
import { PreviewControls } from './PreviewControls'
import { PreviewPane } from './PreviewPane'
import { Preview } from './Preview'
import { SaveDialog } from './SaveDialog'
import { ExportDialog } from './ExportDialog'
import { DatevFileDialog } from './DatevFileDialog'
import { HelpModal } from './HelpModal'
import { ContextMenu } from './ContextMenu'
import { SaveSplitButton } from './SaveSplitButton'
import { TagEditor } from './TagEditor'
import { TagViewBar } from './TagViewBar'
import { StatusBar } from './StatusBar'
import { LanguageProvider } from './i18n/LanguageProvider'
import { useKeyboard } from './hooks/useKeyboard'

afterEach(() => { cleanup(); delete window.pywebview; document.documentElement.lang = ''; localStorage.clear() })

const tree = {
  id: 'root', is_folder: true, children: [
    { id: 'F', name: 'Ordner', is_folder: true, collapsed: false, status: '', children: [
      { id: 'L1', name: 'doc1', is_folder: false, pdf_length: 2, status: 'erfasst', children: [] },
      { id: 'L2', name: 'doc2', is_folder: false, pdf_length: 2, status: 'zu erfassen', children: [] },
    ] },
    { id: 'L3', name: 'doc3', is_folder: false, pdf_length: 1, status: 'vorjahreswert', children: [] },
  ],
}
const renderTree = (props = {}) => render(
  <Tree node={tree} selectedIds={[]} primaryId={null} grabbedId={null} forceExpand={false}
    levelsFor={() => []} pending={[]} onSelect={vi.fn()} onContext={vi.fn()} onToggleCollapse={vi.fn()}
    onMove={vi.fn()} onMoveMany={vi.fn()} onDropFiles={vi.fn()} onRename={vi.fn()} {...props} />,
)

describe('AX-1 tree ARIA structure', () => {
  it('has only role=none/treeitem children, nested lists are groups, rows carry aria-level', () => {
    const { container } = renderTree()
    const root = container.querySelector('[role=tree]')
    for (const li of root.querySelectorAll('li')) expect(li.getAttribute('role')).toBe('none')
    const group = root.querySelector('ul')
    expect(group.getAttribute('role')).toBe('group')
    expect(screen.getByText(/doc1/).closest('[role=treeitem]').getAttribute('aria-level')).toBe('2')
    expect(screen.getByText(/doc3/).closest('[role=treeitem]').getAttribute('aria-level')).toBe('1')
    expect(root.getAttribute('aria-multiselectable')).toBe('true')
    expect(root.getAttribute('aria-label')).toBe('Dokumentstruktur')
  })
})

describe('AX-12 roving tabindex', () => {
  it('the primary row is the single tab stop', () => {
    const { container } = renderTree({ primaryId: 'L2', selectedIds: ['L2'] })
    const stops = [...container.querySelectorAll('[role=treeitem]')].filter((r) => r.tabIndex === 0)
    expect(stops).toHaveLength(1)
    expect(stops[0]).toHaveTextContent('doc2')
  })
  it('without a primary the first row is the tab stop', () => {
    const { container } = renderTree()
    const stops = [...container.querySelectorAll('[role=treeitem]')].filter((r) => r.tabIndex === 0)
    expect(stops).toHaveLength(1)
    expect(stops[0]).toHaveTextContent('Ordner')
  })
})

describe('AX-4 rename input', () => {
  it('is labelled', () => {
    renderTree({ primaryId: 'L1', selectedIds: ['L1'] })
    fireEvent.keyDown(window, { key: 'F2' })
    expect(screen.getByRole('textbox', { name: 'Umbenennen' })).toBeInTheDocument()
  })
  it('a click on nothing ends the renaming and leaves the focus on the entry', () => {
    renderTree({ primaryId: 'L1', selectedIds: ['L1'] })
    fireEvent.keyDown(window, { key: 'F2' })
    fireEvent.blur(screen.getByRole('textbox', { name: 'Umbenennen' }))
    expect(document.activeElement).toBe(document.querySelector('[data-node="L1"]'))
  })
})

describe('AX-7 status dots have text alternatives', () => {
  it('leaf and folder aggregate dots expose their status names', () => {
    renderTree()
    expect(screen.getAllByRole('img', { name: 'Erfasst' }).length).toBeGreaterThan(0)
    expect(screen.getAllByRole('img', { name: 'Zu erfassen' }).length).toBeGreaterThan(0)
    expect(screen.getAllByRole('img', { name: 'Vorjahr' }).length).toBeGreaterThan(0)
  })
})

describe('AX-9 chevron name', () => {
  it('folder chevron has an aria-label, not the glyph', () => {
    renderTree()
    expect(screen.getByRole('button', { name: 'Zuklappen' })).toBeInTheDocument()
  })
})

function installApi() {
  window.pywebview = { api: new Proxy({}, { get(_, p) {
    if (typeof p !== 'string' || p === 'then') return undefined
    return () => Promise.resolve(
      p === 'page_count' ? { ok: true, count: 2 }
        : p === 'page_dims' ? { ok: true, dims: [[595, 842], [595, 842]] }
          : p === 'compress_options' ? { ok: true, options: [], original_size: 100 }
            : { ok: true, pages: [] })
  } }) }
}

describe('AX-2 / AX-9 preview controls', () => {
  it('compress select and rotate buttons have names', () => {
    installApi()
    render(<PreviewControls node={{ id: 'n', name: 'd', is_folder: false, pdf_length: 2, has_source: true, dpi_current: 150 }}
      dispatch={vi.fn()} onPreview={vi.fn()} onResolved={vi.fn()} />)
    expect(screen.getByRole('combobox', { name: 'Komprimierungsmethode' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'links drehen' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'rechts drehen' })).toBeInTheDocument()
  })
})

describe('AX-9 zoom bar, status bar, tags', () => {
  it('zoom buttons are named by their action', () => {
    installApi()
    render(<PreviewPane previewRef={{ current: null }} tagsOn={false} selected={{ id: 'n', name: 'd', is_folder: false, pdf_length: 2 }}
      docTags={[]} dispatch={() => {}} session="s" onPreview={() => {}} defaultDpi={150} onCompressionResolved={() => {}}
      windowed pages={null} pageInfo={null} zoom={1} setZoom={vi.fn()} previewReq={null} onPageInfo={() => {}} busy={0} />)
    for (const n of ['kleiner', 'größer', '100% — zurücksetzen']) expect(screen.getByRole('button', { name: n })).toBeInTheDocument()
  })
  it('tag editor star/remove name the tag', () => {
    render(<TagEditor node={{ id: 'N', tags: ['abc'] }} docTags={[]} dispatch={vi.fn()} />)
    expect(screen.getByRole('button', { name: 'Tag entfernen: abc' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Zu Favoriten: abc/ })).toBeInTheDocument()
  })
  it('tag search clear is named', () => {
    render(<TagViewBar search="x" setSearch={vi.fn()} group={false} setGroup={vi.fn()} allTags={[]}
      onOpenInNewWindow={vi.fn()} onReset={vi.fn()} />)
    expect(screen.getByRole('button', { name: 'Suche löschen' })).toBeInTheDocument()
  })
  it('status bar cache buttons are named', async () => {
    window.pywebview = { api: new Proxy({}, { get: (_, p) => (p === 'then' ? undefined : () => ({ ok: true, cache_used: 0, cache_budget: 200 * 1048576, cache_free: 0, cache_pages: 0, prefetch_active: false })) }) }
    render(<StatusBar docPages={20} />)
    expect(await screen.findByRole('button', { name: 'Cache verkleinern (−50 MB)' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Cache vergrößern (+50 MB)' })).toBeInTheDocument()
  })
})

describe('AX-3 dialogs are named', () => {
  it('Save dialog', () => {
    render(<SaveDialog count={1} onChoose={vi.fn()} onCancel={vi.fn()} />)
    expect(screen.getByRole('dialog', { name: 'Komprimierungs-Alternativen speichern?' })).toBeInTheDocument()
  })
  it('Export dialog', () => {
    render(<ExportDialog hasTags={false} onChoose={vi.fn()} onCancel={vi.fn()} />)
    expect(screen.getByRole('dialog', { name: 'PDF exportieren' })).toBeInTheDocument()
  })
  it('DATEV filing dialog', () => {
    render(<DatevFileDialog clients={[]} placements={[]} currentYear={2026} onSubmit={vi.fn()} onCancel={vi.fn()} />)
    expect(screen.getByRole('dialog', { name: 'Nach DATEV ablegen' })).toBeInTheDocument()
  })
})

describe('AX-5 scrollable regions are keyboard reachable', () => {
  it('help body', () => {
    const { container } = render(<HelpModal lang="de" onClose={vi.fn()} />)
    const body = container.querySelector('.help-body')
    expect(body.tabIndex).toBe(0)
    expect(body.getAttribute('aria-label')).toBeTruthy()
  })
  it('page preview', async () => {
    installApi()
    const { container } = render(<Preview session="s1" node={{ id: 'n', is_folder: false, pdf_length: 2 }} zoom={1} previewReq={null} onPage={null} />)
    await waitFor(() => expect(container.querySelector('.win-preview')).not.toBeNull())
    const el = container.querySelector('.win-preview')
    expect(el.tabIndex).toBe(0)
    expect(screen.getByRole('region', { name: 'Seitenvorschau' })).toBe(el)
  })
})

describe('AX-10 focus returns after Escape', () => {
  it('save split menu returns focus to the caret', () => {
    render(<SaveSplitButton onSave={vi.fn()} onSaveAs={vi.fn()} />)
    const caret = screen.getByRole('button', { name: 'Weitere Speicheroptionen' })
    fireEvent.click(caret)
    const item = screen.getByRole('menuitem')
    item.focus()
    fireEvent.keyDown(item, { key: 'Escape' })
    expect(screen.queryByRole('menu')).toBeNull()
    expect(document.activeElement).toBe(caret)
  })
  it('context menu returns focus to the invoking element when it closes', () => {
    const row = document.createElement('div'); row.tabIndex = -1; document.body.appendChild(row); row.focus()
    const node = { id: 'L', name: 'doc', is_folder: false, pdf_length: 3 }
    const props = { dispatch: vi.fn(), onClose: vi.fn(), statuses: [], selectedIds: [] }
    const { rerender } = render(<ContextMenu menu={{ x: 1, y: 1, node }} {...props} />)
    expect(document.activeElement).not.toBe(row)
    rerender(<ContextMenu menu={null} {...props} />)
    expect(document.activeElement).toBe(row)
    row.remove()
  })
})

describe('AX-11 document language', () => {
  beforeEach(() => { try { localStorage.setItem('beleg.lang', 'fr') } catch { /* */ } })
  afterEach(() => { try { localStorage.removeItem('beleg.lang') } catch { /* */ } })
  it('follows the selected UI language', () => {
    render(<LanguageProvider><span /></LanguageProvider>)
    expect(document.documentElement.lang).toBe('fr')
  })
  it('maps a non-BCP-47 internal code to a private-use tag', () => {
    localStorage.setItem('beleg.lang', 'mnn')
    render(<LanguageProvider><span /></LanguageProvider>)
    expect(document.documentElement.lang).toBe('x-mnn')
  })
})
void within

describe('r6 A1 dialogs have an accessible name', () => {
  it('ExportDialog', () => {
    render(<ExportDialog hasTags={false} onChoose={() => {}} onCancel={() => {}} />)
    expect(screen.getByRole('dialog', { name: 'PDF exportieren' })).toBeInTheDocument()
  })
  it('SaveDialog', () => {
    render(<SaveDialog count={2} onChoose={() => {}} onCancel={() => {}} />)
    expect(screen.getByRole('dialog', { name: 'Komprimierungs-Alternativen speichern?' })).toBeInTheDocument()
  })
  it('DatevFileDialog', () => {
    render(<DatevFileDialog clients={[]} placements={[]} currentYear={2026} onSubmit={() => {}} onCancel={() => {}} />)
    expect(screen.getByRole('dialog', { name: 'Nach DATEV ablegen' })).toBeInTheDocument()
  })
})

describe('r6 A2 focus returns to the trigger', () => {
  const node = { id: 'L', name: 'doc', is_folder: false, pdf_length: 3, status: '' }
  it('ContextMenu: closing returns focus to the row', () => {
    const props = { dispatch: vi.fn(), onClose: vi.fn(), statuses: [], selectedIds: [] }
    const { rerender } = render(
      <div><div data-testid="row" tabIndex={-1} /><ContextMenu menu={null} {...props} /></div>)
    const row = screen.getByTestId('row')
    row.focus()
    rerender(<div><div data-testid="row" tabIndex={-1} /><ContextMenu menu={{ x: 5, y: 5, node }} {...props} /></div>)
    expect(document.activeElement).not.toBe(row)          // focus moved into the menu
    expect(document.activeElement.closest('[role="menu"]')).not.toBeNull()
    rerender(<div><div data-testid="row" tabIndex={-1} /><ContextMenu menu={null} {...props} /></div>)
    expect(document.activeElement).toBe(screen.getByTestId('row'))
  })
  it('SaveSplitButton: Escape returns focus to the caret', () => {
    render(<SaveSplitButton onSave={() => {}} onSaveAs={() => {}} />)
    const caret = screen.getByLabelText('Weitere Speicheroptionen')
    fireEvent.click(caret)
    expect(screen.getByRole('menuitem')).toHaveFocus()
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(screen.queryByRole('menu')).toBeNull()
    expect(caret).toHaveFocus()
  })
})

describe('r6 A3 global shortcuts ignore buttons / menus', () => {
  function Harness({ spies }) {
    useKeyboard({
      enabled: true, tree: { id: 'root', is_folder: true, children: [{ id: 'a', name: 'a', is_folder: false, children: [] }, { id: 'b', name: 'b', is_folder: false, children: [] }] },
      selected: { id: 'a' }, selectedIds: ['a'], grab: null, setGrab: () => {}, select: spies.select, dispatch: () => {},
      moveMany: () => {}, setCollapsedFor: () => {}, saveFile: () => {}, openFile: () => {}, exportPdf: () => {},
      newWindow: () => {}, undo: () => {}, redo: () => {}, deleteSelection: spies.del, canUndo: true, canRedo: true,
    })
    return (
      <div>
        <button data-testid="btn">undo</button>
        <div role="menu"><button role="menuitem" data-testid="mi">x</button><div role="menuitem" tabIndex={-1} data-testid="mi-div">y</div></div>
        <div role="tree"><div role="treeitem" tabIndex={-1} data-testid="row"><button data-testid="chev">▾</button></div></div>
      </div>
    )
  }
  const setup = () => { const spies = { select: vi.fn(), del: vi.fn() }; render(<Harness spies={spies} />); return spies }
  it('Delete on a toolbar button does not delete', () => {
    const s = setup(); fireEvent.keyDown(screen.getByTestId('btn'), { key: 'Delete' }); expect(s.del).not.toHaveBeenCalled()
  })
  it('ArrowDown on a menuitem does not move the tree selection', () => {
    const s = setup(); fireEvent.keyDown(screen.getByTestId('mi'), { key: 'ArrowDown' }); expect(s.select).not.toHaveBeenCalled()
  })
  // R7: a non-button menuitem is only covered by the [role=menu] guard (no defaultPrevented shortcut)
  it('ArrowDown/Delete on a non-button menuitem (not defaultPrevented) is ignored', () => {
    const s = setup(); const el = screen.getByTestId('mi-div')
    const ev = new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true, cancelable: true })
    el.dispatchEvent(ev); expect(ev.defaultPrevented).toBe(false)
    fireEvent.keyDown(el, { key: 'Delete' })
    expect(s.select).not.toHaveBeenCalled(); expect(s.del).not.toHaveBeenCalled()
  })
  it('an already-handled (defaultPrevented) key is ignored', () => {
    const s = setup(); const ev = new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true, cancelable: true })
    ev.preventDefault(); document.body.dispatchEvent(ev); expect(s.select).not.toHaveBeenCalled()
  })
  it('still works from the tree row, a tree chevron and the body', () => {
    const s = setup()
    fireEvent.keyDown(screen.getByTestId('row'), { key: 'ArrowDown' })
    fireEvent.keyDown(screen.getByTestId('chev'), { key: 'ArrowDown' })
    fireEvent.keyDown(document.body, { key: 'Delete' })
    expect(s.select).toHaveBeenCalledTimes(2)
    expect(s.del).toHaveBeenCalledTimes(1)
  })
})

describe('r6 A4 status dots: shape + contrast', () => {
  const css = readFileSync('src/App.css', 'utf8')
  const lum = (hex) => {
    const c = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
      .map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4))
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
  }
  const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05) }
  const colorOf = (sel) => {
    const esc = sel.replace(/[\\^$.*+?()[\]{}|]/g, '\\$&')
    const m = css.match(new RegExp(`${esc}\\s*\\{[^}]*?(?:background\\s*:|border-color\\s*:|border\\s*:\\s*\\d+px solid)\\s*(#[0-9a-fA-F]{3,6})\\b`))
    expect(m, `${sel} colour`).not.toBeNull()
    const h = m[1]
    return h.length === 4 ? `#${h[1]}${h[1]}${h[2]}${h[2]}${h[3]}${h[3]}` : h
  }
  it.each(['.sdot.red', '.sdot.yellow', '.sdot.green', '.sdot.black'])('%s >= 3:1 on white and on the selected row', (sel) => {
    const c = colorOf(sel)
    expect(ratio(c, '#ffffff')).toBeGreaterThanOrEqual(3)
    expect(ratio(c, '#e6f0fb')).toBeGreaterThanOrEqual(3)
  })
  it('undecided ring colour >= 3:1', () => {
    const c = colorOf('.alt-dot')
    expect(ratio(c, '#ffffff')).toBeGreaterThanOrEqual(3)
    expect(ratio(c, '#e6f0fb')).toBeGreaterThanOrEqual(3)
  })
  it('each status renders a distinct shape, labels kept', () => {
    const tree = { id: 'root', is_folder: true, children: [
      { id: 'F', name: 'F', is_folder: true, collapsed: false, children: [
        { id: 'a', name: 'a', is_folder: false, status: 'vorjahreswert', children: [] },
        { id: 'b', name: 'b', is_folder: false, status: 'zu erfassen', children: [] },
        { id: 'c', name: 'c', is_folder: false, status: 'erfasst', children: [] },
        { id: 'd', name: 'd', is_folder: false, status: '', children: [] },
      ] }] }
    const { container } = render(<Tree node={tree} selectedIds={[]} primaryId={null} grabbedId={null} forceExpand={false}
      levelsFor={() => []} pending={[]} onSelect={() => {}} onContext={() => {}} onToggleCollapse={() => {}}
      onMove={() => {}} onMoveMany={() => {}} onDropFiles={() => {}} onRename={() => {}} />)
    const dots = [...container.querySelectorAll('.sdot')]
    const byClass = new Map(dots.map((d) => [d.className.replace('sdot ', ''), d.getAttribute('data-shape')]))
    const shapes = [...byClass.values()]
    expect(byClass.size).toBe(4)                         // red, yellow, green, black (folder aggregate)
    expect(new Set(shapes).size).toBe(4)                 // every colour has its own shape
    for (const s of shapes) { expect(s).toBeTruthy(); expect(css).toContain(`[data-shape="${s}"]`) }
    dots.forEach((d) => expect(d.getAttribute('aria-label')).toBeTruthy())
  })
})

describe('r6 A5 html lang follows the UI language', () => {
  it('defaults to the UI language and follows the stored one', () => {
    localStorage.setItem('beleg.lang', 'de')
    render(<LanguageProvider><span>x</span></LanguageProvider>)
    expect(document.documentElement.lang).toBe('de')
    cleanup()
    localStorage.setItem('beleg.lang', 'fr')
    render(<LanguageProvider><span>x</span></LanguageProvider>)
    expect(document.documentElement.lang).toBe('fr')
  })
  it('maps regional / joke codes to valid BCP-47', () => {
    localStorage.setItem('beleg.lang', 'vie')
    render(<LanguageProvider><span>x</span></LanguageProvider>)
    expect(document.documentElement.lang).toBe('de-AT-x-vie')   // "vie" alone would mean Vietnamese
  })
  it('index.html is lang=de', () => {
    expect(readFileSync('index.html', 'utf8')).toMatch(/<html lang="de"/)
  })
})

describe('r6 A6 tree semantics', () => {
  const tree = { id: 'root', is_folder: true, children: [
    { id: 'F', name: 'F', is_folder: true, collapsed: false, children: [{ id: 'L1', name: 'l1', is_folder: false, children: [] }] },
    { id: 'L2', name: 'l2', is_folder: false, children: [] }] }
  const r = (primaryId) => render(<Tree node={tree} selectedIds={[]} primaryId={primaryId} grabbedId={null} forceExpand={false}
    levelsFor={() => []} pending={[]} onSelect={() => {}} onContext={() => {}} onToggleCollapse={() => {}}
    onMove={() => {}} onMoveMany={() => {}} onDropFiles={() => {}} onRename={() => {}} />)
  it('exactly one tab stop: the primary row', () => {
    r('L2')
    const stops = screen.getAllByRole('treeitem').filter((e) => e.tabIndex === 0)
    expect(stops.map((e) => e.textContent)).toEqual([expect.stringContaining('l2')])
  })
  it('falls back to the first row without a primary', () => {
    r(null)
    expect(screen.getAllByRole('treeitem').filter((e) => e.tabIndex === 0)).toHaveLength(1)
  })
  it('group / level / chevron not a tab stop', () => {
    const { container } = r('L2')
    expect(container.querySelector('ul[role="group"]')).not.toBeNull()
    expect(screen.getAllByRole('treeitem')[0]).toHaveAttribute('aria-level', '1')
    expect(screen.getByText(/l1/).closest('[role="treeitem"]')).toHaveAttribute('aria-level', '2')
    expect(container.querySelector('.tw-chevron').tabIndex).toBe(-1)
  })
})

describe('r6 A7 input labels', () => {
  it('tag input has a name', () => {
    render(<TagEditor node={{ id: 'n', tags: [] }} docTags={[]} dispatch={() => {}} />)
    expect(screen.getByLabelText('+ Tag')).toBeInTheDocument()
  })
  it('partial chip is announced', () => {
    render(<TagEditor nodes={[{ id: 'a', tags: ['x'] }, { id: 'b', tags: [] }]} docTags={[]} dispatch={() => {}} />)
    expect(screen.getByText('nur auf einigen markiert', { exact: false })).toBeInTheDocument()
  })
  it('inline rename input has a name', () => {
    const tree = { id: 'root', is_folder: true, children: [{ id: 'L', name: 'doc', is_folder: false, children: [] }] }
    vi.useFakeTimers()
    render(<Tree node={tree} selectedIds={['L']} primaryId="L" grabbedId={null} forceExpand={false}
      levelsFor={() => []} pending={[]} onSelect={() => {}} onContext={() => {}} onToggleCollapse={() => {}}
      onMove={() => {}} onMoveMany={() => {}} onDropFiles={() => {}} onRename={() => {}} />)
    fireEvent.click(screen.getByRole('treeitem'))
    act(() => { vi.advanceTimersByTime(400) })
    vi.useRealTimers()
    expect(screen.getByLabelText('Umbenennen')).toBeInTheDocument()
  })
})

describe('r6 A8 status bar is a live region', () => {
  beforeEach(() => { window.pywebview = { api: { render_stats: () => ({ ok: false }) } } })
  afterEach(() => { delete window.pywebview })
  it('activity text sits in role=status', () => {
    render(<StatusBar docPages={0} />)
    expect(screen.getByRole('status')).toHaveTextContent('Bereit')
  })
})
