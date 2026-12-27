// Shapes for the system surfaces (health, model sources, the lineup) and the one
// place that maps server bodies onto them.
import type { components } from '../api/schema'

export interface LineupRole {
  role: string
  modelKey: string
  route: string
  node: string
  family: string
  contextWindow: number | null
  thinking: boolean
  locality: string
}

export interface Lineup {
  name: string
  roles: LineupRole[]
}

export type Connections = components['schemas']['Connections']
export type ServerView = components['schemas']['ServerView']
export type AgentView = components['schemas']['AgentView']

export interface ModelHealth {
  /** Whether seats can be filled. `unset`: no model source at all; `unreachable`: none answers. */
  state: 'ok' | 'degraded' | 'unreachable' | 'unset' | 'unknown'
  detail: string | null
  /** What keeps seats of the lineup in use from their models, one line each. */
  errors: string[]
}

export interface SystemHealth {
  status: string
  version: string
  models: ModelHealth
}

type Json = Record<string, unknown>
const obj = (v: unknown): Json => (typeof v === 'object' && v !== null && !Array.isArray(v) ? (v as Json) : {})
const str = (v: unknown, d = ''): string => (typeof v === 'string' ? v : d)
const list = (v: unknown): unknown[] => (Array.isArray(v) ? v : [])

const HEALTH: Readonly<Record<string, ModelHealth['state']>> = { ok: 'ok', degraded: 'degraded', unavailable: 'unreachable', unset: 'unset' }

export function toHealth(body: unknown): SystemHealth {
  const o = obj(body)
  const g = obj(o.gateway)
  return {
    status: str(o.status, 'unknown'),
    version: str(o.version),
    models: { state: HEALTH[str(g.state)] ?? 'unknown', detail: str(g.detail) || null, errors: list(g.errors).map(String) },
  }
}

/** The lineup in use, from the readiness list of lineup files. */
export function toLineup(found: components['schemas']['LineupSummary'] | undefined): Lineup | null {
  if (!found) return null
  return {
    name: found.name,
    roles: (found.roles ?? []).map((r) => ({
      role: r.role,
      modelKey: r.model_key,
      route: r.route,
      node: r.node,
      family: r.family,
      contextWindow: r.context_window ?? null,
      thinking: r.thinking,
      locality: r.locality,
    })),
  }
}

/** "edge/ornith1.5-35b-moe-q4km" → "ornith1.5-35b-moe-q4km". */
export function modelName(route: string): string {
  return route.includes('/') ? route.slice(route.indexOf('/') + 1) : route
}

export type RoleGroupId = 'seats' | 'writers' | 'reading'

export interface RoleGroup {
  id: RoleGroupId
  label: string
  description: string
  roles: LineupRole[]
}

const WRITER_ROLES = /^(synthesizer|report_writer|judge|clerk|moderator)$|(writer|synth)/i

/** Human-readable name for a dotted or underscored role key ("panel.technical" → "Technical"). */
export function roleLabel(role: string): string {
  const leaf = role.includes('.') ? role.slice(role.lastIndexOf('.') + 1) : role
  const words = leaf.replace(/_/g, ' ').trim()
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : role
}

/** Classifies a lineup role key into Panel seats, Writers or Reading. */
export function roleGroupOf(role: string): RoleGroupId {
  if (role.startsWith('panel.') || role.startsWith('seat.')) return 'seats'
  if (WRITER_ROLES.test(role)) return 'writers'
  return 'reading'
}

/** Groups lineup roles data-driven by role prefix and responsibility (spec 08). */
export function groupLineupRoles(roles: readonly LineupRole[]): RoleGroup[] {
  const buckets: Record<RoleGroupId, LineupRole[]> = { seats: [], writers: [], reading: [] }
  for (const r of roles) buckets[roleGroupOf(r.role)].push(r)
  const meta: { id: RoleGroupId; label: string; description: string }[] = [
    { id: 'seats', label: 'Panel seats', description: 'Independent seats that assess the source and debate.' },
    { id: 'writers', label: 'Writers', description: 'Synthesis, report drafting and adjudication roles.' },
    { id: 'reading', label: 'Reading', description: 'Figure description, structure analysis and fast extraction.' },
  ]
  return meta.filter((m) => buckets[m.id].length > 0).map((m) => ({ ...m, roles: buckets[m.id] }))
}

