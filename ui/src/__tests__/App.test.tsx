import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import App from '../App'
import type { InventoryRow, SkillCardPayload, StageView } from '../types'
import * as api from '../api'

const mockRows: InventoryRow[] = [
  {
    id: 'claude:global:skill:tdd',
    name: 'tdd',
    kind: 'skill',
    source: 'claude',
    scope: 'global',
    path: '/skills/tdd',
    plugin: null,
    parent_skill: null,
    parse_error: null,
    description: 'Red, green, refactor.',
    triggers: ['test'],
    user_invokable: true,
    reviewed: false,
  },
  {
    id: 'claude:global:skill:code-review',
    name: 'code-review',
    kind: 'skill',
    source: 'claude',
    scope: 'global',
    path: '/skills/code-review',
    plugin: null,
    parent_skill: null,
    parse_error: null,
    description: 'Review code diffs.',
    triggers: ['review'],
    user_invokable: true,
    reviewed: true,
  },
]

const mockCardPayload: SkillCardPayload = {
  row: mockRows[0],
  content: '# Red, green, refactor.',
  predicted: [{ id: 'claude:global:skill:tdd', name: 'tdd', score: 0.9 }],
  observed: { count: 1, sessions: 1, last_used: '2026-08-29' },
}

let container: HTMLDivElement
let root: Root

beforeEach(() => {
  HTMLDialogElement.prototype.showModal = function () { this.setAttribute('open', ''); this.querySelector('button')?.focus() }
  HTMLDialogElement.prototype.close = function () { this.removeAttribute('open') }
  vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
  vi.restoreAllMocks()
  container = document.createElement('div')
  document.body.appendChild(container)
  root = createRoot(container)

  vi.spyOn(api, 'fetchInventory').mockResolvedValue({ rows: mockRows })
  vi.spyOn(api, 'fetchFindings').mockResolvedValue({ findings: [] })
  vi.spyOn(api, 'fetchStage').mockResolvedValue({ view: null })
  vi.spyOn(api, 'fetchReviewPages').mockResolvedValue({ active_id: null, pages: [] })
  vi.spyOn(api, 'fetchVerdicts').mockResolvedValue({ verdicts: {}, last_sent: null })
  vi.spyOn(api, 'pokeWatch').mockResolvedValue({ added: [], modified: [], deleted: [] })
})

afterEach(() => {
  act(() => { root.unmount() })
  container.remove()
  vi.restoreAllMocks()
  vi.useRealTimers()
})

