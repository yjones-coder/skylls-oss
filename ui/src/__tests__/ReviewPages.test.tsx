import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from '../App'
import * as api from '../api'
import type { InventoryRow, ReviewPagesData, SkillCardPayload, StageView, VerdictMap } from '../types'

const ads: InventoryRow[] = Array.from({ length: 57 }, (_, i) => ({
  id: `agents:global:skill:ads-${i}`, name: `ads-${i}`, kind: 'skill', source: 'agents', scope: 'global',
  path: `/skills/ads-${i}`, plugin: null, parent_skill: null, parse_error: null, description: 'Ads review', triggers: [], user_invokable: true,
}))
const intro: InventoryRow = { ...ads[0], id: 'agents:global:skill:intro', name: 'intro', path: '/home/user/.agents/skills/intro' }
const card: SkillCardPayload = { row: intro, content: '# Intro instructions', predicted: [], observed: { count: 0, sessions: 0, last_used: null } }
const page = { id: 'ads-page', created_at: '2026-11-05T12:00:00Z', updated_at: '2026-11-05T12:00:00Z', ids: ads.map(r => r.id), rows: ads }
let saved: ReviewPagesData
let marks: VerdictMap
let container: HTMLDivElement
let root: Root

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
  saved = { active_id: page.id, pages: [structuredClone(page)] }
  marks = {}
  HTMLDialogElement.prototype.showModal = function () { this.setAttribute('open', ''); this.querySelector('button')?.focus() }
  HTMLDialogElement.prototype.close = function () { this.removeAttribute('open') }
  vi.spyOn(api, 'fetchInventory').mockResolvedValue({ rows: [...ads, intro] })
  vi.spyOn(api, 'fetchFindings').mockResolvedValue({ findings: [] })
  vi.spyOn(api, 'pokeWatch').mockResolvedValue({ added: [], modified: [], deleted: [] })
  vi.spyOn(api, 'fetchStage').mockResolvedValue({ view: null })
  vi.spyOn(api, 'fetchReviewPages').mockImplementation(async () => structuredClone(saved))
  vi.spyOn(api, 'selectReviewPage').mockImplementation(async id => { saved.active_id = id; return structuredClone(saved) })
  vi.spyOn(api, 'fetchVerdicts').mockImplementation(async () => ({ verdicts: structuredClone(marks), last_sent: null }))
  vi.spyOn(api, 'setVerdict').mockImplementation(async (id, mark) => {
    const row = [...ads, intro].find(r => r.id === id)!
    if (mark) marks[id] = { id, name: row.name, path: row.path, mark, updated_at: 'now' }
    else delete marks[id]
    return { verdicts: structuredClone(marks), last_sent: null }
  })
  vi.spyOn(api, 'openRow').mockImplementation(async id => ({ ...card, row: [...ads, intro].find(r => r.id === id)! }))
  vi.spyOn(api, 'fetchComparison').mockImplementation(async (left, right) => {
    const side = (id: string) => ({ row: saved.pages.flatMap(page => page.rows).find(row => row.id === id) ?? [...ads, intro].find(row => row.id === id)!,
      content: `# Instructions for ${id}`, read_error: null })
    return { left: side(left), right: side(right) }
  })
  container = document.createElement('div'); document.body.append(container); root = createRoot(container)
})

function reviewRow(index: number) { return review().querySelectorAll('tbody tr')[index] }
async function selectDiff(index: number) { await click(buttonIn(reviewRow(index), 'Select for diff')) }
function selectedDiff(index: number) { return buttonIn(reviewRow(index), 'Select for diff').getAttribute('aria-pressed') }

