// Where each model source runs, by the prefix of its routes. The system store fills it
// from the server's list, so a page can sign a machine's words without asking again.
import { shallowRef } from 'vue'
import type { Where } from '../ui/PProvenance.vue'

export const places = shallowRef<Readonly<Record<string, Where>>>({})

/** Where a model route runs, or null while the server has not said. */
export function modelWhere(route: string | null | undefined): Where | null {
  if (!route) return null
  return places.value[route.split('/', 1)[0]!] ?? places.value.environment ?? null
}
