// Branch rule (CLAUDE.md, "Branch rule"): only the branch "test" of this repository may be merged into
// "master". Run by the CI job "zweigregel" on pull requests; any other head into master turns it red.
import { pathToFileURL } from 'node:url'

export const ERLAUBTE_QUELLEN = { master: ['test'] }

export function zweigregel({ ziel, quelle, repo, quellRepo }) {
  const erlaubt = Object.hasOwn(ERLAUBTE_QUELLEN, ziel) ? ERLAUBTE_QUELLEN[ziel] : null
  if (!erlaubt) return { ok: true, meldung: `Ziel „${ziel}“: keine Einschränkung.` }
  if (quellRepo !== repo || !erlaubt.includes(quelle)) {
    return {
      ok: false,
      meldung: `Nach „${ziel}“ darf nur „${erlaubt.join('“, „')}“ aus diesem Repo, nicht „${quelle}“ (${quellRepo}). Den Pull Request auf „test“ richten.`,
    }
  }
  return { ok: true, meldung: `„${quelle}“ darf nach „${ziel}“.` }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const e = process.env
  const r = zweigregel({ ziel: e.PR_ZIEL, quelle: e.PR_QUELLE, repo: e.REPO, quellRepo: e.PR_QUELL_REPO })
  console.log(r.meldung)
  process.exit(r.ok ? 0 : 1)
}
