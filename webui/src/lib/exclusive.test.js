import { describe, it, expect } from 'vitest'
import { exclusive } from './exclusive'

describe('exclusive (audit r7 D2 — re-entrancy guard)', () => {
  it('ignores calls while the first is still pending, then allows again', async () => {
    let n = 0
    let release
    const fn = exclusive(() => { n += 1; return new Promise((r) => { release = r }) })
    const p1 = fn()
    const p2 = fn()
    expect(n).toBe(1)
    expect(await p2).toBeUndefined()
    release('ok')
    expect(await p1).toBe('ok')
    fn()
    expect(n).toBe(2)
  })
  it('releases the guard when the function throws', async () => {
    let n = 0
    const fn = exclusive(async () => { n += 1; throw new Error('x') })
    await expect(fn()).rejects.toThrow('x')
    await expect(fn()).rejects.toThrow('x')
    expect(n).toBe(2)
  })
})

describe('exclusive — synchronous throw (R7N-4)', () => {
  it('releases the guard when fn throws synchronously (not just rejects)', async () => {
    let n = 0
    const fn = exclusive(() => { n += 1; if (n === 1) throw new Error('sync'); return 'ok' })
    expect(() => fn()).toThrow('sync')
    expect(await fn()).toBe('ok')  // not stuck in "running"
    expect(n).toBe(2)
  })
})
