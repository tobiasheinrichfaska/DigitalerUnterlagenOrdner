// Component tests for the per-node tag editor: add (Enter/comma/blur/quick-fav),
// remove (× and Backspace-on-empty), de-duplication, and the localStorage-backed
// favourites set. Every mutation names the ONE tag it adds or removes (TagMany). German source strings (no provider).
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, cleanup, within } from '@testing-library/react'
import { TagEditor } from './TagEditor'

const FAV_KEY = 'beleg.tagFavourites'

beforeEach(() => localStorage.clear())
afterEach(cleanup)

const renderEditor = ({ tags = [], docTags = [] } = {}) => {
  const dispatch = vi.fn()
  const node = { id: 'N1', tags }
  render(<TagEditor node={node} docTags={docTags} dispatch={dispatch} />)
  return { dispatch }
}

const sent = (dispatch) => dispatch.mock.calls.map(([{ type, node_ids, tag, add }]) => `${type} ${node_ids} ${add ? '+' : '-'}${tag}`)

describe('TagEditor — rapid adds (AP-3)', () => {
  it('two quick adds before the node prop refreshes accumulate', () => {
    const { dispatch } = renderEditor({ tags: [] })
    const input = screen.getByPlaceholderText('+ Tag')
    fireEvent.change(input, { target: { value: 'a' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    fireEvent.change(input, { target: { value: 'b' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    expect(sent(dispatch)).toEqual(['TagMany N1 +a', 'TagMany N1 +b'])
  })
})

describe('TagEditor — several tags while the program is slow (audit round 75)', () => {
  it('the first answer does not make the later ones forgotten', async () => {
    const answers = []
    const dispatch = vi.fn(() => new Promise((done) => { answers.push(done) }))
    const editor = (tags) => <TagEditor node={{ id: 'N1', tags }} dispatch={dispatch} />
    const { rerender } = render(editor([]))
    const input = screen.getByPlaceholderText('+ Tag')
    const type = (value) => { fireEvent.change(input, { target: { value } }); fireEvent.keyDown(input, { key: 'Enter' }) }
    type('a'); type('b')
    rerender(editor(['a'])); answers[0](); await Promise.resolve()
    type('c'); type('b')
    fireEvent.keyDown(input, { key: 'Backspace' })
    fireEvent.keyDown(input, { key: 'Backspace' })
    expect(sent(dispatch)).toEqual(['+a', '+b', '+c', '-c', '-b'].map((edit) => `TagMany N1 ${edit}`))
  })

  it('an edit on its way counts only for its own entry, and a failed one not at all (audit round 76)', async () => {
    const answers = []
    const dispatch = vi.fn(() => new Promise((_, fail) => { answers.push(fail) }))
    const editor = (id) => <TagEditor node={{ id, tags: [] }} dispatch={dispatch} />
    const { rerender } = render(editor('N1'))
    const type = (value) => {
      const input = screen.getByPlaceholderText('+ Tag')
      fireEvent.change(input, { target: { value } }); fireEvent.keyDown(input, { key: 'Enter' })
    }
    type('a')
    rerender(editor('N2')); type('a')
    rerender(editor('N1')); answers[0](new Error('weg')); await Promise.resolve(); await Promise.resolve()
    type('a')
    expect(sent(dispatch)).toEqual(['TagMany N1 +a', 'TagMany N2 +a', 'TagMany N1 +a'])
  })
})

describe('TagEditor — adding', () => {
  it('Enter adds the typed tag', () => {
    const { dispatch } = renderEditor({ tags: ['a'] })
    const input = screen.getByPlaceholderText('+ Tag')
    fireEvent.change(input, { target: { value: 'steuer' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    expect(sent(dispatch)).toEqual(['TagMany N1 +steuer'])
  })

  it('comma also commits the tag', () => {
    const { dispatch } = renderEditor()
    const input = screen.getByPlaceholderText('+ Tag')
    fireEvent.change(input, { target: { value: 'beleg' } })
    fireEvent.keyDown(input, { key: ',' })
    expect(sent(dispatch)).toEqual(['TagMany N1 +beleg'])
  })

  it('blur with pending text commits it', () => {
    const { dispatch } = renderEditor()
    const input = screen.getByPlaceholderText('+ Tag')
    fireEvent.change(input, { target: { value: 'rest' } })
    fireEvent.blur(input)
    expect(sent(dispatch)).toEqual(['TagMany N1 +rest'])
  })

  it('does not add a duplicate tag', () => {
    const { dispatch } = renderEditor({ tags: ['x'] })
    const input = screen.getByPlaceholderText('+ Tag')
    fireEvent.change(input, { target: { value: 'x' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    expect(dispatch).not.toHaveBeenCalled()
  })

  it('trims surrounding whitespace before adding', () => {
    const { dispatch } = renderEditor()
    const input = screen.getByPlaceholderText('+ Tag')
    fireEvent.change(input, { target: { value: '  spaced  ' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    expect(sent(dispatch)).toEqual(['TagMany N1 +spaced'])
  })
})

describe('TagEditor — removing', () => {
  it('the × button removes that tag', () => {
    const { dispatch } = renderEditor({ tags: ['a', 'b'] })
    // the remove button title is "Tag entfernen"; first one removes 'a'
    fireEvent.click(screen.getAllByTitle('Tag entfernen')[0])
    expect(sent(dispatch)).toEqual(['TagMany N1 -a'])
  })

  it('Backspace on an empty input removes the last tag', () => {
    const { dispatch } = renderEditor({ tags: ['a', 'b'] })
    const input = screen.getByPlaceholderText('+ Tag')
    fireEvent.keyDown(input, { key: 'Backspace' })
    expect(sent(dispatch)).toEqual(['TagMany N1 -b'])
  })
})

describe('TagEditor — favourites (localStorage)', () => {
  it('Backspace in typed text leaves the tags alone (audit round 94)', () => {
    const { dispatch } = renderEditor({ tags: ['a'] })
    const input = screen.getByPlaceholderText('+ Tag')
    fireEvent.change(input, { target: { value: 'Spen' } })
    fireEvent.keyDown(input, { key: 'Backspace' })
    expect(dispatch).not.toHaveBeenCalled()
  })

  it('a HELD Backspace that emptied the input leaves the tags alone (audit round 35)', () => {
    const { dispatch } = renderEditor({ tags: ['a', 'b'] })
    const input = screen.getByPlaceholderText('+ Tag')
    fireEvent.keyDown(input, { key: 'Backspace', repeat: true })
    expect(dispatch).not.toHaveBeenCalled()
  })
})

describe('TagEditor — favourites (localStorage)', () => {
  it('quick-fav chips appear for favourites not already on the node and add on click', () => {
    localStorage.setItem(FAV_KEY, JSON.stringify(['wichtig']))
    const { dispatch } = renderEditor({ tags: [] })
    const chip = screen.getByText('+ wichtig')
    fireEvent.click(chip)
    expect(sent(dispatch)).toEqual(['TagMany N1 +wichtig'])
  })

  it('eight favourites have a button, all are suggested', () => {
    const favs = Array.from({ length: 10 }, (_, i) => `F${i}`)
    localStorage.setItem(FAV_KEY, JSON.stringify(favs))
    renderEditor({ tags: [] })
    expect(screen.getAllByTitle('Favorit hinzufügen').map((b) => b.textContent)).toEqual(favs.slice(0, 8).map((f) => `+ ${f}`))
    expect([...document.querySelectorAll('#te-suggest option')].map((o) => o.value)).toEqual(expect.arrayContaining(favs))
  })

  it('starring a tag persists it to localStorage favourites', () => {
    renderEditor({ tags: ['neu'] })
    fireEvent.click(screen.getByTitle('Zu Favoriten'))
    expect(JSON.parse(localStorage.getItem(FAV_KEY))).toContain('neu')
  })

  it('document tags are offered as autocomplete suggestions', () => {
    const { container } = (() => {
      const dispatch = vi.fn()
      const r = render(<TagEditor node={{ id: 'N1', tags: ['a'] }} docTags={['a', 'b', 'c']} dispatch={dispatch} />)
      return r
    })()
    const opts = [...container.querySelectorAll('#te-suggest option')].map((o) => o.value)
    // 'a' is already on the node, so it is filtered out of the suggestions
    expect(opts).toEqual(['b', 'c'])
  })
})

it('favourites chosen in another window meanwhile stay (audit round 82)', () => {
  renderEditor({ tags: ['neu'] })
  localStorage.setItem(FAV_KEY, JSON.stringify(['Miete', 'Strom']))
  fireEvent.click(screen.getByTitle('Zu Favoriten'))
  expect(JSON.parse(localStorage.getItem(FAV_KEY))).toEqual(['Miete', 'Strom', 'neu'])
  localStorage.setItem(FAV_KEY, JSON.stringify(['Porto', 'neu']))
  fireEvent.click(screen.getByTitle('Aus Favoriten entfernen'))
  expect(JSON.parse(localStorage.getItem(FAV_KEY))).toEqual(['Porto'])
})

describe('TagEditor — multi select (#7: TagMany)', () => {
  // A(Steuer, 2024) + B(Steuer) → Steuer on all; 2024 only on A (partial)
  const nodes = [{ id: 'A', tags: ['Steuer', '2024'] }, { id: 'B', tags: ['Steuer'] }]
  const setupMulti = () => {
    const dispatch = vi.fn()
    const utils = render(<TagEditor node={nodes[0]} nodes={nodes} docTags={[]} dispatch={dispatch} />)
    return { ...utils, dispatch }
  }

  it('shows a "N markiert" badge with the selection count', () => {
    setupMulti()
    expect(screen.getByText('2 markiert')).toBeInTheDocument()
  })

  it('renders the tag UNION; a tag not on every node is partial', () => {
    const { container } = setupMulti()
    const partial = container.querySelectorAll('.te-chip-partial')
    expect(partial.length).toBe(1)
    expect(partial[0].textContent).toContain('2024')
    const solid = [...container.querySelectorAll('.te-chip')].filter((c) => !c.classList.contains('te-chip-partial'))
    expect(solid.length).toBe(1)
    expect(solid[0].textContent).toContain('Steuer')
  })

  it('offers a tag only some of them carry, not one all of them carry', () => {
    const { container } = render(<TagEditor node={nodes[0]} nodes={nodes} docTags={['Steuer', '2024']} dispatch={vi.fn()} />)
    expect([...container.querySelectorAll('#te-suggest option')].map((o) => o.value)).toEqual(['2024'])
  })

  it('adding a tag dispatches TagMany add over ALL selected ids', () => {
    const { dispatch } = setupMulti()
    const input = screen.getByPlaceholderText('+ Tag')
    fireEvent.change(input, { target: { value: 'Wichtig' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    expect(dispatch).toHaveBeenCalledWith({ type: 'TagMany', node_ids: ['A', 'B'], tag: 'Wichtig', add: true })
  })

  it('removing a full chip dispatches TagMany remove over ALL selected ids', () => {
    const { container, dispatch } = setupMulti()
    const solid = [...container.querySelectorAll('.te-chip')].find((c) => !c.classList.contains('te-chip-partial'))
    fireEvent.click(within(solid).getByTitle('Tag entfernen'))
    expect(dispatch).toHaveBeenCalledWith({ type: 'TagMany', node_ids: ['A', 'B'], tag: 'Steuer', add: false })
  })

  it('Backspace does NOT remove a tag in multi mode (avoids a surprise bulk delete)', () => {
    const { dispatch } = setupMulti()
    const input = screen.getByPlaceholderText('+ Tag')
    fireEvent.keyDown(input, { key: 'Backspace' })
    expect(dispatch).not.toHaveBeenCalled()
  })
})

describe('TagEditor — a button pressed while a tag is typed (audit 43)', () => {
  // the browser blurs the field on mouse down; adding the tag there would move the button away
  it('keeps the field focused, so the click still hits its button', () => {
    renderEditor({ tags: ['alt'] })
    const input = screen.getByPlaceholderText('+ Tag')
    fireEvent.change(input, { target: { value: 'neu' } })
    expect(fireEvent.mouseDown(screen.getByRole('button', { name: 'Tag entfernen: alt' }))).toBe(false)
    expect(fireEvent.mouseDown(input)).toBe(true)
  })

  it('a favourite does not swallow the typed text', () => {
    localStorage.setItem(FAV_KEY, JSON.stringify(['fav']))
    const { dispatch } = renderEditor()
    const input = screen.getByPlaceholderText('+ Tag')
    fireEvent.change(input, { target: { value: 'neu' } })
    fireEvent.click(screen.getByRole('button', { name: '+ fav' }))
    expect(input).toHaveValue('neu')
    fireEvent.blur(input)
    expect(sent(dispatch)).toEqual(['TagMany N1 +fav', 'TagMany N1 +neu'])
  })
})

describe('TagEditor — Backspace before the answer (audit 63)', () => {
  it('takes the tag typed last, not the one before it', () => {
    const { dispatch } = renderEditor({ tags: ['Bank'] })
    const input = screen.getByPlaceholderText('+ Tag')
    fireEvent.change(input, { target: { value: 'Zinz' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    fireEvent.keyDown(input, { key: 'Backspace' })
    expect(sent(dispatch)).toEqual(['TagMany N1 +Zinz', 'TagMany N1 -Zinz'])
  })
})
