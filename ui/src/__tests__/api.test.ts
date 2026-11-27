import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { fetchInventory, fetchFindings, pokeWatch, setFindingState, openRow, fetchReviewPages, selectReviewPage, fetchComparison } from '../api'
import { ApiError } from '../types'
import type { WatchResponse } from '../types'

const ok = (body: unknown) => ({ ok: true, status: 200, json: async () => body }) as Response

describe('fetchComparison', () => {
  it('reads both inventory ids through an authenticated GET', async () => {
    const payload = { left: { content: 'left' }, right: { content: 'right' } }
    const spy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(ok(payload))
    await expect(fetchComparison('agents:global:skill:a', 'codex:global:skill:b')).resolves.toEqual(payload)
    const [url, options] = spy.mock.calls[0]
    expect(url).toBe('/api/compare?left=agents%3Aglobal%3Askill%3Aa&right=codex%3Aglobal%3Askill%3Ab')
    expect(options?.method ?? 'GET').toBe('GET')
    expect(options?.body).toBeUndefined()
    expect((options?.headers as Record<string, string>)['X-Skylls-Token']).toBe('tok-123')
  })
})

beforeEach(() => {
  ;(window as unknown as { __SKYLLS_TOKEN__?: string }).__SKYLLS_TOKEN__ = 'tok-123'
})

afterEach(() => {
  vi.restoreAllMocks()
  delete (window as unknown as { __SKYLLS_TOKEN__?: string }).__SKYLLS_TOKEN__
})

describe('fetchJson token handling', () => {
  it('sends the injected session token on every /api call', async () => {
    const spy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(ok({ rows: [] }))
    await fetchInventory()
    const [, options] = spy.mock.calls[0]
    expect((options?.headers as Record<string, string>)['X-Skylls-Token']).toBe('tok-123')
  })

  it('omits the header when no token was injected', async () => {
    delete (window as unknown as { __SKYLLS_TOKEN__?: string }).__SKYLLS_TOKEN__
    const spy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(ok({ rows: [] }))
    await fetchInventory()
    expect(spy.mock.calls[0][1]).toBeUndefined()
  })
})

describe('fetchInventory', () => {
  it('returns rows on success', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(ok({ rows: [{ id: 'a' }] }))
    await expect(fetchInventory()).resolves.toEqual({ rows: [{ id: 'a' }] })
  })

  it('throws ApiError with status on a non-2xx response', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      { ok: false, status: 401, statusText: 'Unauthorized' } as Response,
    )
    await expect(fetchInventory()).rejects.toMatchObject({ name: 'ApiError', status: 401 })
  })

  it('throws ApiError on network failure', async () => {
    vi.spyOn(globalThis, 'fetch').mockRejectedValue(new Error('offline'))
    await expect(fetchInventory()).rejects.toBeInstanceOf(ApiError)
  })
})

describe('fetchFindings', () => {
  it('returns findings on success', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(ok({ findings: [{ id: 'f1' }] }))
    await expect(fetchFindings()).resolves.toEqual({ findings: [{ id: 'f1' }] })
  })
})

describe('pokeWatch', () => {
  it('calls /api/watch and returns WatchResponse with token', async () => {
    const mockWatch: WatchResponse = {
      added: [{ id: 'a', path: '/path/a' }],
      modified: [],
      deleted: [{ id: 'b', path: '/path/b' }],
    }
    const spy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(ok(mockWatch))
    const result = await pokeWatch()
    expect(result).toEqual(mockWatch)
    const [url, options] = spy.mock.calls[0]
    expect(url).toBe('/api/watch')
    expect((options?.headers as Record<string, string>)['X-Skylls-Token']).toBe('tok-123')
  })

  it('throws ApiError on non-2xx response', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      { ok: false, status: 500, statusText: 'Server Error' } as Response,
    )
    await expect(pokeWatch()).rejects.toMatchObject({ name: 'ApiError', status: 500 })
  })
})

describe('setFindingState', () => {
  it('POSTs the id, state and reason', async () => {
    const spy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(ok({ ok: true }))
    await setFindingState('divergence:foo', 'dismissed', 'intentional')
    const [url, options] = spy.mock.calls[0]
    expect(url).toBe('/api/findings/set-state')
    expect(options?.method).toBe('POST')
    expect(JSON.parse(options?.body as string)).toEqual({
      id: 'divergence:foo', state: 'dismissed', reason: 'intentional',
    })
  })
})

describe('openRow', () => {
  it('calls /api/open with row id and sends token', async () => {
    const mockCard = {
      row: { id: 'claude:global:skill:tdd', name: 'tdd', kind: 'skill' },
      content: '# tdd',
      predicted: [],
      observed: { count: 0, sessions: 0, last_used: null },
    }
    const spy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(ok(mockCard))
    const result = await openRow('claude:global:skill:tdd')
    expect(result).toEqual(mockCard)
    const [url, options] = spy.mock.calls[0]
    expect(url).toBe('/api/open?id=claude%3Aglobal%3Askill%3Atdd')
    expect((options?.headers as Record<string, string>)['X-Skylls-Token']).toBe('tok-123')
  })

  it('throws ApiError with status on non-2xx response (e.g. 404)', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      { ok: false, status: 404, statusText: 'Not Found' } as Response,
    )
    await expect(openRow('unknown:id')).rejects.toMatchObject({ name: 'ApiError', status: 404 })
  })

  it('throws ApiError on network failure', async () => {
    vi.spyOn(globalThis, 'fetch').mockRejectedValue(new Error('network down'))
    await expect(openRow('some:id')).rejects.toBeInstanceOf(ApiError)
  })
})

describe('saved review page API', () => {
  it('loads and selects saved pages using the shared token header', async () => {
    const saved = { active_id: 'page-a', pages: [] }
    const spy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(ok(saved))
    await expect(fetchReviewPages()).resolves.toEqual(saved)
    await expect(selectReviewPage('page-a')).resolves.toEqual(saved)
    expect(spy.mock.calls[0][0]).toBe('/api/review-pages')
    const [url, options] = spy.mock.calls[1]
    expect(url).toBe('/api/review-pages')
    expect(options?.method).toBe('POST')
    expect(JSON.parse(options?.body as string)).toEqual({ active_id: 'page-a' })
    expect((options?.headers as Record<string, string>)['X-Skylls-Token']).toBe('tok-123')
  })
})

import { stripTokenFromAddressBar } from '../api'

describe('stripTokenFromAddressBar', () => {
  it('removes a session token from the query with replaceState', () => {
    const replaceState = vi.fn()
    const location = { href: 'http://127.0.0.1:7432/?token=secret-token&companion=legacy', pathname: '/', search: '?token=secret-token&companion=legacy', hash: '' } as Location
    stripTokenFromAddressBar(replaceState as unknown as History['replaceState'], location)
    expect(replaceState).toHaveBeenCalled()
    const next = replaceState.mock.calls[0][2] as string
    expect(next).not.toContain('token=')
    expect(next).toContain('companion=legacy')
  })
})
