import { createContext, useContext, useState } from 'react'
import { editTag } from '../api'
import type { ComparisonIds, InventoryRow, SiblingRow, VerdictMap, VerdictMark } from '../types'
import TagChips from './TagChips'
import FileTime from './FileTime'

interface ReviewContextValue {
  rows: InventoryRow[]
  verdicts: VerdictMap
  marking?: ReadonlySet<string>
  onMark?: (id: string, mark: VerdictMark | null) => Promise<void>
  onRowUpdated?: (row: InventoryRow) => void
  onOpen?: (row: Pick<InventoryRow, 'id'>) => void
  onSend?: (ids: string[]) => Promise<string>
  comparison?: ComparisonIds
  onSelectForDiff?: (id: string) => void
  onClearComparison?: () => void
  onCompare?: (left: string, right: string) => void
}
export const ReviewContext = createContext<ReviewContextValue>({ rows: [], verdicts: {} })
export const useReview = () => useContext(ReviewContext)

export function MarkLabel({ id }: { id: string }) {
  const { verdicts } = useReview()
  const mark = verdicts[id]?.mark
  return mark ? <span className={`verdict-label ${mark}`} aria-label={`Marked ${mark}`}>{mark === 'keep' ? 'Keep' : 'Delete'}</span> : null
}

export function MarkControls({ id }: { id: string }) {
  const { verdicts, onMark, marking } = useReview()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function mark(value: VerdictMark | null) {
    setBusy(true); setError('')
    try { await onMark?.(id, value) } catch (err) { setError(String(err)) }
    finally { setBusy(false) }
  }
  return <div className="review-controls">
    {(['keep', 'delete'] as const).map((value) => <button key={value} disabled={busy || marking?.has(id)} aria-pressed={verdicts[id]?.mark === value} onClick={() => mark(value)}>{value === 'keep' ? 'Keep' : 'Delete'}</button>)}
    <button disabled={busy || marking?.has(id)} aria-label="Clear mark" onClick={() => mark(null)}>Clear</button>
    <MarkLabel id={id} />
    {error && <span role="alert">{error}</span>}
  </div>
}

export function TagEditor({ row }: { row: InventoryRow }) {
  const { onRowUpdated } = useReview()
  const [tag, setTag] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  if (row.kind !== 'skill') return null
  async function change(value: string, action: 'add' | 'remove') {
    setBusy(true); setError('')
    try {
      const result = await editTag(row.id, value, action)
      onRowUpdated?.(result.row)
      setTag('')
    } catch (err) { setError(err instanceof Error ? err.message : String(err)) }
    finally { setBusy(false) }
  }
  return <div className="tag-editor">
    <form onSubmit={(event) => { event.preventDefault(); void change(tag, 'add') }}>
      <input aria-label={`New tag for ${row.name}`} placeholder="Add tag" pattern="[a-z0-9][a-z0-9-]{0,31}" maxLength={32} required value={tag} disabled={busy} onChange={(event) => setTag(event.target.value)} />
      <button disabled={busy}>Add tag</button>
    </form>
    {(row.tags ?? []).map((value) => <button key={value} disabled={busy} onClick={() => change(value, 'remove')} aria-label={`Remove tag ${value}`}>Remove {value}</button>)}
    {error && <div role="alert">{error}</div>}
  </div>
}

export function SiblingList({ siblings = [], rowId }: { siblings?: SiblingRow[]; rowId?: string }) {
  const { rows, onCompare } = useReview()
  if (!siblings.length) return null
  return <div className="sibling-list"><strong>Other rows with this name</strong>
    <ul>{siblings.map((sibling) => <li key={sibling.id}>
      <span>{sibling.source}</span>{' '}<code>{sibling.path}</code>{' '}
      <TagChips tags={rows.find((r) => r.id === sibling.id)?.tags ?? sibling.tags} />{' '}
      <span>{sibling.body_differs === null ? 'Body comparison unavailable' : sibling.body_differs ? 'Instruction body differs' : 'Instruction body matches'}</span>
      {' '}<FileTime {...sibling} />
      {rowId && onCompare && <button onClick={() => onCompare(rowId, sibling.id)}>Compare with this row</button>}
    </li>)}</ul>
  </div>
}
