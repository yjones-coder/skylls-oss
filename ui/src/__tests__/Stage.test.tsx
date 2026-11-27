import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import Stage from '../components/Stage'
import fixture from '../__fixtures__/stage.json'
import type { StageView, SkillCardPayload, TablePayload } from '../types'
import { openRow } from '../api'

vi.mock('../api', () => ({ openRow: vi.fn() }))

const skillCardView = fixture.skillCard as StageView
const tableView = fixture.table as StageView
const subgraphView = fixture.subgraph as StageView
const diffView = fixture.diff as StageView
const mergeReviewView = fixture.mergeReview as StageView
const mergeReviewSmallView = fixture.mergeReviewSmall as StageView

let container: HTMLDivElement
let root: Root

beforeEach(() => {
  vi.mocked(openRow).mockReset()
  vi.mocked(openRow).mockResolvedValue(skillCardView.payload as SkillCardPayload)
  HTMLDialogElement.prototype.showModal = function () { this.setAttribute('open', ''); this.querySelector('button')?.focus() }
  HTMLDialogElement.prototype.close = function () { this.removeAttribute('open') }
  container = document.createElement('div')
  document.body.appendChild(container)
  root = createRoot(container)
})

afterEach(() => {
  act(() => { root.unmount() })
  container.remove()
})

function render(view: StageView | null) {
  act(() => {
    root.render(<Stage view={view} />)
  })
}

describe('Stage', () => {
  it('shows the empty-state placeholder when there is no view', () => {
    render(null)
    expect(container.textContent).toContain('Nothing on the stage yet')
  })

  it('renders a skill_card view with the skill name and content', () => {
    render(skillCardView)
    expect(container.textContent).toContain('tdd')
    expect(container.querySelector('article')?.textContent).toContain('Red, green, refactor.')
  })

  it('renders predicted and observed side by side on a skill_card view', () => {
    render(skillCardView)
    expect(container.textContent).toContain('Predicted (router)')
    expect(container.textContent).toContain('tdd · 0.82')
    expect(container.textContent).toContain('Observed (usage)')
    expect(container.textContent).toContain('never')
  })

  it('shows the predicted-but-never-fired gap line when observed.count is 0', () => {
    render(skillCardView)
    expect(container.textContent).toContain('Predicted-active but never fired')
  })

  it('renders a table view with a row from the payload', () => {
    render(tableView)
    expect(container.querySelector('table')).toBeTruthy()
    expect(container.textContent).toContain('tdd')
  })

  it('renders a subgraph view with the center node and its neighbour', () => {
    render(subgraphView)
    expect(container.textContent).toContain('tdd')
    expect(container.textContent).toContain('tdd-runner')
    expect(container.textContent).toContain('nested-agent')
  })

  it('renders a diff view with both panes', () => {
    render(diffView)
    const pres = container.querySelectorAll('pre')
    expect(pres).toHaveLength(2)
    expect(pres[0].textContent).toContain('line one')
    expect(pres[1].textContent).toContain('changed')
    expect(container.textContent).toContain('before')
    expect(container.textContent).toContain('after')
  })

  it('renders a merge_review view with the surviving name and a confirm control', () => {
    render(mergeReviewView)
    expect(container.textContent).toContain('tdd')
    expect(container.textContent).toContain('survives')
    expect(container.textContent).toMatch(/confirm merge/i)
  })

  it('shows the orchestrator-break banner as the headline when orchestrators are non-empty', () => {
    render(mergeReviewView)
    expect(container.textContent).toContain('will break')
    expect(container.textContent).toContain('claude:global:agent:tdd-runner')
  })

  it('shows a calm message when no orchestrators depend on the absorbed skills', () => {
    render(mergeReviewSmallView)
    expect(container.textContent).toContain('No orchestrators depend on the absorbed skills')
  })

  it('always shows the "Will be removed" deletion card with no collapse control', () => {
    render(mergeReviewView)
    expect(container.textContent).toContain('Will be removed')
    expect(container.textContent).toContain('/home/u/.claude/skills/tdd-lite/SKILL.md')
    expect(container.querySelector('button[aria-expanded]')).toBeNull()
  })

  it('shows dropped coverage phrases honestly', () => {
    render(mergeReviewView)
    expect(container.textContent).toContain('unit test first')
  })

  it('copies a seed prompt naming the surviving skill when Confirm is clicked', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.assign(navigator, { clipboard: { writeText } })

    render(mergeReviewView)
    const button = [...container.querySelectorAll('button')].find((b) => /confirm merge/i.test(b.textContent ?? ''))
    expect(button).toBeTruthy()
    await act(async () => {
      button!.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    })

    expect(writeText).toHaveBeenCalledTimes(1)
    const seed = writeText.mock.calls[0][0] as string
    expect(seed).toContain('tdd')
  })

  it('only renders the file list when deletions.length >= 4', () => {
    render(mergeReviewView)
    expect(container.textContent).toContain('File list')

    render(mergeReviewSmallView)
    expect(container.textContent).not.toContain('File list')
  })
})


