import { describe, expect, it } from 'vitest'
import {
  groupLineupRoles,
  lineupChanges,
  lineupSources,
  lineupTrouble,
  roleLabel,
  seatDiversityNotice,
  sourceFor,
  sourcesOf,
  type LineupRole,
  type Source,
} from './adapters'

function role(name: string, route: string, thinking = false): LineupRole {
  return {
    role: name,
    modelKey: name,
    route,
    node: route.split('/')[0] ?? 'local',
    family: 'qwen',
    contextWindow: 131072,
    thinking,
    locality: 'lan',
  }
}

describe('lineup role grouping and diversity', () => {
  it('groups lineup roles into Panel seats, Writers and Reading', () => {
    const groups = groupLineupRoles([
      role('dev', 'edge/qwen3.8'),
      role('panel.technical', 'gpu/qwopus'),
      role('panel.skeptic', 'edge/qwen3.8'),
      role('synthesizer', 'gpu/qwopus', true),
      role('report_writer', 'gpu/qwopus', true),
      role('vision', 'gpu/qwopus'),
      role('analysis', 'gpu/qwopus'),
    ])
    expect(groups.map((g) => [g.id, g.label, g.roles.map((r) => r.role)])).toEqual([
      ['seats', 'Panel seats', ['panel.technical', 'panel.skeptic']],
      ['writers', 'Writers', ['synthesizer', 'report_writer']],
      ['reading', 'Reading', ['dev', 'vision', 'analysis']],
    ])
    expect(roleLabel('panel.technical')).toBe('Technical')
    expect(roleLabel('report_writer')).toBe('Report writer')
  })

  it('reports when panel seats share models and stays quiet when all differ', () => {
    expect(
      seatDiversityNotice([role('panel.technical', 'gpu/qwopus'), role('panel.skeptic', 'edge/qwen3.8')]),
    ).toBeNull()

    expect(
      seatDiversityNotice([role('panel.technical', 'gpu/qwopus'), role('panel.clarity', 'gpu/qwopus')]),
    ).toBe('All 2 panel seats share qwopus. Seat diversity comes from scoped mandates rather than separate models.')

    expect(
      seatDiversityNotice([
        role('panel.technical', 'gpu/qwopus'),
        role('panel.clarity', 'gpu/qwopus'),
        role('panel.skeptic', 'edge/qwen3.8'),
      ]),
    ).toBe('2 seats share qwopus (2 distinct models across 3 panel seats).')
  })
})

const source = (id: string, part: Partial<Source> = {}): Source => ({ id, name: id, kind: 'server', where: 'network', state: 'ready', detail: null, models: 1, signIn: null, ...part })
const agent = (id: string, part: Partial<Source> = {}) => source(id, { kind: 'agent', where: 'cloud', signIn: `${id} login`, ...part })

describe('where a seat gets its model', () => {
  it('reads a route by its prefix, and a bare one as the environment server', () => {
    const all = [source('desk'), agent('claude'), source('environment')]
    expect(sourceFor('claude/sonnet', all)?.id).toBe('claude')
    expect(sourceFor('gpu/qwen', all)?.id).toBe('environment')
    expect(sourceFor('gpu/qwen', all.slice(0, 2))).toBeNull()
  })

  it('groups the lineup by source, this machine first', () => {
    const seats = [role('panel.a', 'claude/sonnet'), role('panel.b', 'desk/qwen'), role('reader', 'desk/qwen')]
    const groups = lineupSources({ name: 'mix', roles: seats }, [agent('claude'), source('desk', { where: 'machine' })])
    expect(groups.map((g) => [g.source?.id, g.where, g.models.map((m) => m.roles.length)])).toEqual([['desk', 'machine', [2]], ['claude', 'cloud', [1]]])
  })

  it('names the one thing most seats wait on, and says nothing when every seat can run', () => {
    const lineup = { name: 'mix', roles: [role('panel.a', 'codex/gpt'), role('panel.b', 'codex/gpt'), role('reader', 'desk/qwen')] }
    const desk = source('desk', { state: 'failed', detail: 'refused' })
    expect(lineupTrouble(lineup, [agent('codex', { name: 'Codex', state: 'signed_out' }), desk], null)).toMatchObject({
      title: 'Sign in to Codex', seats: 2, to: '/settings/connections',
      why: '2 seats run on Codex, and it is not signed in. Run codex login in a terminal, then check again.',
    })
    expect(lineupTrouble(lineup, [agent('codex'), desk], null)?.title).toBe('Start desk')
    expect(lineupTrouble(lineup, [agent('codex')], null)?.title).toBe('Choose another model')
    expect(lineupTrouble(lineup, [agent('codex'), source('desk', { state: 'unchecked' })], null)).toBeNull()
    const health = { state: 'degraded' as const, detail: null, errors: ["reader: desk does not serve 'desk/qwen'"] }
    expect(lineupTrouble(lineup, [agent('codex'), source('desk')], health)?.why).toBe("reader: desk does not serve 'desk/qwen'.")
  })

  it('says where each source runs in the page\'s words', () => {
    const view = { id: 'x', name: 'X', state: 'ready' as const, editable: true, has_key: false, api_key_env: '', enabled: true, url: '', models: 0 }
    const servers = (['local', 'lan', 'cloud'] as const).map((locality) => ({ ...view, locality }))
    expect(sourcesOf({ servers, agents: [] }).map((s) => s.where)).toEqual(['machine', 'network', 'cloud'])
  })
})

describe('switching lineups', () => {
  const seat = (role: string, route: string, thinking = false) => ({ role, route, thinking })
  it('lists only the seats whose model, route or thinking changes, panel seats first', () => {
    const mix = [seat('judge', 'claude/sonnet'), seat('panel.skeptic', 'codex/terra', true), seat('reader', 'gpu/qwopus'), seat('dev', 'edge/qwen')]
    const dev = [seat('judge', 'gpu/qwopus', true), seat('panel.skeptic', 'edge/qwen'), seat('reader', 'gpu/qwopus'), seat('dev', 'edge/qwen', true), seat('vision', 'gpu/qwopus')]
    expect(lineupChanges(mix, dev)).toEqual([
      { role: 'panel.skeptic', from: 'codex/terra', to: 'edge/qwen', thinking: false },
      { role: 'judge', from: 'claude/sonnet', to: 'gpu/qwopus', thinking: false },
      { role: 'dev', from: 'edge/qwen', to: 'edge/qwen', thinking: true },
      { role: 'vision', from: null, to: 'gpu/qwopus', thinking: false },
    ])
    expect(lineupChanges(mix, mix)).toEqual([])
  })
})
