// What Settings changes besides the model sources: how documents are read, whether related
// work may be looked up, and the lineup files.
import { defineStore } from 'pinia'
import { ref, shallowRef } from 'vue'
import type { components } from '../api/schema'
import { ApiError } from '../api/problem'
import { useKernelServices } from '../services'
import type { LoadStatus } from './apps'
import { useSystemStore, type LineupSummary } from './system'

export type Settings = components['schemas']['Settings']
export type LineupChoices = components['schemas']['LineupChoices']
export type LineupSave = components['schemas']['LineupSave']

export const useSettingsStore = defineStore('settings', () => {
  const { api } = useKernelServices()
  const system = useSystemStore()
  const values = shallowRef<Settings | null>(null)
  const status = ref<LoadStatus>('idle')
  const error = shallowRef<ApiError | null>(null)
  const saving = ref(false)
  /** The lineup Settings saved last, so its swap warnings outlive the editor. */
  const lastSaved = shallowRef<LineupSummary | null>(null)

  async function load(): Promise<void> {
    status.value = 'loading'
    error.value = null
    try {
      values.value = await api.get('/api/v1/settings')
      status.value = 'ready'
    } catch (cause) {
      if (!(cause instanceof ApiError)) throw cause
      error.value = cause
      status.value = 'error'
    }
  }

  async function save(patch: Partial<Settings>): Promise<void> {
    saving.value = true
    try {
      values.value = await api.put('/api/v1/settings', { body: patch })
    } finally {
      saving.value = false
    }
  }

  /** Every model a seat can take. `fresh` asks the servers and starts the agents first. */
  function lineupChoices(fresh = false): Promise<LineupChoices> {
    return api.get('/api/v1/lineups/choices', { query: { fresh } })
  }

  /** Puts every seat on one model, saves that as a lineup file and uses it. */
  async function useOneModel(route: string, contextWindow: number | null): Promise<void> {
    await api.post('/api/v1/lineups', { body: { route, name: 'default', context_window: contextWindow } })
    await system.load()
  }

  /** Saves a lineup file (and makes it active when ``body.activate``). */
  async function saveLineup(name: string, body: LineupSave): Promise<void> {
    lastSaved.value = await api.put('/api/v1/lineups/{name}', { path: { name }, body })
    await system.load()
  }

  async function activateLineup(name: string): Promise<void> {
    await api.post('/api/v1/lineups/{name}/activate', { path: { name } })
    await system.load()
  }

  return { values, status, error, saving, lastSaved, load, save, lineupChoices, useOneModel, saveLineup, activateLineup }
})
