import { useState } from 'react'
import { MarkControls, SiblingList, TagEditor, useReview } from './ReviewControls'
import TagChips from './TagChips'
import FileTime from './FileTime'
import type { ReviewPage as SavedReviewPage } from '../types'

export default function ReviewPage({ page }: { page: SavedReviewPage }) {
  const { rows, onOpen, onSend, comparison = [null, null], onSelectForDiff, onClearComparison, onCompare } = useReview()
  const [sending, setSending] = useState(false)
  const [sent, setSent] = useState('')
  const [error, setError] = useState('')
  const byId = new Map(page.rows.map(row => [row.id, row]))
  const currentRows = new Map(rows.map(row => [row.id, row]))
  async function send() {
    setSending(true); setSent(''); setError('')
    try {
      const timestamp = await onSend?.(page.ids)
      if (timestamp) setSent(`Verdicts saved at ${timestamp}`)
    } catch (err) { setError(err instanceof Error ? err.message : String(err)) }
    finally { setSending(false) }
  }
  return <section className="review-page" aria-label="Review page">
    <div className="send-verdicts">
      <h1>Review skills <span>({page.ids.length})</span></h1>
      <button disabled={sending} onClick={send}>Send verdicts</button>
      {sent && <span role="status">{sent}</span>}
      {error && <span role="alert">{error}</span>}
    </div>
    <div className="comparison-controls" aria-label="Comparison selection">
      <span>Left: {rows.find(row => row.id === comparison[0])?.name ?? comparison[0] ?? 'none'}</span>
      <span>Right: {rows.find(row => row.id === comparison[1])?.name ?? comparison[1] ?? 'none'}</span>
      <button onClick={onClearComparison}>Clear comparison</button>
      {comparison[0] && comparison[1] && <button className="compare-button" onClick={() => onCompare?.(comparison[0]!, comparison[1]!)}>Compare</button>}
    </div>
    <table className="review-table">
      <thead><tr><th>Skill and verdict</th><th>Source</th><th>File time</th></tr></thead>
      <tbody>{page.ids.map(id => {
        const stored = byId.get(id)
        if (!stored) return <tr key={id}><td colSpan={3}><code>{id}</code><p>Inventory row unavailable.</p></td></tr>
        const row = currentRows.get(id) ?? stored
        return <tr key={id}>
          <td>
            <button className="skill-name-button" onClick={() => onOpen?.(row)}>{row.name}</button>
            <TagChips tags={row.tags} />
            {row.kind === 'skill' && <div>
              <button className="select-for-diff" aria-pressed={comparison.includes(id)} onClick={() => onSelectForDiff?.(id)}>Select for diff</button>
              {comparison.includes(id) && <span> {comparison[0] === id ? 'Left' : 'Right'}</span>}
            </div>}
            <MarkControls id={id} />
            <p className="review-path">{row.path}</p>
            <TagEditor row={row} />
            <SiblingList siblings={stored.siblings} rowId={row.kind === 'skill' ? id : undefined} />
          </td>
          <td className="review-source">{row.kind}<br />{row.source}<br />{row.scope}</td>
          <td><FileTime {...stored} /></td>
        </tr>
      })}</tbody>
    </table>
  </section>
}
