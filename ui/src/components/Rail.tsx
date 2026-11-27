import { useMemo, useState, type CSSProperties } from 'react'
import { ChevronDown, ChevronRight, TriangleAlert } from 'lucide-react'
import Fuse from 'fuse.js'
import { setFindingState } from '../api'
import { color, font, mono } from '../theme'
import TagChips from './TagChips'
import { MarkLabel } from './ReviewControls'
import type { InventoryRow, InventoryKind, InventorySource, Finding, FindingCategory, FindingSeverity } from '../types'

const GROUP_ORDER: InventorySource[] = ['codex', 'claude', 'hermes', 'agents', 'grok', 'plugin']

const GROUP_LABELS: Record<InventorySource, string> = {
  codex: '.codex',
  claude: '.claude',
  hermes: '.hermes',
  agents: '.agents',
  grok: '.grok',
  plugin: 'Plugins',
  local: 'Added folders',
}

const KIND_LABEL: Record<InventoryKind, string> = {
  skill: 'Skill',
  agent: 'Agent',
  config: 'Config',
}

type TriageView = 'all' | FindingCategory | 'parse_errors'

const QUEUE_VIEWS: TriageView[] = ['all', 'divergence', 'conflict', 'new', 'parse_errors']

const VIEW_LABEL: Record<TriageView, string> = {
  all: 'All',
  divergence: 'Diverged',
  conflict: 'Conflicts',
  new: 'New',
  parse_errors: 'Parse errors',
}

const SEVERITY_COLOUR: Record<FindingSeverity, string> = {
  error: color.danger,
  warn: color.warn,
  info: color.muted,
}

const SEVERITY_RANK: Record<FindingSeverity, number> = { error: 3, warn: 2, info: 1 }

const smallBtnStyle: CSSProperties = {
  background: color.raised,
  border: `1px solid ${color.hairline}`,
  borderRadius: 6,
  color: color.secondary,
  fontFamily: font,
  fontSize: 12,
  lineHeight: '16px',
  padding: '4px 8px',
  cursor: 'pointer',
}

const visuallyHidden: CSSProperties = {
  position: 'absolute', width: 1, height: 1, padding: 0, margin: -1,
  overflow: 'hidden', clip: 'rect(0,0,0,0)', whiteSpace: 'nowrap', border: 0,
}

interface RailProps {
  rows: InventoryRow[]
  findings?: Finding[]
  onDismiss?: () => void
  selectedId?: string | null
  onSelectRow?: (row: InventoryRow) => void
}