describe('stage skill modal', () => {
  async function openTable() {
    render(tableView)
    const button = container.querySelector('tbody button') as HTMLButtonElement
    button.focus()
    await act(async () => { container.querySelector('tbody tr')!.dispatchEvent(new MouseEvent('click', { bubbles: true })) })
    return button
  }

  it('opens a table row above the current stage and closes on Escape with focus restored', async () => {
    const button = await openTable()
    const dialog = container.querySelector('dialog')!
    expect(dialog.getAttribute('aria-modal')).toBe('true')
    expect(container.querySelector('table')).toBeTruthy()
    expect(openRow).toHaveBeenCalledWith((tableView.payload as TablePayload).rows[0].id)
    act(() => { dialog.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })) })
    expect(container.querySelector('dialog')).toBeNull()
    expect(document.activeElement).toBe(button)
  })

  it.each(['Close', 'backdrop'])('dismisses from %s and restores focus', async (control) => {
    const button = await openTable()
    const target = control === 'Close' ? container.querySelector('dialog button')! : container.querySelector('dialog')!
    act(() => { target.dispatchEvent(new MouseEvent('click', { bubbles: true })) })
    expect(container.querySelector('dialog')).toBeNull()
    expect(document.activeElement).toBe(button)
  })

  it('renders Markdown and frontmatter fields without raw HTML', async () => {
    vi.mocked(openRow).mockResolvedValue({ ...(skillCardView.payload as SkillCardPayload), content: `---
name: tdd
tags: [automatt]
---
# A real heading

**bold** and \`inline\`

- one
- two

> quote

[link](https://example.com)

| A | B |
| - | - |
| x | y |

\`\`\`js
const x = 1
\`\`\`

<script>alert('bad')</script>
<div>raw HTML</div>` })
    await openTable()
    const dialog = container.querySelector('dialog')!
    expect(dialog.querySelector('article h1')?.textContent).toBe('A real heading')
    for (const selector of ['strong', 'code', 'ul li', 'blockquote', 'a', 'table', 'pre code']) expect(dialog.querySelector(selector)).toBeTruthy()
    expect(dialog.querySelector('script')).toBeNull()
    expect(dialog.textContent).not.toContain('raw HTML')
    expect(dialog.textContent).not.toContain('---')
    expect(dialog.querySelector('header [data-tag="automatt"]')?.textContent).toBe('automatt')
    expect(dialog.querySelector('dl[aria-label="Frontmatter"]')?.textContent).toContain('tags')
  })

  it('shows the automatt chip only on the tagged implement row', () => {
    const base = (tableView.payload as TablePayload).rows[0]
    render({ ...tableView, payload: { rows: [
      { ...base, id: 'auto', name: 'implement', tags: ['automatt'] },
      { ...base, id: 'matt', name: 'implement', tags: [] },
    ] } })
    const rows = container.querySelectorAll('tbody tr')
    expect(rows[0].querySelector('[data-tag="automatt"]')?.textContent).toBe('automatt')
    expect(rows[0].querySelector('button')?.getAttribute('aria-label')).toContain('implement automatt')
    expect(rows[1].querySelector('[data-tag="automatt"]')).toBeNull()
    expect(rows[1].querySelector('button')?.getAttribute('aria-label')).not.toContain('automatt')
  })

  it('opens subgraph peers as buttons', async () => {
    render(subgraphView)
    await act(async () => { container.querySelector('button')!.click() })
    expect(openRow).toHaveBeenCalledWith('claude:global:agent:tdd-runner')
    expect(container.querySelector('dialog')).toBeTruthy()
    expect(container.textContent).toContain('nested-agent')
  })

  it('shows a load error and still allows dismissal', async () => {
    vi.mocked(openRow).mockRejectedValue(new Error('Cannot load skill'))
    await openTable()
    expect(container.querySelector('dialog [role="alert"]')?.textContent).toBe('Cannot load skill')
    act(() => { (container.querySelector('dialog button') as HTMLButtonElement).click() })
    expect(container.querySelector('dialog')).toBeNull()
  })
})


