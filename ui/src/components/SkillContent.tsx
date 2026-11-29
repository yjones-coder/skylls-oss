import { useState, type CSSProperties } from 'react'
import ReactMarkdown, { defaultUrlTransform } from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { splitContent } from '../skillMarkdown'
import { color, font, mono } from '../theme'
import './SkillContent.css'

function isAllowedImageSrc(src: string | undefined): src is string {
  if (!src) return false
  const trimmed = src.trim()
  if (!trimmed || trimmed.startsWith('//')) return false
  if (/^data:image\//i.test(trimmed)) return true
  const colon = trimmed.indexOf(':')
  if (colon === -1) return true
  const slash = trimmed.indexOf('/')
  const questionMark = trimmed.indexOf('?')
  const numberSign = trimmed.indexOf('#')
  return (
    (slash !== -1 && colon > slash) ||
    (questionMark !== -1 && colon > questionMark) ||
    (numberSign !== -1 && colon > numberSign)
  )
}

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
        ? <article className="skill-markdown">
            <ReactMarkdown
              remarkPlugins={[remarkGfm]}
              skipHtml
              urlTransform={(url, key, node) =>
                key === 'src' && node.tagName === 'img'
                  ? (isAllowedImageSrc(url) ? url : '')
                  : defaultUrlTransform(url)
              }
              components={{
                img({ src, alt, ...props }) {
                  if (!isAllowedImageSrc(src)) {
                    const label = typeof alt === 'string' && alt.length > 0 ? `[image: ${alt}]` : '[image]'
                    return <span>{label}</span>
                  }
                  return <img src={src} alt={alt} {...props} />
                },
              }}
            >
              {parsed.body}
            </ReactMarkdown>
          </article>
        : <pre className="skill-source">{parsed.body}</pre>}
    </div>
  )
}
