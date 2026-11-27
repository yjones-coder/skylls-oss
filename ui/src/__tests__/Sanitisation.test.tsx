// @vitest-environment jsdom
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import Sanitisation, { type SanitisationClient, type SanitisationData } from '../workspace/Sanitisation';
let container: HTMLDivElement, root: Root;
const expectation = { id: 'one', name: 'full-loop', intent: 'keep' as const, preferred: '/shared/full-loop', candidates: ['/shared/full-loop'], remove: ['/old/full-loop'], excluded: [] };
let data: SanitisationData, client: SanitisationClient;
beforeEach(() => {
  (globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;
  container = document.createElement('div'); document.body.append(container); root = createRoot(container);
  data = { revision: 0, expectations: [], targets: [], harnesses: ['claude'], import_preview: [expectation], plans: [], transactions: [], runs: [] };
  client = { load: vi.fn(async () => structuredClone(data)), command: vi.fn(async value => {
    if (value.action === 'save') { data.expectations = value.expectations as typeof data.expectations; data.targets = value.targets as string[]; }
    return structuredClone(data);
  }) };
});
afterEach(async () => { await act(async () => root.unmount()); container.remove(); });
async function mount(preview = false) { await act(async () => root.render(<Sanitisation client={client} preview={preview}/>)); }
function button(text: string) { return [...container.querySelectorAll('button')].find(b => b.textContent?.includes(text))!; }
async function click(element: Element) { await act(async () => (element as HTMLElement).click()); }
it('imports saved intentions for confirmation without starting a repair', async () => {
  await mount(); await click(button('Import latest'));
  expect(container.textContent).toContain('full-loop');
  expect((button('Run check') as HTMLButtonElement).disabled).toBe(true);
  expect(client.command).not.toHaveBeenCalled();
  await click(button('Confirm checklist'));
  expect(client.command).toHaveBeenCalledWith(expect.objectContaining({ action: 'save', expectations: [expectation], targets: ['claude'] }));
  expect((button('Run check') as HTMLButtonElement).disabled).toBe(false);
});
it('requires exact-change approval before applying a preview', async () => {
  data.expectations = [expectation]; data.targets = ['claude'];
  data.plans = [{ id: 'plan', status: 'preview', blocked: [], operations: [{ kind: 'link', path: '/claude/full-loop', target: '/shared/full-loop', reason: 'Restore access' }] }];
  await mount();
  expect((button('Apply approved') as HTMLButtonElement).disabled).toBe(true);
  const check = [...container.querySelectorAll('label')].find(l => l.textContent?.includes('I approve'))!.querySelector('input')!;
  await click(check); await click(button('Apply approved'));
  expect(client.command).toHaveBeenCalledWith({ action: 'apply', id: 'plan' });
});
it('keeps blocked repairs disabled even when approved', async () => {
  data.plans = [{ id: 'plan', status: 'preview', blocked: ['Preferred source would be removed'], operations: [{ kind: 'remove', path: '/shared/full-loop', reason: 'Remove' }] }];
  await mount(); await click([...container.querySelectorAll('label')].find(l => l.textContent?.includes('I approve'))!.querySelector('input')!);
  expect((button('Apply approved') as HTMLButtonElement).disabled).toBe(true);
  expect(container.textContent).toContain('Preferred source would be removed');
});
it('preserves the checklist draft after a failed save', async () => {
  await mount(); await click(button('Import latest'));
  vi.mocked(client.command).mockRejectedValueOnce(Error('Concurrent edit: reload'));
  await click(button('Confirm checklist'));
  expect(container.textContent).toContain('Concurrent edit: reload');
  expect(container.textContent).toContain('full-loop');
});
it('reloads a concurrent revision without losing the draft', async () => {
  await mount(); await click(button('Import latest'));
  vi.mocked(client.command).mockRejectedValueOnce(Error('Checklist changed. Reload before saving.'));
  await click(button('Confirm checklist'));
  data.revision = 4;
  await click(button('Reload latest'));
  expect(container.querySelector('[role="alert"]')).toBeNull();
  expect(container.textContent).toContain('full-loop');
  await click(button('Confirm checklist'));
  expect(client.command).toHaveBeenLastCalledWith(expect.objectContaining({ action: 'save', revision: 4, expectations: [expectation] }));
});
it('sample preview never calls the local service', async () => {
  await mount(true);
  expect(client.load).not.toHaveBeenCalled();
  expect(client.command).not.toHaveBeenCalled();
});
