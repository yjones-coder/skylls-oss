import { useState } from 'react';
import type { Rules } from './model';
import { installationLabel, verdictLabel } from './model';
const groups = [
    ['sources', 'Scan source', ['claude', 'grok', 'agents', 'hermes', 'codex', 'plugin', 'local']],
    ['installation', 'Installation', ['exact', 'different', 'none', 'unknown']],
    ['verdicts', 'Verdict', ['unreviewed', 'needs-review', 'keep', 'delete']],
    ['findings', 'Findings', ['any', 'divergence', 'conflict', 'new']],
    ['usage', 'Usage', ['used', 'unused', 'unavailable']],
] as const;
const labels: Record<string, string> = { ...installationLabel, ...verdictLabel, any: 'Any open finding', used: 'Recorded use', unused: 'No recorded use', unavailable: 'Incomplete or unavailable tracking' };
export default function Filters({ rules, onChange }: {
    rules: Rules;
    onChange: (rules: Rules) => void;
}) {
    const [tagText, setTagText] = useState(rules.tags?.join(', ') ?? '');
    function toggle(key: keyof Rules, value: string) {
        const values = (rules[key] as string[] | undefined) ?? [];
        onChange({ ...rules, [key]: values.includes(value) ? values.filter(v => v !== value) : [...values, value] });
    }
    return <div className="ws-filter-panel">
    <p>Match every category. Match any selected value within a category.</p><p>Usage matches the displayed evidence scope. No recorded use requires complete coverage; missing or partial history is not zero.</p>
    <div className="ws-filter-groups">{groups.map(([key, title, choices]) => <fieldset key={key}><legend>{title}</legend>{choices.map(value => <label key={value}><input type="checkbox" checked={rules[key]?.includes(value) ?? false} onChange={() => toggle(key, value)}/>{labels[value] ?? value}</label>)}</fieldset>)}</div>
    <label>Within folder<input value={rules.folder ?? ''} onChange={event => onChange({ ...rules, folder: event.target.value })} placeholder="Folder path"/></label>
    <label>Tags (comma separated)<input value={tagText} onChange={event => { setTagText(event.target.value); onChange({ ...rules, tags: event.target.value.split(',').map(s => s.trim()).filter(Boolean) }); }}/></label>
    <button type="button" onClick={() => { setTagText(''); onChange({ text: rules.text }); }}>Clear filters</button>
  </div>;
}
