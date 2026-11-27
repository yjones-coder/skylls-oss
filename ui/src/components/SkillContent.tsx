import { useState, type CSSProperties } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { splitContent } from '../skillMarkdown'
import { color, font, mono } from '../theme'
import './SkillContent.css'

export default function SkillContent({ content, collapseFrontmatter = false }: { content: string; collapseFrontmatter?: boolean }) {
  const [mode, setMode] = useState<'markdown' | 'preview'>('preview')
  const parsed = splitContent(content)
  const fields = <dl className="skill-fields" aria-label="Frontmatter">
    {Object.entries(parsed.fields).map(([key, value]) => (
      <div key={key}><dt>{key}</dt><dd>{typeof value === 'string' ? value : JSON.stringify(value)}</dd></div>
    ))}
  </dl>
  return (
    <div className="skill-content" style={{ fontFamily: font, color: color.text,
      '--modal-card': color.card, '--modal-muted': color.secondary, '--modal-border': color.hairline,
      '--modal-accent': color.accent, '--modal-mono': mono } as CSSProperties}>
      {parsed.error && <p role="alert">{parsed.error}</p>}
      {Object.keys(parsed.fields).length > 0 && (collapseFrontmatter
        ? <details className="ws-frontmatter"><summary>Frontmatter</summary>{fields}</details>
        : fields)}
      <div className="skill-content-toggle" role="group" aria-label="Content view">
        <button type="button" aria-pressed={mode === 'markdown'} onClick={() => setMode('markdown')}>Markdown</button>
        <button type="button" aria-pressed={mode === 'preview'} onClick={() => setMode('preview')}>Preview</button>
      </div>
      {mode === 'preview'
        ? <article className="skill-markdown"><ReactMarkdown remarkPlugins={[remarkGfm]} skipHtml>{parsed.body}</ReactMarkdown></article>
        : <pre className="skill-source">{parsed.body}</pre>}
    </div>
  )
}
