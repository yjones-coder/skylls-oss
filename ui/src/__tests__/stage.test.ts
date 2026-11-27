import { describe, it, expect } from 'vitest'
import { resolveStage } from '../stage'
import fixture from '../__fixtures__/stage.json'
import type { StageView } from '../types'

const agentView = fixture.skillCard as StageView
const fileEventView = fixture.fileEventDiff as StageView
const userView = fixture.userView as StageView

describe('resolveStage', () => {
  it('an agent view does not replace an active file_event view', () => {
    expect(resolveStage(fileEventView, agentView)).toBe(fileEventView)
  })

  it('a file_event view replaces an active agent view', () => {
    expect(resolveStage(agentView, fileEventView)).toBe(fileEventView)
  })

  it('ties: incoming wins (it is newer)', () => {
    const other = { ...agentView, ts: '2026-07-11T10:10:00Z' } as StageView
    expect(resolveStage(agentView, other)).toBe(other)
  })

  it('null incoming clears the stage', () => {
    expect(resolveStage(agentView, null)).toBeNull()
  })

  it('null current: any incoming view is accepted', () => {
    expect(resolveStage(null, userView)).toBe(userView)
  })

  it('a lower-precedence view does not replace a higher one (polling never clobbers)', () => {
    expect(resolveStage(agentView, userView)).toBe(agentView)
  })

  it('a higher-precedence view replaces a lower one', () => {
    expect(resolveStage(userView, agentView)).toBe(agentView)
  })
})
