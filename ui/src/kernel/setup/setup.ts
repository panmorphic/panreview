// Pure state derivation and persistence for first-run setup (/setup) and the
// embeddable SetupChecklist card. Contains zero domain vocabulary.
import { groupLineupRoles, lineupTrouble, modelName, readySources, seatDiversityNotice, type Lineup, type SeatTrouble, type Source, type SystemHealth } from '../settings/adapters'
import type { AppRegistry } from '../shell/registry'

export type SetupStepId = 'models' | 'seats' | 'program' | 'documents'
export type SetupStepState = 'done' | 'attention' | 'pending'

export interface SetupStep {
  id: SetupStepId
  number: number
  title: string
  state: SetupStepState
  summary: string
  detail: string | null
  actionLabel: string
  actionTo: string
  secondaryLabel?: string
  secondaryTo?: string
  /** What the step needs from you when it is not the usual thing, as a title and why. */
  fix?: SeatTrouble
}

export interface SetupInputs {
  health: SystemHealth | null
  lineup: Lineup | null
  /** Model servers and coding agents. */
  connections: readonly Source[]
  /** Sources parsed into spans; one that failed to parse cannot be cited. */
  sourceCount: number
  /** Sources that could not be parsed, said beside the count. */
  sourceFailed?: number
  runCount: number
  completedSteps: ReadonlySet<SetupStepId>
  apps: AppRegistry
}

const VISITED_KEY = 'panreview.setup.visited'
const DONE_KEY = 'panreview.setup.done'

export function hasVisitedSetup(storage: Pick<Storage, 'getItem'> | null = safeStorage()): boolean {
  try {
    return storage?.getItem(VISITED_KEY) === '1'
  } catch {
    return false
  }
}

export function markSetupVisited(storage: Pick<Storage, 'setItem'> | null = safeStorage()): void {
  try {
    storage?.setItem(VISITED_KEY, '1')
  } catch {
    // Private browsing or disabled storage; session continues without persistence.
  }
}

export function readCompletedSteps(storage: Pick<Storage, 'getItem'> | null = safeStorage()): Set<SetupStepId> {
  try {
    const raw = storage?.getItem(DONE_KEY)
    if (!raw) return new Set()
    const parsed = JSON.parse(raw)
    if (!Array.isArray(parsed)) return new Set()
    return new Set(parsed.filter((x): x is SetupStepId => x === 'models' || x === 'seats' || x === 'program' || x === 'documents'))
  } catch {
    return new Set()
  }
}

export function writeCompletedSteps(steps: ReadonlySet<SetupStepId>, storage: Pick<Storage, 'setItem'> | null = safeStorage()): void {
  try {
    storage?.setItem(DONE_KEY, JSON.stringify([...steps]))
  } catch {
    // Ignore unavailable storage.
  }
}

function safeStorage(): Storage | null {
  try {
    return typeof window !== 'undefined' ? window.localStorage : null
  } catch {
    return null
  }
}

/** Discovers program and document routes from the injected app registry without importing any app module. */
export function discoverAppRoutes(apps: AppRegistry): {
  programsTo: string | null
  programImportTo: string | null
  documentsTo: string
} {
  let programsTo: string | null = null
  let programImportTo: string | null = null
  let appDocsTo: string | null = null

  for (const app of apps) {
    for (const r of app.routes) {
      if (!programsTo && r.path.endsWith('/programs')) programsTo = r.path
      if (!programImportTo && r.path.endsWith('/programs/import')) programImportTo = r.path
      if (!appDocsTo && r.path.endsWith('/new')) appDocsTo = r.path
    }
    if (!appDocsTo && app.routes[0]?.path) appDocsTo = app.routes[0].path
  }

  return {
    programsTo,
    programImportTo,
    documentsTo: appDocsTo ?? '/sources',
  }
}

function contextRangeText(lineup: Lineup | null): string | null {
  const windows = (lineup?.roles ?? []).map((r) => r.contextWindow).filter((w): w is number => w !== null && w > 0)
  if (!windows.length) return null
  const minK = Math.round(Math.min(...windows) / 1024)
  const maxK = Math.round(Math.max(...windows) / 1024)
  return minK === maxK ? `${minK}K context` : `${minK}K to ${maxK}K context`
}