export default function Rail({ rows, findings = [], onDismiss, selectedId, onSelectRow }: RailProps) {
  const [query, setQuery] = useState('')
  const [collapsed, setCollapsed] = useState<Set<InventorySource>>(new Set())
  const [view, setView] = useState<TriageView>('all')

  const fuse = useMemo(() => new Fuse(rows, {
    keys: [
      { name: 'name', weight: 0.7 },
      { name: 'description', weight: 0.3 },
    ],
    threshold: 0.4,
  }), [rows])

  const visibleRows = useMemo(() => {
    if (!query.trim()) return rows
    return fuse.search(query).map((r) => r.item)
  }, [rows, fuse, query])

  const groups = useMemo(() => {
    const map = new Map<InventorySource, InventoryRow[]>()
    for (const row of visibleRows) {
      const list = map.get(row.source) ?? []
      list.push(row)
      map.set(row.source, list)
    }
    for (const list of map.values()) {
      list.sort((a, b) => a.name.localeCompare(b.name))
    }
    return map
  }, [visibleRows])

  const memberSeverity = useMemo(() => {
    const map = new Map<string, { severity: FindingSeverity; title: string }>()
    for (const f of findings) {
      if (f.state !== 'open') continue
      for (const id of f.members) {
        const existing = map.get(id)
        if (!existing || SEVERITY_RANK[f.severity] > SEVERITY_RANK[existing.severity]) {
          map.set(id, { severity: f.severity, title: f.title })
        }
      }
    }
    return map
  }, [findings])

  const openCounts = useMemo(() => {
    const c: Record<FindingCategory, number> = { divergence: 0, conflict: 0, new: 0 }
    for (const f of findings) if (f.state === 'open') c[f.category]++
    return c
  }, [findings])

  const unreviewedCount = useMemo(
    () => rows.filter((r) => r.reviewed === false).length,
    [rows],
  )

  const queueFindings = useMemo(() => {
    if (view === 'all' || view === 'parse_errors') return []
    const q = query.trim().toLowerCase()
    const list = findings.filter((f) => f.category === view)
    const filtered = q
      ? list.filter((f) => f.title.toLowerCase().includes(q) || f.detail.toLowerCase().includes(q))
      : list
    return [...filtered].sort((a, b) => (a.state === 'open' ? 0 : 1) - (b.state === 'open' ? 0 : 1))
  }, [findings, view, query])

  const parseErrors = useMemo(() => rows.filter((row) => row.parse_error), [rows])
  const visibleParseErrors = useMemo(() => {
    const text = query.trim().toLowerCase()
    return parseErrors.filter((row) => [row.name, row.source, row.path, row.parse_error].some((value) => value?.toLowerCase().includes(text)))
  }, [parseErrors, query])

  function toggleGroup(source: InventorySource) {
    setCollapsed((prev) => {
      const next = new Set(prev)
      if (next.has(source)) next.delete(source)
      else next.add(source)
      return next
    })
  }

  return (
    <div style={{
      display: 'flex',
      flexDirection: 'column',
      width: '100%',
      minWidth: 0,
      height: '100%',
      boxSizing: 'border-box',
      background: color.deep,
      fontFamily: font,
      color: color.text,
      overflow: 'hidden',
    }}>
      <div style={{ padding: 12, borderBottom: `1px solid ${color.hairline}`, flexShrink: 0 }}>
        <label htmlFor="rail-search" style={visuallyHidden}>Search inventory</label>
        <input
          id="rail-search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search"
          style={{
            width: '100%',
            boxSizing: 'border-box',
            height: 36,
            background: color.raised,
            border: `1px solid ${color.hairline}`,
            borderRadius: 8,
            color: color.text,
            fontFamily: font,
            fontSize: 14,
            padding: '0 12px',
          }}
        />
      </div>

      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4, padding: '8px 12px', borderBottom: `1px solid ${color.hairline}`, flexShrink: 0 }}>
        {QUEUE_VIEWS.map((v) => (
          <button
            key={v}
            className="skylls-press"
            aria-pressed={view === v}
            onClick={() => setView(v)}
            style={{
              flex: v === 'parse_errors' ? '1 1 100%' : 1,
              height: 32,
              background: view === v ? color.raised : 'transparent',
              border: `1px solid ${color.hairline}`,
              borderRadius: 8,
              color: view === v ? color.text : color.secondary,
              cursor: 'pointer',
              padding: '0 4px',
              fontFamily: font,
              fontSize: 12,
              fontWeight: view === v ? 500 : 400,
            }}
          >
            {VIEW_LABEL[v]}
            {v !== 'all' && (
              <span style={{ color: v === 'parse_errors' && parseErrors.length ? color.danger : color.muted, fontFamily: mono, fontVariantNumeric: 'tabular-nums' }}> {v === 'parse_errors' ? parseErrors.length : openCounts[v]}</span>
            )}
          </button>
        ))}
      </div>

      <div style={{ overflowY: 'auto', overflowX: 'hidden', flex: 1, minWidth: 0 }}>
        {view === 'all' && unreviewedCount > 0 && (
          <div style={{
            padding: '8px 12px',
            fontSize: 13,
            lineHeight: '20px',
            color: color.secondary,
            borderBottom: `1px solid ${color.hairline}`,
          }}>
            <span style={{ fontFamily: mono, fontVariantNumeric: 'tabular-nums', color: color.text }}>{unreviewedCount}</span>
            {' '}unreviewed
          </div>
        )}
        {view === 'all' ? (
          <>
            {GROUP_ORDER.map((source) => {
              const groupRows = groups.get(source) ?? []
              if (groupRows.length === 0) return null
              const isCollapsed = collapsed.has(source)
              return (
                <RailGroup
                  key={source}
                  source={source}
                  rows={groupRows}
                  collapsed={isCollapsed}
                  onToggle={() => toggleGroup(source)}
                  memberSeverity={memberSeverity}
                  selectedId={selectedId}
                  onSelectRow={onSelectRow}
                />
              )
            })}
            {visibleRows.length === 0 && (
              <p style={{ color: color.muted, fontSize: 14, textAlign: 'center', margin: '24px 12px' }}>
                No matches
              </p>
            )}
          </>
        ) : view === 'parse_errors' ? (
          <ul style={{ listStyle: 'none', margin: 0, padding: 0 }}>
            {visibleParseErrors.map((row) => <ParseErrorItem key={row.id} row={row} onSelect={onSelectRow} />)}
            {visibleParseErrors.length === 0 && <li style={{ color: color.muted, fontSize: 14, padding: '24px 12px', textAlign: 'center' }}>No matches</li>}
          </ul>
        ) : (
          <ul style={{ listStyle: 'none', margin: 0, padding: 0 }}>
            {queueFindings.map((f) => (
              <FindingItem key={f.id} finding={f} onDismiss={onDismiss} />
            ))}
            {queueFindings.length === 0 && (
              <p style={{ color: color.muted, fontSize: 14, textAlign: 'center', margin: '24px 12px' }}>
                No matches
              </p>
            )}
          </ul>
        )}
      </div>
    </div>
  )
}

