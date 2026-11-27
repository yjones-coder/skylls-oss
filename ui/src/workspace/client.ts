import { fetchJson } from '../api';
import type { WorkspaceClient, WorkspaceData, Detail } from './model';
export const liveClient: WorkspaceClient = {
    load: period => fetchJson<WorkspaceData>(`/api/workspace?period=${encodeURIComponent(period)}`),
    command: (command, period) => fetchJson<WorkspaceData>(`/api/workspace?period=${encodeURIComponent(period)}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(command) }),
    detail: (id, period) => fetchJson<Detail>(`/api/workspace/detail?id=${encodeURIComponent(id)}&period=${encodeURIComponent(period)}`),
    file: (id, file, version) => fetchJson(`/api/workspace/file?id=${encodeURIComponent(id)}&file=${encodeURIComponent(file)}${version ? `&version=${encodeURIComponent(version)}` : ''}`),
};