describe('Markdown / Preview toggle', () => {
  const content = '---\nname: example\ntags: [automatt]\n---\n# Heading\n\n**bold text**\n\n<script>bad()</script>'
  const payload = { ...(skillCardView.payload as SkillCardPayload), content }

  function selectMode(scope: Element, label: string) {
    const button = [...scope.querySelectorAll('button')].find((item) => item.textContent === label)!
    act(() => { button.click() })
    expect(button.getAttribute('aria-pressed')).toBe('true')
  }

  it.each(['card', 'modal'])('toggles source and formatted content in the %s without reloading', async (view) => {
    vi.mocked(openRow).mockResolvedValue(payload)
    if (view === 'card') render({ ...skillCardView, payload })
    else {
      render(tableView)
      await act(async () => { (container.querySelector('tbody button') as HTMLButtonElement).click() })
    }
    const scope = view === 'card' ? container : container.querySelector('dialog')!
    const requests = vi.mocked(openRow).mock.calls.length
    const fields = scope.querySelector('[aria-label="Frontmatter"]')
    const table = container.querySelector('table')
    expect(scope.querySelector('article h1')?.textContent).toBe('Heading')
    expect(scope.querySelector('strong')?.textContent).toBe('bold text')
    expect(scope.querySelector('script')).toBeNull()
    expect(scope.querySelector('button[aria-pressed="true"]')?.textContent).toBe('Preview')
    selectMode(scope, 'Markdown')
    expect(scope.querySelector('.skill-source')?.textContent).toContain('# Heading\n\n**bold text**')
    expect(scope.querySelector('.skill-source')?.textContent).not.toContain('tags:')
    expect(scope.querySelector('article')).toBeNull()
    expect(scope.querySelector('[aria-label="Frontmatter"]')).toBe(fields)
    selectMode(scope, 'Preview')
    expect(scope.querySelector('strong')?.textContent).toBe('bold text')
    expect(openRow).toHaveBeenCalledTimes(requests)
    if (view === 'modal') {
      expect(container.querySelector('table')).toBe(table)
      expect(scope.querySelector('header h1')?.textContent).toContain('tdd')
      selectMode(scope, 'Markdown')
      act(() => { (scope.querySelector('header button') as HTMLButtonElement).click() })
      await act(async () => { (container.querySelector('tbody button') as HTMLButtonElement).click() })
      expect(container.querySelector('dialog button[aria-pressed="true"]')?.textContent).toBe('Preview')
    }
  })

  it('resets to Preview when a different skill card opens', () => {
    render({ ...skillCardView, payload })
    selectMode(container, 'Markdown')
    render({ ...skillCardView, payload: { ...payload, row: { ...payload.row, id: 'different' } } })
    expect(container.querySelector('button[aria-pressed="true"]')?.textContent).toBe('Preview')
  })
})

describe('Same-name siblings', () => {
  it('keeps a sibling with different tags visible in the table and card', () => {
    const sibling = { id: 'other', source: 'hermes', path: '/skills/other/SKILL.md', tags: ['mattpocock'], body_differs: true }
    const row = { ...(tableView.payload as import('../types').TablePayload).rows[0], tags: ['automatt'], siblings: [sibling] }
    render({ ...tableView, payload: { rows: [row] } })
    expect(container.textContent).toContain(sibling.path)
    expect(container.textContent).toContain('Instruction body differs')
    expect(container.querySelector('[data-tag="mattpocock"]')).toBeTruthy()
    render({ ...skillCardView, payload: { ...(skillCardView.payload as import('../types').SkillCardPayload), siblings: [sibling] } })
    expect(container.textContent).toContain(sibling.path)
    expect(container.querySelector('[data-tag="mattpocock"]')).toBeTruthy()
  })
})

describe('Parse error details', () => {
  it('shows the parser error alongside the original file content', () => {
    const payload = skillCardView.payload as import('../types').SkillCardPayload
    render({ ...skillCardView, payload: { ...payload, row: { ...payload.row, parse_error: 'Malformed YAML frontmatter: line 2' } } })
    expect(container.querySelector('[role="alert"]')?.textContent).toContain('Malformed YAML frontmatter: line 2')
    expect(container.textContent).toContain('Red, green, refactor.')
  })
})
