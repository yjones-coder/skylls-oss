import { useEffect, useRef, useState } from 'react';
import SkillContent from '../components/SkillContent';
import FileTime from '../components/FileTime';
import { usageProjection, installationLabel, verdictLabel, verdict } from './model';
import type { Detail, Review, SkillRow, WorkspaceClient, WorkspaceData, Command } from './model';
export function UsageNumbers({ row }: {
    row: SkillRow;
}) {
    const usage = usageProjection(row.usage);
    if (usage.total === null)
        return <span className="ws-muted">{row.usage.coverage}</span>;
    const suffix = usage.scope === 'name-only' ? ', name-only history' : '';
    return <span><span className="ws-usage-numbers"><span aria-label={`Human ${usage.human}${suffix}`}>{usage.human}</span><span aria-label={`Agent ${usage.agent}${suffix}`}>{usage.agent}</span><span aria-label={`Unknown ${usage.unknown}${suffix}`}>{usage.unknown}</span></span>{usage.scope === 'name-only' && <small>Name only, location unknown</small>}</span>;
}
export default function Inspector({ row, data, client, period, onPeriod, onSave, onClose, onCompare, onStep, expanded, onExpand }: {
    row: SkillRow;
    data: WorkspaceData;
    client: WorkspaceClient;
    period: string;
    onPeriod: (period: string) => void;
    onSave: (command: Command) => Promise<boolean>;
    onClose: () => void;
    onCompare: (left: string, right: string, version?: string) => void;
    onStep: (delta: number) => void;
    expanded: boolean;
    onExpand: () => void;
}) {
    const usage = usageProjection(row.usage);
    const [tab, setTab] = useState('Content');
    const [detail, setDetail] = useState<Detail | null>(null);
    const [error, setError] = useState('');
    const [file, setFile] = useState('SKILL.md');
    const [content, setContent] = useState('');
    const [raw, setRaw] = useState(false);
    const [draftKey] = useState(() => `skylls.review.draft:${row.id}:${row.fingerprint ?? 'unknown'}`);
    const [initialDraft] = useState<Review | null>(() => { try {
        return JSON.parse(sessionStorage.getItem(draftKey) ?? 'null');
    }
    catch {
        return null;
    } });
    const [draft, setDraft] = useState<Review>(initialDraft ?? row.review);
    const [dirty, setDirty] = useState(Boolean(initialDraft));
    const [busy, setBusy] = useState(false);
    const [saved, setSaved] = useState('');
    const [tagText, setTagText] = useState((initialDraft ?? row.review).tags.join(', '));
    useEffect(() => { if (dirty)
        sessionStorage.setItem(draftKey, JSON.stringify(draft));
    else
        sessionStorage.removeItem(draftKey); }, [dirty, draft, draftKey]);
    const request = useRef(0);
    const changed = detail && detail.row.fingerprint !== row.fingerprint;
    const conflicted = dirty && row.review.revision !== draft.revision;
    useEffect(() => { let cancelled = false; client.detail(row.id, period).then(value => { if (!cancelled) {
        setDetail(value);
        setContent(value.content);
    } }).catch(err => { if (!cancelled)
        setError(String(err.message)); }); return () => { cancelled = true; }; }, [client, row.id, period]);
    async function readFile(next: string) { const version = ++request.current; setFile(next); setError(''); try {
        const value = await client.file(row.id, next);
        if (version === request.current)
            setContent(value.content);
    }
    catch (err) {
        if (version === request.current)
            setError(String((err as Error).message));
    } }
    async function save(review: Review, keepDraft = false) { setBusy(true); setSaved(''); try {
        if (await onSave({ action: 'review.save', id: row.id, fingerprint: row.fingerprint, expected_revision: review.revision, review })) {
            if (keepDraft)
                setDraft(current => ({ ...current, revision: review.revision + 1, mark: review.mark }));
            else
                setDirty(false);
            setSaved('Saved');
        }
    }
    finally {
        setBusy(false);
    } }
    const shownReview = dirty ? draft : row.review;
    function edit(patch: Partial<Review>) { setDraft({ ...shownReview, ...patch }); setDirty(true); setSaved(''); }
    return <aside className={`ws-inspector${expanded ? ' expanded' : ''}`} aria-label="Skill inspector">
    <header className="ws-inspector-header"><div className="ws-toolbar"><button onClick={() => { onStep(-1); }} aria-label="Previous skill">←</button><button onClick={() => { onStep(1); }} aria-label="Next skill">→</button><h2>{row.name}</h2><span className="ws-spacer"/><button onClick={onExpand}>{expanded ? 'Restore list' : 'Expand'}</button><button onClick={() => { onClose(); }}>Close</button></div>
      <div className="ws-inspector-meta"><span>{row.source}</span><span className={`ws-badge ${row.installation}`}>{installationLabel[row.installation]}</span><span className={`ws-badge ${verdict(row)}`}>{verdictLabel[verdict(row)]}</span></div>
      <code className="ws-path ws-current-path" title={row.path}>{row.path}</code>
      <details className="ws-skill-details"><summary>Skill details</summary><p>{row.description}</p><code className="ws-path">{row.path}</code><small>Version {row.fingerprint?.slice(0, 12) ?? 'unavailable'}</small><FileTime {...row}/></details>
      <div className="ws-verdict-controls" aria-label="Verdict">{(['keep', 'delete', null] as const).map(mark => <button key={mark ?? 'clear'} aria-pressed={row.review.mark === mark} disabled={busy || row.missing || !row.fingerprint || Boolean(changed)} onClick={() => void save({ ...row.review, mark }, dirty)}>{mark === 'keep' ? 'Keep' : mark === 'delete' ? 'Delete' : 'Clear verdict'}</button>)}</div>
      {row.copies > 1 && <small>Verdict shared across {row.copies} identical copies.</small>}
      {row.previous_review && <p className="ws-notice">This version needs review. The previous verdict stays in its history.</p>}
      {row.parse_error && <p role="alert">Parse error: {row.parse_error}</p>}{row.missing && <p role="alert">This location is unavailable. Its set membership is preserved.</p>}
      {row.version_error && <p role="alert">Version comparison unavailable: {row.version_error}</p>}
      {changed && <p role="alert">Skill changed while open. Reopen it to review the current version. Your draft is retained.</p>}
      {conflicted && <p role="alert">Another writer changed this review. Your draft is kept. <button onClick={() => setDraft({ ...draft, revision: row.review.revision })}>Use latest revision with my draft</button></p>}
      <nav aria-label="Skill information">{['Content', 'Copies', 'Usage', 'Review'].map(value => <button key={value} aria-current={tab === value ? 'page' : undefined} onClick={() => setTab(value)}>{value}</button>)}</nav>
    </header>
    <div className="ws-inspector-body">
      {error && <p role="alert">{error}<button onClick={() => void readFile(file)}>Retry file</button></p>}
      {detail?.read_error && <p role="alert">{detail.read_error}</p>}
      {tab === 'Content' && <><div className="ws-toolbar"><label className="ws-grow"><span className="ws-sr">File</span><select aria-label="Skill file" value={file} onChange={event => void readFile(event.target.value)}>{(detail?.files.length ? detail.files : ['SKILL.md']).map(path => <option key={path}>{path}</option>)}</select></label><button aria-pressed={raw} onClick={() => setRaw(!raw)}>{raw ? 'Read rendered' : 'Read source'}</button></div>{!detail && !error ? <p role="status">Loading skill…</p> : raw ? <pre className="ws-source">{content}</pre> : <SkillContent content={content} collapseFrontmatter/>}</>}
      {tab === 'Copies' && <><h3>Copies and versions</h3>{(detail?.copies ?? data.rows.filter(r => r.name === row.name)).filter(r => r.id !== row.id).map(copy => <article className="ws-copy" key={copy.id}><strong>{copy.name}</strong><p>{copy.source} · {copy.installed ? 'Installed' : 'Discovered'}</p><code className="ws-path">{copy.path}</code><p>{!copy.fingerprint || !row.fingerprint ? 'Comparison unavailable' : copy.fingerprint === row.fingerprint ? 'Exact content match' : 'Different version'}</p><button disabled={copy.missing || row.missing} onClick={() => onCompare(row.id, copy.id)}>Compare this copy</button></article>)}{(detail?.copies.length ?? 0) <= 1 && <p>No other copies with this name were found.</p>}</>}
      {tab === 'Usage' && <><h3>Recorded invocations</h3><label>Period<select value={period} onChange={event => onPeriod(event.target.value)}><option value="all">All recorded history</option>{[7, 30, 90].map(days => <option value={String(days)} key={days}>Last {days} days</option>)}</select></label><div className="ws-usage-card"><div>Human · Agent · Unknown</div><UsageNumbers row={row}/></div><p>Last use{usage.scope === 'name-only' ? ' (name only)' : ''}: {usage.last_used ? new Date(usage.last_used).toLocaleString() : 'Not established'}</p><p>{row.usage.attribution}</p>{row.usage.name_only && <article className="ws-copy"><h3>Name-only history</h3><p>These records match the skill name. They cannot be assigned to this location or version.</p><p>Human: {row.usage.name_only.human} · Agent: {row.usage.name_only.agent} · Unknown: {row.usage.name_only.unknown}</p><p>Last recorded: {row.usage.name_only.last_used ?? 'Not established'}</p></article>}<p>Human means an explicit slash command. Agent means a proven agent-selected invocation. Reads alone do not count.</p><h3>Collection status</h3><p role="status">{data.usage_refresh?.status === 'scanning' ? 'Indexing local usage history…' : data.usage_refresh?.status ?? 'Not refreshed'}</p><p>Last successful refresh: {data.usage_refresh?.last_success ? new Date(data.usage_refresh.last_success).toLocaleString() : 'Not established'}</p>{data.usage_refresh?.error && <p role="alert">{data.usage_refresh.error}</p>}<button disabled={busy || !data.usage_enabled || data.usage_refresh?.status === 'scanning'} onClick={() => void onSave({ action: 'usage.refresh' })}>{['failed', 'interrupted'].includes(data.usage_refresh?.status ?? '') ? 'Retry usage refresh' : 'Refresh usage'}</button><h3>Orchestrator coverage</h3>{data.coverage.map(item => <article className="ws-copy" key={item.source}><strong>{item.source}: {item.status}</strong><p>{item.detail}</p>{data.usage_refresh?.sources[item.source]?.last_success && <small>Last success: {new Date(data.usage_refresh.sources[item.source].last_success!).toLocaleString()}</small>}{data.usage_refresh?.sources[item.source]?.error && <p role="alert">{data.usage_refresh.sources[item.source].error}</p>}</article>)}<button disabled={busy} onClick={() => void onSave({ action: 'usage.configure', enabled: !data.usage_enabled })}>{data.usage_enabled ? 'Disable usage collection' : 'Enable local usage collection'}</button><p className="ws-muted">Collection reads local history. Raw conversation text is not sent to the agent.</p></>}
      {tab === 'Review' && <><h3>Your review</h3><label>Notes<textarea rows={7} value={shownReview.notes} onChange={event => edit({ notes: event.target.value })}/></label><label>Review tags (comma separated)<input value={dirty ? tagText : row.review.tags.join(', ')} onChange={event => { setTagText(event.target.value); edit({ tags: event.target.value.split(',').map(s => s.trim()).filter(Boolean) }); }}/></label><p className="ws-muted">Declared skill tags: {row.tags?.join(', ') || 'None'}. Review tags do not edit skill files.</p><div className="ws-toolbar"><button className="ws-primary" disabled={busy || !dirty || !row.fingerprint || Boolean(changed) || conflicted} onClick={() => void save(shownReview)}>{busy ? 'Saving…' : 'Save review'}</button><span role="status">{dirty ? 'Unsaved draft kept in this browser tab' : saved}</span></div><h3>Findings</h3>{data.findings.filter(f => f.members.includes(row.id)).map(f => <article className="ws-copy" key={f.id}><strong>{f.title}</strong><p>{f.detail}</p><small>Deterministic finding · {f.state}</small></article>)}{row.review.findings.map(f => <article className="ws-copy" key={f.id}><strong>{f.title}</strong><p>{f.detail}</p><small>Agent: {f.author}</small>{f.proposal && <><h4>Proposed change</h4><pre className="ws-source">{f.proposal}</pre></>}</article>)}{!row.finding_count && !row.review.findings.length && <p>No findings for this version.</p>}<h3>Previous version reviews</h3>{detail?.previous?.length ? detail.previous.map(previous => <article className="ws-copy" key={previous.fingerprint}><span>{previous.review.mark ?? 'No verdict'}</span><p>{previous.review.notes}</p><code>{previous.fingerprint.slice(0, 12)}</code>{previous.files?.length ? <button onClick={() => onCompare(row.id, row.id, previous.fingerprint)}>Compare with reviewed version</button> : <p>Reviewed content was not recorded for this historical version.</p>}</article>) : <p>No previous review is available.</p>}</>}
    </div>
  </aside>;
}
