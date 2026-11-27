import { useEffect, useId, useRef, useState } from 'react'
import SkillContent from './SkillContent'
import TagChips from './TagChips'
import FileTime from './FileTime'
import { MarkControls, SiblingList, TagEditor, useReview } from './ReviewControls'
import { splitContent } from '../skillMarkdown'
import { openRow } from '../api'
import type { SkillCardPayload } from '../types'
import { color, font, mono } from '../theme'
import './SkillModal.css'

type ModalProps = { onClose: () => void; opener?: HTMLElement } & (
  { payload: SkillCardPayload; id?: never; name?: never; tags?: never } |
  { payload?: never; id: string; name: string; tags?: string[] }
)

export default function SkillModal({ payload: initialPayload, id, name, tags, onClose, opener }: ModalProps) {
  const dialog = useRef<HTMLDialogElement>(null)
  const originalFocus = useRef(opener ?? document.activeElement as HTMLElement | null)
  const titleId = useId()
  const [loaded, setLoaded] = useState<SkillCardPayload | null>(null)
  const [error, setError] = useState<string | null>(null)
  const { rows } = useReview()
  const payload = initialPayload ?? loaded
  const row = rows.find((entry) => entry.id === payload?.row.id) ?? payload?.row

  useEffect(() => {
    const element = dialog.current!
    element.showModal()
    return () => { element.close(); originalFocus.current?.focus() }
  }, [])

  useEffect(() => {
    if (initialPayload || !id) return
    let cancelled = false
    openRow(id).then((result) => {
      if (!cancelled) setLoaded(result)
    }).catch((err: unknown) => {
      if (!cancelled) setError(err instanceof Error ? err.message : String(err))
    })
    return () => { cancelled = true }
  }, [id, initialPayload])

  const parsed = splitContent(payload?.content ?? '')
  const frontmatterTags = Array.isArray(parsed.fields.tags)
    ? parsed.fields.tags.filter((tag): tag is string => typeof tag === 'string') : undefined
  return (
    <dialog ref={dialog} className="skill-modal" role="dialog" aria-modal="true" aria-labelledby={titleId}
      style={{ fontFamily: font, color: color.text, background: color.page, borderColor: color.hairline,
        '--modal-card': color.card, '--modal-muted': color.secondary, '--modal-border': color.hairline,
        '--modal-accent': color.accent, '--modal-mono': mono } as React.CSSProperties}
      onCancel={(event) => { event.preventDefault(); onClose() }}
      onKeyDown={(event) => { if (event.key === 'Escape') { event.preventDefault(); onClose() } }}
      onClick={(event) => { if (event.target === event.currentTarget) onClose() }}>
      <div className="skill-modal-content">
        <header>
          <div><h1 id={titleId}>{row?.name ?? name} <TagChips tags={row?.tags ?? frontmatterTags ?? tags} /></h1>
            {payload && <FileTime {...payload.row} />}</div>
          <button autoFocus onClick={onClose}>Close</button>
        </header>
        {!payload && !error && <p role="status">Loading skill…</p>}
        {error && <p role="alert">{error}</p>}
        {payload && row && <>
          <dl className="skill-fields">
            {(['kind', 'source', 'scope', 'path'] as const).map((key) => (
              <div key={key}><dt>{key}</dt><dd>{row[key]}</dd></div>
            ))}
          </dl>
          <MarkControls id={row.id} />
          <TagEditor row={row} />
          <SiblingList siblings={payload.siblings} rowId={row.kind === 'skill' ? row.id : undefined} />
          {row.parse_error && <p role="alert">Parse error: {row.parse_error}</p>}
          {(payload.read_error || row.read_error) && <p role="alert">{payload.read_error || row.read_error}</p>}
          <SkillContent key={row.id} content={payload.content} />
        </>}
      </div>
    </dialog>
  )
}