/** Notice when two or more panel seats share one underlying model route. */
export function seatDiversityNotice(seats: readonly LineupRole[]): string | null {
  if (seats.length < 2) return null
  const counts = new Map<string, number>()
  for (const s of seats) {
    const name = modelName(s.route) || s.modelKey
    counts.set(name, (counts.get(name) ?? 0) + 1)
  }
  if (counts.size === 1) {
    const [only] = counts.keys()
    return `All ${seats.length} panel seats share ${only}. Seat diversity comes from scoped mandates rather than separate models.`
  }
  const shared = [...counts.entries()].filter(([, n]) => n > 1)
  if (!shared.length) return null
  const parts = shared.map(([m, n]) => `${n} seats share ${m}`).join(', ')
  return `${parts} (${counts.size} distinct models across ${seats.length} panel seats).`
}

/** Where a model runs, in the words a person uses for it. */
export type Where = 'machine' | 'network' | 'cloud'

export const WHERE_LABEL: Readonly<Record<Where, string>> = {
  machine: 'This machine',
  network: 'Local network',
  cloud: 'Cloud',
}

/** The server's word for where a model runs, as the page says it. */
export function whereOf(locality: string): Where {
  return locality === 'local' ? 'machine' : locality === 'lan' ? 'network' : 'cloud'
}

/** A model server or a coding agent: the place a seat's model comes from. */
export interface Source {
  id: string
  name: string
  kind: 'server' | 'agent'
  where: Where
  state: ServerView['state'] | AgentView['state']
  detail: string | null
  models: number
  /** The terminal command that signs an agent in. */
  signIn: string | null
}

/** How a source stands, as its lamp and a word. */
export const STANDING: Readonly<Record<Source['state'], { status: string; label: string }>> = {
  ready: { status: 'ready', label: 'Ready' },
  unchecked: { status: 'pending', label: 'Not asked yet' },
  signed_out: { status: 'awaiting_human', label: 'Not signed in' },
  missing: { status: 'skipped', label: 'Not installed' },
  failed: { status: 'failed', label: 'Does not answer' },
  off: { status: 'skipped', label: 'Switched off' },
}

/** The server the environment names, whose routes carry no prefix. */
const ENVIRONMENT = 'environment'

export function sourcesOf(c: Connections | null): Source[] {
  return [
    ...(c?.servers ?? []).map((s): Source => ({ id: s.id, name: s.name, kind: 'server', where: whereOf(s.locality), state: s.state, detail: s.detail ?? null, models: s.models ?? 0, signIn: null })),
    ...(c?.agents ?? []).map((a): Source => ({ id: a.id, name: a.name, kind: 'agent', where: whereOf(a.locality), state: a.state, detail: a.detail ?? null, models: a.models ?? 0, signIn: a.sign_in || null })),
  ]
}

/** The source a route goes to: the one its prefix names, else the environment's server. */
export function sourceFor(route: string, sources: readonly Source[]): Source | null {
  const head = route.split('/', 1)[0]
  return sources.find((s) => s.id === head && s.id !== ENVIRONMENT) ?? sources.find((s) => s.id === ENVIRONMENT) ?? null
}

/** Sources that answered and have a model to give. */
export const readySources = (sources: readonly Source[]): Source[] => sources.filter((s) => s.state === 'ready' && s.models > 0)

export interface SourceSeats {
  /** Null when nothing in Settings serves these seats' routes. */
  source: Source | null
  where: Where
  models: { route: string; name: string; roles: LineupRole[] }[]
}

const ORDER: Record<Where, number> = { machine: 0, network: 1, cloud: 2 }

/** The lineup seen from where its models come from: each source, its models and the seats on each. */
export function lineupSources(lineup: Lineup | null, sources: readonly Source[]): SourceSeats[] {
  const out = new Map<string, SourceSeats>()
  for (const r of lineup?.roles ?? []) {
    const source = sourceFor(r.route, sources)
    const key = source?.id ?? ''
    const group = out.get(key) ?? { source, where: source?.where ?? whereOf(r.locality), models: [] }
    let model = group.models.find((m) => m.route === r.route)
    if (!model) group.models.push((model = { route: r.route, name: modelName(r.route) || r.modelKey, roles: [] }))
    model.roles.push(r)
    out.set(key, group)
  }
  return [...out.values()].sort((a, b) => ORDER[a.where] - ORDER[b.where])
}

