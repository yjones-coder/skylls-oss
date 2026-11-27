import type { StageSource, StageView } from './types'

const RANK: Record<StageSource, number> = { file_event: 3, agent: 2, user: 1 }

// Return the view that should own the stage. An incoming view wins only if its
// source rank is >= the current view's rank (ties → incoming, it's newer).
// null incoming clears.
export function resolveStage(current: StageView | null, incoming: StageView | null): StageView | null {
  if (incoming === null) return null
  if (current === null) return incoming
  return RANK[incoming.source] >= RANK[current.source] ? incoming : current
}
