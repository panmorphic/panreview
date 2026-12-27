import { describe, expect, it } from 'vitest'
import type { AppRegistry } from '../shell/registry'
import type { Source } from '../settings/adapters'
import { deriveSetupSteps, discoverAppRoutes, setupNeedsChecklist, sourceTally } from './setup'
import { guideFor } from './guide'

const fakeApps: AppRegistry = [
  {
    name: 'alpha',
    navLabel: 'Alpha',
    icon: 'document',
    routes: [
      { path: '/alpha', component: { template: '<div />' } },
      { path: '/alpha/new', component: { template: '<div />' } },
      { path: '/alpha/programs', component: { template: '<div />' } },
      { path: '/alpha/programs/import', component: { template: '<div />' } },
    ],
  },
]

const desk: Source = { id: 'gpu', name: 'Desk', kind: 'server', where: 'network', state: 'ready', detail: null, models: 2, signIn: null }
const codex: Source = { id: 'codex', name: 'Codex', kind: 'agent', where: 'cloud', state: 'signed_out', detail: null, models: 0, signIn: 'codex login' }
const seat = (role: string, route: string) => ({ role, modelKey: role, route, node: '', family: 'f', contextWindow: 131072, thinking: false, locality: 'lan' })
const base = { health: null, lineup: null, connections: [], sourceCount: 0, runCount: 0, completedSteps: new Set<never>(), apps: fakeApps }

describe('first-run setup state', () => {
  it('discovers program and document links from the app registry generically', () => {
    expect(discoverAppRoutes(fakeApps)).toEqual({
      programsTo: '/alpha/programs',
      programImportTo: '/alpha/programs/import',
      documentsTo: '/alpha/new',
    })
    expect(discoverAppRoutes([])).toEqual({
      programsTo: null,
      programImportTo: null,
      documentsTo: '/sources',
    })
  })

  it('derives step completion from live readiness, sources and runs', () => {
    const lineup = { name: 'default', roles: [seat('panel.technical', 'gpu/qwen'), seat('synthesizer', 'gpu/qwen')] }
    const steps = deriveSetupSteps({ ...base, lineup, connections: [desk], sourceCount: 3, runCount: 1 })
    expect(steps.map((s) => s.state)).toEqual(['done', 'done', 'done', 'done'])
    expect(setupNeedsChecklist(steps)).toBe(false)
  })

  it('starts a fresh install at connecting a model, then at choosing one', () => {
    const fresh = deriveSetupSteps(base)
    expect([fresh[0]!.state, fresh[0]!.actionTo]).toEqual(['pending', '/settings/connections'])
    const connected = deriveSetupSteps({ ...base, connections: [desk] })
    expect(connected.slice(0, 2).map((s) => [s.state, s.actionLabel])).toEqual([['done', 'See the connections'], ['pending', 'Choose a model']])
    expect(deriveSetupSteps({ ...base, connections: [{ ...desk, state: 'failed' }] })[0]!.summary).toBe('Desk does not answer.')
  })

  it('holds the seats step, and names the fix, while a seat waits on a sign-in', () => {
    const lineup = { name: 'mix', roles: [seat('panel.a', 'gpu/qwen'), seat('panel.skeptic', 'codex/gpt')] }
    const [models, seats] = deriveSetupSteps({ ...base, lineup, connections: [desk, codex] })
    expect([models!.state, seats!.state, seats!.actionTo]).toEqual(['done', 'attention', '/settings/connections'])
    expect(guideFor(seats!).instruction).toBe('Sign in to Codex')
  })

  it('counts only parsed documents, and says how many could not be read', () => {
    const some = deriveSetupSteps({ ...base, ...sourceTally([{ status: 'ready' }, { status: 'failed' }, { status: 'parsing' }]) })[3]!
    expect([some.state, some.summary]).toEqual(['done', '1 document parsed into citable spans; 1 could not be read'])
    const none = deriveSetupSteps({ ...base, ...sourceTally([{ status: 'failed' }, { status: 'failed' }]) })[3]!
    expect(none.state).toBe('pending')
    expect(none.summary).toMatch(/^2 documents could not be read\. Upload/)
  })
})
