const palette = ['#a5c8ff', '#f1b9d5', '#c9b6f3', '#e8ca89', '#9ad2c9']

export function tagColor(tag: string): string {
  if (tag === 'automatt') return '#8fd8a4'
  if (tag === 'mattpocock') return '#eead7b'
  let hash = 0
  for (const character of tag) hash = (Math.imul(hash, 31) + character.charCodeAt(0)) | 0
  return palette[(hash >>> 0) % palette.length]
}

export default function TagChips({ tags = [] }: { tags?: string[] }) {
  return <span className="tag-chips">{tags.map((tag) => <span key={tag} data-tag={tag} className="tag-chip" style={{ color: tagColor(tag), borderColor: tagColor(tag) }}>{tag}</span>)}</span>
}
