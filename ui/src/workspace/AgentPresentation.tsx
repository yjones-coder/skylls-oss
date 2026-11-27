import SkillContent from '../components/SkillContent';
import Stage from '../components/Stage';
import { SplitDiff } from '../components/DiffPrototype';
import type { DiffPayload, SkillCardPayload, StageView, TablePayload, SubgraphPayload } from '../types';
export default function AgentPresentation({ view, onOpen }: {
    view: StageView;
    onOpen: (id: string) => void;
}) {
    if (view.kind === 'table')
        return <table className="ws-table"><thead><tr><th>Skill</th><th>Source</th><th>Location</th></tr></thead><tbody>{(view.payload as TablePayload).rows.map(row => <tr key={row.id}><td><button className="ws-skill-link" onClick={() => onOpen(row.id)}>{row.name}</button><p>{row.description}</p></td><td>{row.source}</td><td><code className="ws-path">{row.path}</code></td></tr>)}</tbody></table>;
    if (view.kind === 'skill_card') {
        const payload = view.payload as SkillCardPayload;
        return <article><h2>{payload.row.name}</h2><code className="ws-path">{payload.row.path}</code><button onClick={() => onOpen(payload.row.id)}>Open skill inspector</button><SkillContent content={payload.content}/></article>;
    }
    if (view.kind === 'diff') {
        const payload = view.payload as DiffPayload;
        return <SplitDiff left={payload.left} right={payload.right} neutralLabels/>;
    }
    if (view.kind === 'subgraph')
        return <div>{(view.payload as SubgraphPayload).nodes.map(row => <button key={row.id} onClick={() => onOpen(row.id)}>{row.name}</button>)}</div>;
    return <Stage view={view}/>;
}