export function deriveSetupSteps(input: SetupInputs): SetupStep[] {
  const routes = discoverAppRoutes(input.apps)
  const ready = readySources(input.connections)
  const trouble = lineupTrouble(input.lineup, input.connections, input.health?.models) ?? undefined
  const silent = input.connections.filter((c) => c.kind === 'server' && c.state === 'failed')
  const modelsStep: SetupStep = {
    id: 'models',
    number: 1,
    title: 'Models',
    state: ready.length || (input.lineup && !trouble) ? 'done' : silent.length ? 'attention' : 'pending',
    summary: ready.length
      ? [ready.map((c) => c.name).join(', ') + (ready.length === 1 ? ' is ready' : ' are ready'), contextRangeText(input.lineup)].filter(Boolean).join(' · ')
      : silent.length
        ? `${silent.map((c) => c.name).join(', ')} ${silent.length === 1 ? 'does' : 'do'} not answer.`
        : input.lineup && !trouble
          ? `${input.lineup.name} is in use.`
          : 'No server or agent has offered a model yet.',
    detail: 'A cloud model reads what a seat sends it on its provider’s servers. A server on this machine or your network keeps your documents there.',
    actionLabel: ready.length ? 'See the connections' : 'Connect a model',
    actionTo: '/settings/connections',
  }

  const groups = input.lineup ? groupLineupRoles(input.lineup.roles) : []
  const seats = groups.find((g) => g.id === 'seats')?.roles ?? []
  const writers = groups.find((g) => g.id === 'writers')?.roles ?? []
  const reading = groups.find((g) => g.id === 'reading')?.roles ?? []
  const seatsReady = !!input.lineup?.roles.length && !trouble
  const diversity = seatDiversityNotice(seats)

  const seatsStep: SetupStep = {
    id: 'seats',
    number: 2,
    title: 'Seats',
    state: seatsReady ? 'done' : input.lineup ? 'attention' : 'pending',
    summary: input.lineup
      ? `${input.lineup.name}: ${seats.length} panel ${seats.length === 1 ? 'seat' : 'seats'}, ${writers.length} ${writers.length === 1 ? 'writer' : 'writers'}, ${reading.length} reading` + (trouble ? `. ${trouble.why}` : '')
      : 'No model is chosen yet.',
    detail: input.lineup
      ? (diversity ?? (seats.length ? `Panel models: ${[...new Set(seats.map((s) => modelName(s.route)))].join(', ')}.` : null))
      : 'One model can fill every seat. Single seats can get another one later.',
    actionLabel: seatsReady ? 'See the seats' : (trouble?.action ?? 'Choose a model'),
    actionTo: trouble?.to ?? '/settings/models',
    fix: trouble,
  }

  const programDone = input.completedSteps.has('program') || input.runCount > 0
  const programStep: SetupStep = {
    id: 'program',
    number: 3,
    title: 'First program',
    state: programDone ? 'done' : 'pending',
    summary: programDone
      ? input.runCount > 0
        ? `${input.runCount} ${input.runCount === 1 ? 'run' : 'runs'} recorded under a program`
        : 'Program step marked complete'
      : 'Pick a built-in program template or import criteria and a form.',
    detail: 'A program defines the criteria, scales, seat roles and protocol for each run.',
    actionLabel: 'Choose a program',
    actionTo: routes.programsTo ?? '/',
    secondaryLabel: routes.programImportTo ? 'Import a form' : undefined,
    secondaryTo: routes.programImportTo ?? undefined,
  }

  const docsDone = input.completedSteps.has('documents') || input.sourceCount > 0
  const failed = input.sourceFailed ?? 0
  const docs = (n: number) => `${n} ${n === 1 ? 'document' : 'documents'}`
  const docsStep: SetupStep = {
    id: 'documents',
    number: 4,
    title: 'Add documents',
    state: docsDone ? 'done' : 'pending',
    summary:
      input.sourceCount > 0
        ? `${docs(input.sourceCount)} parsed into citable spans${failed ? `; ${failed} could not be read` : ''}`
        : docsDone
          ? 'Document step marked complete'
          : failed
            ? `${docs(failed)} could not be read. Upload a PDF, Markdown, text or LaTeX source to parse into spans.`
            : 'Upload a PDF, Markdown, text or LaTeX source to parse into spans.',
    detail: 'Files are kept in your data folder and cut into spans on this machine.',
    actionLabel: 'Add documents',
    actionTo: routes.documentsTo,
    secondaryLabel: routes.documentsTo !== '/sources' ? 'Open sources' : undefined,
    secondaryTo: routes.documentsTo !== '/sources' ? '/sources' : undefined,
  }

  return [modelsStep, seatsStep, programStep, docsStep]
}

/** The sources setup counts: parsed ones, and apart from them the ones that failed. */
export function sourceTally(items: readonly { status: string }[]): Pick<SetupInputs, 'sourceCount' | 'sourceFailed'> {
  return {
    sourceCount: items.filter((s) => s.status === 'ready').length,
    sourceFailed: items.filter((s) => s.status === 'failed').length,
  }
}

/** True when any foundational check (models or seats) has regressed or setup is still incomplete. */
export function setupNeedsChecklist(steps: readonly SetupStep[]): boolean {
  return steps.some((s) => s.state !== 'done')
}
