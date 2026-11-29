// Audit r6 a11y regression tests (A1-A8). Rendered without a LanguageProvider
// (German source strings) unless a test wraps one. No vi.mock (vmThreads).
import { describe, it, expect, vi, afterEach, beforeEach } from 'vitest'
import { render, screen, fireEvent, cleanup, act } from '@testing-library/react'
import { readFileSync } from 'node:fs'
import { ExportDialog } from './ExportDialog'
import { SaveDialog } from './SaveDialog'
import { DatevFileDialog } from './DatevFileDialog'
import { ContextMenu } from './ContextMenu'
import { SaveSplitButton } from './SaveSplitButton'
import { Tree } from './Tree'
import { StatusBar } from './StatusBar'
import { TagEditor } from './TagEditor'
import { LanguageProvider } from './i18n/LanguageProvider'
import { useKeyboard } from './hooks/useKeyboard'

afterEach(() => { cleanup(); document.documentElement.removeAttribute('lang'); try { localStorage.clear() } catch { /* ignore */ } })

describe('A1 dialogs have an accessible name', () => {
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

describe('A2 focus returns to the trigger', () => {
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

describe('A3 global shortcuts ignore buttons / menus', () => {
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

describe('A4 status dots: shape + contrast', () => {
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

describe('A5 html lang follows the UI language', () => {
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

describe('A6 tree semantics', () => {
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

describe('A7 input labels', () => {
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

describe('A8 status bar is a live region', () => {
  beforeEach(() => { window.pywebview = { api: { render_stats: () => ({ ok: false }) } } })
  afterEach(() => { delete window.pywebview })
  it('activity text sits in role=status', () => {
    render(<StatusBar docPages={0} />)
    expect(screen.getByRole('status')).toHaveTextContent('Bereit')
  })
})
