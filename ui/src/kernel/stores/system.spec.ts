import { createPinia } from 'pinia'
import { describe, expect, it, vi } from 'vitest'
import { createApp, defineComponent } from 'vue'
import { createApiClient, type ApiClient } from '../api/client'
import { modelWhere } from '../run/places'
import { kernelServicesKey } from '../services'
import { useSystemStore } from './system'

const server = { id: 'desk', name: 'Desk', url: 'http://127.0.0.1:1234/v1', locality: 'local', editable: true, enabled: true, has_key: false, api_key_env: '', state: 'ready', models: 2 }
const agent = { id: 'claude', name: 'Claude Code', locality: 'cloud', installed: true, state: 'unchecked', sign_in: 'claude auth login', models: 0, editable: false }
const role = (role: string, route: string) => ({ role, route, model_key: role, thinking: false, family: '', node: '', locality: 'local' })
const readiness = {
  health: { status: 'ok', version: '0.4.0', gateway: { state: 'ok' } },
  lineups: { items: [{ name: 'default', active: true, valid: true, roles: [role('reader', 'desk/q'), role('panel.a', 'claude/sonnet')] }] },
  connections: { servers: [server], agents: [agent] },
}

function open(api: ApiClient) {
  const app = createApp(defineComponent({ render: () => null }))
  app.provide(kernelServicesKey, { api, apps: [] })
  app.use(createPinia())
  return app.runWithContext(() => useSystemStore())
}

describe('useSystemStore', () => {
  it('reads health, the lineup and the sources once, however many pages ask', async () => {
    const fetch = vi.fn(async () => new Response(JSON.stringify(readiness), { headers: { 'content-type': 'application/json' } }))
    const system = open(createApiClient({ fetch }))
    await Promise.all([system.ensure(), system.load(), system.ensure()])
    await system.ensure()
    expect(fetch).toHaveBeenCalledTimes(1)
    expect([system.lineup?.name, system.health?.models.state, system.trouble]).toEqual(['default', 'ok', null])
    expect(system.ready.map((s) => s.id)).toEqual(['desk'])
    expect([modelWhere('desk/q'), modelWhere('claude/sonnet'), modelWhere('gone/q'), modelWhere(null)]).toEqual(['local', 'cloud', null, null])
  })

  it('starts the agents only when a check asks for them', async () => {
    const get = vi.fn(async () => readiness)
    const post = vi.fn(async (_path: string, _opts: unknown) => readiness.connections)
    const system = open({ get, post } as unknown as ApiClient)
    await system.load()
    expect(post).not.toHaveBeenCalled()
    await system.check()
    await system.check(true)
    expect(post.mock.calls.map(([, opts]) => opts)).toEqual([{ query: { agents: false } }, { query: { agents: true } }])
  })
})
