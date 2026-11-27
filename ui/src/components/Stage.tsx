import { useState, type CSSProperties, type MouseEvent } from 'react'
import SkillModal from './SkillModal'
import { DiffPrototype } from './DiffPrototype'
import SkillContent from './SkillContent'
import TagChips from './TagChips'
import { MarkControls, SiblingList, TagEditor, useReview } from './ReviewControls'
import type { StageView, SkillCardPayload, TablePayload, SubgraphPayload, DiffPayload, MergeReviewPayload, InventoryKind, InventoryRow } from '../types'
import { color, font, mono } from '../theme'

const KIND_LABEL: Record<InventoryKind, string> = {
  skill: 'Skill',
  agent: 'Agent',
  config: 'Config',
}

const monoStyle: CSSProperties = {
  fontFamily: mono,
  fontSize: 13,
  lineHeight: '20px',
  whiteSpace: 'pre-wrap',
  overflowWrap: 'anywhere',
  color: color.secondary,
  margin: 0,
}

const cardStyle: CSSProperties = {
  background: color.card,
  border: `1px solid ${color.hairline}`,
  borderRadius: 12,
  padding: 16,
}

interface StageProps {
  view: StageView | null
  loading?: boolean
  error?: string | null
}

type OpenTarget = { id: string; name: string; tags?: string[] }
type OpenSkill = (row: OpenTarget, event: MouseEvent<HTMLElement>) => void

export default function Stage({ view, loading = false, error = null }: StageProps) {
  const [selected, setSelected] = useState<{ row: OpenTarget; opener: HTMLElement } | null>(null)
  const { onOpen } = useReview()
  const openSkill: OpenSkill = (row, event) => {
    if (onOpen) onOpen(row)
    else setSelected({ row, opener: event.currentTarget })
  }
  return (<>
    <div className="stage-page" style={{
      width: '100%',
      height: '100%',
      boxSizing: 'border-box',
      overflow: 'auto',
      fontFamily: font,
      color: color.text,
      background: color.page,
    }}>
      {loading && <LoadingStage />}
      {!loading && error && <ErrorStage error={error} />}
      {!loading && !error && view === null && <EmptyStage />}
      {!loading && !error && view?.kind === 'skill_card' && <SkillCard payload={view.payload as SkillCardPayload} />}
      {!loading && !error && view?.kind === 'table' && <TableView key={JSON.stringify((view.payload as TablePayload).rows.map((row) => row.id))} payload={view.payload as TablePayload} onOpen={openSkill} />}
      {!loading && !error && view?.kind === 'subgraph' && <SubgraphView payload={view.payload as SubgraphPayload} onOpen={openSkill} />}
      {!loading && !error && view?.kind === 'diff' && <DiffView payload={view.payload as DiffPayload} />}
      {!loading && !error && view?.kind === 'merge_review' && <MergeReview payload={view.payload as MergeReviewPayload} />}
    </div>
    {selected && <SkillModal key={selected.row.id} {...selected.row} opener={selected.opener} onClose={() => setSelected(null)} />}
  </>)
}

function LoadingStage() {
  return (
    <div
      role="status"
      aria-live="polite"
      style={{
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        height: '100%',
        color: color.secondary,
        fontSize: 14,
      }}
    >
      Loading
    </div>
  )
}

function ErrorStage({ error }: { error: string }) {
  return (
    <div
      role="alert"
      style={{
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        justifyContent: 'center',
        height: '100%',
        textAlign: 'center',
      }}
    >
      <div style={{ color: color.text, fontSize: 16, fontWeight: 500, marginBottom: 8 }}>
        Error loading skill
      </div>
      <div style={{ color: color.secondary, fontSize: 14, maxWidth: 480 }}>
        {error}
      </div>
    </div>
  )
}

function EmptyStage() {
  if (new URLSearchParams(window.location.search).has('variant')) return <DiffPrototype />
  return (
    <div style={{
      display: 'flex', alignItems: 'center', justifyContent: 'center',
      height: '100%', color: color.muted, fontSize: 14, textAlign: 'center',
    }}>
      Nothing on the stage yet. Ask the agent to show a skill
      <a href="?variant=A" className="diff-prototype-link">Compare diff layouts</a>
    </div>
  )
}

