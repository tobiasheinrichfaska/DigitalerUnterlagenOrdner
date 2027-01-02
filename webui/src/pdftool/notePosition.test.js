import { describe, it, expect } from 'vitest'
import { correctNotePosition } from './notePosition'

// a note of 100 x 60 points, letters of 10: PDF.js sets its first line 10 below the upper edge
const note = (more) => ({
  subtype: 'FreeText', rect: [200, 300, 300, 360], rotation: 0, hasAppearance: true,
  defaultAppearanceData: { fontSize: 10 }, textContent: ['a', 'b', 'c'], textPosition: [0, 23], ...more,
})
const place = (more, bottom) => correctNotePosition(note(more), bottom).textPosition

describe('correctNotePosition (audit round 97)', () => {
  it('names the first line, not the last one', () => {
    expect(place()).toEqual([0, 50])
    expect(place({ textContent: ['a', '', 'c'] })).toEqual([0, 50])
  })
  it('empty lines at the end have no place and do not count', () => {
    expect(place({ textContent: ['a', 'b', ''], textPosition: [0, 36.5] })).toEqual([0, 50])
  })
  it('one line stays', () => {
    expect(place({ textContent: ['a'], textPosition: [0, 41] })).toEqual([0, 41])
  })
  it('closer lines of another program do not lift the text out of its note', () => {
    expect(place({ textPosition: [0, 30] })).toEqual([0, 50])
    expect(place({ textPosition: [0, 55] })).toEqual([0, 55])
  })
  it('without an appearance the place is that of the first line already', () => {
    expect(place({ hasAppearance: false, textPosition: [0, 40] })).toEqual([0, 40])
  })
  it('on a sheet turned by 270° the lines run to the left and the cut edge counts the other way', () => {
    const turned = { rotation: 270, rect: [200, 300, 260, 400] }
    expect(place({ ...turned, textPosition: [23, 100] }, 60)).toEqual([50, 220])
    expect(place({ ...turned, textPosition: [23, 90] })).toEqual([50, 110])
  })
  it.each([90, 180])('turned by %i° the smallest place is that of the first line', (rotation) => {
    expect(place({ rotation }, 60)).toEqual([0, 23])
  })
  it('leaves everything else alone', () => {
    for (const data of [{ subtype: 'Link' }, { subtype: 'FreeText' }, note({ textContent: [] })]) {
      expect(correctNotePosition(structuredClone(data), 60)).toEqual(data)
    }
  })
})
