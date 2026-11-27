import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import Rail from '../components/Rail'
import fixture from '../__fixtures__/inventory.json'
import findingsFixture from '../__fixtures__/findings.json'
import type { InventoryData, FindingsData } from '../types'
import { setFindingState } from '../api'

vi.mock('../api', () => ({
  setFindingState: vi.fn().mockResolvedValue({ ok: true }),
}))

const rows = (fixture as InventoryData).rows
const findings = (findingsFixture as FindingsData).findings

let container: HTMLDivElement
let root: Root

beforeEach(() => {
  container = document.createElement('div')
  document.body.appendChild(container)
  root = createRoot(container)
})

afterEach(() => {
  act(() => { root.unmount() })
  container.remove()
})

function renderRail() {
  act(() => {
    root.render(<Rail rows={rows} findings={findings} />)
  })
}

function setInputValue(input: HTMLInputElement, value: string) {
  const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')!.set!
  act(() => {
    setter.call(input, value)
    input.dispatchEvent(new Event('input', { bubbles: true }))
  })
}

function click(el: Element) {
  act(() => {
    el.dispatchEvent(new MouseEvent('click', { bubbles: true }))
  })
}

function groupButtons(): HTMLButtonElement[] {
  return Array.from(container.querySelectorAll('button'))
}

function findGroupButton(label: string): HTMLButtonElement {
  const btn = groupButtons().find((b) => b.textContent?.includes(label))
  if (!btn) throw new Error(`group button "${label}" not found`)
  return btn
}

function rowTexts(): string[] {
  return Array.from(container.querySelectorAll('li')).map((li) => li.textContent ?? '')
}

describe('Rail', () => {
  it('renders groups by source with correct per-group counts', () => {
    renderRail()

    const codexBtn = findGroupButton('.codex')
    const claudeBtn = findGroupButton('.claude')
    const hermesBtn = findGroupButton('.hermes')
    const grokBtn = findGroupButton('.grok')
    const pluginsBtn = findGroupButton('Plugins')

    // codex: code-arch = 1
    expect(codexBtn.textContent).toContain('1')
    // claude: tdd, code-review, general-purpose, claude_md:project = 4
    expect(claudeBtn.textContent).toContain('4')
    // hermes: ads, audit-google, dogfood x2, broken = 5
    expect(hermesBtn.textContent).toContain('5')
    // grok: think = 1
    expect(grokBtn.textContent).toContain('1')
    // plugin: wrangler = 1
    expect(pluginsBtn.textContent).toContain('1')

    // No ".agents" group since no rows use that source in the fixture
    expect(groupButtons().find((b) => b.textContent?.includes('.agents'))).toBeUndefined()
  })

  it('search narrows results live via fuse.js and hides empty groups', () => {
    renderRail()
    const input = container.querySelector('#rail-search') as HTMLInputElement
    expect(input).toBeTruthy()

    setInputValue(input, 'dogfood')

    // Only the hermes group (containing both dogfood rows) should remain
    expect(findGroupButton('.hermes').textContent).toContain('2')
    expect(groupButtons().find((b) => b.textContent?.includes('.codex'))).toBeUndefined()
    expect(groupButtons().find((b) => b.textContent?.includes('.claude'))).toBeUndefined()
    expect(groupButtons().find((b) => b.textContent?.includes('.grok'))).toBeUndefined()
    expect(groupButtons().find((b) => b.textContent?.includes('Plugins'))).toBeUndefined()

    const dogfoodRows = rowTexts().filter((t) => t.includes('dogfood'))
    expect(dogfoodRows).toHaveLength(2)
  })

  it('renders the collision pair: two distinct rows both named "dogfood"', () => {
    renderRail()
    const dogfoodRows = Array.from(container.querySelectorAll('li')).filter((li) =>
      li.textContent?.includes('dogfood'),
    )
    expect(dogfoodRows).toHaveLength(2)
    // Confirm they are backed by two distinct source rows (different paths)
    const sourceIds = rows.filter((r) => r.name === 'dogfood').map((r) => r.id)
    expect(sourceIds).toHaveLength(2)
    expect(new Set(sourceIds).size).toBe(2)
  })

  it('shows a warning marker on the row with a parse_error', () => {
    renderRail()
    const brokenRow = Array.from(container.querySelectorAll('li')).find((li) =>
      li.textContent?.includes('broken'),
    )
    expect(brokenRow).toBeTruthy()
    const marker = brokenRow!.querySelector('[title="Malformed YAML frontmatter"]')
    expect(marker).toBeTruthy()
    expect(marker?.getAttribute('aria-label')).toContain('parse error')
    expect(marker?.querySelector('svg')).toBeTruthy()
  })

  it('shows a new/unreviewed indicator on a row with reviewed:false, absent for reviewed:true', () => {
    renderRail()
    const brokenRow = Array.from(container.querySelectorAll('li')).find((li) =>
      li.textContent?.includes('broken'),
    )
    expect(brokenRow!.querySelector('[title="new, unreviewed"]')).toBeTruthy()

    const tddRow = Array.from(container.querySelectorAll('li')).find((li) => li.textContent === 'Skilltdd')
    expect(tddRow).toBeTruthy()
    expect(tddRow!.querySelector('[title="new, unreviewed"]')).toBeNull()
  })

  it('shows the rail strip with the unreviewed count, hidden when zero', () => {
    renderRail()
    expect(container.textContent).toContain('1 unreviewed')

    const reviewedRows = rows.map((r) => ({ ...r, reviewed: true }))
    act(() => {
      root.render(<Rail rows={reviewedRows} findings={findings} />)
    })
    expect(container.textContent).not.toContain('new / unreviewed')
  })

  it('shows parent_skill for a nested agent row', () => {
    renderRail()
    const agentRow = Array.from(container.querySelectorAll('li')).find((li) =>
      li.textContent?.includes('audit-google'),
    )
    expect(agentRow).toBeTruthy()
    expect(agentRow!.textContent).toContain('ads')
  })

  it('collapsing a group hides its rows and toggling again restores them', () => {
    renderRail()
    const claudeBtn = findGroupButton('.claude')
    expect(claudeBtn.getAttribute('aria-expanded')).toBe('true')
    expect(rowTexts().some((t) => t.includes('tdd'))).toBe(true)

    click(claudeBtn)
    expect(findGroupButton('.claude').getAttribute('aria-expanded')).toBe('false')
    expect(rowTexts().some((t) => t.includes('tdd'))).toBe(false)

    click(findGroupButton('.claude'))
    expect(findGroupButton('.claude').getAttribute('aria-expanded')).toBe('true')
    expect(rowTexts().some((t) => t.includes('tdd'))).toBe(true)
  })

  it('has a labelled search input', () => {
    renderRail()
    const label = container.querySelector('label[for="rail-search"]')
    expect(label).toBeTruthy()
    expect(label?.textContent).toMatch(/search/i)
  })
})

