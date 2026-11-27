import { useEffect, useId, useRef, useState } from 'react'
import { fetchComparison } from '../api'
import type { ComparisonPayload } from '../types'
import { SplitDiff } from './DiffPrototype'
import FileTime from './FileTime'
import { color, font } from '../theme'
import './SkillModal.css'

export default function ComparisonModal({ ids, onClose }: { ids: [string, string]; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const originalFocus = useRef(document.activeElement as HTMLElement | null)
  const titleId = useId()
  const [payload, setPayload] = useState<ComparisonPayload | null>(null)
  const [error, setError] = useState('')
  const [left, right] = ids

  useEffect(() => {
    const element = dialog.current!
    element.showModal()
    return () => {
      element.close()
      const target = originalFocus.current?.isConnected ? originalFocus.current : document.querySelector<HTMLElement>('.compare-button')
      target?.focus()
    }
  }, [])

  useEffect(() => {
    let cancelled = false
    fetchComparison(left, right).then(result => {
      if (!cancelled) setPayload(result)
    }).catch((err: unknown) => {
      if (!cancelled) setError(err instanceof Error ? err.message : String(err))
    })
    return () => { cancelled = true }
  }, [left, right])

  return <dialog ref={dialog} className="skill-modal comparison-modal" aria-modal="true" aria-labelledby={titleId}
    style={{ fontFamily: font, color: color.text, background: color.page, borderColor: color.hairline,
      '--modal-card': color.card, '--modal-border': color.hairline } as React.CSSProperties}
    onCancel={event => { event.preventDefault(); onClose() }}
    onKeyDown={event => { if (event.key === 'Escape') { event.preventDefault(); onClose() } }}
    onClick={event => { if (event.target === event.currentTarget) onClose() }}>
    <div className="skill-modal-content">
      <header><h1 id={titleId}>Compare skills</h1><button autoFocus onClick={onClose}>Close</button></header>
      {!payload && !error && <p role="status">Loading comparison…</p>}
      {error && <p role="alert">{error}</p>}
      {payload && <>
        <div className="comparison-metadata">{(['left', 'right'] as const).map(side => {
          const { row, read_error } = payload[side]
          return <div key={side}><h2>{side === 'left' ? 'Left' : 'Right'}: {row.name}</h2>
            <p>{row.source} · {row.scope}</p><FileTime {...row} />
            <p className="review-path">{row.path}</p>
            {read_error && <p role="alert">Could not read {row.name}: {read_error}</p>}
          </div>
        })}</div>
        <SplitDiff left={{ label: payload.left.row.name, content: payload.left.content }}
          right={{ label: payload.right.row.name, content: payload.right.content }} neutralLabels />
      </>}
    </div>
  </dialog>
}
