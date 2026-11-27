import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import Workspace from '../workspace/Workspace'
import { createPreviewClient } from '../workspace/preview'
import type { WorkspaceClient } from '../workspace/model'
let container: HTMLDivElement
let root: Root
let client: ReturnType<typeof createPreviewClient>
beforeEach(() => {
  localStorage.clear(); sessionStorage.clear()
  vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
  client = createPreviewClient()
  HTMLDialogElement.prototype.showModal = function () { this.setAttribute('open', '') }
  HTMLDialogElement.prototype.close = function () { this.removeAttribute('open') }
  container = document.createElement('div'); document.body.append(container); root = createRoot(container)
})
afterEach(() => { act(() => root.unmount()); container.remove(); vi.restoreAllMocks(); vi.useRealTimers() })
async function mount(value: WorkspaceClient = client) { await act(async () => root.render(<Workspace client={value} />)) }
function button(text: string, scope: ParentNode = container) { const result = [...scope.querySelectorAll('button')].find(value => value.textContent === text); if (!result) throw Error(`No button: ${text}`); return result }
async function click(element: Element) { await act(async () => { (element as HTMLElement).click() }) }
async function type(element: HTMLInputElement | HTMLTextAreaElement, text: string) { await act(async () => { const prototype = element.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype; Object.getOwnPropertyDescriptor(prototype, 'value')!.set!.call(element, text); element.dispatchEvent(new Event('input', { bubbles: true })) }) }
async function openTdd() { await click(container.querySelectorAll('.ws-skill-link')[3]) }
async function openSet() { await click(container.querySelectorAll('.ws-nav-primary button')[1]); await click(container.querySelectorAll('.ws-set-card')[0]) }
describe('manual audit workspace', () => {
  it('starts with Browse, all five sources, installation and honest usage states', async () => {
    await mount()
    expect(container.querySelector('h1')?.textContent).toBe('Browse skills')
    for (const source of ['.claude', '.grok', '.agents', '.hermes', '.codex']) expect(container.querySelector('.ws-nav-context')?.textContent).toContain(source)
    expect(container.textContent).toContain('Different version installed')
    expect(container.textContent).toContain('Unavailable')
    expect(container.querySelectorAll('tbody tr')).toHaveLength(6)
  })
  it('opens an inspector without selecting a location or replacing the list', async () => {
    await mount(); await openTdd()
    expect(container.querySelector('table')).toBeTruthy()
    expect(container.querySelector('[aria-label="Skill inspector"]')?.textContent).toContain('tdd')
    expect(container.textContent).toContain('0 selected locations')
    await click(button('Close', container.querySelector('.ws-inspector')!))
    expect(container.querySelector('.ws-inspector')).toBeNull()
  })
  it('shares a verdict between exact copies but leaves another version unreviewed', async () => {
    await mount(); await openTdd(); await click(button('Keep', container.querySelector('.ws-inspector')!))
    const data = await client.load('all')
    expect(data.rows.filter(row => row.review.mark === 'keep').map(row => row.id).sort()).toEqual(['tdd-agents', 'tdd-claude'])
    expect(data.rows.find(row => row.id === 'tdd-clone')?.review.mark).toBeNull()
  })
  it('adds selected locations to a saved set and leaves skill files alone', async () => {
    await mount()
    await click(container.querySelector('tbody input')!)
    await click(button('Add to set'))
    const select = container.querySelector('.ws-inline-action select') as HTMLSelectElement
    await act(async () => { select.value = 'sample-review'; select.dispatchEvent(new Event('change', { bubbles: true })) })
    await click(button('Add selected'))
    const data = await client.load('all')
    expect(data.sets[0].ids).toContain('new')
  })
  it('creates an empty named set and keeps notes after a failed save', async () => {
    await mount(); await click(container.querySelectorAll('.ws-nav-primary button')[1]); await click(button('New set'))
    const form = container.querySelector('dialog form')!
    const name = form.querySelector('input')!
    await type(name, 'My review')
    vi.spyOn(client, 'command').mockRejectedValueOnce(Error('Save failed'))
    await act(async () => { form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })) })
    expect(container.querySelector('dialog input')?.getAttribute('value')).toBe('My review')
    expect(container.querySelector('dialog')?.textContent).toContain('Save failed')
    await act(async () => { form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })) })
    expect((await client.load('all')).sets.find(set => set.name === 'My review')?.ids).toEqual([])
  })
  it('keeps search and selected location state when switching sections', async () => {
    await mount()
    await type(container.querySelector('.ws-search input')!, 'tdd')
    await click(container.querySelector('tbody input')!)
    await click(container.querySelectorAll('.ws-nav-primary button')[1])
    await click(container.querySelectorAll('.ws-nav-primary button')[0])
    expect((container.querySelector('.ws-search input') as HTMLInputElement).value).toBe('tdd')
    expect(container.textContent).toContain('1 selected locations')
    expect(container.querySelectorAll('tbody tr')).toHaveLength(3)
  })
  it('new agent pages never switch an open review', async () => {
    await mount(); await openSet()
    client.scenario('agent')
    await act(async () => { vi.advanceTimersByTime(4000) })
    expect(container.querySelector('h1')?.textContent).toBe('Skills to review')
    expect(container.querySelector('.ws-agent-notice')?.textContent).toContain('1 new agent page')
    await click(container.querySelector('.ws-agent-notice')!)
    expect(container.querySelector('h1')?.textContent).toBe('Agent views')
    expect(container.querySelector('.stage-diff')).toBeNull()
  })
  it('review notes remain editable after a failed save', async () => {
    await mount(); await openTdd(); await click(button('Review', container.querySelector('.ws-inspector')!))
    const textarea = container.querySelector('.ws-inspector textarea') as HTMLTextAreaElement
    await type(textarea, 'Keep this review draft')
    vi.spyOn(client, 'command').mockRejectedValueOnce(Error('Concurrent edit'))
    await click(button('Save review'))
    expect(textarea.value).toBe('Keep this review draft')
    expect(container.textContent).toContain('Concurrent edit')
  })
  it('sends only explicitly selected paths and does not start an agent', async () => {
    await mount(); await openSet(); await click(container.querySelector('tbody input')!); await click(button('Send request'))
    const dialog = container.querySelector('dialog')!
    expect(dialog.querySelectorAll('input:checked')).toHaveLength(1)
    await type(dialog.querySelector('textarea')!, 'Inspect this location')
    await act(async () => { dialog.querySelector('form')!.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })) })
    const request = (await client.load('all')).requests[0]
    expect(request.targets).toHaveLength(1)
    expect(request.status).toBe('waiting')
    expect(container.textContent).toContain('No agent has been started')
  })
  it('shows a missing member without dropping it from the set', async () => {
    client.scenario('missing'); await mount(); await openSet()
    expect(container.textContent).toContain('Location unavailable')
    expect(container.querySelectorAll('tbody tr')).toHaveLength(4)
  })
})

describe('usage refresh lifecycle', () => {
  it('offers refresh and retry with persisted status without moving the review', async () => {
    const command = vi.spyOn(client, 'command')
    const initial = await client.load('all')
    initial.usage_enabled = true
    initial.usage_refresh = { status: 'failed', last_success: '2026-11-06T12:00:00Z', error: 'Source access failed', sources: {} }
    vi.spyOn(client, 'load').mockResolvedValue(initial)
    await mount(); await openTdd(); await click(button('Usage'))
    expect(container.textContent).toContain('Source access failed')
    expect(container.textContent).toContain('Last successful refresh:')
    await click(button('Retry usage refresh'))
    expect(command).toHaveBeenCalledWith({ action: 'usage.refresh' }, 'all')
    expect(container.querySelector('[aria-label="Skill inspector"]')?.textContent).toContain('tdd')
  })
})
