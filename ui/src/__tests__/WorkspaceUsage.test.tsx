import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import Workspace from '../workspace/Workspace'
import { createPreviewClient } from '../workspace/preview'
import type { WorkspaceClient, Usage } from '../workspace/model'
import cases from '../../../tests/fixtures/usage-cases.json'
let container: HTMLDivElement
let root: Root
beforeEach(() => {
  localStorage.clear(); sessionStorage.clear()
  vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
  container = document.createElement('div'); document.body.append(container); root = createRoot(container)
})
afterEach(() => { act(() => root.unmount()); container.remove(); vi.restoreAllMocks(); vi.useRealTimers() })
async function click(element: Element) { await act(async () => (element as HTMLElement).click()) }
function button(text: string) { return [...container.querySelectorAll('button')].find(b => b.textContent === text)! }
async function select(element: HTMLSelectElement, value: string) { await act(async () => { element.value = value; element.dispatchEvent(new Event('change', { bubbles: true })) }) }
async function fixtureClient() {
  const client = createPreviewClient()
  const data = await client.load('all')
  const template = data.rows[0]
  data.rows = cases.map(item => ({ ...template, id: item.name, name: item.name, path: `/fixtures/${item.name}`, usage: item.usage as Usage }))
  data.sets = []
  return { ...client, load: vi.fn(async (period: string) => { void period; return structuredClone(data) }), detail: vi.fn(async (id: string) => ({ row: data.rows.find(r => r.id === id)!, content: '# Fixture', files: ['SKILL.md'], copies: [] })) } satisfies WorkspaceClient
}
function rowNames() { return [...container.querySelectorAll('.ws-skill-link')].map(el => el.textContent) }
it('sorts the counts shown, with name-only use above lower location totals and unknowns last', async () => {
  const client = await fixtureClient()
  await act(async () => root.render(<Workspace client={client}/>))
  await select(container.querySelector('[aria-label="Sort skills"]')!, 'usage')
  expect(rowNames()).toEqual(['name-only', 'location-primary', 'retained-use', 'partial-positive', 'complete-zero', 'disabled', 'empty-unattributed', 'partial-empty', 'unavailable'])
  const row = [...container.querySelectorAll('tbody tr')].find(tr => tr.textContent?.includes('name-only'))!
  expect(row.textContent).toContain('Name only, location unknown')
})
it.each(['used', 'unused', 'unavailable'] as const)('filters %s using the same evidence scope as displayed counts', async (filter) => {
  const client = await fixtureClient()
  await act(async () => root.render(<Workspace client={client}/>))
  await click(button('Filters'))
  const labels = { used: 'Recorded use', unused: 'No recorded use', unavailable: 'Incomplete or unavailable tracking' }
  const label = [...container.querySelectorAll('label')].find(el => el.textContent === labels[filter])!
  await click(label.querySelector('input')!)
  expect(rowNames()).toEqual(cases.filter(item => item.expected[filter]).map(item => item.name).sort())
})
it('uses selected-period counts and name-only last use without moving the review', async () => {
  const client = await fixtureClient()
  const data = await client.load('all')
  const periods = {
    all: { agent: 5, last: '2026-10-03T12:00:00+00:00' },
    '7': { agent: 1, last: '2026-10-06T12:00:00+00:00' },
    '30': { agent: 2, last: '2026-10-05T12:00:00+00:00' },
    '90': { agent: 3, last: '2026-10-04T12:00:00+00:00' },
  }
  client.load.mockImplementation(async period => {
    const next = structuredClone(data)
    const usage = next.rows.find(row => row.id === 'name-only')!.usage
    const selected = periods[period as keyof typeof periods]
    usage.name_only = { human: 0, agent: selected.agent, unknown: 0, last_used: selected.last }
    return next
  })
  await act(async () => root.render(<Workspace client={client}/>))
  await click([...container.querySelectorAll('.ws-skill-link')].find(el => el.textContent === 'name-only')!)
  await click(button('Usage'))
  expect(container.querySelector('.ws-inspector')?.textContent).toContain(`Last use (name only): ${new Date('2026-10-03T12:00:00+00:00').toLocaleString()}`)
  const period = container.querySelector('.ws-inspector select') as HTMLSelectElement
  for (const value of ['7', '30', '90', 'all']) {
    await select(period, value)
    expect(client.load).toHaveBeenCalledWith(value)
    expect(container.querySelector('.ws-inspector h2')?.textContent).toContain('name-only')
    const selected = periods[value as keyof typeof periods]
    expect(container.querySelector(`.ws-inspector [aria-label="Agent ${selected.agent}, name-only history"]`)).toBeTruthy()
    expect(container.querySelector('.ws-inspector')?.textContent).toContain(`Last use (name only): ${new Date(selected.last).toLocaleString()}`)
  }
})
it('defers changed live usage results while preserving drafts, pins and exclusions', async () => {
  const client = await fixtureClient()
  const data = await client.load('all')
  data.sets = [{ id: 'live-use', name: 'Used skills', purpose: '', notes: '', kind: 'live', ids: [], rules: { usage: ['used'] }, pinned: ['disabled'], excluded: ['location-primary'], revision: 1, updated_at: '', author: 'You' }]
  client.load.mockImplementation(async () => structuredClone(data))
  await act(async () => root.render(<Workspace client={client}/>))
  await click(container.querySelectorAll('.ws-nav-primary button')[1])
  await click(container.querySelector('.ws-set-card')!)
  expect(rowNames()).toEqual(['disabled', 'name-only', 'partial-positive', 'retained-use'])
  await click([...container.querySelectorAll('.ws-skill-link')].find(el => el.textContent === 'name-only')!)
  await click(button('Review'))
  const textarea = container.querySelector('.ws-inspector textarea') as HTMLTextAreaElement
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!.call(textarea, 'Keep this draft')
    textarea.dispatchEvent(new Event('input', { bubbles: true }))
  })
  data.rows.find(row => row.id === 'name-only')!.usage = { human: null, agent: null, unknown: null, last_used: null, coverage: 'Name-only history', source_coverage: 'Available', evidence_scope: 'name-only', attribution: 'Location unknown', name_only: { human: 0, agent: 0, unknown: 0, last_used: null } }
  await act(async () => { vi.advanceTimersByTime(4000) })
  expect(button('Update results')).toBeTruthy()
  expect(rowNames()).toContain('name-only')
  expect(textarea.value).toBe('Keep this draft')
  await click(button('Update results'))
  expect(rowNames()).toEqual(['disabled', 'partial-positive', 'retained-use'])
  expect(container.querySelector('h1')?.textContent).toBe('Used skills')
  expect(textarea.value).toBe('Keep this draft')
})
