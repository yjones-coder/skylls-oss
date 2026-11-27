import { useEffect, useState } from 'react';
import { fetchJson } from '../api';

type Expectation = { id: string; name: string; intent: 'keep' | 'retire'; preferred: string; candidates: string[]; remove: string[]; excluded: string[] };
type Evidence = { id: string; path: string; target: string | null; link: string | null; fingerprint: string | null; problem: string | null; disabled: boolean; managed: boolean };
type Row = Expectation & { cells: Record<string, { status: string; evidence: Evidence[] }> };
type Operation = { kind: string; path: string; target?: string; reason: string; harness?: string; items?: { name: string; path: string; plugin: string | null }[] };
type Plan = { id: string; status: string; blocked: string[]; operations: Operation[] };
type Transaction = { id: string; at: string; status: string; error?: string; operations: Operation[] };
export type SanitisationData = { revision: number; expectations: Expectation[]; targets: string[]; harnesses: string[]; import_preview: Expectation[]; plans: Plan[]; transactions: Transaction[]; runs: { id: string; at: string; clean: boolean; errors: string[]; roots: { path: string; harness: string }[]; rows: Row[] }[] };
export type SanitisationClient = { load: () => Promise<SanitisationData>; command: (value: Record<string, unknown>) => Promise<SanitisationData> };
const live: SanitisationClient = {
  load: () => fetchJson('/api/sanitisation'),
  command: value => fetchJson('/api/sanitisation', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(value) }),
};
const harnesses = ['codex', 'claude', 'grok', 'hermes'];
export default function Sanitisation({ preview = false, client = live }: { preview?: boolean; client?: SanitisationClient }) {
  const [data, setData] = useState<SanitisationData | null>(null);
  const [draft, setDraft] = useState<Expectation[] | null>(null);
  const [targets, setTargets] = useState<string[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [approval, setApproval] = useState<string | null>(null);
  const [dirty, setDirty] = useState(false);
  const [filter, setFilter] = useState('');
  const [newName, setNewName] = useState('');
  useEffect(() => {
    if (preview) return;
    let active = true;
    client.load().then(next => { if (active) { setData(next); setTargets(next.targets.length ? next.targets : next.harnesses); } }).catch(err => { if (active) setError(err.message); });
    return () => { active = false; };
  }, [client, preview]);
  async function run(value: Record<string, unknown>) {
    setBusy(true); setError('');
    try {
      const next = await client.command(value); setData(next); setApproval(null);
      if (value.action === 'save') { setDraft(null); setDirty(false); setSelected([]); }
      return true;
    } catch (err) { setError((err as Error).message); return false; }
    finally { setBusy(false); }
  }
  async function reload() {
    setBusy(true);
    try {
      const next = await client.load();
      setData(next);
      if (!dirty) setTargets(next.targets.length ? next.targets : next.harnesses);
      setApproval(null);
      setError('');
    } catch (err) { setError((err as Error).message); }
    finally { setBusy(false); }
  }
  if (preview) return <div className="ws-empty"><h2>Sanitisation</h2><p>Open the local workspace to check your skills. This sample preview does not access skill files.</p></div>;
  if (!data) return <div role={error ? 'alert' : 'status'} className="ws-empty">{error || 'Loading sanitisation checklist…'}{error && <button disabled={busy} onClick={() => void reload()}>Reload latest</button>}</div>;
  const expectations = draft ?? data.expectations;
  const latest = data.runs.at(-1);
  const plan = data.plans.at(-1);
  const currentRun = latest && !dirty && draft === null ? latest : null;
  const visible = expectations.filter(row => row.name.toLowerCase().includes(filter.toLowerCase()));
  function update(id: string, patch: Partial<Expectation>) { setDraft(expectations.map(row => row.id === id ? { ...row, ...patch } : row)); setDirty(true); }
  return <div className="ws-sanitisation">
    <p>Review the cut, check harness access, then approve exact repairs. Archives and history stay outside live discovery.</p>
    {error && <p role="alert" className="ws-error">{error}<button disabled={busy} onClick={() => void reload()}>Reload latest</button></p>}
    <div className="ws-toolbar">
      <button disabled={busy} onClick={() => { setDraft(data.import_preview); setDirty(true); }}>Import latest saved verdicts ({data.import_preview.length} skills)</button>
      <button disabled={busy || !expectations.length || !targets.length} onClick={() => void run({ action: 'save', revision: data.revision, expectations, targets })}>Confirm checklist</button>
      <button disabled={busy || dirty || draft !== null || !data.expectations.length} onClick={() => void run({ action: 'scan' })}>Run check</button>
      <label>Find a skill<input value={filter} onChange={event => setFilter(event.target.value)}/></label>
    </div>
    <form className="ws-toolbar" onSubmit={event => { event.preventDefault(); if (!newName.trim() || expectations.some(row => row.name === newName.trim())) return; setDraft([...expectations, { id: crypto.randomUUID(), name: newName.trim(), intent: 'keep', preferred: '', candidates: [], remove: [], excluded: [] }]); setNewName(''); setDirty(true); }}><label>Skill missing from the saved cut<input value={newName} onChange={e => setNewName(e.target.value)} placeholder="Skill or broken-link name"/></label><button disabled={busy || !newName.trim()}>Add to checklist</button></form>
    <fieldset disabled={busy}><legend>Target harnesses</legend><div className="ws-toolbar">{harnesses.map(h => <label key={h}><input type="checkbox" checked={targets.includes(h)} onChange={() => { setTargets(targets.includes(h) ? targets.filter(x => x !== h) : [...targets, h]); setDirty(true); }}/>{h}{!data.harnesses.includes(h) && ' (not installed here)'}</label>)}</div></fieldset>
    {(dirty || draft !== null) && <p className="ws-notice">Review and confirm this checklist before running repairs. Keep/Delete marks describe intentions; they do not prove files were removed.</p>}
    {currentRun && <div role="status" className="ws-notice"><strong>{currentRun.clean ? 'Verified clean within checked scope' : 'Check needs attention'}</strong> · {new Date(currentRun.at).toLocaleString()}<details><summary>Checked locations and limitations</summary>{currentRun.roots.map((root, i) => <p key={i}>{root.harness}: <code>{root.path}</code></p>)}<p>This check covers these local locations and saved configuration. Running sessions, command-line overrides and other machines are not checked.</p></details>{currentRun.errors.map((value, i) => <p key={i}>{value}</p>)}</div>}
    <div className="ws-table-scroll" role="region" aria-label="Sanitisation results" tabIndex={0}><table className="ws-table"><thead><tr><th>Select</th><th>Skill and intention</th>{targets.map(h => <th key={h}>{h}</th>)}</tr></thead><tbody>{visible.map(row => {
      const result = currentRun?.rows.find(r => r.id === row.id);
      return <tr key={row.id}><td><input aria-label={`Repair ${row.name}`} type="checkbox" checked={selected.includes(row.id)} onChange={() => setSelected(selected.includes(row.id) ? selected.filter(id => id !== row.id) : [...selected, row.id])}/></td><td><strong>{row.name}</strong><label>Intention<select value={row.intent} onChange={e => update(row.id, { intent: e.target.value as Expectation['intent'] })}><option value="keep">Keep preferred version</option><option value="retire">Retire skill</option></select></label>{row.intent === 'keep' && <label>Preferred location<input value={row.preferred} list={`preferred-${row.id}`} placeholder="Choose or paste an absolute skill directory" onChange={e => update(row.id, { preferred: e.target.value })}/><datalist id={`preferred-${row.id}`}>{row.candidates.map(path => <option key={path} value={path}/>)}</datalist></label>}<details><summary>{row.remove.length} unwanted locations</summary><textarea aria-label={`Unwanted locations for ${row.name}`} rows={3} value={row.remove.join('\n')} onChange={e => update(row.id, { remove: e.target.value.split('\n').filter(Boolean) })}/></details></td>{targets.map(h => <td key={h}><strong>{result?.cells[h]?.status ?? 'Not checked'}</strong><label><input type="checkbox" checked={row.excluded.includes(h)} onChange={() => update(row.id, { excluded: row.excluded.includes(h) ? row.excluded.filter(x => x !== h) : [...row.excluded, h] })}/>Intentional exception</label>{result?.cells[h]?.evidence.map(item => <details key={item.id}><summary>{item.disabled ? 'Disabled' : item.problem ?? (item.link ? 'Linked folder' : 'Copy')}{item.managed ? ' · managed source' : ''}</summary><code className="ws-path">{item.path}</code>{item.link && <p>Link text: <code>{item.link}</code></p>}{item.target && <p>Resolved target: <code>{item.target}</code></p>}<p>{item.fingerprint ? `Content version ${item.fingerprint.slice(0, 12)}` : 'Content version unverified'}</p>{item.managed && <p>Use the harness native disable or removal control. Cache files are not edited.</p>}</details>)}</td>)}</tr>;
    })}</tbody></table></div>
    {!expectations.length && <p className="ws-empty">Import the latest saved cut decisions to start. Missing files remain in the checklist.</p>}
    <div className="ws-selection-bar"><span>{selected.length} selected skills</span><button disabled={busy || dirty || draft !== null || !selected.length} onClick={() => void run({ action: 'preview', ids: selected })}>Preview repairs</button></div>
    {plan && <section className="ws-source-card" aria-label="Repair preview"><h2>Repair preview</h2>{plan.operations.map((op, i) => <p key={i}><strong>{op.kind}</strong> <code>{op.path}</code>{op.target && <> → <code>{op.target}</code></>}<small>{op.reason}</small>{op.items?.map(item => <small key={item.path}>Set {op.harness} visibility off for {item.plugin ? `${item.plugin}:` : ''}{item.name} at <code>{item.path}</code></small>)}</p>)}{plan.blocked.map((value, i) => <p role="alert" key={i}>{value}</p>)}{!plan.operations.length && <p>No applicable repairs.</p>}<p>Removed directories go into recoverable quarantine. Removing a link leaves its target intact.</p>{plan.status === 'preview' && <><label><input type="checkbox" checked={approval === plan.id} onChange={e => setApproval(e.target.checked ? plan.id : null)}/>I approve these exact changes</label><button disabled={busy || dirty || draft !== null || plan.blocked.length > 0 || !plan.operations.length || approval !== plan.id} onClick={() => void run({ action: 'apply', id: plan.id })}>Apply approved repairs and verify</button></>}</section>}
    {data.transactions.length > 0 && <section aria-label="Repair history"><h2>Repair history and recovery</h2>{[...data.transactions].reverse().map(tx => <article className="ws-source-card" key={tx.id}><strong>{tx.status}</strong> · {new Date(tx.at).toLocaleString()}<p>{tx.operations.length} operations</p>{tx.error && <p role="alert">{tx.error}</p>}<button disabled={busy || tx.status === 'undone'} onClick={() => void run({ action: 'undo', id: tx.id })}>Undo this batch</button></article>)}</section>}
  </div>;
}