function findViewButton(label: string): HTMLButtonElement {
  const btn = Array.from(container.querySelectorAll('button[aria-pressed]')).find((b) =>
    b.textContent?.startsWith(label),
  ) as HTMLButtonElement | undefined
  if (!btn) throw new Error(`view button "${label}" not found`)
  return btn
}

describe('Rail findings', () => {
  beforeEach(() => {
    ;(navigator as unknown as { clipboard: { writeText: ReturnType<typeof vi.fn> } }).clipboard = {
      writeText: vi.fn().mockResolvedValue(undefined),
    }
  })

  it('the triage toggle switches between All and a queue view', () => {
    renderRail()
    expect(findViewButton('Diverged').getAttribute('aria-pressed')).toBe('false')

    click(findViewButton('Diverged'))

    expect(findViewButton('Diverged').getAttribute('aria-pressed')).toBe('true')
    expect(container.textContent).toContain('dogfood diverges across sources')
    // Grouped inventory view is gone
    expect(groupButtons().find((b) => b.textContent?.includes('.claude'))).toBeUndefined()
  })

  it('shows the open-finding count on each queue segment', () => {
    renderRail()
    expect(findViewButton('Diverged').textContent).toContain('1')
    expect(findViewButton('Conflicts').textContent).toContain('1')
    // "new" finding in the fixture is dismissed, so open count is 0
    expect(findViewButton('New').textContent).toContain('0')
  })

  it('marks an inventory row that is a member of an open finding with a severity badge', () => {
    renderRail()
    const dogfoodRows = Array.from(container.querySelectorAll('li')).filter((li) =>
      li.textContent?.includes('dogfood'),
    )
    expect(dogfoodRows).toHaveLength(2)
    for (const li of dogfoodRows) {
      expect(li.querySelector('[aria-label^="finding:"]')).toBeTruthy()
    }
  })

  it('the copy-prompt button writes seed_prompt to the clipboard', () => {
    renderRail()
    click(findViewButton('Conflicts'))

    const copyBtn = Array.from(container.querySelectorAll('button')).find((b) => b.textContent === 'Copy')
    expect(copyBtn).toBeTruthy()
    click(copyBtn!)

    expect(navigator.clipboard.writeText).toHaveBeenCalledWith('Resolve the tdd naming conflict.')
  })

  it('dismiss calls the API and a dismissed finding can be re-opened', () => {
    renderRail()
    click(findViewButton('Diverged'))

    const dismissBtn = Array.from(container.querySelectorAll('button')).find((b) => b.textContent === 'Dismiss')
    expect(dismissBtn).toBeTruthy()
    click(dismissBtn!)
    expect(setFindingState).toHaveBeenCalledWith('divergence:skill:dogfood', 'dismissed')

    click(findViewButton('New'))
    const reopenBtn = Array.from(container.querySelectorAll('button')).find((b) => b.textContent === 'Re-open')
    expect(reopenBtn).toBeTruthy()
    click(reopenBtn!)
    expect(setFindingState).toHaveBeenCalledWith('new:hermes:global:skill:ads', 'open')
  })

  it('search filters findings within the active queue view', () => {
    renderRail()
    click(findViewButton('Conflicts'))
    const input = container.querySelector('#rail-search') as HTMLInputElement

    setInputValue(input, 'tdd')
    expect(container.textContent).toContain('tdd name collides with another skill')

    setInputValue(input, 'nonexistent-xyz')
    expect(container.textContent).not.toContain('tdd name collides with another skill')
    expect(container.textContent).toContain('No matches')
  })
})

