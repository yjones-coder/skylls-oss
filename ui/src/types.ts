// ── API error ─────────────────────────────────────────────────────────────────

export class ApiError extends Error {
  status?: number
  constructor(message: string, status?: number) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

// ── Inventory (rail) ─────────────────────────────────────────────────────────

export type InventoryKind = 'skill' | 'agent' | 'config'
export type InventorySource = 'codex' | 'claude' | 'hermes' | 'plugin' | 'agents' | 'grok' | 'local'
export type InventoryScope = 'global' | 'project'

interface InventoryRowBase {
  id: string
  kind: InventoryKind
  name: string
  source: InventorySource
  scope: InventoryScope
  path: string
  plugin: string | null
  parent_skill: string | null
  parse_error: string | null
  usage_count?: number
  reviewed?: boolean
  provenance?: string
  read_error?: string | null
  tags?: string[]
  siblings?: SiblingRow[]
  file_mtime?: string | null
  tested_date?: string | null
}

export interface SkillInventoryRow extends InventoryRowBase {
  kind: 'skill'
  description: string
  triggers: string[]
  user_invokable: boolean
}

export interface AgentInventoryRow extends InventoryRowBase {
  kind: 'agent'
  description: string
  model: string
  tools: string[]
}

export interface ConfigInventoryRow extends InventoryRowBase {
  kind: 'config'
  description?: string
}

export type InventoryRow = SkillInventoryRow | AgentInventoryRow | ConfigInventoryRow

export interface InventoryData {
  rows: InventoryRow[]
}

// ── Findings (triage queues) ────────────────────────────────────────────────

export type FindingCategory = 'divergence' | 'conflict' | 'new'
export type FindingSeverity = 'error' | 'warn' | 'info'
export type FindingState = 'open' | 'dismissed' | 'fixed'

export interface Finding {
  id: string
  category: FindingCategory
  severity: FindingSeverity
  state: FindingState
  reason: string | null
  title: string
  detail: string
  members: string[]
  seed_prompt: string
  data: {
    variants?: { id: string; source: string; scope: string; path: string; hash: string | null }[]
    paths?: string[]
  }
}

export interface FindingsData {
  findings: Finding[]
}

// ── Stage ────────────────────────────────────────────────────────────────────

export type StageSource = 'file_event' | 'agent' | 'user'
export type StageKind = 'skill_card' | 'table' | 'subgraph' | 'diff' | 'merge_review'

export interface SkillCardPayload {
  row: InventoryRow
  content: string
  predicted: { id: string; name: string; score: number }[]
  observed: { count: number; sessions: number; last_used: string | null }
  read_error?: string | null
  siblings?: SiblingRow[]
}

export interface SiblingRow {
  id: string
  source: string
  path: string
  tags: string[]
  body_differs: boolean | null
  file_mtime?: string | null
  tested_date?: string | null
}

export type ComparisonIds = [string | null, string | null]
export interface ComparisonSide {
  row: InventoryRow
  content: string
  read_error: string | null
}
export interface ComparisonPayload {
  left: ComparisonSide
  right: ComparisonSide
}

export type VerdictMark = 'keep' | 'delete'
export interface VerdictEntry {
  id: string
  name: string
  path: string
  mark: VerdictMark
  updated_at: string
}
export type VerdictMap = Record<string, VerdictEntry>
export interface VerdictPacket {
  sent_at: string
  verdicts: VerdictMap
  stage_ids: string[]
}
export interface VerdictData {
  verdicts: VerdictMap
  last_sent: VerdictPacket | null
}

export type RowOpenResponse = SkillCardPayload

export interface RowOpenError {
  error: string
}

export interface TablePayload {
  rows: InventoryRow[]
}

export interface SubgraphPayload {
  center: string
  nodes: { id: string; name: string; kind: string; source: string; tags?: string[] }[]
  edges: { source: string; target: string; rel: string }[]
}

export interface DiffPayload {
  left: { label: string; content: string }
  right: { label: string; content: string }
}

export interface MergeReviewPayload {
  surviving_name: string
  absorbed: string[]
  coverage: { covered: string[]; dropped: string[] }
  new_conflicts: string[]
  blast_radius: {
    orchestrators: string[]
    config_mentions: string[]
  }
  deletions: string[]
}

export interface StageView {
  kind: StageKind
  source: StageSource
  ts: string
  payload: SkillCardPayload | TablePayload | SubgraphPayload | DiffPayload | MergeReviewPayload
}

// ── Watch (reconciliation) ──────────────────────────────────────────────────

export interface WatchItem {
  id?: string | null
  path: string
}

export interface WatchResponse {
  added: WatchItem[]
  modified: WatchItem[]
  deleted: WatchItem[]
}


// Saved pages are independent of the stage view and its precedence rules.
export interface ReviewPage {
  id: string
  created_at: string
  updated_at: string
  ids: string[]
  rows: InventoryRow[]
}
export interface ReviewPagesData {
  active_id: string | null
  pages: ReviewPage[]
}
