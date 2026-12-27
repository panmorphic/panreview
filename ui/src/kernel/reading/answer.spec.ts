import { describe, expect, it } from 'vitest'
import { answerFailure } from './answer'
import { localityOf } from './locality'

const role = (route: string, locality: string) => ({ role: 'reader', modelKey: route.split('/')[1] ?? '', route, locality })

describe('localityOf', () => {
  it('tells this machine, the local network and the cloud apart', () => {
    const roles = [role('local/a', 'local'), role('edge/b', 'lan'), role('claude/c', 'cloud')]
    expect(localityOf('local/a', roles)).toBe('local')
    expect(localityOf('b', roles)).toBe('network')
    expect(localityOf('claude/c', roles)).toBe('cloud')
  })

  it('says nothing when the lineup does not know the model', () => {
    expect(localityOf('x/y', [role('edge/b', 'lan')])).toBeNull()
    expect(localityOf(null, [role('edge/b', 'lan')])).toBeNull()
  })
})

describe('answerFailure', () => {
  it('says a short plain reason as it is, and folds a long one away', () => {
    expect(answerFailure('the reader took longer than 120 s')).toEqual({ says: 'The reader could not answer: it took longer than 120 s.', detail: null })
    expect(answerFailure(`ValueError: ${'x'.repeat(200)}`)).toMatchObject({ says: 'The reader could not answer.' })
    expect(answerFailure(null)).toEqual({ says: 'The reader could not answer.', detail: null })
  })
})