export function SkillCard({ payload }: { payload: SkillCardPayload }) {
  const { content, predicted, observed, read_error } = payload
  const { rows } = useReview()
  const row = rows.find((r) => r.id === payload.row.id) ?? payload.row
  const effectiveReadError = read_error || row.read_error
  const predictsSelf = predicted?.some((p) => p.id === row.id)
  const showGap = predictsSelf && observed?.count === 0

  return (
    <div>
      <div style={{ display: 'flex', alignItems: 'baseline', gap: 12, marginBottom: 8, flexWrap: 'wrap' }}>
        <span style={{ fontSize: 28, lineHeight: 1.15, fontWeight: 500, color: color.text }}>{row.name}</span>
        <TagChips tags={row.tags} />
        <span style={{ fontFamily: mono, fontSize: 12, color: color.muted }}>
          {KIND_LABEL[row.kind]}
        </span>
        <span style={{ fontSize: 13, color: color.secondary }}>{row.source}</span>
      </div>
      <div style={{ fontFamily: mono, fontSize: 12, lineHeight: '16px', color: color.muted, marginBottom: 16, wordBreak: 'break-all' }}>{row.path}</div>
      <TagEditor row={row} />
      <SiblingList siblings={payload.siblings} rowId={row.kind === 'skill' ? row.id : undefined} />
      {row.parse_error && <div role="alert" style={{ ...cardStyle, marginBottom: 16 }}>
        <strong style={{ color: color.danger }}>Parse error</strong>
        <pre style={{ ...monoStyle, marginTop: 8 }}>{row.parse_error}</pre>
      </div>}
      {effectiveReadError && (
        <div
          role="alert"
          style={{
            ...cardStyle,
            borderLeft: `2px solid ${color.danger}`,
            marginBottom: 16,
            color: color.secondary,
            fontSize: 14,
          }}
        >
          <strong style={{ color: color.text, fontWeight: 500 }}>Error reading file</strong>
          {' '}{effectiveReadError}
        </div>
      )}
      <SkillContent key={row.id} content={content} />
      {(predicted || observed) && (
        <div className="stage-predobs">
          {predicted && (
            <div className="stage-predobs-pane">
              <div style={{ fontSize: 12, lineHeight: '16px', color: color.muted, marginBottom: 8 }}>
                Predicted (router)
              </div>
              {predicted.length === 0 ? (
                <div style={{ fontSize: 14, color: color.muted }}>No predicted triggers</div>
              ) : (
                <ul style={{ margin: 0, paddingLeft: 0, listStyle: 'none' }}>
                  {predicted.map((p) => (
                    <li key={p.id} style={{ fontSize: 14, color: color.text, padding: '4px 0', display: 'flex', justifyContent: 'space-between', gap: 12 }}>
                      <span>{p.name} · </span>
                      <span style={{ fontFamily: mono, fontVariantNumeric: 'tabular-nums', color: p.id === row.id ? color.accent : color.muted }}>{p.score.toFixed(2)}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
          {observed && (
            <div className="stage-predobs-pane">
              <div style={{ fontSize: 12, lineHeight: '16px', color: color.muted, marginBottom: 8 }}>
                Observed (usage)
              </div>
              <div style={{ fontSize: 28, lineHeight: 1, fontWeight: 500, fontVariantNumeric: 'tabular-nums', color: showGap ? color.accent : color.text }}>
                {observed.count}
              </div>
              <div style={{ fontSize: 14, color: color.secondary, marginTop: 8 }}>
                {observed.count === 1 ? 'fire' : 'fires'} across {observed.sessions} {observed.sessions === 1 ? 'session' : 'sessions'}
              </div>
              <div style={{ fontFamily: mono, fontSize: 12, color: color.muted, marginTop: 8 }}>
                Last used {observed.last_used ?? 'never'}
              </div>
              {showGap && (
                <div style={{ fontSize: 13, color: color.secondary, marginTop: 12 }}>
                  Predicted-active but never fired. The description may not match how it is invoked
                </div>
              )}
            </div>
          )}
        </div>
      )}
      <style>{`
        .stage-predobs { display: flex; flex-wrap: wrap; gap: 16px; margin-top: 16px; }
        .stage-predobs-pane {
          flex: 1 1 240px;
          min-width: 0;
          box-sizing: border-box;
          background: #19191b;
          border: 1px solid rgba(237, 237, 237, 0.08);
          border-radius: 12px;
          padding: 16px;
        }
        @media (max-width: 640px) {
          .stage-predobs-pane { flex-basis: 100%; }
        }
      `}</style>
    </div>
  )
}

const TABLE_COLUMNS: { key: 'name' | 'kind' | 'source' | 'scope'; label: string }[] = [
  { key: 'name', label: 'Name' },
  { key: 'kind', label: 'Kind' },
  { key: 'source', label: 'Source' },
  { key: 'scope', label: 'Scope' },
]

function TableView({ payload, onOpen }: { payload: TablePayload; onOpen: OpenSkill }) {
  const { rows, onSend } = useReview()
  const [sending, setSending] = useState(false)
  const [sent, setSent] = useState('')
  const [error, setError] = useState('')
  async function send() {
    setSending(true); setError(''); setSent('')
    try {
      const timestamp = await onSend?.(payload.rows.map((row) => row.id))
      if (timestamp) setSent(`Verdicts saved at ${timestamp}`)
    } catch (err) { setError(err instanceof Error ? err.message : String(err)) }
    finally { setSending(false) }
  }
  const cell: CSSProperties = {
    padding: '8px 12px',
    borderBottom: `1px solid ${color.hairline}`,
    color: color.text,
    fontSize: 14,
    textAlign: 'left',
  }
  return (
    <div style={{ overflowX: 'auto' }}>
      <div className="send-verdicts">
        <button disabled={sending} onClick={send}>Send verdicts</button>
        {sent && <span role="status">{sent}</span>}
        {error && <span role="alert">{error}</span>}
      </div>
      <table style={{ borderCollapse: 'collapse', width: '100%', fontSize: 14 }}>
        <thead>
          <tr>
            {TABLE_COLUMNS.map((c) => (
              <th key={c.key} style={{
                ...cell,
                color: color.muted,
                fontSize: 12,
                fontWeight: 400,
              }}>{c.label}</th>
            ))}
            <th style={cell}>Verdict</th>
          </tr>
        </thead>
        <tbody>
          {payload.rows.map((stored: InventoryRow) => {
            const row = rows.find((r) => r.id === stored.id) ?? stored
            return (
            <tr key={row.id} className="stage-row" onClick={(event) => {
              if (!(event.target as HTMLElement).closest('button, input, form')) event.currentTarget.querySelector('button')?.click()
            }}>
              <td style={cell}>
                <button className="skill-name-button" aria-label={`${row.name} ${(row.tags ?? []).join(" ")} · ${row.source} · ${row.scope}`} onClick={(event) => onOpen(row, event)}>{row.name}</button>{' '}
                <TagChips tags={row.tags} />
                <TagEditor row={row} />
                <SiblingList siblings={stored.siblings} />
              </td>
              <td style={{ ...cell, color: color.secondary }}>{KIND_LABEL[row.kind]}</td>
              <td style={{ ...cell, color: color.secondary }}>{row.source}</td>
              <td style={{ ...cell, color: color.secondary }}>{row.scope}</td>
              <td style={cell}><MarkControls id={row.id} /></td>
            </tr>
          )})}
        </tbody>
      </table>
    </div>
  )
}

function SubgraphView({ payload, onOpen }: { payload: SubgraphPayload; onOpen: OpenSkill }) {
  const centerNode = payload.nodes.find((n) => n.id === payload.center)
  const nodesById = new Map(payload.nodes.map((n) => [n.id, n]))

  const grouped = new Map<string, SubgraphPayload['edges']>()
  for (const e of payload.edges) {
    const list = grouped.get(e.rel) ?? []
    list.push(e)
    grouped.set(e.rel, list)
  }

  return (
    <div>
      <div style={{ ...cardStyle, marginBottom: 24, maxWidth: 480 }}>
        <div style={{ fontSize: 20, lineHeight: 1.2, fontWeight: 500, color: color.text }}>{centerNode?.name ?? payload.center}</div>
        {centerNode && (
          <div style={{ fontSize: 13, color: color.secondary, marginTop: 4 }}>{centerNode.kind} · {centerNode.source}</div>
        )}
      </div>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
        {[...grouped.entries()].map(([rel, edges]) => (
          <div key={rel}>
            <div style={{ fontSize: 12, lineHeight: '16px', color: color.muted, marginBottom: 8 }}>
              {rel}
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
              {edges.map((e) => {
                const peerId = e.source === payload.center ? e.target : e.source
                const peer = nodesById.get(peerId)
                return (
                  <button key={peerId} onClick={(event) => onOpen(peer ?? { id: peerId, name: peerId }, event)} style={{
                    cursor: 'pointer', fontFamily: font, textAlign: 'left',
                    height: 36,
                    display: 'flex',
                    alignItems: 'center',
                    padding: '0 12px',
                    borderRadius: 8,
                    background: color.card,
                    border: `1px solid ${color.hairline}`,
                    fontSize: 14,
                    color: color.text,
                  }}>
                    {peer?.name ?? peerId}<TagChips tags={peer?.tags} />
                  </button>
                )
              })}
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}

function DiffView({ payload }: { payload: DiffPayload }) {
  if (new URLSearchParams(window.location.search).has('variant')) return <DiffPrototype key={JSON.stringify(payload)} payload={payload} />
  return (
    <div>
      <a href="?variant=A" className="diff-prototype-link">Compare diff layouts</a>
      <div className="stage-diff">
      <div className="stage-diff-pane">
        <div style={{ fontSize: 13, color: color.secondary, marginBottom: 8, fontWeight: 500 }}>{payload.left.label}</div>
        <pre style={{ ...monoStyle, color: color.text }}>{payload.left.content}</pre>
      </div>
      <div className="stage-diff-pane">
        <div style={{ fontSize: 13, color: color.secondary, marginBottom: 8, fontWeight: 500 }}>{payload.right.label}</div>
        <pre style={{ ...monoStyle, color: color.text }}>{payload.right.content}</pre>
      </div>
      <style>{`
        .stage-diff { display: flex; flex-wrap: wrap; gap: 16px; }
        .stage-diff-pane {
          flex: 1 1 320px;
          min-width: 0;
          box-sizing: border-box;
          background: #19191b;
          border: 1px solid rgba(237, 237, 237, 0.08);
          border-radius: 12px;
          padding: 16px;
          overflow: auto;
          max-height: 70vh;
        }
        @media (max-width: 640px) {
          .stage-diff-pane { flex-basis: 100%; }
        }
      `}</style>
    </div>
    </div>
  )
}

const tileStyle: CSSProperties = {
  minWidth: 0,
  boxSizing: 'border-box',
  background: color.card,
  border: `1px solid ${color.hairline}`,
  borderRadius: 12,
  padding: 16,
}

async function copyMergeSeed(payload: MergeReviewPayload) {
  const seed = `Confirmed. Snapshot these files then merge ${payload.absorbed.join(', ')} into ${payload.surviving_name}: ${payload.deletions.join(', ')}`
  await navigator.clipboard.writeText(seed)
}

function MergeReview({ payload }: { payload: MergeReviewPayload }) {
  const { surviving_name, absorbed, coverage, new_conflicts, blast_radius, deletions } = payload
  const hasOrchestratorBreaks = blast_radius.orchestrators.length > 0
  const label: CSSProperties = { fontSize: 12, lineHeight: '16px', color: color.muted, marginBottom: 8 }
  const figure: CSSProperties = { fontSize: 28, lineHeight: 1, color: color.text, fontWeight: 500, fontVariantNumeric: 'tabular-nums' }

  return (
    <div className="merge-review">
      <div className="merge-review-main">
        <div style={{ display: 'flex', alignItems: 'center', gap: 16, flexWrap: 'wrap', marginBottom: 16 }}>
          <div style={{ flex: 1, minWidth: 0 }}>
            <div style={{ fontSize: 28, lineHeight: 1.15, fontWeight: 500, color: color.text }}>
              {surviving_name} survives
            </div>
            <div style={{ fontSize: 14, color: color.secondary, marginTop: 4 }}>
              absorbing {absorbed.length} {absorbed.length === 1 ? 'skill' : 'skills'}: {absorbed.join(', ')}
            </div>
          </div>
          <button
            className="skylls-primary"
            onClick={() => copyMergeSeed(payload)}
            style={{
              background: color.text,
              border: 'none',
              borderRadius: 8,
              color: color.page,
              fontFamily: font,
              fontSize: 14,
              fontWeight: 500,
              height: 36,
              padding: '0 16px',
              cursor: 'pointer',
            }}
          >
            Confirm merge
          </button>
        </div>

        {hasOrchestratorBreaks ? (
          <div style={{ ...cardStyle, marginBottom: 16 }}>
            <div style={{ fontSize: 14, fontWeight: 500, color: color.text }}>
              {blast_radius.orchestrators.length} {blast_radius.orchestrators.length === 1 ? 'orchestrator dispatches' : 'orchestrators dispatch'} a skill this merge deletes
            </div>
            <div style={{ fontSize: 13, color: color.secondary, marginTop: 4 }}>
              Update their references or they will break
            </div>
            <ul style={{ margin: '8px 0 0', paddingLeft: 20, fontSize: 14, color: color.text }}>
              {blast_radius.orchestrators.map((id) => <li key={id}>{id}</li>)}
            </ul>
          </div>
        ) : (
          <div style={{ ...cardStyle, marginBottom: 16, fontSize: 14, color: color.secondary }}>
            No orchestrators depend on the absorbed skills
          </div>
        )}

        <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', marginBottom: 16 }}>
          <div style={{ ...tileStyle, flex: '2 1 220px' }}>
            <div style={label}>Coverage</div>
            <div style={figure}>
              {coverage.covered.length}/{coverage.covered.length + coverage.dropped.length}
            </div>
            <div style={{ fontSize: 13, color: color.secondary, marginTop: 8 }}>phrases kept</div>
            {coverage.dropped.length > 0 && (
              <div style={{ fontSize: 13, color: color.warn, marginTop: 8 }}>
                dropped: {coverage.dropped.join(', ')}
              </div>
            )}
          </div>
          <div style={{ ...tileStyle, flex: '1 1 140px' }}>
            <div style={label}>New conflicts</div>
            <div style={figure}>{new_conflicts.length}</div>
            {new_conflicts.length > 0 && (
              <div style={{ fontSize: 13, color: color.secondary, marginTop: 8 }}>{new_conflicts.join(', ')}</div>
            )}
          </div>
          <div style={{ ...tileStyle, flex: '1 1 160px' }}>
            <div style={label}>Blast radius</div>
            <div style={figure}>{blast_radius.orchestrators.length}</div>
            <div style={{ fontSize: 13, color: color.secondary, marginTop: 8 }}>
              orchestrators, {blast_radius.config_mentions.length} configs
            </div>
          </div>
        </div>

        <div style={{ ...cardStyle, marginBottom: 16 }}>
          <div style={{ fontSize: 14, fontWeight: 500, color: color.text, marginBottom: 8 }}>Will be removed</div>
          <ul style={{ margin: 0, paddingLeft: 20, fontSize: 13, color: color.secondary }}>
            {deletions.map((path) => <li key={path} style={{ wordBreak: 'break-all', fontFamily: mono }}>{path}</li>)}
          </ul>
        </div>

        {deletions.length >= 4 && (
          <div style={{ ...cardStyle, maxHeight: 200, overflow: 'auto' }}>
            <div style={{ ...label }}>
              File list
            </div>
            <pre style={monoStyle}>{deletions.join('\n')}</pre>
          </div>
        )}
      </div>

      <div className="merge-review-rail">
        <div style={{ fontSize: 14, fontWeight: 500, color: color.text, marginBottom: 8 }}>Edit log</div>
        <div style={{ fontSize: 13, color: color.muted }}>
          Edits will appear here as the agent works
        </div>
      </div>

      <style>{`
        .merge-review { display: flex; flex-wrap: wrap; gap: 16px; }
        .merge-review-main { flex: 1 1 480px; min-width: 0; box-sizing: border-box; }
        .merge-review-rail {
          flex: 0 1 240px;
          min-width: 180px;
          box-sizing: border-box;
          background: #19191b;
          border: 1px solid rgba(237, 237, 237, 0.08);
          border-radius: 12px;
          padding: 16px;
          align-self: flex-start;
        }
        @media (max-width: 640px) {
          .merge-review-main { flex-basis: 100%; }
          .merge-review-rail { flex-basis: 100%; }
        }
      `}</style>
    </div>
  )
}
