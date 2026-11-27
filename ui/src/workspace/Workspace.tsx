import { useCallback, useEffect, useRef, useState, type CSSProperties } from 'react';
import { FolderSearch, Library, ListChecks, MessagesSquare, PanelLeftClose, PanelLeftOpen, RefreshCw, Search, SlidersHorizontal, Plus, ArrowRight, GitCompareArrows, X } from 'lucide-react';
import Sanitisation from './Sanitisation';
import Inspector, { UsageNumbers } from './Inspector';
import SetEditor from './SetEditor';
import Filters from './Filters';
import { liveClient } from './client';
import { createPreviewClient } from './preview';
import { usageProjection, emptyReview, installationLabel, matches, members, verdict, verdictLabel } from './model';
import type { ActionRequest, Command, ReviewSet, Rules, SkillRow, WorkspaceClient, WorkspaceData } from './model';
import AgentPresentation from './AgentPresentation';
import { SplitDiff, VariantA } from '../components/DiffPrototype';
import './workspace.css';
const emptyData: WorkspaceData = { revision: 0, rows: [], sets: [], sources: [], presentations: [], requests: [], findings: [], usage_enabled: false, coverage: [], warnings: [] };
const sampleClient = createPreviewClient();
const isPreview = () => new URLSearchParams(window.location.search).get('preview') === 'workspace';
const savedState = () => { try {
    return JSON.parse(localStorage.getItem(isPreview() ? 'skylls.sample.navigation' : 'skylls.workspace.navigation') ?? '{}');
}
catch {
    return {};
} };
type View = 'browse' | 'sets' | 'agent' | 'sources' | 'sanitisation';
type ListState = {
    rules: Rules;
    sort: string;
    selected: string[];
    scroll: number;
    inspector: string | null;
};
const blankList = (): ListState => ({ rules: {}, sort: 'name', selected: [], scroll: 0, inspector: null });
function missing(id: string): SkillRow { return { id, name: id, kind: 'skill', source: 'agents', scope: 'global', path: 'Location unavailable', plugin: null, parent_skill: null, parse_error: null, description: '', triggers: [], user_invokable: false, fingerprint: null, installed: false, installation: 'unknown', discovery: 'Saved set', missing: true, review: emptyReview(), previous_review: false, copies: 0, finding_count: 0, usage: { human: null, agent: null, unknown: null, last_used: null, coverage: 'Unavailable', attribution: 'Location unavailable' } }; }
export default function Workspace({ client: suppliedClient }: {
    client?: WorkspaceClient;
}) {
    const preview = !suppliedClient && isPreview();
    const client = suppliedClient ?? (preview ? sampleClient : liveClient);
    const [initial] = useState(savedState);
    const [view, setView] = useState<View>(initial.view ?? 'browse');
    const [setId, setSetId] = useState<string | null>(initial.setId ?? null);
    const [pageId, setPageId] = useState<string | null>(initial.pageId ?? null);
    const [seen, setSeen] = useState<string[]>(initial.seen ?? []);
    const [listStates, setListStates] = useState<Record<string, ListState>>(initial.lists ?? {});
    const [data, setData] = useState<WorkspaceData>(emptyData);
    const [pendingData, setPendingData] = useState<WorkspaceData | null>(null);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState('');
    const [busy, setBusy] = useState(false);
    const [status, setStatus] = useState('');
    const [period, setPeriod] = useState('all');
    const [filterOpen, setFilterOpen] = useState(false);
    const [editor, setEditor] = useState<ReviewSet | 'new' | null>(null);
    const [addOpen, setAddOpen] = useState(false);
    const [targetSet, setTargetSet] = useState('');
    const [requestOpen, setRequestOpen] = useState(false);
    const [instruction, setInstruction] = useState('');
    const [requestTargets, setRequestTargets] = useState<string[]>([]);
    const [requestResult, setRequestResult] = useState<ActionRequest | null>(null);
    const [folder, setFolder] = useState('');
    const [sourceEdit, setSourceEdit] = useState<string | null>(null);
    const [expanded, setExpanded] = useState(false);
    const [width, setWidth] = useState(42);
    const [navOpen, setNavOpen] = useState(false);
    const [comparison, setComparison] = useState<[
        string,
        string
    ] | null>(null);
    const [unified, setUnified] = useState(window.innerWidth < 760);
    const [compareVersion, setCompareVersion] = useState<string | null>(null);
    const [compareFile, setCompareFile] = useState('SKILL.md');
    const [compareFiles, setCompareFiles] = useState<string[]>(['SKILL.md']);
    const [compareContent, setCompareContent] = useState<[
        string,
        string
    ] | null>(null);
    const [compareError, setCompareError] = useState('');
    const [compareMissing, setCompareMissing] = useState('');
    const inFlight = useRef(0);
    const loadSequence = useRef(0);
    const mutation = useRef(0);
    const scrollArea = useRef<HTMLDivElement>(null);
    const mainHeading = useRef<HTMLHeadingElement>(null);
    const listKey = view === 'sets' && setId ? `set:${setId}` : 'browse';
    const list = listStates[listKey] ?? blankList();
    const activeSet = view === 'sets' ? data.sets.find(set => set.id === setId) : undefined;
    const unread = data.presentations.filter(page => !seen.includes(page.id));
    const currentPage = data.presentations.find(page => page.id === pageId);
    const stateRef = useRef({ listKey, inspector: list.inspector, activeSet, data });
    useEffect(() => { stateRef.current = { listKey, inspector: list.inspector, activeSet, data }; }, [listKey, list.inspector, activeSet, data]);
    function updateList(patch: Partial<ListState>) { setListStates(current => ({ ...current, [listKey]: { ...(current[listKey] ?? blankList()), ...patch } })); }
    const refresh = useCallback(async (defer = false, force = false) => {
        if (inFlight.current && !force)
            return;
        const load = ++loadSequence.current;
        inFlight.current = load;
        const version = mutation.current;
        try {
            const next = await client.load(period);
            if (version !== mutation.current || load !== loadSequence.current)
                return;
            const current = stateRef.current;
            const nextSet = next.sets.find(set => set.id === current.activeSet?.id);
            const setChanged = Boolean(current.activeSet && nextSet && (current.activeSet.revision !== nextSet.revision || JSON.stringify(members(current.activeSet, current.data.rows, current.data.findings)) !== JSON.stringify(members(nextSet, next.rows, next.findings))));
            const inventoryChanged = current.data.rows.length > 0 && JSON.stringify(current.data.rows.map(row => [row.id, row.fingerprint])) !== JSON.stringify(next.rows.map(row => [row.id, row.fingerprint]));
            if (defer && (setChanged || inventoryChanged)) {
                setPendingData(next);
                // Agent notifications and request acknowledgements remain live without moving rows.
                setData(old => ({ ...old, presentations: next.presentations, requests: next.requests, sources: next.sources }));
            }
            else {
                setData(next);
                setPendingData(null);
            }
            setError('');
        }
        catch (err) {
            if (load === loadSequence.current)
                setError((err as Error).message);
        }
        finally {
            if (inFlight.current === load) {
                inFlight.current = 0;
                setLoading(false);
            }
        }
    }, [client, period]);
    useEffect(() => { let active = true; void Promise.resolve().then(() => { if (active)
        void refresh(false, true); }); const timer = window.setInterval(() => { void refresh(true); }, 4000); return () => { active = false; clearInterval(timer); }; }, [refresh]);
    useEffect(() => { localStorage.setItem(preview ? 'skylls.sample.navigation' : 'skylls.workspace.navigation', JSON.stringify({ view, setId, pageId, lists: listStates, seen })); }, [view, setId, pageId, listStates, seen, preview]);
    useEffect(() => { if (scrollArea.current)
        scrollArea.current.scrollTop = listStates[listKey]?.scroll ?? 0; }, [listKey, listStates]);
    useEffect(() => {
        if (!comparison)
            return;
        let cancelled = false;
        Promise.all(comparison.map(id => client.detail(id, period))).then(async (details) => {
            const sideFiles = details.map((detail, index) => index === 0 && compareVersion ? detail.previous?.find(item => item.fingerprint === compareVersion)?.files ?? [] : detail.files);
            const files = [...new Set(sideFiles.flat())].sort();
            const notices = sideFiles.map((files, index) => files.includes(compareFile) ? '' : `File not present in ${index === 0 ? 'left' : 'right'} copy.`).filter(Boolean);
            const result = await Promise.all(comparison.map(async (id, index) => {
                if (!sideFiles[index].includes(compareFile))
                    return { content: '' };
                try {
                    return await client.file(id, compareFile, index === 0 ? compareVersion ?? undefined : undefined);
                }
                catch (err) {
                    return { content: '', error: `${index === 0 ? 'Left' : 'Right'}: ${(err as Error).message}` };
                }
            }));
            if (!cancelled) {
                setCompareFiles(files);
                setCompareMissing(notices.join(' '));
                setCompareContent([result[0].content, result[1].content]);
                setCompareError(result.map(item => 'error' in item ? item.error : '').filter(Boolean).join(' '));
            }
        }).catch(err => { if (!cancelled)
            setCompareError(err.message); });
        return () => { cancelled = true; };
    }, [comparison, compareFile, compareVersion, client, period]);
    async function run(command: Command): Promise<boolean> {
        if (busy)
            return false;
        setBusy(true);
        setError('');
        setStatus('Saving…');
        mutation.current++;
        try {
            const next = await client.command(command, period);
            setData(next);
            setPendingData(null);
            setStatus('Saved');
            return true;
        }
        catch (err) {
            setError((err as Error).message);
            setStatus('Save failed. Your input is kept.');
            return false;
        }
        finally {
            setBusy(false);
            mutation.current++;
        }
    }
    function navigate(next: View, id?: string) { setView(next); setSetId(next === 'sets' ? id ?? null : setId); setEditor(null); setAddOpen(false); setComparison(null); setExpanded(false); setNavOpen(false); setRequestResult(null); }
    function openPage(id: string) { setPageId(id); setSeen(old => [...new Set([...old, id])]); navigate('agent'); }
    const allMembers = activeSet ? members(activeSet, data.rows, data.findings) : data.rows.map(row => row.id);
    const byId = new Map(data.rows.map(row => [row.id, row]));
    const baseRows = allMembers.map(id => byId.get(id) ?? missing(id));
    const rows = baseRows.filter(row => matches(row, list.rules, data.findings)).sort((a, b) => list.sort === 'usage' ? (usageProjection(b.usage).total ?? -1) - (usageProjection(a.usage).total ?? -1) || a.name.localeCompare(b.name) || a.path.localeCompare(b.path) : list.sort === 'findings' ? b.finding_count - a.finding_count || a.name.localeCompare(b.name) : a.name.localeCompare(b.name) || a.path.localeCompare(b.path));
    const selected = list.selected.filter(id => allMembers.includes(id));
    const selectedRows = selected.map(id => byId.get(id)).filter((row): row is SkillRow => Boolean(row && !row.missing));
    const inspector = list.inspector ? byId.get(list.inspector) ?? (activeSet && allMembers.includes(list.inspector) ? missing(list.inspector) : null) : null;
    const listVisible = view === 'browse' || (view === 'sets' && activeSet);
    function toggle(id: string) { updateList({ selected: selected.includes(id) ? selected.filter(value => value !== id) : [...selected, id] }); }
    function compare(left: string, right: string, version?: string) { setCompareVersion(version ?? null); setCompareContent(null); setCompareError(''); setCompareFile('SKILL.md'); setComparison([left, right]); setExpanded(false); }
    async function sendRequest(event: React.FormEvent) {
        event.preventDefault();
        if (!activeSet)
            return;
        const targets = requestTargets.map(id => byId.get(id)!).filter(Boolean);
        if (await run({ action: 'request.create', set_id: activeSet.id, expected_revision: activeSet.revision, ids: requestTargets, versions: Object.fromEntries(targets.map(row => [row.id, row.fingerprint])), instruction })) {
            setRequestOpen(false);
            setInstruction('');
            setStatus('Request saved, waiting for agent. No agent has been started.');
        }
    }
    return <div className="ws-app" style={{ '--ws-inspector-width': `${width}%` } as CSSProperties}>
    {preview && <div className="ws-preview-banner"><strong>Sample data preview</strong><span>No local skills or services are changed.</span><label>Scenario<select onChange={event => { sampleClient.scenario(event.target.value); void refresh(); }}><option value="normal">Normal review</option><option value="missing">Missing skill</option><option value="partial">Incomplete scan</option><option value="disabled">Usage disabled</option><option value="agent">New agent page</option><option value="conflict">Concurrent edit</option><option value="empty">Empty library</option></select></label></div>}
    <header className="ws-topbar"><button className="ws-icon" aria-label="Toggle navigation" onClick={() => setNavOpen(!navOpen)}>{navOpen ? <PanelLeftClose size={18}/> : <PanelLeftOpen size={18}/>}</button><span className="ws-wordmark">skylls<span className="ws-wordmark-dot">.</span></span><span className="ws-spacer"/><button className="ws-agent-notice" onClick={() => navigate('agent')}><MessagesSquare size={16}/>{unread.length ? `${unread.length} new agent ${unread.length === 1 ? 'page' : 'pages'}` : 'Agent views'}</button></header>
    <div className="ws-layout">
      <nav className={`ws-navigation${navOpen ? ' is-open' : ''}`} aria-label="Main navigation"><div className="ws-nav-primary">{([['browse', Library, 'Browse'], ['sets', ListChecks, 'Review sets'], ['agent', MessagesSquare, 'Agent views'], ['sanitisation', ListChecks, 'Sanitisation']] as const).map(([key, Icon, title]) => <button key={key} aria-current={view === key ? 'page' : undefined} onClick={() => navigate(key)}><Icon size={18}/><span>{title}</span><small>{key === 'browse' ? data.rows.length : key === 'sets' ? data.sets.length : unread.length || ''}</small></button>)}</div>
        <div className="ws-nav-context"><p className="ws-eyebrow">{view === 'browse' || view === 'sources' ? 'Scan sources' : view === 'sets' ? 'Your review sets' : view === 'sanitisation' ? 'Skills maintenance' : 'Saved agent pages'}</p>
          {(view === 'browse' || view === 'sources') && <>{['claude', 'grok', 'agents', 'hermes', 'codex', 'plugin'].map(source => <button key={source} onClick={() => { navigate('browse'); setListStates(old => ({ ...old, browse: { ...(old.browse ?? blankList()), rules: { sources: [source] } } })); }}><span className="ws-source-dot"/>{source === 'plugin' ? 'Plugins' : `.${source}`}<small>{data.rows.filter(row => row.source === source).length}</small></button>)}<button onClick={() => navigate('sources')}><FolderSearch size={15}/>Manage scan sources</button></>}
          {view === 'sets' && data.sets.map(set => <button key={set.id} aria-current={setId === set.id ? 'page' : undefined} onClick={() => navigate('sets', set.id)}><span>{set.name}</span><small>{set.kind === 'live' ? 'Live' : set.ids.length}</small></button>)}
          {view === 'agent' && data.presentations.map(page => <button key={page.id} aria-current={pageId === page.id ? 'page' : undefined} onClick={() => openPage(page.id)}>{!seen.includes(page.id) && <span className="ws-unread-dot"/>}<span>{page.title}</span></button>)}
        </div><div className="ws-nav-footer"><small>{data.usage_enabled ? 'Usage collection enabled' : 'Usage collection off'}</small></div>
      </nav>
      <main className="ws-main" aria-label="Workspace">
        <div className="ws-messages">{error && <div role="alert" className="ws-error">{error}<button onClick={() => void refresh()}>Reload latest</button><button aria-label="Dismiss error" onClick={() => setError('')}><X size={15}/></button></div>}{data.warnings.map(warning => <p className="ws-notice" key={warning}>{warning}</p>)}{pendingData && <div role="status" className="ws-notice">Library or set changed. Your current results are kept.<button onClick={() => { setData(pendingData); setPendingData(null); }}>Update results</button></div>}</div>
        {loading && <p role="status" className="ws-empty">Loading your library…</p>}
        <div className="ws-working-area">
          <section className={`ws-results${expanded && inspector ? ' ws-hidden' : ''}${comparison ? ' ws-hidden' : ''}`}>
            <header className="ws-page-heading"><div className="ws-page-identity"><div className="ws-title-line"><h1 ref={mainHeading} tabIndex={-1}>{view === 'browse' ? 'Browse skills' : view === 'sets' ? activeSet?.name ?? 'Review sets' : view === 'sources' ? 'Scan sources' : view === 'sanitisation' ? 'Sanitisation' : 'Agent views'}</h1>{listVisible && <span className="ws-page-total">{rows.length} of {allMembers.length} locations</span>}</div>{activeSet?.purpose && <p>{activeSet.purpose}</p>}</div><div className="ws-toolbar">{view === 'browse' && <><button onClick={() => void run({ action: 'source.refresh' })} disabled={busy}><RefreshCw size={15}/>Refresh</button><button className="ws-primary" onClick={() => navigate('sources')}><FolderSearch size={16}/>Scan folder</button></>}{view === 'sets' && !activeSet && <button className="ws-primary" onClick={() => setEditor('new')}><Plus size={16}/>New set</button>}{activeSet && <><button onClick={() => setEditor(activeSet)}>Edit set</button><button className="ws-primary" onClick={() => { setRequestTargets(selectedRows.filter(row => row.fingerprint).map(row => row.id)); setRequestOpen(true); }}>Send request<ArrowRight size={16}/></button></>}</div></header>
            {activeSet && <div className="ws-set-summary"><span>{baseRows.filter(row => row.fingerprint && row.review.mark && !row.missing).length} with a current verdict</span><span>{baseRows.filter(row => row.previous_review && !row.review.mark).length} need review again</span><small>Updated by {activeSet.author}</small>{activeSet.kind === 'live' && <span>{activeSet.pinned.length} pinned · {activeSet.excluded.length} excluded</span>}{activeSet.notes && <p>{activeSet.notes}</p>}</div>}
            {listVisible && <><div className="ws-list-tools"><label className="ws-search"><Search size={17}/><span className="ws-sr">Search skills</span><input value={list.rules.text ?? ''} placeholder="Search skills by name or description" onChange={event => updateList({ rules: { ...list.rules, text: event.target.value } })}/></label><button aria-expanded={filterOpen} onClick={() => setFilterOpen(!filterOpen)}><SlidersHorizontal size={16}/>Filters</button><label className="ws-sort"><span className="ws-sr">Sort skills</span><select aria-label="Sort skills" value={list.sort} onChange={event => updateList({ sort: event.target.value })}><option value="name">Name</option><option value="usage">Recorded usage</option><option value="findings">Open findings</option></select></label><label className="ws-period"><span className="ws-sr">Usage period</span><select aria-label="Usage period" value={period} onChange={event => setPeriod(event.target.value)}><option value="all">All history</option>{[7, 30, 90].map(days => <option value={String(days)} key={days}>{days} days</option>)}</select></label></div>{filterOpen && <Filters rules={list.rules} onChange={rules => updateList({ rules })}/>}
              <div className="ws-table-scroll" role="region" aria-label="Skill results" tabIndex={0} ref={scrollArea} onScroll={event => updateList({ scroll: event.currentTarget.scrollTop })}><table className="ws-table"><thead><tr><th><input type="checkbox" aria-label="Select visible locations" checked={rows.length > 0 && rows.every(row => selected.includes(row.id))} onChange={event => updateList({ selected: event.target.checked ? [...new Set([...selected, ...rows.map(row => row.id)])] : selected.filter(id => !rows.some(row => row.id === id)) })}/></th><th>Skill</th><th>Installation / source</th><th>Verdict</th><th><span>Invocations</span><span className="ws-usage-labels">Human · Agent · Unknown</span></th><th>Findings</th></tr></thead><tbody>{rows.map(row => <tr key={row.id} data-current={inspector?.id === row.id || undefined}><td><input type="checkbox" aria-label={`Select ${row.name} at ${row.path}`} checked={selected.includes(row.id)} onChange={() => toggle(row.id)}/></td><td><button className="ws-skill-link" onClick={() => { updateList({ inspector: row.id }); setExpanded(false); }}>{row.name}</button><p className="ws-row-description">{row.missing ? 'Location unavailable' : row.description}</p>{activeSet?.kind === 'live' && <small>{activeSet.pinned.includes(row.id) ? 'Pinned addition' : 'Matches search'}</small>}</td><td><span className={`ws-installation ${row.installation}`}>{installationLabel[row.installation]}</span><small>{row.source} · {row.installed ? 'installed' : row.discovery}</small></td><td><span className={`ws-badge ${verdict(row)}`}>{verdictLabel[verdict(row)]}</span></td><td><UsageNumbers row={row}/></td><td>{row.finding_count ? <button className="ws-finding-count" onClick={() => updateList({ inspector: row.id })}>{row.finding_count} open</button> : <span className="ws-muted">-</span>}</td></tr>)}</tbody></table>{!loading && !rows.length && <div className="ws-empty"><Library size={30}/><h2>{activeSet && allMembers.length === 0 ? 'This set is empty' : 'No matching skills'}</h2><p>{activeSet ? 'Add skills from Browse or adjust this set’s search.' : 'Scan another folder or clear the current filters.'}</p><button onClick={() => { updateList({ rules: {} }); setFilterOpen(false); if (activeSet && !allMembers.length)
            navigate('browse'); }}>{activeSet && !allMembers.length ? 'Add skills from Browse' : 'Clear filters'}</button></div>}</div>
              <footer className="ws-selection-bar"><span><strong>{selected.length}</strong> selected locations</span><button disabled={!selectedRows.length} onClick={() => { setTargetSet(data.sets[0]?.id ?? ''); setAddOpen(!addOpen); }}>Add to set</button><button disabled={selectedRows.length !== 2} onClick={() => compare(selectedRows[0].id, selectedRows[1].id)}><GitCompareArrows size={15}/>Compare</button>{activeSet && <><button onClick={() => navigate('browse')}>Add skills</button><button disabled={!selected.length || busy} onClick={() => void run({ action: 'set.members', id: activeSet.id, expected_revision: activeSet.revision, operation: 'remove', ids: selected })}>Remove from set</button></>}<button disabled={!selected.length} onClick={() => updateList({ selected: [] })}>Clear selection</button></footer>
              {addOpen && <section className="ws-inline-action" aria-label="Add selected skills to set"><label>Review set<select value={targetSet} onChange={event => setTargetSet(event.target.value)}><option value="">Choose a set</option>{data.sets.map(set => <option key={set.id} value={set.id}>{set.name}{set.kind === 'live' ? ' (pin additions)' : ''}</option>)}</select></label><button disabled={!targetSet || busy} onClick={async () => { const set = data.sets.find(s => s.id === targetSet)!; if (await run({ action: 'set.members', id: targetSet, expected_revision: set.revision, operation: 'add', ids: selectedRows.map(row => row.id) }))
            setAddOpen(false); }}>Add selected</button><button onClick={() => { setAddOpen(false); setEditor('new'); }}>Create a new set</button></section>}
            </>}
            {view === 'sets' && !activeSet && !editor && <div className="ws-set-list">{data.sets.map(set => { const ids = members(set, data.rows, data.findings); return <button className="ws-set-card" key={set.id} onClick={() => navigate('sets', set.id)}><span className="ws-toolbar"><ListChecks size={20}/><span className="ws-badge">{set.kind === 'live' ? 'Live' : 'Fixed'}</span></span><strong>{set.name}</strong><p>{set.purpose || 'No purpose added'}</p><span>{ids.length} locations · {ids.filter(id => byId.get(id)?.review.mark).length} with verdicts</span><small>{set.author} · {new Date(set.updated_at).toLocaleString()}</small></button>; })}{!data.sets.length && !loading && <div className="ws-empty"><h2>Start a review</h2><p>Create an empty set or select skills in Browse.</p><button onClick={() => setEditor('new')}>Create your first set</button></div>}</div>}
            {view === 'sanitisation' && <Sanitisation preview={preview || Boolean(suppliedClient)}/>}
            {view === 'sources' && <div className="ws-sources"><form className="ws-inline-action" onSubmit={async (event) => { event.preventDefault(); if (await run({ action: sourceEdit ? 'source.update' : 'source.add', id: sourceEdit, path: folder })) {
        setFolder('');
        setSourceEdit(null);
    } }}><label className="ws-grow">Folder or skill path<input required value={folder} onChange={event => setFolder(event.target.value)} placeholder="Paste an absolute folder path"/></label><button className="ws-primary" disabled={busy || !folder.trim()}>{sourceEdit ? 'Save and scan' : 'Add and scan'}</button>{sourceEdit && <button type="button" onClick={() => { setFolder(''); setSourceEdit(null); }}>Cancel edit</button>}</form><p>Folder scans include cloned repositories and skills nested inside them. Existing skill files are not changed.</p>{data.sources.map(source => <article className="ws-source-card" key={source.id}><div><strong>{source.automatic ? `.${source.source}` : 'Added folder'}</strong><span className="ws-badge">{source.automatic ? 'Automatic' : 'Added'}</span><code className="ws-path">{source.path}</code><p>{source.status} · {source.count} skills · {source.scanned_at ? new Date(source.scanned_at).toLocaleString() : source.automatic && source.status === 'ready' ? 'Current inventory' : 'Not scanned'}</p>{source.errors.map((value, index) => <p role="alert" key={index}>{value}</p>)}</div>{!source.automatic && <button onClick={() => { setSourceEdit(source.id); setFolder(source.path); }}>Edit folder</button>}<button disabled={busy} onClick={() => void run({ action: source.status === 'scanning' ? 'source.stop' : 'source.scan', id: source.id })}>{source.status === 'scanning' ? 'Stop scan' : 'Rescan'}</button></article>)}</div>}
            {view === 'agent' && <div className="ws-agent-pages"><p>New pages wait here until you open them. Chat stays in your agent application.</p><div className="ws-page-tabs" aria-label="Agent pages">{data.presentations.map(page => <button key={page.id} aria-current={pageId === page.id ? 'page' : undefined} onClick={() => openPage(page.id)}>{page.title}{!seen.includes(page.id) ? ' · New' : ''}</button>)}{pageId && <button onClick={() => setPageId(null)}>Close page</button>}</div>{currentPage && <AgentPresentation view={currentPage.view} onOpen={id => { navigate('browse'); setListStates(old => ({ ...old, browse: { ...(old.browse ?? blankList()), inspector: data.rows.find(row => row.id === id || row.legacy_id === id)?.id ?? id } })); }}/>}{!data.presentations.length && <div className="ws-empty"><MessagesSquare size={28}/><h2>No agent pages yet</h2><p>An agent can inspect your sets and present a card, comparison, or review page here.</p></div>}<h2>Action requests</h2>{data.requests.length ? data.requests.map(request => <button className="ws-request-card" key={request.id} onClick={() => setRequestResult(request)}><strong>{request.set_name}</strong><span className="ws-badge">{request.status === 'waiting' ? 'Waiting for agent' : request.status}</span><p>{request.instruction}</p><small>{request.targets.length} selected locations · {new Date(request.created_at).toLocaleString()}</small></button>) : <p>No requests sent. Use Send request from a review set.</p>}</div>}
          </section>
          {comparison && <section className="ws-comparison" aria-label="Skill comparison"><header><div><p className="ws-eyebrow">Compare exact locations</p><h2>Compare skills</h2></div><button onClick={() => setComparison(null)}>Back to results</button></header><div className="ws-comparison-locations">{comparison.map((id, index) => <div key={index}><label>{index === 0 ? 'Left copy' : 'Right copy'}<select value={id} onChange={event => { const next = [...comparison] as [
        string,
        string
    ]; next[index] = event.target.value; setCompareVersion(null); setCompareContent(null); setCompareError(''); setComparison(next); }}>{data.rows.filter(row => row.kind === 'skill' && !row.missing && (row.id !== comparison[1 - index] || row.id === id)).map(row => <option value={row.id} key={row.id}>{row.name} · {row.source} · {row.path}</option>)}</select></label><code className="ws-path">{byId.get(id)?.path}</code><small>{index === 0 && compareVersion ? `Reviewed version ${compareVersion.slice(0, 12)}` : `Current version ${byId.get(id)?.fingerprint?.slice(0, 12) ?? 'unavailable'}`}</small></div>)}</div><div className="ws-toolbar"><button disabled={Boolean(compareVersion)} onClick={() => { setCompareContent(null); setCompareError(''); setComparison([comparison[1], comparison[0]]); }}>Swap copies</button><button aria-pressed={unified} onClick={() => setUnified(!unified)}>{unified ? 'Use split view' : 'Use unified view'}</button><label>File<select value={compareFile} onChange={event => { setCompareContent(null); setCompareError(''); setCompareFile(event.target.value); }}>{compareFiles.map(file => <option key={file}>{file}</option>)}</select></label></div>{compareMissing && <p className="ws-notice">{compareMissing}</p>}{compareError && <p role="alert">{compareError}</p>}{!compareContent && !compareError && <p role="status">Loading comparison…</p>}{compareContent && (unified ? <VariantA left={{ label: byId.get(comparison[0])?.name ?? 'Left', content: compareContent[0] }} right={{ label: byId.get(comparison[1])?.name ?? 'Right', content: compareContent[1] }}/> : <SplitDiff left={{ label: byId.get(comparison[0])?.name ?? 'Left', content: compareContent[0] }} right={{ label: byId.get(comparison[1])?.name ?? 'Right', content: compareContent[1] }} neutralLabels/>)}</section>}
          {inspector && listVisible && !comparison && <>{!expanded && <div className="ws-resize-handle" role="separator" aria-label="Resize skill inspector" aria-orientation="vertical" aria-valuemin={30} aria-valuemax={65} aria-valuenow={width} tabIndex={0} onKeyDown={event => { if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
        event.preventDefault();
        setWidth(old => Math.max(30, Math.min(65, old + (event.key === 'ArrowLeft' ? 2 : -2))));
    } }} onPointerDown={event => { event.currentTarget.setPointerCapture(event.pointerId); }} onPointerMove={event => { if (event.buttons !== 1)
        return; const bounds = event.currentTarget.parentElement!.getBoundingClientRect(); setWidth(Math.max(30, Math.min(65, (bounds.right - event.clientX) / bounds.width * 100))); }}/>}<Inspector key={inspector.id} row={inspector} data={data} client={client} period={period} onPeriod={setPeriod} onSave={run} onClose={() => { updateList({ inspector: null }); setExpanded(false); mainHeading.current?.focus(); }} onCompare={compare} onStep={delta => { const index = rows.findIndex(row => row.id === inspector.id); const next = rows[(index + delta + rows.length) % rows.length]; if (next)
        updateList({ inspector: next.id }); }} expanded={expanded} onExpand={() => setExpanded(!expanded)}/></>}
        </div>
        <footer className="ws-statusbar"><span role="status">{status || (loading ? 'Loading…' : 'Library loaded')}</span><span>{data.rows.length} locations · {new Set(data.rows.map(row => row.fingerprint).filter(Boolean)).size} versions</span><span>{preview ? 'Sample data' : error ? 'Connection or save needs attention' : 'Local workspace'}</span></footer>
      </main>
    </div>
    {editor && <WorkspaceDialog title={editor === 'new' ? 'Create review set' : 'Edit review set'} onClose={() => setEditor(null)}>{error && <p role="alert" className="ws-error">{error}</p>}<SetEditor existing={editor === 'new' ? undefined : editor} selected={selected} data={data} onSave={run} onClose={() => setEditor(null)}/></WorkspaceDialog>}
    {requestOpen && activeSet && <WorkspaceDialog title="Review action request" onClose={() => setRequestOpen(false)}><form className="ws-editor" onSubmit={event => void sendRequest(event)}><header><div><p className="ws-eyebrow">{activeSet.name}</p><h2>Request agent action</h2></div><button type="button" onClick={() => setRequestOpen(false)}>Cancel</button></header><p>Choose locations explicitly. Shared verdicts do not select other copies.</p>{error && <p role="alert">{error}</p>}<div className="ws-request-targets">{baseRows.map(row => <label key={row.id}><input type="checkbox" disabled={!row.fingerprint || row.missing} checked={requestTargets.includes(row.id)} onChange={() => setRequestTargets(old => old.includes(row.id) ? old.filter(id => id !== row.id) : [...old, row.id])}/><span><strong>{row.name}</strong> · {verdictLabel[verdict(row)]}<code className="ws-path">{row.path}</code><small>Version {row.fingerprint?.slice(0, 12) ?? 'unavailable'}</small></span></label>)}</div><label>Instruction<textarea autoFocus required rows={4} value={instruction} onChange={event => setInstruction(event.target.value)} placeholder="Describe what the agent should do with these selected locations."/></label><p>{requestTargets.length} locations selected. The request records these versions and decisions. Sending does not start an agent or delete files.</p><button className="ws-primary" disabled={busy || !requestTargets.length || !instruction.trim()}>{busy ? 'Saving…' : 'Send request'}</button></form></WorkspaceDialog>}
    {requestResult && <WorkspaceDialog title="Action request" onClose={() => setRequestResult(null)}><div className="ws-editor"><header><h2>{requestResult.set_name}</h2><button onClick={() => setRequestResult(null)}>Close</button></header><span className="ws-badge">{requestResult.status}</span><p>{requestResult.instruction}</p>{requestResult.targets.map(target => <article className="ws-copy" key={target.id}><strong>{target.name} · {target.mark ?? 'No verdict'}</strong><code className="ws-path">{target.path}</code><small>Reviewed version: {target.fingerprint.slice(0, 12)}</small></article>)}{requestResult.acknowledgement && <p>Agent acknowledgement: {requestResult.acknowledgement}</p>}</div></WorkspaceDialog>}
  </div>;
}
function WorkspaceDialog({ title, onClose, children }: {
    title: string;
    onClose: () => void;
    children: React.ReactNode;
}) {
    const ref = useRef<HTMLDialogElement>(null);
    const opener = useRef(document.activeElement as HTMLElement | null);
    useEffect(() => { ref.current?.showModal(); const element = ref.current; const previous = opener.current; return () => { element?.close(); previous?.focus(); }; }, []);
    return <dialog ref={ref} aria-label={title} className="ws-dialog" onCancel={event => { event.preventDefault(); onClose(); }}>{children}</dialog>;
}
