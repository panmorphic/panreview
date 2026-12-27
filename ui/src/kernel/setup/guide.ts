// What each setup step means for someone who has never run PanReview: the step
// as an instruction, why it matters in plain words, and who does it. Kept
// apart from setup.ts, which derives state, so the words can change freely.
import type { SetupStep, SetupStepId } from './setup'

export interface StepGuide {
  /** The step as something to do. */
  instruction: string
  /** Why, for a first-timer. */
  why: string
  /** Whether the machines can finish the step by themselves once you point them. */
  checked: boolean
}

export const STEP_GUIDE: Readonly<Record<SetupStepId, StepGuide>> = {
  models: {
    instruction: 'Connect a model',
    why: 'PanReview thinks with models you choose: a coding agent you are signed in to, such as Claude Code or Codex, or a model server such as LM Studio or Ollama. One of them is enough to begin.',
    checked: true,
  },
  seats: {
    instruction: 'Choose a model for the seats',
    why: 'The panel that weighs the work, the writers that draft and the readers that pull out figures each need a model. One model can fill every seat.',
    checked: true,
  },
  program: {
    instruction: 'Choose a program',
    why: 'A program is the brief for a run: what to weigh, on which scale, and how the seats talk to each other. Start from a built-in one; you can change it later.',
    checked: false,
  },
  documents: {
    instruction: 'Add your first document',
    why: 'Sources are what the seats read and quote. Add a PDF, Markdown, text or LaTeX file; it is cut into quotable spans here on this machine.',
    checked: false,
  },
}

/** The guide for a step as it stands now: seats whose model cannot answer need that put right, not a new choice. */
export function guideFor(step: Pick<SetupStep, 'id' | 'fix'>): StepGuide {
  return step.fix ? { instruction: step.fix.title, why: step.fix.why, checked: true } : STEP_GUIDE[step.id]
}
