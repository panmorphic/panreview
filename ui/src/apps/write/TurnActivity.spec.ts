import { afterEach, describe, expect, it } from 'vitest'
import { createApp, h, type App } from 'vue'
import { writerSteps } from './steps'
import type { WriteEvent, WriteTurn } from './store'
import TurnActivity from './TurnActivity.vue'

let app: App | null = null
let host: HTMLElement | null = null

afterEach(() => {
  app?.unmount()
  host?.remove()
  app = null
})

const ev = (id: number, body: Record<string, unknown>): WriteEvent => ({ event_id: id, turn_id: 'wt_1', created_at: '2026-11-12T10:00:00Z', body })

function mount(status: string, events: WriteEvent[]) {
  const turn = { turn_id: 'wt_1', status, changed_files: ['a.tex'], error: null } as unknown as WriteTurn
  host = document.createElement('div')
  document.body.appendChild(host)
  app = createApp({ render: () => h(TurnActivity, { turn, events, following: false }) })
  app.mount(host)
  return [...host.querySelectorAll('.timeline .pn-status')].map((el) => [el.className.match(/tone-(\w+)/)?.[1], el.textContent?.trim()])
}

describe('TurnActivity', () => {
  it('draws the live lamp only on the status the turn is still in', () => {
    const events = [ev(1, { type: 'write_status', status: 'running' }), ev(2, { type: 'write_status', status: 'completed' })]
    expect(mount('completed', events)).toEqual([
      ['muted', 'Turn started'],
      ['ok', 'Turn completed'],
    ])
  })

  it('keeps the lamp live while the turn runs', () => {
    expect(mount('running', [ev(1, { type: 'write_status', status: 'running' })])).toEqual([['live', 'Turn running']])
  })
})

describe('writerSteps', () => {
  it('joins words into passages and keeps each tool call one step', () => {
    const steps = writerSteps([
      ev(1, { type: 'thought', text: 'The abstract is ' }),
      ev(2, { type: 'thought', text: 'short.' }),
      ev(3, { type: 'tool', id: 'a', kind: 'search', title: 'grep Method', paths: [], status: 'pending' }),
      ev(4, { type: 'tool', id: 'b', kind: 'edit', title: 'Edit', paths: ['paper.md'], status: 'in_progress' }),
      ev(5, { type: 'tool', id: 'a', kind: 'search', title: 'grep Method', paths: [], status: 'completed' }),
      ev(6, { type: 'tool', id: 'b', kind: 'edit', title: 'Edit', paths: ['paper.md'], status: 'failed' }),
      ev(7, { type: 'refused', title: 'curl example.org' }),
      ev(8, { type: 'said', text: 'Done.' }),
    ])
    expect(steps.map((s) => [s.act, s.detail, s.pending ?? false, s.failed ?? false])).toEqual([
      ['Thought', 'The abstract is short.', false, false],
      ['grep Method', '', false, false],
      ['Edited paper.md', '', false, true],
      ['Refused', 'curl example.org', false, true],
      ['Said', 'Done.', false, false],
    ])
  })
})
