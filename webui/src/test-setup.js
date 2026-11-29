import '@testing-library/jest-dom/vitest'
import { afterEach } from 'vitest'
import { cleanup, configure } from '@testing-library/react'

// Slow CI runners (GitHub ubuntu, all test files in parallel) exceeded the 1000 ms default of
// findBy*/waitFor (seen: App.import.test.jsx "drops two fake files", green locally and on the
// previous CI run of the same code). Raise the DEFAULT only; tests that need a shorter bound pass it explicitly.
configure({ asyncUtilTimeout: 5000 })

// unmount React trees between tests so the DOM doesn't accumulate
afterEach(() => cleanup())
