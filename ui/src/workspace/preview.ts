/** Explicit, isolated sample-data client: never calls a local skill or API. */
import { emptyReview, members } from './model';
import type { WorkspaceClient, WorkspaceData, SkillRow, ReviewSet, Detail, Command } from './model';
const now = () => new Date().toISOString();
const sourcePath = '/sample/skills';
export function sampleWorkspace(): WorkspaceData {
    const make = (id: string, name: string, source: SkillRow['source'], fingerprint: string, installed: boolean): SkillRow => ({ id, name, source, kind: 'skill', scope: 'global', path: `${sourcePath}/${source}/${id}`, plugin: null, parent_skill: null, parse_error: null, description: name === 'tdd' ? 'Build features with a test, a small change, and a passing check.' : 'Inspect local skills and explain what needs attention.', triggers: [], user_invokable: true, tags: ['development'], fingerprint, installed, installation: installed ? 'exact' : 'different', discovery: installed ? 'Automatic source' : 'Cloned repositories', review: emptyReview(), previous_review: false, copies: 1, finding_count: 0, usage: { human: 8, agent: 21, unknown: 3, last_used: '2026-11-06T09:15:00Z', coverage: 'Available', attribution: 'Location proven; historical version unknown' } });
    const rows = [make('tdd-claude', 'tdd', 'claude', 'version-one', true), make('tdd-agents', 'tdd', 'agents', 'version-one', true), make('tdd-clone', 'tdd', 'codex', 'version-two', false), make('audit', 'skill-audit', 'hermes', 'version-three', true), make('research', 'research', 'grok', 'version-four', true), make('new', 'release-notes', 'agents', 'version-five', false)];
    rows[0].copies = 2;
    rows[1].copies = 2;
    rows[2].previous_review = true;
    rows[2].finding_count = 1;
    rows[4].usage = { human: null, agent: null, unknown: null, last_used: null, coverage: 'Unavailable', attribution: 'No proven activation records' };
    rows[5].installation = 'none';
    const set: ReviewSet = { id: 'sample-review', name: 'Skills to review', purpose: 'Compare installed copies with the cloned repository.', notes: '', kind: 'fixed', ids: rows.slice(0, 4).map(r => r.id), pinned: [], excluded: [], rules: {}, revision: 1, updated_at: now(), author: 'You' };
    return { revision: 1, rows, sets: [set, { ...set, id: 'sample-live', name: 'Not installed', purpose: 'Review new repository skills before installation.', kind: 'live', rules: { installation: ['none', 'different'] } }], sources: ['claude', 'grok', 'agents', 'hermes', 'codex'].map(source => ({ id: source, source, path: `${sourcePath}/.${source}/skills`, automatic: true, status: 'ready', count: rows.filter(r => r.source === source).length, scanned_at: now(), errors: [] })), presentations: [], requests: [], findings: [{ id: 'sample-finding', title: 'Installed copy differs', detail: 'The cloned version has changed instructions and a new supporting file.', category: 'divergence', severity: 'warn', state: 'open', reason: null, members: ['tdd-clone'], seed_prompt: '', data: {} }], usage_enabled: true, coverage: ['claude', 'codex', 'hermes', 'grok'].map(source => ({ source, status: source === 'codex' || source === 'grok' ? 'Unavailable' : 'Available', detail: 'Sample evidence only' })), warnings: [] };
}
export function createPreviewClient(): WorkspaceClient & {
    scenario(name: string): void;
} {
    let data = sampleWorkspace();
    const find = (id: unknown) => { const row = data.rows.find(r => r.id === id); if (!row)
        throw Error('Skill unavailable'); return row; };
    const contents = (row: SkillRow, file = 'SKILL.md') => file === 'SKILL.md' ? `---\nname: ${row.name}\ndescription: ${row.description}\n---\n# ${row.name}\n\n${row.description}\n\n## Workflow\n\n1. Read the relevant source.\n2. Make the smallest useful change.\n3. Run a check.\n${row.id === 'tdd-clone' ? '\n4. Inspect supporting files before starting.\n' : ''}` : '# Supporting files\n\nKeep test cases focused on observable behaviour.';
    const clone = () => structuredClone(data);
    return {
        async load() { return clone(); },
        async file(id, file) { return { content: contents(find(id), file) }; },
        async detail(id) { const row = find(id); return { row: structuredClone(row), content: contents(row), files: ['SKILL.md', 'references/testing.md'], copies: data.rows.filter(r => r.name === row.name), previous: row.previous_review ? [{ fingerprint: 'old-version', review: { ...emptyReview(), mark: 'keep' } }] : [] } satisfies Detail; },
        scenario(name) {
            data = sampleWorkspace();
            if (name === 'missing')
                data.rows[0].missing = true;
            if (name === 'partial') {
                data.sources[0].status = 'partial';
                data.sources[0].errors = ['A repository folder could not be read.'];
                data.warnings = ['The latest scan is incomplete.'];
            }
            if (name === 'disabled') {
                data.usage_enabled = false;
                data.rows.forEach(row => { row.usage = { human: null, agent: null, unknown: null, last_used: null, coverage: 'Disabled', attribution: 'Usage collection is off' }; });
            }
            if (name === 'agent')
                data.presentations.push({ id: 'sample-page', title: 'Compare tdd versions', created_at: now(), view: { kind: 'diff', source: 'agent', ts: now(), payload: { left: { label: 'Installed tdd', content: 'Read. Test. Change.' }, right: { label: 'Cloned tdd', content: 'Read. Inspect supporting files. Test. Change.' } } } });
            if (name === 'empty') {
                data.rows = [];
                data.sets = [];
            }
            if (name === 'conflict')
                data.warnings.push('Another agent updated this set. Your draft will be kept if saving conflicts.');
        },
        async command(c: Command) {
            if (c.action === 'set.save') {
                const old = data.sets.find(s => s.id === c.id);
                if (old && old.revision !== c.expected_revision)
                    throw Error('This set changed. Your draft is kept. Reload the latest record and retry.');
                const next = { id: old?.id ?? crypto.randomUUID(), name: String(c.name), purpose: String(c.purpose ?? ''), notes: String(c.notes ?? ''), kind: c.kind, ids: c.ids ?? [], pinned: old?.pinned ?? [], excluded: old?.excluded ?? [], rules: c.rules ?? {}, revision: (old?.revision ?? 0) + 1, author: 'You', updated_at: now() } as ReviewSet;
                data.sets = old ? data.sets.map(s => s.id === old.id ? next : s) : [...data.sets, next];
            }
            else if (c.action === 'set.members') {
                const set = data.sets.find(s => s.id === c.id)!;
                if (set.revision !== c.expected_revision)
                    throw Error('This set changed; retry from the latest version.');
                const ids = c.ids as string[];
                if (set.kind === 'fixed')
                    set.ids = c.operation === 'add' ? [...new Set([...set.ids, ...ids])] : set.ids.filter(id => !ids.includes(id));
                else if (c.operation === 'add') {
                    set.pinned = [...new Set([...set.pinned, ...ids])];
                    set.excluded = set.excluded.filter(id => !ids.includes(id));
                }
                else {
                    set.excluded = [...new Set([...set.excluded, ...ids])];
                    set.pinned = set.pinned.filter(id => !ids.includes(id));
                }
                set.revision++;
            }
            else if (c.action === 'review.save') {
                const row = find(c.id);
                if (row.review.revision !== c.expected_revision)
                    throw Error('Review changed. Your draft is kept; reload the current review before retrying.');
                const review = { ...row.review, ...c.review as object, revision: row.review.revision + 1 };
                data.rows = data.rows.map(r => r.fingerprint === row.fingerprint ? { ...r, review } : r);
            }
            else if (c.action === 'request.create') {
                const set = data.sets.find(s => s.id === c.set_id)!;
                const targets = (c.ids as string[]).map(id => { const row = find(id); return { id, name: row.name, path: row.path, fingerprint: row.fingerprint!, mark: row.review.mark }; });
                data.requests.push({ id: crypto.randomUUID(), set_id: set.id, set_name: set.name, instruction: String(c.instruction), targets, status: 'waiting', created_at: now() });
            }
            else if (c.action === 'source.update') {
                const source = data.sources.find(s => s.id === c.id);
                if (source)
                    source.path = String(c.path);
            }
            else if (c.action === 'source.add')
                data.sources.push({ id: crypto.randomUUID(), path: String(c.path), source: 'local', automatic: false, status: 'ready', count: 0, scanned_at: now(), errors: [] });
            else if (c.action === 'usage.configure')
                data.usage_enabled = Boolean(c.enabled);
            else if (c.action === 'source.refresh' || c.action === 'source.scan' || c.action === 'source.stop') { /* sample scan completes immediately */ }
            else
                throw Error('This sample control is unavailable');
            data.revision++;
            data.sets.forEach(set => { if (set.kind === 'live')
                set.ids = members(set, data.rows, data.findings); });
            return clone();
        },
    };
}
