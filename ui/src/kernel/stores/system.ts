// What the shell knows about the machines: health, the lineup in use and the model
// sources, from one read of /readiness. The server repeats what each source said last;
// check() asks them again.
import { defineStore } from 'pinia'
import { computed, ref, shallowRef } from 'vue'
import type { components } from '../api/schema'
import { ApiError } from '../api/problem'
import { places } from '../run/places'
import { useKernelServices } from '../services'
import { lineupTrouble, readySources, sourcesOf, toHealth, toLineup, type Connections, type Lineup, type SystemHealth } from '../settings/adapters'
import type { LoadStatus } from './apps'

export type LineupSummary = components['schemas']['LineupSummary']
export type ServerSave = components['schemas']['ServerSave']
export type LocalServer = components['schemas']['LocalServer']
export type ModelTestResult = components['schemas']['ModelTestResult']

const PLACE = { machine: 'local', network: 'network', cloud: 'cloud' } as const

export const useSystemStore = defineStore('system', () => {
  const { api } = useKernelServices()

  const health = shallowRef<SystemHealth | null>(null)
  const lineups = shallowRef<LineupSummary[]>([])
  const connections = shallowRef<Connections | null>(null)
  const status = ref<LoadStatus>('idle')
  const error = shallowRef<ApiError | null>(null)
  const checking = ref(false)
  const checkedAt = ref<string | null>(null)
  let reading: Promise<void> | null = null

  const lineup = computed<Lineup | null>(() => toLineup(lineups.value.find((l) => l.active && l.valid)))
  const sources = computed(() => sourcesOf(connections.value))
  const ready = computed(() => readySources(sources.value))
  const trouble = computed(() => lineupTrouble(lineup.value, sources.value, health.value?.models))

  function show(found: Connections): void {
    connections.value = found
    places.value = Object.fromEntries(sources.value.map((s) => [s.id, PLACE[s.where]]))
  }

  function load(): Promise<void> {
    if (reading) return reading
    if (status.value !== 'ready') status.value = 'loading'
    reading = (async () => {
      try {
        const found = await api.get('/api/v1/readiness')
        health.value = toHealth(found.health)
        lineups.value = found.lineups.items
        show(found.connections)
        error.value = null
        status.value = 'ready'
      } catch (cause) {
        if (!(cause instanceof ApiError)) throw cause
        error.value = cause
        status.value = 'error'
      } finally {
        reading = null
      }
    })()
    return reading
  }

  /** load(), unless it has been read already. */
  function ensure(): Promise<void> {
    return status.value === 'ready' ? Promise.resolve() : load()
  }

  /** Asks every server for its models and, with `agents`, starts each installed agent to ask it too. */
  async function check(agents = false): Promise<void> {
    checking.value = true
    try {
      show(await api.post('/api/v1/connections/check', { query: { agents } }))
      checkedAt.value = new Date().toISOString()
      await load()
    } finally {
      checking.value = false
    }
  }

  async function saveServer(id: string, body: ServerSave): Promise<void> {
    show(await api.put('/api/v1/connections/{id}', { path: { id }, body }))
    await load()
  }

  async function removeServer(id: string): Promise<void> {
    show(await api.delete('/api/v1/connections/{id}', { path: { id } }))
    await load()
  }

  /** Model servers that answer on this machine and are not in Settings yet. */
  async function findLocal(): Promise<LocalServer[]> {
    return (await api.get('/api/v1/connections/local')).found
  }

  function testModel(route: string): Promise<ModelTestResult> {
    return api.post('/api/v1/models/test', { body: { route } })
  }

  return {
    health, lineups, lineup, connections, sources, ready, trouble, status, error, checking, checkedAt,
    load, ensure, check, saveServer, removeServer, findLocal, testModel,
  }
})