describe('review-page comparison', () => {
  it('selects one row without opening or fetching a comparison', async () => {
    await mount(); await selectDiff(0)
    expect(selectedDiff(0)).toBe('true')
    expect(reviewRow(0).textContent).toContain('Left')
    expect([...review().querySelectorAll('button')].some(button => button.textContent === 'Compare')).toBe(false)
    expect(container.querySelector('dialog')).toBeNull()
    expect(api.fetchComparison).not.toHaveBeenCalled()
    await selectDiff(0)
    expect(selectedDiff(0)).toBe('false')
  })

  it('opens two bodies over the same marked page, then keeps selection and focus after closing', async () => {
    saved.pages[0].rows[0].file_mtime = '2026-10-20T12:13:14Z'
    saved.pages[0].rows[0].tested_date = '2026-10-19'
    await mount(); await click(buttonIn(firstRow(), 'Keep'))
    const mounted = review()
    await selectDiff(0); await selectDiff(1)
    expect(container.querySelector('dialog')).toBeNull()
    const compare = buttonIn(review(), 'Compare')
    compare.focus(); await click(compare)
    const modal = container.querySelector('dialog')!
    expect(api.fetchComparison).toHaveBeenCalledWith(ads[0].id, ads[1].id)
    expect(api.openRow).not.toHaveBeenCalled()
    expect(modal.textContent).toContain(`Instructions for ${ads[0].id}`)
    expect(modal.textContent).toContain(`Instructions for ${ads[1].id}`)
    expect(modal.querySelector('.comparison-metadata')?.textContent).toContain('agents')
    expect(modal.querySelector('time')?.getAttribute('datetime')).toBe('2026-10-20T12:13:14.000Z')
    expect(modal.textContent).toContain('tested_date: 2026-10-19')
    expect(modal.querySelector('.diff-prototype-split')?.children).toHaveLength(2)
    expect(review()).toBe(mounted)
    expect(buttonIn(firstRow(), 'Keep').getAttribute('aria-pressed')).toBe('true')
    await click(buttonIn(modal, 'Close'))
    expect(container.querySelector('dialog')).toBeNull()
    expect(review()).toBe(mounted)
    expect(buttonIn(firstRow(), 'Keep').getAttribute('aria-pressed')).toBe('true')
    expect(selectedDiff(0)).toBe('true'); expect(selectedDiff(1)).toBe('true')
    expect(document.activeElement).toBe(compare)
    await click(buttonIn(review(), 'Compare'))
    expect(api.fetchComparison).toHaveBeenLastCalledWith(ads[0].id, ads[1].id)
  })

  it('replaces only the right side on a third selection', async () => {
    await mount(); await selectDiff(0); await selectDiff(1); await selectDiff(2)
    expect(selectedDiff(0)).toBe('true')
    expect(selectedDiff(1)).toBe('false')
    expect(selectedDiff(2)).toBe('true')
    await click(buttonIn(review(), 'Compare'))
    expect(api.fetchComparison).toHaveBeenCalledWith(ads[0].id, ads[2].id)
  })

  it('clears each side in place, fills the empty side, and clears both selections', async () => {
    await mount(); await selectDiff(0); await selectDiff(1); await selectDiff(0)
    expect(reviewRow(1).textContent).toContain('Right')
    expect(selectedDiff(1)).toBe('true')
    await selectDiff(2); await selectDiff(1)
    expect(reviewRow(2).textContent).toContain('Left')
    expect(selectedDiff(1)).toBe('false')
    await selectDiff(0)
    await click(buttonIn(review(), 'Compare'))
    expect(api.fetchComparison).toHaveBeenCalledWith(ads[2].id, ads[0].id)
    await click(buttonIn(container.querySelector('dialog')!, 'Close'))
    await click(buttonIn(review(), 'Clear comparison'))
    expect(selectedDiff(0)).toBe('false'); expect(selectedDiff(2)).toBe('false')
    expect(container.querySelector('.compare-button')).toBeNull()
  })

  it('compares the current row with its sibling, including sibling dates', async () => {
    saved.pages[0].rows[0].siblings = [{ id: ads[1].id, source: 'codex', path: '/skills/copy', tags: [], body_differs: true,
      file_mtime: '2026-10-22T09:00:00Z', tested_date: '2026-10-20' }]
    await mount(); await selectDiff(2)
    const sibling = firstRow().querySelector('.sibling-list li')!
    expect(sibling.querySelector('time')?.textContent).toBe(new Date('2026-10-22T09:00:00Z').toLocaleString())
    expect(sibling.textContent).toContain('tested_date: 2026-10-20')
    await click(buttonIn(sibling, 'Compare with this row'))
    expect(api.fetchComparison).toHaveBeenCalledWith(ads[0].id, ads[1].id)
    expect(selectedDiff(0)).toBe('true'); expect(selectedDiff(1)).toBe('true'); expect(selectedDiff(2)).toBe('false')
  })

  it('compares from a skill modal sibling and returns to the marked review page', async () => {
    vi.mocked(api.openRow).mockResolvedValueOnce({ ...card, row: ads[0], siblings: [
      { id: ads[1].id, source: 'codex', path: '/skills/copy', tags: [], body_differs: true },
    ] })
    await mount(); await click(buttonIn(firstRow(), 'Keep'))
    const mounted = review()
    await click(firstRow().querySelector('.skill-name-button')!)
    await click(buttonIn(container.querySelector('dialog')!, 'Compare with this row'))
    expect(container.querySelectorAll('dialog')).toHaveLength(1)
    expect(api.fetchComparison).toHaveBeenCalledWith(ads[0].id, ads[1].id)
    await click(buttonIn(container.querySelector('dialog')!, 'Close'))
    expect(review()).toBe(mounted)
    expect(buttonIn(firstRow(), 'Keep').getAttribute('aria-pressed')).toBe('true')
  })

  it('keeps the comparison and page mounted through stage diffs, watch changes and file-event notices', async () => {
    await mount(); await click(buttonIn(firstRow(), 'Keep')); await selectDiff(0); await selectDiff(1)
    await click(buttonIn(review(), 'Compare'))
    const mounted = review(), modal = container.querySelector('dialog')
    const diff: StageView = { kind: 'diff', source: 'agent', ts: 'later', payload: { left: { label: 'old', content: 'old' }, right: { label: 'new', content: 'new' } } }
    vi.mocked(api.fetchStage).mockResolvedValue({ view: diff }); await tick()
    vi.mocked(api.pokeWatch).mockResolvedValue({ added: [], deleted: [], modified: [{ id: ads[0].id, path: ads[0].path }] })
    vi.mocked(api.fetchStage).mockResolvedValue({ view: { ...diff, source: 'file_event', ts: 'latest' } }); await tick()
    expect(container.querySelector('.review-file-notice')).not.toBeNull()
    expect(container.querySelector('dialog')).toBe(modal)
    expect(review()).toBe(mounted)
    expect(buttonIn(firstRow(), 'Keep').getAttribute('aria-pressed')).toBe('true')
    expect(selectedDiff(0)).toBe('true'); expect(selectedDiff(1)).toBe('true')
    expect(api.fetchComparison).toHaveBeenCalledTimes(1)
  })

  it('shows local modification time with UTC ISO description and tested_date beside it', async () => {
    const fileTime = '2026-11-01T15:04:03Z'
    saved.pages[0].rows[0].file_mtime = fileTime
    saved.pages[0].rows[0].tested_date = '2026-10-31'
    await mount()
    const cell = firstRow().querySelectorAll('td')[2]
    const time = cell.querySelector('time')!
    expect(time.textContent).toBe(new Date(fileTime).toLocaleString())
    expect(time.getAttribute('datetime')).toBe(new Date(fileTime).toISOString())
    expect(document.getElementById(time.getAttribute('aria-describedby')!)?.textContent).toBe(new Date(fileTime).toISOString())
    expect(time.parentElement?.textContent).toContain('tested_date: 2026-10-31')
  })

  it('shows time unavailable for a missing file and leaves selection and marks usable', async () => {
    saved.pages[0].rows[0].file_mtime = null
    saved.pages[0].rows[0].read_error = 'File not found'
    await mount()
    expect(firstRow().querySelectorAll('td')[2].textContent).toBe('time unavailable')
    await click(buttonIn(firstRow(), 'Keep')); await selectDiff(0)
    expect(buttonIn(firstRow(), 'Keep').getAttribute('aria-pressed')).toBe('true')
    expect(selectedDiff(0)).toBe('true')
  })

  it('uses current payload dates in the skill modal header', async () => {
    vi.mocked(api.openRow).mockResolvedValueOnce({ ...card, row: { ...ads[0], file_mtime: '2026-11-02T01:02:03Z', tested_date: '2026-10-30' } })
    await mount(); await click(firstRow().querySelector('.skill-name-button')!)
    const header = container.querySelector('dialog header')!
    expect(header.querySelector('time')?.getAttribute('datetime')).toBe('2026-11-02T01:02:03.000Z')
    expect(header.textContent).toContain('tested_date: 2026-10-30')
  })

  it('shows a comparison failure and preserves selections for retry', async () => {
    vi.mocked(api.fetchComparison).mockRejectedValueOnce(new Error('offline'))
    await mount(); await selectDiff(0); await selectDiff(1); await click(buttonIn(review(), 'Compare'))
    expect(container.querySelector('dialog [role="alert"]')?.textContent).toBe('offline')
    await click(buttonIn(container.querySelector('dialog')!, 'Close'))
    await click(buttonIn(review(), 'Compare'))
    expect(container.querySelector('dialog')?.textContent).toContain(`Instructions for ${ads[0].id}`)
  })

  it('ignores a response after closing the loading modal', async () => {
    let finish!: (value: Awaited<ReturnType<typeof api.fetchComparison>>) => void
    vi.mocked(api.fetchComparison).mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    await mount(); await selectDiff(0); await selectDiff(1); await click(buttonIn(review(), 'Compare'))
    expect(container.querySelector('dialog [role="status"]')?.textContent).toContain('Loading')
    await click(buttonIn(container.querySelector('dialog')!, 'Close'))
    const side = { row: ads[0], content: 'Late content', read_error: null }
    await act(async () => finish({ left: side, right: side }))
    expect(container.querySelector('dialog')).toBeNull()
    expect(selectedDiff(0)).toBe('true')
  })

  it('clears comparison when changing saved pages', async () => {
    addPage(); await mount(); await selectDiff(0); await selectDiff(1)
    await select('intro-page'); await select('ads-page')
    expect(selectedDiff(0)).toBe('false'); expect(selectedDiff(1)).toBe('false')
  })
})
afterEach(() => { act(() => root.unmount()); container.remove(); vi.restoreAllMocks(); vi.useRealTimers() })
async function mount() { await act(async () => root.render(<App />)) }
async function tick() { await act(async () => { vi.advanceTimersByTime(1500) }) }
async function click(button: Element) { await act(async () => { (button as HTMLElement).click() }) }
function buttonIn(scope: Element, label: string) {
  const button = [...scope.querySelectorAll('button')].find(b => b.textContent === label)
  if (!button) throw new Error(`Missing ${label}`)
  return button
}
function review() { return container.querySelector('.review-page')! }
function firstRow() { return review().querySelector('tbody tr')! }
function addPage() {
  saved.pages.push({ ...page, id: 'intro-page', ids: [intro.id], rows: [intro] })
}
async function select(id: string) {
  await act(async () => {
    const select = container.querySelector('select')!
    select.value = id; select.dispatchEvent(new Event('change', { bubbles: true }))
  })
}

