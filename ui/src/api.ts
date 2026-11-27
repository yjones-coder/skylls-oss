import { ApiError } from './types'
import type {
  InventoryData,
  FindingsData,
  FindingState,
  StageView,
  RowOpenResponse,
  WatchResponse,
  VerdictData,
  VerdictMark,
  InventoryRow,
  ReviewPagesData,
  ComparisonPayload,
} from './types'

export async function fetchJson<T>(url: string, options?: RequestInit): Promise<T> {
  // The companion server (skylls/app.py) injects a per-run session token into
  // the served index as window.__SKYLLS_TOKEN__ and requires it on /api/*.
  const token = (window as unknown as { __SKYLLS_TOKEN__?: string }).__SKYLLS_TOKEN__
  const finalOptions = token
    ? { ...options, headers: { ...(options?.headers ?? {}), 'X-Skylls-Token': token } }
    : options
  let res: Response
  try {
    res = await fetch(url, finalOptions)
  } catch (err) {
    throw new ApiError(`Network error: ${(err as Error).message}`)
  }
  if (!res.ok) {
    let body: { error?: string } | null = null
    try { body = await res.json() } catch { /* Some failures have no JSON body. */ }
    throw new ApiError(body?.error ?? `HTTP ${res.status}: ${res.statusText}`, res.status)
  }
  return res.json() as Promise<T>
}

export function fetchInventory(): Promise<InventoryData> {
  return fetchJson<InventoryData>('/api/inventory')
}

export function fetchFindings(): Promise<FindingsData> {
  return fetchJson<FindingsData>('/api/findings')
}

export function fetchStage(): Promise<{ view: StageView | null }> {
  return fetchJson('/api/stage')
}

export function pokeWatch(): Promise<WatchResponse> {
  return fetchJson<WatchResponse>('/api/watch')
}

export function setFindingState(id: string, state: FindingState, reason?: string): Promise<{ ok: boolean }> {
  return fetchJson('/api/findings/set-state', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ id, state, reason }),
  })
}

export function openRow(id: string): Promise<RowOpenResponse> {
  return fetchJson<RowOpenResponse>(`/api/open?id=${encodeURIComponent(id)}`)
}

export function fetchComparison(left: string, right: string): Promise<ComparisonPayload> {
  return fetchJson(`/api/compare?left=${encodeURIComponent(left)}&right=${encodeURIComponent(right)}`)
}

export function fetchVerdicts(): Promise<VerdictData> {
  return fetchJson('/api/verdicts')
}

export function setVerdict(id: string, mark: VerdictMark | null): Promise<VerdictData> {
  return fetchJson('/api/verdicts', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id, mark }) })
}

export function sendVerdicts(stage_ids: string[], page_id?: string): Promise<VerdictData> {
  return fetchJson('/api/verdicts/send', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ stage_ids, ...(page_id ? { page_id } : {}) }) })
}

export function editTag(id: string, tag: string, action: 'add' | 'remove'): Promise<{ row: InventoryRow }> {
  return fetchJson('/api/tags', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id, tag, action }) })
}

export function fetchReviewPages(): Promise<ReviewPagesData> {
  return fetchJson('/api/review-pages')
}

export function selectReviewPage(active_id: string): Promise<ReviewPagesData> {
  return fetchJson('/api/review-pages', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ active_id }) })
}

export function stripTokenFromAddressBar(
  replaceState: History['replaceState'] = window.history.replaceState.bind(window.history),
  location: Location = window.location,
): void {
  const url = new URL(location.href)
  if (!url.searchParams.has('token')) {
    return
  }
  url.searchParams.delete('token')
  const next = `${url.pathname}${url.search}${url.hash}`
  replaceState({}, '', next)
}
