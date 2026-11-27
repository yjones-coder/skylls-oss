import { parseDocument } from 'yaml'

export function splitContent(content: string): { fields: Record<string, unknown>; body: string; error: string | null } {
  const match = /^(?:\uFEFF)?---\r?\n([\s\S]*?)\r?\n---(?:\r?\n|$)/.exec(content)
  if (!match) return { fields: {}, body: content, error: null }
  const doc = parseDocument(match[1])
  if (doc.errors.length) {
    return { fields: {}, body: content.slice(match[0].length), error: 'Cannot parse YAML frontmatter.' }
  }
  const fields: unknown = doc.toJS({ maxAliasCount: 100 })
  return {
    fields: fields && typeof fields === 'object' && !Array.isArray(fields) ? fields as Record<string, unknown> : {},
    body: content.slice(match[0].length),
    error: null,
  }
}