describe('saved review pages', () => {
  it.each(['agent', 'file_event'] as const)('shows 57 ads rows above an intro %s card on load and polling', async source => {
    vi.mocked(api.fetchStage).mockResolvedValue({ view: { kind: 'skill_card', source, ts: '2026-11-05T13:00:00Z', payload: card } })
    await mount()
    const mounted = review()
    expect(mounted.querySelectorAll('tbody tr')).toHaveLength(57)
    expect(buttonIn(firstRow(), 'Keep')).toBeTruthy()
    expect(buttonIn(firstRow(), 'Delete')).toBeTruthy()
    expect(buttonIn(firstRow(), 'Clear')).toBeTruthy()
    expect(container.querySelector('.skylls-stage')?.textContent).not.toContain('Intro instructions')
    await tick()
    expect(review()).toBe(mounted)
    expect(container.querySelector('.skylls-rail.is-collapsed')).toBeNull()
  })

  it('keeps the mounted page and marks through diff and file-event updates and notice dismissal', async () => {
    await mount()
    await click(buttonIn(firstRow(), 'Keep'))
    const mounted = review()
    const diff: StageView = { kind: 'diff', source: 'agent', ts: '2026-11-05T13:00:00Z', payload: { left: { label: 'old', content: 'old' }, right: { label: 'new', content: 'new' } } }
    vi.mocked(api.fetchStage).mockResolvedValue({ view: diff }); await tick()
    expect(review()).toBe(mounted)
    vi.mocked(api.fetchStage).mockResolvedValue({ view: {kind: 'skill_card', source: 'file_event', ts: '2026-11-05T14:00:00Z', payload: card} }); await tick()
    await click(container.querySelector('[aria-label="Dismiss file change notice"]')!)
    await tick()
    expect(container.querySelector('.review-file-notice')).toBeNull()
    expect(review()).toBe(mounted)
    expect(buttonIn(firstRow(), 'Keep').getAttribute('aria-pressed')).toBe('true')
  })

  it('opens intro from the rail and closes it without losing page marks', async () => {
    await mount(); await click(buttonIn(firstRow(), 'Keep'))
    const mounted = review()
    const railIntro = [...container.querySelectorAll('.skylls-rail li')].find(li => li.textContent?.includes('intro'))!
    await click(railIntro)
    const modal = container.querySelector('dialog')!
    expect(modal.textContent).toContain('Intro instructions')
    await click(buttonIn(modal, 'Delete'))
    expect(marks[intro.id].mark).toBe('delete')
    await click(buttonIn(modal, 'Close'))
    expect(container.querySelector('dialog')).toBeNull()
    expect(review()).toBe(mounted)
    expect(buttonIn(firstRow(), 'Keep').getAttribute('aria-pressed')).toBe('true')
  })

  it('shares Keep, Delete, and Clear between row and modal', async () => {
    await mount()
    await click(firstRow().querySelector('.skill-name-button')!)
    const modal = container.querySelector('dialog')!
    await click(buttonIn(modal, 'Keep'))
    expect(buttonIn(firstRow(), 'Keep').getAttribute('aria-pressed')).toBe('true')
    await click(buttonIn(modal, 'Delete'))
    expect(buttonIn(firstRow(), 'Delete').getAttribute('aria-pressed')).toBe('true')
    await click(buttonIn(modal, 'Clear'))
    expect(buttonIn(firstRow(), 'Delete').getAttribute('aria-pressed')).toBe('false')
    expect(marks[ads[0].id]).toBeUndefined()
  })

  it('retains a second presented page and restores the selected page on a fresh app load without a stage', async () => {
    await mount(); await click(buttonIn(firstRow(), 'Keep'))
    addPage(); saved.active_id = 'intro-page'; await tick()
    expect(container.querySelectorAll('option')).toHaveLength(2)
    await select('ads-page')
    expect(api.selectReviewPage).toHaveBeenCalledWith('ads-page')
    expect(saved.active_id).toBe('ads-page')
    act(() => root.unmount()); root = createRoot(container)
    await mount()
    expect(container.querySelector('select')?.value).toBe('ads-page')
    expect(review().querySelectorAll('tbody tr')).toHaveLength(57)
    expect(buttonIn(firstRow(), 'Keep').getAttribute('aria-pressed')).toBe('true')
  })

  it('does not let an older page poll overwrite a saved selection', async () => {
    addPage(); await mount()
    let finish!: (value: ReviewPagesData) => void
    const old = structuredClone(saved)
    vi.mocked(api.fetchReviewPages).mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    await tick(); await select('intro-page')
    await act(async () => finish(old))
    expect(container.querySelector('select')?.value).toBe('intro-page')
    expect(review().textContent).toContain('intro')
  })

  it('opens a rail skill in the modal while the saved pages are still loading', async () => {
    let finish!: (value: ReviewPagesData) => void
    vi.mocked(api.fetchReviewPages).mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    await mount()
    const railIntro = [...container.querySelectorAll('.skylls-rail li')].find(li => li.textContent?.includes('intro'))!
    await click(railIntro)
    expect(container.querySelector('dialog')?.textContent).toContain('Intro instructions')
    await act(async () => finish(structuredClone(saved)))
    expect(container.querySelector('dialog')?.textContent).toContain('Intro instructions')
    expect(review().querySelectorAll('tbody tr')).toHaveLength(57)
  })

  it('disables marking the same row in the modal while a page mark is pending', async () => {
    let finish!: (value: apiResult) => void
    type apiResult = Awaited<ReturnType<typeof api.setVerdict>>
    vi.mocked(api.setVerdict).mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    await mount()
    act(() => { (buttonIn(firstRow(), 'Keep') as HTMLElement).click() })
    await click(firstRow().querySelector('.skill-name-button')!)
    const modal = container.querySelector('dialog')!
    expect((buttonIn(modal, 'Delete') as HTMLButtonElement).disabled).toBe(true)
    await act(async () => finish({ verdicts: {}, last_sent: null }))
    expect((buttonIn(modal, 'Delete') as HTMLButtonElement).disabled).toBe(false)
    await click(buttonIn(modal, 'Delete'))
    expect(buttonIn(firstRow(), 'Delete').getAttribute('aria-pressed')).toBe('true')
  })

  it('keeps the page and marks visible if loading or selecting pages fails', async () => {
    addPage(); await mount(); await click(buttonIn(firstRow(), 'Keep'))
    const mounted = review()
    vi.mocked(api.fetchReviewPages).mockRejectedValue(new Error('offline'))
    await tick()
    expect(review()).toBe(mounted)
    vi.mocked(api.selectReviewPage).mockRejectedValue(new Error('selection failed'))
    await select('intro-page')
    expect(container.querySelector('select')?.value).toBe('ads-page')
    expect(review()).toBe(mounted)
    expect(buttonIn(firstRow(), 'Keep').getAttribute('aria-pressed')).toBe('true')
  })

  it('shows unavailable saved IDs and sends page IDs despite an intro stage', async () => {
    saved.pages[0].ids.push('unavailable')
    vi.mocked(api.fetchStage).mockResolvedValue({ view: {kind: 'skill_card', source: 'file_event', ts: 'now', payload: card} })
    vi.spyOn(api, 'sendVerdicts').mockResolvedValue({ verdicts: {}, last_sent: {sent_at: 'saved-time', stage_ids: saved.pages[0].ids, verdicts: {}} })
    await mount()
    expect(review().textContent).toContain('Inventory row unavailable.')
    await click(buttonIn(review(), 'Send verdicts'))
    expect(api.sendVerdicts).toHaveBeenCalledWith(saved.pages[0].ids, page.id)
    expect(review().textContent).toContain('Verdicts saved at saved-time')
  })
})