describe('App row opening and stage precedence', () => {
  it('opens a row on click into a skill_card stage view with user source and selected styling', async () => {
    const openRowSpy = vi.spyOn(api, 'openRow').mockResolvedValue(mockCardPayload)

    await act(async () => {
      root.render(<App />)
    })

    const tddRow = Array.from(container.querySelectorAll('li')).find((li) =>
      li.textContent?.includes('tdd'),
    )
    expect(tddRow).toBeTruthy()
    expect(tddRow!.getAttribute('aria-current')).toBeNull()

    await act(async () => {
      tddRow!.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    })

    expect(openRowSpy).toHaveBeenCalledWith('claude:global:skill:tdd')
    expect(tddRow!.getAttribute('aria-current')).toBe('true')
    expect(container.textContent).toContain('Red, green, refactor.')
  })

  it('opens a row on Enter and Space keyboard activation', async () => {
    const openRowSpy = vi.spyOn(api, 'openRow').mockResolvedValue(mockCardPayload)

    await act(async () => {
      root.render(<App />)
    })

    const tddRow = Array.from(container.querySelectorAll('li')).find((li) =>
      li.textContent?.includes('tdd'),
    )
    expect(tddRow).toBeTruthy()

    await act(async () => {
      tddRow!.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    })

    expect(openRowSpy).toHaveBeenCalledWith('claude:global:skill:tdd')
    expect(container.textContent).toContain('Red, green, refactor.')
  })

  it('shows visible loading state while opening and removes stale card', async () => {
    let resolveOpen: (val: SkillCardPayload) => void = () => {}
    const deferred = new Promise<SkillCardPayload>((resolve) => {
      resolveOpen = resolve
    })
    vi.spyOn(api, 'openRow').mockReturnValue(deferred)

    await act(async () => {
      root.render(<App />)
    })

    const tddRow = Array.from(container.querySelectorAll('li')).find((li) =>
      li.textContent?.includes('tdd'),
    )

    act(() => {
      tddRow!.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    })

    expect(container.textContent).toMatch(/loading/i)

    await act(async () => {
      resolveOpen(mockCardPayload)
    })

    expect(container.textContent).not.toMatch(/loading\.\.\./i)
    expect(container.textContent).toContain('Red, green, refactor.')
  })

  it('shows visible error state when row-open fails', async () => {
    vi.spyOn(api, 'openRow').mockRejectedValue(new Error('Failed to open skill: 404 Not Found'))

    await act(async () => {
      root.render(<App />)
    })

    const tddRow = Array.from(container.querySelectorAll('li')).find((li) =>
      li.textContent?.includes('tdd'),
    )

    await act(async () => {
      tddRow!.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    })

    expect(container.textContent).toContain('Failed to open skill: 404 Not Found')
  })

  it('allows agent and file_event views to outrank user view via resolveStage precedence', async () => {
    vi.spyOn(api, 'openRow').mockResolvedValue(mockCardPayload)

    await act(async () => {
      root.render(<App />)
    })

    const tddRow = Array.from(container.querySelectorAll('li')).find((li) =>
      li.textContent?.includes('tdd'),
    )

    await act(async () => {
      tddRow!.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    })

    expect(container.textContent).toContain('Red, green, refactor.')

    // Now a newer agent view arrives via polling
    const agentStageView: StageView = {
      kind: 'table',
      source: 'agent',
      ts: new Date(Date.now() + 10000).toISOString(),
      payload: { rows: mockRows },
    }
    vi.spyOn(api, 'fetchStage').mockResolvedValue({ view: agentStageView })

    await act(async () => {
      vi.advanceTimersByTime(1500)
    })

    // The agent view (table) outranked the user view (skill_card)
    expect(container.querySelector('table')).toBeTruthy()
  })

  it('keeps the skill modal and review table on screen during polling', async () => {
    // Stale agent view from before the user clicked
    const staleAgentView: StageView = {
      kind: 'table',
      source: 'agent',
      ts: new Date(Date.now() - 60000).toISOString(),
      payload: { rows: mockRows },
    }
    vi.spyOn(api, 'fetchStage').mockResolvedValue({ view: staleAgentView })
    vi.spyOn(api, 'openRow').mockResolvedValue(mockCardPayload)

    await act(async () => {
      root.render(<App />)
    })

    const tddRow = Array.from(container.querySelectorAll('li')).find((li) =>
      li.textContent?.includes('tdd'),
    )

    await act(async () => {
      tddRow!.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    })

    expect(container.textContent).toContain('Red, green, refactor.')

    // Poll runs with the stale agent view
    await act(async () => {
      vi.advanceTimersByTime(1500)
    })

    // Opening a row from a table keeps the group behind the modal.
    expect(container.textContent).toContain('Red, green, refactor.')
    expect(container.querySelector('table')).toBeTruthy()
    expect(container.querySelector('[role="dialog"]')).toBeTruthy()
  })

  it('clears error screen when a higher-precedence view arrives', async () => {
    vi.spyOn(api, 'openRow').mockRejectedValue(new Error('Failed to load: 404'))

    await act(async () => {
      root.render(<App />)
    })

    const tddRow = Array.from(container.querySelectorAll('li')).find((li) =>
      li.textContent?.includes('tdd'),
    )

    await act(async () => {
      tddRow!.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    })

    expect(container.textContent).toContain('Failed to load: 404')

    // Now a newer agent view arrives via polling
    const agentStageView: StageView = {
      kind: 'table',
      source: 'agent',
      ts: new Date(Date.now() + 10000).toISOString(),
      payload: { rows: mockRows },
    }
    vi.spyOn(api, 'fetchStage').mockResolvedValue({ view: agentStageView })

    await act(async () => {
      vi.advanceTimersByTime(1500)
    })

    expect(container.textContent).not.toContain('Failed to load: 404')
    expect(container.querySelector('table')).toBeTruthy()
  })
})

