import { describe, expect, it } from 'vitest'
import type { LineupRole } from './adapters'
import { changedRoles, choiceOptions, draftOf, type ModelChoice } from './lineupEdit'

const role = (r: string, route: string, thinking = false): LineupRole => ({
  role: r, modelKey: r, route, node: route.split('/')[0]!, family: '', contextWindow: null, thinking, locality: 'lan',
})
const choice = (route: string, locality: ModelChoice['locality'], cw: number | null = null): ModelChoice => ({
  route, name: route, source: route.split('/')[0]!, kind: locality === 'cloud' ? 'agent' : 'server', locality, family: '', context_window: cw, thinking: false,
})

describe('lineup seat editor', () => {
  it('lists models on your own machines first, and keeps a held route nobody offers', () => {
    const opts = choiceOptions([choice('claude/sonnet', 'cloud'), choice('edge/q', 'lan'), choice('desk/g', 'local', 131072)], ['laptop/old'])
    expect(opts.map((o) => o.label)).toEqual(['desk/g · 128K', 'edge/q', 'claude/sonnet · cloud', 'laptop/old (not offered now)'])
  })

  it('sends only the roles whose model or thinking changed', () => {
    const roles = [role('panel.technical', 'gpu/q'), role('synthesizer', 'gpu/q', true)]
    const draft = draftOf(roles)
    expect(changedRoles(roles, draft)).toEqual({})
    draft[0]!.route = 'gpu/g'
    draft[1]!.thinking = false
    expect(changedRoles(roles, draft)).toEqual({
      'panel.technical': { route: 'gpu/g', thinking: false },
      synthesizer: { route: 'gpu/q', thinking: false },
    })
  })
})