describe('Rail row interaction and selection', () => {
  it('calls onSelectRow on click', () => {
    const onSelectRow = vi.fn()
    act(() => {
      root.render(<Rail rows={rows} findings={findings} onSelectRow={onSelectRow} />)
    })

    const tddRow = Array.from(container.querySelectorAll('li')).find((li) =>
      li.textContent?.includes('tdd'),
    )
    expect(tddRow).toBeTruthy()
    click(tddRow!)

    expect(onSelectRow).toHaveBeenCalledTimes(1)
    expect(onSelectRow).toHaveBeenCalledWith(expect.objectContaining({ name: 'tdd' }))
  })

  it('calls onSelectRow on Enter and Space keydown', () => {
    const onSelectRow = vi.fn()
    act(() => {
      root.render(<Rail rows={rows} findings={findings} onSelectRow={onSelectRow} />)
    })

    const tddRow = Array.from(container.querySelectorAll('li')).find((li) =>
      li.textContent?.includes('tdd'),
    )
    expect(tddRow).toBeTruthy()

    act(() => {
      tddRow!.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    })
    expect(onSelectRow).toHaveBeenCalledTimes(1)

    act(() => {
      tddRow!.dispatchEvent(new KeyboardEvent('keydown', { key: ' ', bubbles: true }))
    })
    expect(onSelectRow).toHaveBeenCalledTimes(2)

    // Other keys like Tab or ArrowDown do not trigger onSelectRow
    act(() => {
      tddRow!.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }))
    })
    expect(onSelectRow).toHaveBeenCalledTimes(2)
  })

  it('marks selected row with aria-current="true" and selected styling', () => {
    const selectedId = 'claude:global:skill:tdd'
    act(() => {
      root.render(<Rail rows={rows} findings={findings} selectedId={selectedId} />)
    })

    const tddRow = Array.from(container.querySelectorAll('li')).find((li) =>
      li.textContent?.includes('tdd'),
    )
    expect(tddRow).toBeTruthy()
    expect(tddRow!.getAttribute('aria-current')).toBe('true')
    expect(tddRow!.getAttribute('role')).toBe('button')
    expect(tddRow!.getAttribute('tabindex')).toBe('0')

    const otherRow = Array.from(container.querySelectorAll('li')).find((li) =>
      li.textContent?.includes('code-review'),
    )
    expect(otherRow).toBeTruthy()
    expect(otherRow!.getAttribute('aria-current')).toBeNull()
  })
})

describe('Rail tag chips', () => {
  it('renders one chip for each tag beside the skill name', () => {
    const tagged = rows.map((row, index) => index === 0 ? { ...row, tags: ['automatt', 'mattpocock', 'review'] } : row)
    act(() => { root.render(<Rail rows={tagged} />) })
    const chips = container.querySelectorAll('[data-tag]')
    expect([...chips].map((chip) => chip.textContent)).toEqual(['automatt', 'mattpocock', 'review'])
    expect((chips[0] as HTMLElement).style.color).not.toBe((chips[1] as HTMLElement).style.color)
  })
})

describe('Parse errors bucket', () => {
  it('counts parse errors, lists their source, path and message, and opens the selected row', () => {
    const select = vi.fn()
    act(() => { root.render(<Rail rows={rows} onSelectRow={select} />) })
    const button = findViewButton('Parse errors')
    expect(button.textContent).toBe('Parse errors 1')
    click(button)
    expect(findViewButton('Parse errors').getAttribute('aria-pressed')).toBe('true')
    const broken = rows.find((row) => row.parse_error)!
    expect(container.textContent).toContain(broken.path)
    expect(container.textContent).toContain(broken.source)
    expect(container.textContent).toContain(broken.parse_error)
    expect(container.querySelectorAll('li')).toHaveLength(1)
    const opener = container.querySelector(`button[aria-label="Open ${broken.name} from ${broken.source}"]`)!
    click(opener)
    expect(select).toHaveBeenCalledWith(broken)
  })

  it('searches error messages and removes repaired rows from the bucket', () => {
    renderRail()
    click(findViewButton('Parse errors'))
    setInputValue(container.querySelector('#rail-search') as HTMLInputElement, 'Malformed YAML')
    expect(container.querySelectorAll('li pre')).toHaveLength(1)
    const repaired = rows.map((row) => ({ ...row, parse_error: null }))
    act(() => { root.render(<Rail rows={repaired} />) })
    expect(findViewButton('Parse errors').textContent).toBe('Parse errors 0')
    expect(container.querySelectorAll('li pre')).toHaveLength(0)
  })
})