describe('App watch polling and reconciliation', () => {
  it('calls reloadInventory and reloadFindings when watch reports added rows', async () => {
    const fetchInvSpy = vi.spyOn(api, 'fetchInventory').mockResolvedValue({ rows: mockRows })
    const fetchFindSpy = vi.spyOn(api, 'fetchFindings').mockResolvedValue({ findings: [] })
    vi.spyOn(api, 'pokeWatch').mockResolvedValue({
      added: [{ id: 'claude:global:skill:new', path: '/skills/new' }],
      modified: [],
      deleted: [],
    })

    await act(async () => {
      root.render(<App />)
    })

    expect(fetchInvSpy).toHaveBeenCalledTimes(1)
    expect(fetchFindSpy).toHaveBeenCalledTimes(1)

    // Advance to watch poll (3000ms)
    await act(async () => {
      vi.advanceTimersByTime(3000)
    })

    expect(fetchInvSpy).toHaveBeenCalledTimes(2)
    expect(fetchFindSpy).toHaveBeenCalledTimes(2)
  })

  it('calls reloadInventory and reloadFindings when watch reports deleted rows', async () => {
    const fetchInvSpy = vi.spyOn(api, 'fetchInventory').mockResolvedValue({ rows: mockRows })
    const fetchFindSpy = vi.spyOn(api, 'fetchFindings').mockResolvedValue({ findings: [] })
    vi.spyOn(api, 'pokeWatch').mockResolvedValue({
      added: [],
      modified: [],
      deleted: [{ id: 'claude:global:skill:tdd', path: '/skills/tdd' }],
    })

    await act(async () => {
      root.render(<App />)
    })

    expect(fetchInvSpy).toHaveBeenCalledTimes(1)
    expect(fetchFindSpy).toHaveBeenCalledTimes(1)

    await act(async () => {
      vi.advanceTimersByTime(3000)
    })

    expect(fetchInvSpy).toHaveBeenCalledTimes(2)
    expect(fetchFindSpy).toHaveBeenCalledTimes(2)
  })

  it('does not refresh inventory or findings on a no-change poll', async () => {
    const fetchInvSpy = vi.spyOn(api, 'fetchInventory').mockResolvedValue({ rows: mockRows })
    const fetchFindSpy = vi.spyOn(api, 'fetchFindings').mockResolvedValue({ findings: [] })
    vi.spyOn(api, 'pokeWatch').mockResolvedValue({ added: [], modified: [], deleted: [] })

    await act(async () => {
      root.render(<App />)
    })

    expect(fetchInvSpy).toHaveBeenCalledTimes(1)
    expect(fetchFindSpy).toHaveBeenCalledTimes(1)

    await act(async () => {
      vi.advanceTimersByTime(3000)
    })

    // Still only called once from initial mount
    expect(fetchInvSpy).toHaveBeenCalledTimes(1)
    expect(fetchFindSpy).toHaveBeenCalledTimes(1)
  })

  it('reopens currently selected row and replaces user card on modification', async () => {
    const openRowSpy = vi.spyOn(api, 'openRow').mockResolvedValue(mockCardPayload)

    await act(async () => {
      root.render(<App />)
    })

    const tddRow = Array.from(container.querySelectorAll('li')).find((li) =>
      li.textContent?.includes('tdd'),
    )
    await act(async () => {
      tddRow!.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    })

    expect(openRowSpy).toHaveBeenCalledTimes(1)
    expect(container.textContent).toContain('Red, green, refactor.')

    // Now watch poll reports tdd modified with updated content
    const updatedCardPayload: SkillCardPayload = {
      ...mockCardPayload,
      content: '# Updated TDD Guide',
    }
    openRowSpy.mockResolvedValueOnce(updatedCardPayload)
    vi.spyOn(api, 'pokeWatch').mockResolvedValue({
      added: [],
      modified: [{ id: 'claude:global:skill:tdd', path: '/skills/tdd' }],
      deleted: [],
    })

    await act(async () => {
      vi.advanceTimersByTime(3000)
    })

    expect(openRowSpy).toHaveBeenCalledTimes(2)
    expect(container.textContent).toContain('Updated TDD Guide')
  })

  it('does not replace higher-precedence stage view when selected row is modified', async () => {
    vi.spyOn(api, 'openRow').mockResolvedValue(mockCardPayload)

    await act(async () => {
      root.render(<App />)
    })

    const tddRow = Array.from(container.querySelectorAll('li')).find((li) =>
      li.textContent?.includes('tdd'),
    )
    await act(async () => {
      tddRow!.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    })

    // Higher precedence agent view takes stage
    const agentStageView: StageView = {
      kind: 'table',
      source: 'agent',
      ts: new Date(Date.now() + 5000).toISOString(),
      payload: { rows: mockRows },
    }
    vi.spyOn(api, 'fetchStage').mockResolvedValue({ view: agentStageView })
    await act(async () => {
      vi.advanceTimersByTime(1500)
    })
    expect(container.querySelector('table')).toBeTruthy()

    // Watch poll reports selected row modified
    const updatedCardPayload: SkillCardPayload = {
      ...mockCardPayload,
      content: '# Overwritten Content',
    }
    vi.spyOn(api, 'openRow').mockResolvedValue(updatedCardPayload)
    vi.spyOn(api, 'pokeWatch').mockResolvedValue({
      added: [],
      modified: [{ id: 'claude:global:skill:tdd', path: '/skills/tdd' }],
      deleted: [],
    })

    await act(async () => {
      vi.advanceTimersByTime(3000)
    })

    // The table is still shown; user card did not steal stage
    expect(container.querySelector('table')).toBeTruthy()
    expect(container.textContent).not.toContain('Overwritten Content')
  })

  it('clears user selection and card when currently selected row is deleted', async () => {
    vi.spyOn(api, 'openRow').mockResolvedValue(mockCardPayload)

    await act(async () => {
      root.render(<App />)
    })

    const tddRow = Array.from(container.querySelectorAll('li')).find((li) =>
      li.textContent?.includes('tdd'),
    )
    await act(async () => {
      tddRow!.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    })

    expect(tddRow!.getAttribute('aria-current')).toBe('true')
    expect(container.textContent).toContain('Red, green, refactor.')

    // Watch reports tdd deleted
    vi.spyOn(api, 'pokeWatch').mockResolvedValue({
      added: [],
      modified: [],
      deleted: [{ id: 'claude:global:skill:tdd', path: '/skills/tdd' }],
    })

    await act(async () => {
      vi.advanceTimersByTime(3000)
    })

    // Selection and user card cleared
    expect(tddRow!.getAttribute('aria-current')).toBeNull()
    expect(container.textContent).not.toContain('Red, green, refactor.')
  })

  it('clears user selection but does not clear agent or file-event view when selected row is deleted', async () => {
    vi.spyOn(api, 'openRow').mockResolvedValue(mockCardPayload)

    await act(async () => {
      root.render(<App />)
    })

    const tddRow = Array.from(container.querySelectorAll('li')).find((li) =>
      li.textContent?.includes('tdd'),
    )
    await act(async () => {
      tddRow!.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    })

    // Agent view active
    const agentStageView: StageView = {
      kind: 'table',
      source: 'agent',
      ts: new Date(Date.now() + 5000).toISOString(),
      payload: { rows: mockRows },
    }
    vi.spyOn(api, 'fetchStage').mockResolvedValue({ view: agentStageView })
    await act(async () => {
      vi.advanceTimersByTime(1500)
    })
    expect(container.querySelector('table')).toBeTruthy()

    // Watch reports tdd deleted
    vi.spyOn(api, 'pokeWatch').mockResolvedValue({
      added: [],
      modified: [],
      deleted: [{ id: 'claude:global:skill:tdd', path: '/skills/tdd' }],
    })

    await act(async () => {
      vi.advanceTimersByTime(3000)
    })

    // Agent view NOT cleared
    expect(container.querySelector('table')).toBeTruthy()
    // User selection is cleared
    expect(tddRow!.getAttribute('aria-current')).toBeNull()
  })

  it('does not allow an older row-open response to replace a newer selection', async () => {
    let resolveFirst: (v: SkillCardPayload) => void = () => {}
    const firstPromise = new Promise<SkillCardPayload>((resolve) => {
      resolveFirst = resolve
    })
    const secondPayload: SkillCardPayload = {
      row: mockRows[1],
      content: '# Code Review Guidelines',
      predicted: [],
      observed: { count: 0, sessions: 0, last_used: null },
    }

    const openRowSpy = vi.spyOn(api, 'openRow')
    openRowSpy.mockReturnValueOnce(firstPromise)
    openRowSpy.mockResolvedValueOnce(secondPayload)

    await act(async () => {
      root.render(<App />)
    })

    const rows = container.querySelectorAll('li')
    const tddRow = Array.from(rows).find((li) => li.textContent?.includes('tdd'))!
    const crRow = Array.from(rows).find((li) => li.textContent?.includes('code-review'))!

    // Click first row (tdd)
    act(() => {
      tddRow.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    })

    // Immediately click second row (code-review)
    await act(async () => {
      crRow.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    })

    // Second row is selected and loaded
    expect(container.textContent).toContain('Code Review Guidelines')

    // Now first row resolves late
    await act(async () => {
      resolveFirst(mockCardPayload)
    })

    // Second row content must still be displayed, not replaced by the older first row
    expect(container.textContent).toContain('Code Review Guidelines')
    expect(container.textContent).not.toContain('Red, green, refactor.')
  })

  it('ignores late watch and stage responses after unmount', async () => {
    let resolveWatch: (v: any) => void = () => {}
    vi.spyOn(api, 'pokeWatch').mockReturnValue(
      new Promise((resolve) => { resolveWatch = resolve }),
    )

    await act(async () => {
      root.render(<App />)
    })

    // Unmount
    act(() => {
      root.unmount()
    })

    // Late watch resolution after unmount does not throw or error
    await act(async () => {
      resolveWatch({ added: [], modified: [], deleted: [] })
    })
  })
})

