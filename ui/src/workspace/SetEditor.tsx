import { useState } from 'react';
import Filters from './Filters';
import { matches } from './model';
import type { ReviewSet, Rules, WorkspaceData, Command } from './model';
export default function SetEditor({ existing, selected, data, onSave, onClose }: {
    existing?: ReviewSet;
    selected: string[];
    data: WorkspaceData;
    onSave: (command: Command) => Promise<boolean>;
    onClose: () => void;
}) {
    const [name, setName] = useState(existing?.name ?? '');
    const [purpose, setPurpose] = useState(existing?.purpose ?? '');
    const [notes, setNotes] = useState(existing?.notes ?? '');
    const [kind, setKind] = useState<'fixed' | 'live'>(existing?.kind ?? 'fixed');
    const [rules, setRules] = useState<Rules>(existing?.rules ?? {});
    const [saving, setSaving] = useState(false);
    const count = data.rows.filter(row => !row.missing && matches(row, rules, data.findings)).length;
    async function save(event: React.FormEvent) {
        event.preventDefault();
        setSaving(true);
        try {
            if (await onSave({ action: 'set.save', id: existing?.id, expected_revision: existing?.revision, name: name.trim(), purpose, notes, kind, rules, ids: existing?.ids ?? selected }))
                onClose();
        }
        finally {
            setSaving(false);
        }
    }
    return <form onSubmit={event => void save(event)} className="ws-editor">
    <header><div><p className="ws-eyebrow">Review set</p><h2>{existing ? 'Edit set' : 'Create a set'}</h2></div><button type="button" onClick={onClose}>Cancel</button></header>
    <label>Name<input autoFocus required maxLength={120} value={name} onChange={event => setName(event.target.value)} placeholder="Skills to review"/></label>
    <label>Purpose<input value={purpose} onChange={event => setPurpose(event.target.value)} placeholder="What do you want to check?"/></label>
    <label>Set type<select value={kind} disabled={Boolean(existing)} onChange={event => setKind(event.target.value as 'fixed' | 'live')}><option value="fixed">Fixed list</option><option value="live">Live saved search</option></select></label>
    <p>{kind === 'fixed' ? `${existing?.ids.length ?? selected.length} selected locations. You and the agent can add or remove members.` : 'Matching skills appear after a scan. Manual additions stay pinned.'}</p>
    {kind === 'live' && <><label>Match name or description<input value={rules.text ?? ''} onChange={event => setRules({ ...rules, text: event.target.value })}/></label><div onClick={event => { if ((event.target as HTMLElement).tagName === 'BUTTON')
        event.preventDefault(); }}><Filters rules={rules} onChange={setRules}/></div><p className="ws-match-count">{count} matching locations before pins and exclusions</p></>}
    <label>Set notes<textarea rows={4} value={notes} onChange={event => setNotes(event.target.value)}/></label>
    <footer><button className="ws-primary" disabled={saving || !name.trim()}>{saving ? 'Saving…' : 'Save set'}</button><span>Your notes stay here if saving fails.</span></footer>
  </form>;
}
