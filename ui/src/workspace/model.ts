import type { InventoryRow, Finding, StageView } from '../types';
export type Rules = {
    text?: string;
    sources?: string[];
    installation?: string[];
    verdicts?: string[];
    tags?: string[];
    findings?: string[];
    usage?: string[];
    folder?: string;
};
export type Review = {
    revision: number;
    mark: 'keep' | 'delete' | null;
    notes: string;
    tags: string[];
    findings: {
        id: string;
        title: string;
        detail: string;
        author: string;
        proposal?: string;
    }[];
    updated_at?: string;
};
export type Usage = {
    human: number | null;
    agent: number | null;
    unknown: number | null;
    last_used: string | null;
    coverage: string;
    attribution: string;
    source_coverage?: string;
    evidence_scope?: 'location' | 'name-only';
    name_only?: {
        human: number;
        agent: number;
        unknown: number;
        last_used: string | null;
    };
};
/** One evidence scope drives display, sorting and live-set matching. */
export function usageProjection(usage: Usage) {
    const sourceCoverage = usage.source_coverage ?? usage.coverage;
    const location = [usage.human, usage.agent, usage.unknown];
    const locationKnown = location.every(value => typeof value === 'number');
    const locationTotal = location.reduce<number>((total, value) => total + (value ?? 0), 0);
    const name = usage.name_only;
    const nameTotal = name ? name.human + name.agent + name.unknown : 0;
    const enabled = sourceCoverage !== 'Disabled';
    const nameFallback = enabled && usage.evidence_scope !== 'location' && (!locationKnown || locationTotal === 0 && usage.coverage === 'Name-only history') && nameTotal > 0;
    const numericLocation = enabled && usage.evidence_scope !== 'name-only' && locationKnown && (locationTotal > 0 || sourceCoverage === 'Available');
    const counts = nameFallback ? name! : numericLocation ? usage : null;
    return {
        human: counts?.human ?? null, agent: counts?.agent ?? null, unknown: counts?.unknown ?? null,
        total: nameFallback ? nameTotal : numericLocation ? locationTotal : null,
        scope: nameFallback ? 'name-only' : numericLocation ? 'location' : 'unavailable',
        complete: sourceCoverage === 'Available' && (nameFallback || numericLocation && nameTotal === 0),
        last_used: counts?.last_used ?? null,
    };
}
export type SkillRow = InventoryRow & {
    fingerprint: string | null;
    legacy_id?: string;
    installed: boolean;
    installation: string;
    discovery: string;
    missing?: boolean;
    version_error?: string | null;
    review: Review;
    previous_review: boolean;
    copies: number;
    usage: Usage;
    finding_count: number;
};
export type ReviewSet = {
    id: string;
    name: string;
    purpose: string;
    notes: string;
    kind: 'fixed' | 'live';
    ids: string[];
    rules: Rules;
    pinned: string[];
    excluded: string[];
    revision: number;
    updated_at: string;
    author: string;
};
export type Source = {
    id: string;
    path: string;
    source: string;
    automatic: boolean;
    status: string;
    count: number;
    scanned_at: string | null;
    errors: string[];
};
export type Presentation = {
    id: string;
    title: string;
    created_at: string;
    view: StageView;
    set_id?: string;
};
export type ActionRequest = {
    id: string;
    set_id: string;
    set_name: string;
    instruction: string;
    targets: {
        id: string;
        name: string;
        path: string;
        fingerprint: string;
        mark: string | null;
    }[];
    status: string;
    created_at: string;
    acknowledgement?: string;
};
export type WorkspaceData = {
    revision: number;
    rows: SkillRow[];
    sets: ReviewSet[];
    sources: Source[];
    presentations: Presentation[];
    requests: ActionRequest[];
    findings: Finding[];
    usage_enabled: boolean;
    usage_refresh?: {
        status: string;
        last_success: string | null;
        error: string | null;
        sources: Record<string, { status: string; last_success: string | null; error: string | null }>;
    };
    coverage: {
        source: string;
        status: string;
        detail: string;
    }[];
    warnings: string[];
};
export type Detail = {
    row: SkillRow;
    content: string;
    files: string[];
    copies: SkillRow[];
    read_error?: string;
    previous?: {
        fingerprint: string;
        review: Review;
        files?: string[];
    }[];
};
export type Command = {
    action: string;
    [key: string]: unknown;
};
export interface WorkspaceClient {
    load(period: string): Promise<WorkspaceData>;
    command(command: Command, period: string): Promise<WorkspaceData>;
    detail(id: string, period: string): Promise<Detail>;
    file(id: string, file: string, version?: string): Promise<{
        content: string;
    }>;
}
export const emptyReview = (): Review => ({ revision: 0, mark: null, notes: '', tags: [], findings: [] });
export function verdict(row: SkillRow): string { return row.review.mark ?? (row.previous_review ? 'needs-review' : 'unreviewed'); }
export function matches(row: SkillRow, rules: Rules, findings: Finding[] = []): boolean {
    const text = (rules.text ?? '').toLowerCase().trim();
    const usage = usageProjection(row.usage);
    return (!text || `${row.name} ${row.description ?? ''}`.toLowerCase().includes(text))
        && (!rules.folder || row.path === rules.folder || row.path.startsWith(rules.folder.replace(/\/$/, '') + '/'))
        && (!rules.sources?.length || rules.sources.includes(row.source))
        && (!rules.installation?.length || rules.installation.includes(row.installation))
        && (!rules.verdicts?.length || rules.verdicts.includes(verdict(row)))
        && (!rules.tags?.length || rules.tags.some(tag => [...(row.tags ?? []), ...row.review.tags].includes(tag)))
        && (!rules.findings?.length || rules.findings.some(value => value === 'any' ? row.finding_count > 0 : findings.some(f => f.members.includes(row.id) && f.category === value && f.state === 'open')))
        && (!rules.usage?.length || rules.usage.some(value => value === 'unavailable' ? !usage.complete : value === 'used' ? (usage.total ?? 0) > 0 : value === 'unused' && usage.complete && usage.total === 0));
}
export function members(set: ReviewSet, rows: SkillRow[], findings: Finding[]): string[] {
    return set.kind === 'fixed' ? set.ids : [...new Set([...rows.filter(row => !row.missing && matches(row, set.rules, findings)).map(row => row.id), ...set.pinned])].filter(id => !set.excluded.includes(id));
}
export const installationLabel: Record<string, string> = { exact: 'Exact copy installed', different: 'Different version installed', none: 'Not installed', unknown: 'Comparison unavailable' };
export const verdictLabel: Record<string, string> = { keep: 'Keep', delete: 'Delete', unreviewed: 'Unreviewed', 'needs-review': 'Needs review' };