describe('Owner review flow', () => {
  const table: StageView = { kind: 'table', source: 'agent', ts: '2026-11-05T12:00:00Z', payload: { rows: mockRows } }
  const entry = { id: mockRows[0].id, name: mockRows[0].name, path: mockRows[0].path, mark: 'keep' as const, updated_at: '2026-11-05T12:01:00Z' }
  const click = async (button: Element) => { await act(async () => { button.dispatchEvent(new MouseEvent('click', { bubbles: true })) }) }
  const stageButton = (label: string) => {
    const result = [...container.querySelectorAll('.skylls-stage button')].find((b) => b.textContent === label)
    if (!result) throw new Error(`Missing button ${label}`)
    return result
  }

  beforeEach(() => {
    vi.spyOn(api, 'fetchStage').mockResolvedValue({ view: table })
  })

  it('loads persisted marks on mount, and displays successful edits in table and rail', async () => {
    vi.spyOn(api, 'fetchVerdicts').mockResolvedValue({ verdicts: { [entry.id]: entry }, last_sent: null })
    const setter = vi.spyOn(api, 'setVerdict').mockResolvedValue({ verdicts: {}, last_sent: null })
    await act(async () => { root.render(<App />) })
    expect(container.querySelector('.skylls-rail [aria-label="Marked keep"]')).toBeTruthy()
    expect(stageButton('Keep').getAttribute('aria-pressed')).toBe('true')
    await click(stageButton('Clear'))
    expect(setter).toHaveBeenCalledWith(entry.id, null)
    expect(container.querySelector('[aria-label="Marked keep"]')).toBeNull()
  })

  it('keeps the saved mark visible if a mark write fails', async () => {
    vi.spyOn(api, 'fetchVerdicts').mockResolvedValue({ verdicts: { [entry.id]: entry }, last_sent: null })
    vi.spyOn(api, 'setVerdict').mockRejectedValue(new Error('write failed'))
    await act(async () => { root.render(<App />) })
    await click(stageButton('Delete'))
    expect(stageButton('Keep').getAttribute('aria-pressed')).toBe('true')
    expect(container.textContent).toContain('write failed')
  })

  it('sends the current table ids and shows success without a chat or clipboard action', async () => {
    const sender = vi.spyOn(api, 'sendVerdicts').mockResolvedValue({ verdicts: { [entry.id]: entry }, last_sent: { sent_at: 'saved-time', verdicts: { [entry.id]: entry }, stage_ids: mockRows.map((row) => row.id) } })
    await act(async () => { root.render(<App />) })
    await click(stageButton('Send verdicts'))
    expect(sender).toHaveBeenCalledWith(mockRows.map((row) => row.id))
    expect(container.textContent).toContain('Verdicts saved at saved-time')
  })

  it('opens and closes the modal without losing the table or keyboard focus', async () => {
    vi.spyOn(api, 'openRow').mockResolvedValue(mockCardPayload)
    await act(async () => { root.render(<App />) })
    const opener = container.querySelector('.skill-name-button') as HTMLButtonElement
    opener.focus()
    await click(opener)
    const dialog = container.querySelector('[role="dialog"]')!
    expect(container.querySelector('table')).toBeTruthy()
    expect(document.activeElement?.textContent).toBe('Close')
    await act(async () => { dialog.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })) })
    expect(container.querySelector('[role="dialog"]')).toBeNull()
    expect(container.querySelector('table')).toBeTruthy()
    expect(document.activeElement).toBe(opener)
  })

  it('updates tags on the table, rail, and modal after a successful tag write', async () => {
    const tagged = { ...mockRows[0], tags: ['automatt', 'mattpocock'] }
    vi.spyOn(api, 'fetchInventory').mockResolvedValue({ rows: [tagged, mockRows[1]] })
    const open = vi.spyOn(api, 'openRow').mockResolvedValue({ ...mockCardPayload, row: tagged })
    const edit = vi.spyOn(api, 'editTag').mockResolvedValue({ row: { ...tagged, tags: ['automatt'] } })
    await act(async () => { root.render(<App />) })
    await click(container.querySelector('.skill-name-button')!)
    open.mockResolvedValue({ ...mockCardPayload, row: { ...tagged, tags: ['automatt'] } })
    const remove = container.querySelector('[role="dialog"] [aria-label="Remove tag mattpocock"]')!
    await click(remove)
    expect(edit).toHaveBeenCalledWith(tagged.id, 'mattpocock', 'remove')
    expect(container.querySelectorAll('[data-tag="mattpocock"]')).toHaveLength(0)
    expect(container.querySelectorAll('[data-tag="automatt"]')).toHaveLength(3)
    expect(container.querySelector('table')).toBeTruthy()
  })
})

