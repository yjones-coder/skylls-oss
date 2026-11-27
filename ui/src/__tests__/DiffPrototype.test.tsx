import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { DiffPrototype } from '../components/DiffPrototype'

let container: HTMLDivElement
let root: Root
const payload = { left: { label: 'live-left', content: 'old instruction' }, right: { label: 'live-right', content: 'new instruction' } }
beforeEach(() => {
  window.history.replaceState({}, '', '/')
  container = document.createElement('div')
  document.body.append(container)
  root = createRoot(container)
})
afterEach(() => { act(() => root.unmount()); container.remove() })
function click(label: string) {
  const button = Array.from(container.querySelectorAll('button')).find(b => b.textContent === label || b.getAttribute('aria-label') === label)!
  act(() => button.click())
}
describe('diff layout comparison', () => {
  it('starts with the live diff and cycles all layouts with buttons and keyboard', () => {
    act(() => root.render(<DiffPrototype payload={payload} />))
    expect(container.textContent).toContain('old instruction')
    expect(container.textContent).not.toContain('Wrangler')
    click('Next variant')
    expect(container.textContent).toContain('Side-by-Side Split Diff')
    expect(window.location.search).toBe('?variant=B')
    act(() => window.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true })))
    expect(container.textContent).toContain('Hunk-Card Review Stream')
    click('Mark Reviewed')
    expect(container.querySelector('[aria-pressed="true"]')).toBeTruthy()
    click('Next variant')
    expect(container.textContent).toContain('Unified Diff')
    click('Show full file')
    expect(container.textContent).toContain('Full File View')
  })
  it('aligns unchanged lines after an insertion', () => {
    window.history.replaceState({}, '', '/?variant=B')
    act(() => root.render(<DiffPrototype payload={{ left: {label: 'left', content: 'a\nb\nc'}, right: {label: 'right', content: 'a\nnew\nb\nc'} }} />))
    expect(container.querySelectorAll('[data-diff="equal"]')).toHaveLength(6)
    expect(container.querySelectorAll('[data-diff="insert"]')).toHaveLength(1)
    expect(container.querySelectorAll('[data-diff="delete"]')).toHaveLength(0)
  })
  it('clears hunk review marks when choosing a different comparison', () => {
    window.history.replaceState({}, '', '/?variant=C')
    act(() => root.render(<DiffPrototype />))
    click('Mark Reviewed')
    click('TDD Refactor')
    expect(container.querySelector('[aria-pressed="true"]')).toBeNull()
  })
  it('does not intercept arrow keys while editing or using an open modal', () => {
    act(() => root.render(<DiffPrototype payload={payload} />))
    const input = document.createElement('input')
    container.append(input); input.focus()
    act(() => input.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true })))
    expect(window.location.search).toBe('')
  })
  it('shows an explicit identical-files state', () => {
    act(() => root.render(<DiffPrototype payload={{left: payload.left, right: payload.left}} />))
    expect(container.textContent).toContain('No changes.')
  })
})
