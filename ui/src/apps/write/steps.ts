// The writer's reported events, folded into the steps a person would name: what it
// thought, what it said, what it read, searched and edited, what it was refused, and how
// the turn ended. A tool reports itself several times; each stays one step.
import type { WriteEvent } from './store'

export type StepKind = 'status' | 'thought' | 'said' | 'tool' | 'note'

export interface WriterStep {
  /** The first event the step was folded from. */
  id: number
  at: string
  kind: StepKind
  act: string
  detail: string
  /** For a status step, the turn status it reported. */
  status?: string
  /** A tool call that failed or was refused. */
  failed?: boolean
  /** A tool call that started and has not reported back. */
  pending?: boolean
}

const str = (v: unknown): string => (typeof v === 'string' ? v : '')
const VERBS: Readonly<Record<string, string>> = { read: 'Read', edit: 'Edited', delete: 'Deleted', move: 'Moved', search: 'Searched' }

/** A tool call in words: its verb and the files it named, else the agent's own title. */
export function toolAct(body: Record<string, unknown>): string {
  const paths = Array.isArray(body.paths) ? [...new Set(body.paths.map(String))] : []
  const verb = VERBS[str(body.kind)]
  return verb && paths.length ? `${verb} ${paths.join(', ')}` : str(body.title) || verb || 'Used a tool'
}

export function writerSteps(events: readonly WriteEvent[]): WriterStep[] {
  const steps: WriterStep[] = []
  const calls = new Map<string, WriterStep>()
  for (const { event_id: id, created_at: at, body } of events) {
    const last = steps.at(-1)
    if (body.type === 'said' || body.type === 'thought') {
      if (last?.kind === body.type) last.detail += str(body.text)
      else steps.push({ id, at, kind: body.type, act: body.type === 'said' ? 'Said' : 'Thought', detail: str(body.text) })
    } else if (body.type === 'tool') {
      let step = calls.get(str(body.id))
      if (!step) steps.push((step = { id, at, kind: 'tool', act: '', detail: '' }))
      calls.set(str(body.id), step)
      step.act = toolAct(body)
      step.pending = body.status !== 'completed' && body.status !== 'failed'
      step.failed = body.status === 'failed'
    } else if (body.type === 'refused') {
      steps.push({ id, at, kind: 'note', act: 'Refused', detail: str(body.title), failed: true })
    } else if (body.type === 'write_status') {
      const status = str(body.status) || 'pending'
      steps.push({ id, at, kind: 'status', act: `Turn ${status}`, detail: '', status })
    }
  }
  return steps
}