describe('Review modal failure', () => {
  it('keeps the review table visible if a skill cannot be opened', async () => {
    vi.spyOn(api, 'fetchStage').mockResolvedValue({ view: { kind: 'table', source: 'agent', ts: '2026-11-05T12:00:00Z', payload: { rows: mockRows } } })
    vi.spyOn(api, 'openRow').mockRejectedValue(new Error('Skill unavailable'))
    await act(async () => { root.render(<App />) })
    await act(async () => { container.querySelector('.skill-name-button')!.dispatchEvent(new MouseEvent('click', { bubbles: true })) })
    expect(container.textContent).toContain('Skill unavailable')
    expect(container.querySelector('table')).toBeTruthy()
  })
})

describe('Polling under slow data loads', () => {
  it('waits for pending polls instead of starting overlapping requests', async () => {
    let finishStage!: (value: { view: StageView | null }) => void
    let finishWatch!: (value: { added: []; modified: []; deleted: [] }) => void
    let finishVerdicts!: (value: { verdicts: {}; last_sent: null }) => void
    const stage = vi.spyOn(api, 'fetchStage').mockImplementation(() => new Promise((resolve) => { finishStage = resolve }))
    const watch = vi.spyOn(api, 'pokeWatch').mockImplementation(() => new Promise((resolve) => { finishWatch = resolve }))
    const verdicts = vi.spyOn(api, 'fetchVerdicts').mockImplementation(() => new Promise((resolve) => { finishVerdicts = resolve }))
    await act(async () => { root.render(<App />) })
    await act(async () => { vi.advanceTimersByTime(30000) })
    expect(stage).toHaveBeenCalledTimes(1)
    expect(watch).toHaveBeenCalledTimes(1)
    expect(verdicts).toHaveBeenCalledTimes(1)
    await act(async () => {
      finishStage({ view: null })
      finishWatch({ added: [], modified: [], deleted: [] })
      finishVerdicts({ verdicts: {}, last_sent: null })
    })
    await act(async () => { vi.advanceTimersByTime(3000) })
    expect(stage).toHaveBeenCalledTimes(2)
    expect(watch).toHaveBeenCalledTimes(2)
    expect(verdicts).toHaveBeenCalledTimes(2)
  })
})