function ParseErrorItem({ row, onSelect }: { row: InventoryRow; onSelect?: (row: InventoryRow) => void }) {
  return <li style={{ padding: 12, borderBottom: `1px solid ${color.hairline}`, overflowWrap: 'anywhere' }}>
    <button className="skylls-press" aria-label={`Open ${row.name} from ${row.source}`} onClick={() => onSelect?.(row)}
      style={{ ...smallBtnStyle, fontSize: 14, color: color.text, textAlign: 'left', maxWidth: '100%' }}>
      {row.name}<TagChips tags={row.tags} />
    </button>{' '}<MarkLabel id={row.id} />
    <div style={{ fontSize: 12, color: color.secondary, marginTop: 8 }}>{KIND_LABEL[row.kind]} · {row.source}</div>
    <code style={{ display: 'block', fontFamily: mono, fontSize: 12, color: color.muted, marginTop: 4 }}>{row.path}</code>
    <pre style={{ fontFamily: mono, fontSize: 12, lineHeight: '18px', color: color.danger, whiteSpace: 'pre-wrap', marginTop: 8 }}>{row.parse_error}</pre>
  </li>
}

function RailGroup({
  source,
  rows,
  collapsed,
  onToggle,
  memberSeverity,
  selectedId,
  onSelectRow,
}: {
  source: InventorySource
  rows: InventoryRow[]
  collapsed: boolean
  onToggle: () => void
  memberSeverity: Map<string, { severity: FindingSeverity; title: string }>
  selectedId?: string | null
  onSelectRow?: (row: InventoryRow) => void
}) {
  return (
    <div>
      <button
        className="skylls-press"
        onClick={onToggle}
        aria-expanded={!collapsed}
        style={{
          display: 'flex',
          alignItems: 'center',
          gap: 8,
          width: '100%',
          height: 32,
          boxSizing: 'border-box',
          background: 'transparent',
          border: 'none',
          borderBottom: `1px solid ${color.hairline}`,
          color: color.secondary,
          cursor: 'pointer',
          padding: '0 12px',
          marginTop: 16,
          fontFamily: font,
          fontSize: 13,
          fontWeight: 500,
          textAlign: 'left',
        }}
      >
        <span style={{ color: color.muted, width: 16, height: 16, display: 'inline-flex', flexShrink: 0 }}>
          {collapsed
            ? <ChevronRight size={16} strokeWidth={1.5} />
            : <ChevronDown size={16} strokeWidth={1.5} />}
        </span>
        <span style={{ flex: 1, minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
          {GROUP_LABELS[source]}
        </span>
        <span style={{ color: color.muted, fontFamily: mono, fontSize: 12, fontVariantNumeric: 'tabular-nums', flexShrink: 0 }}>{rows.length}</span>
      </button>
      {!collapsed && (
        <ul style={{ listStyle: 'none', margin: 0, padding: 0 }}>
          {rows.map((row) => (
            <RailRow
              key={row.id}
              row={row}
              badge={memberSeverity.get(row.id)}
              selected={row.id === selectedId}
              onSelect={onSelectRow}
            />
          ))}
        </ul>
      )}
    </div>
  )
}

function RailRow({
  row,
  badge,
  selected = false,
  onSelect,
}: {
  row: InventoryRow
  badge?: { severity: FindingSeverity; title: string }
  selected?: boolean
  onSelect?: (row: InventoryRow) => void
}) {
  return (
    <li
      role="button"
      tabIndex={0}
      className="skylls-row"
      aria-current={selected ? 'true' : undefined}
      aria-selected={selected}
      onClick={() => onSelect?.(row)}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault()
          onSelect?.(row)
        }
      }}
      style={{
        display: 'flex',
        alignItems: 'center',
        gap: 8,
        minHeight: 36,
        padding: '0 12px 0 36px',
        borderBottom: `1px solid ${color.hairline}`,
        minWidth: 0,
        cursor: 'pointer',
        background: selected ? color.raised : undefined,
      }}
    >
      <span
        title={row.kind}
        style={{
          flexShrink: 0,
          width: 48,
          fontFamily: mono,
          fontSize: 12,
          lineHeight: '16px',
          color: color.muted,
        }}
      >
        {KIND_LABEL[row.kind]}
      </span>
      <span style={{
        flex: 1,
        minWidth: 0,
        overflowWrap: 'anywhere',
        fontSize: 14,
        color: color.text,
      }}>
        {row.name}
        <TagChips tags={row.tags} />
        {row.kind === 'agent' && row.parent_skill && (
          <span style={{ color: color.muted, fontSize: 12 }}> · {row.parent_skill}</span>
        )}
      </span>
      <MarkLabel id={row.id} />
      {row.parse_error && (
        <span
          role="img"
          aria-label={`parse error: ${row.parse_error}`}
          title={row.parse_error}
          style={{ flexShrink: 0, color: color.danger, display: 'inline-flex' }}
        >
          <TriangleAlert size={16} strokeWidth={1.5} />
        </span>
      )}
      {row.reviewed === false && (
        <span
          role="img"
          aria-label="new, unreviewed"
          title="new, unreviewed"
          style={{
            flexShrink: 0,
            fontFamily: mono,
            fontSize: 12,
            lineHeight: '16px',
            color: color.muted,
          }}
        >
          New
        </span>
      )}
      {badge && (
        <span
          role="img"
          aria-label={`finding: ${badge.title}`}
          title={badge.title}
          style={{
            flexShrink: 0,
            width: 8,
            height: 8,
            borderRadius: '50%',
            background: SEVERITY_COLOUR[badge.severity],
          }}
        />
      )}
    </li>
  )
}