/** The one thing that keeps seats from their models, and where to put it right. */
export interface SeatTrouble {
  title: string
  why: string
  to: string
  action: string
  /** How many seats wait on it. */
  seats: number
}

const CONNECTIONS = { to: '/settings/connections', action: 'Open connections' }
const seatsWord = (n: number, one: string, many: string) => `${n} ${n === 1 ? `seat ${one}` : `seats ${many}`}`

function sourceTrouble(source: Source | null, seats: number): SeatTrouble | null {
  if (!source) return { title: 'Choose another model', why: `${seatsWord(seats, 'names a model', 'name models')} that no server or agent in Settings has.`, to: '/settings/models', action: 'Open models', seats }
  const runs = `${seatsWord(seats, 'runs', 'run')} on ${source.name}`
  switch (source.state) {
    case 'signed_out':
      return { title: `Sign in to ${source.name}`, why: `${runs}, and it is not signed in. Run ${source.signIn} in a terminal, then check again.`, ...CONNECTIONS, seats }
    case 'missing':
      return { title: `Install ${source.name}`, why: `${runs}, and it is not installed on this machine.`, ...CONNECTIONS, seats }
    case 'off':
      return { title: `Switch on ${source.name}`, why: `${runs}, and it is switched off.`, ...CONNECTIONS, seats }
    case 'failed':
      return { title: `${source.kind === 'server' ? 'Start' : 'Check'} ${source.name}`, why: `${runs}, and it does not answer.${source.detail ? ` ${source.detail}` : ''}`, ...CONNECTIONS, seats }
    default:
      return null
  }
}

/** What keeps seats on these routes from running, the source most seats wait on first. */
export function seatTrouble(routes: readonly string[], sources: readonly Source[]): SeatTrouble | null {
  const seats = new Map<Source | null, number>()
  for (const route of routes) {
    const source = sourceFor(route, sources)
    seats.set(source, (seats.get(source) ?? 0) + 1)
  }
  return [...seats].map(([source, n]) => sourceTrouble(source, n)).filter((t) => t !== null).sort((a, b) => b.seats - a.seats)[0] ?? null
}

/** The lineup's own trouble: a source that is not ready, else what the server says about its models. */
export function lineupTrouble(lineup: Lineup | null, sources: readonly Source[], health: ModelHealth | null | undefined): SeatTrouble | null {
  if (!lineup) return null
  const found = seatTrouble(lineup.roles.map((r) => r.route), sources)
  const [first] = health?.errors ?? []
  return found ?? (first ? { title: 'Choose another model', why: `${first}.`, to: '/settings/models', action: 'Open models', seats: health!.errors.length } : null)
}

type SeatRoute = Pick<LineupRole, 'role' | 'route' | 'thinking'>

export interface SeatChange {
  role: string
  /** Route in the lineup in use; null when that lineup has no such seat. */
  from: string | null
  to: string | null
  /** The model stays but starts or stops thinking first. */
  thinking: boolean
}

/** The seats that would change if the server started with `next` instead of `current`, panel seats first. */
export function lineupChanges(current: readonly SeatRoute[], next: readonly SeatRoute[]): SeatChange[] {
  const was = new Map(current.map((r) => [r.role, r]))
  const now = new Map(next.map((r) => [r.role, r]))
  const order: Record<RoleGroupId, number> = { seats: 0, writers: 1, reading: 2 }
  return [...new Set([...was.keys(), ...now.keys()])]
    .map((role) => ({ role, a: was.get(role), b: now.get(role) }))
    .filter(({ a, b }) => a?.route !== b?.route || a?.thinking !== b?.thinking)
    .map(({ role, a, b }) => ({ role, from: a?.route ?? null, to: b?.route ?? null, thinking: !!a && !!b && a.route === b.route }))
    .sort((x, y) => order[roleGroupOf(x.role)] - order[roleGroupOf(y.role)])
}