function FindingItem({ finding, onDismiss }: { finding: Finding; onDismiss?: () => void }) {
  const dismissed = finding.state === 'dismissed'
  const variantsLabel = finding.data.variants
    ?.map((v) => GROUP_LABELS[v.source as InventorySource] ?? v.source)
    .join(' ↔ ')

  async function copyPrompt() {
    await navigator.clipboard.writeText(finding.seed_prompt)
  }
  async function dismiss() {
    await setFindingState(finding.id, 'dismissed')
    onDismiss?.()
  }
  async function reopen() {
    await setFindingState(finding.id, 'open')
    onDismiss?.()
  }

  return (
    <li style={{
      padding: '8px 12px',
      borderBottom: `1px solid ${color.hairline}`,
      opacity: dismissed ? 0.5 : 1,
    }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
        <span
          role="img"
          aria-label={`${finding.severity} severity`}
          style={{
            flexShrink: 0,
            width: 8,
            height: 8,
            borderRadius: '50%',
            background: SEVERITY_COLOUR[finding.severity],
          }}
        />
        <span style={{ flex: 1, minWidth: 0, fontSize: 14, color: color.text, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
          {finding.title}
        </span>
      </div>
      <div style={{ fontSize: 13, color: color.secondary, marginTop: 4, marginLeft: 16 }}>
        {finding.detail}
        {variantsLabel && <span> ({variantsLabel})</span>}
      </div>
      {dismissed && finding.reason && (
        <div style={{ fontSize: 13, color: color.muted, marginTop: 4, marginLeft: 16 }}>
          {finding.reason}
        </div>
      )}
      <div style={{ display: 'flex', gap: 8, marginTop: 8, marginLeft: 16 }}>
        <button className="skylls-press" onClick={copyPrompt} style={smallBtnStyle}>Copy</button>
        {dismissed ? (
          <button className="skylls-press" onClick={reopen} style={smallBtnStyle}>Re-open</button>
        ) : (
          <button className="skylls-press" onClick={dismiss} style={smallBtnStyle}>Dismiss</button>
        )}
      </div>
    </li>
  )
}
