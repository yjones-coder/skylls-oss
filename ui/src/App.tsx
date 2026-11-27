import { useEffect, useRef, useState } from 'react'
import { PanelLeftOpen } from 'lucide-react'
import Rail from './components/Rail'
import Stage from './components/Stage'
import ReviewPage from './components/ReviewPage'
import SkillModal from './components/SkillModal'
import ComparisonModal from './components/ComparisonModal'
import { ReviewContext } from './components/ReviewControls'
import { fetchInventory, fetchFindings, fetchStage, pokeWatch, openRow, fetchVerdicts, setVerdict, sendVerdicts, fetchReviewPages, selectReviewPage } from './api'
import { resolveStage } from './stage'
import type { ComparisonIds, InventoryRow, Finding, StageView, SkillCardPayload, VerdictMap, VerdictMark, ReviewPagesData } from './types'

const STAGE_POLL_MS = 1500
const WATCH_POLL_MS = 3000

function markRowReviewed(rows: InventoryRow[], id: string, readError?: string | null): InventoryRow[] {
  return rows.map((r) => (r.id === id && !readError ? { ...r, reviewed: true } : r))
}

export default function App() {
  const [railRows, setRailRows] = useState<InventoryRow[]>([])
  const [findings, setFindings] = useState<Finding[]>([])
  const [stageView, setStageView] = useState<StageView | null>(null)
  const [expandedFileEventTs, setExpandedFileEventTs] = useState<string | null>(null)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [verdicts, setVerdicts] = useState<VerdictMap>({})
  const [verdictError, setVerdictError] = useState('')
  const [modal, setModal] = useState<SkillCardPayload | null>(null)
  const [modalError, setModalError] = useState('')
  const verdictVersion = useRef(0)
  const pendingVerdicts = useRef(0)
  const markingRows = useRef(new Set<string>())
  const [marking, setMarking] = useState<ReadonlySet<string>>(new Set())
  const modalSequence = useRef(0)
  const [reviewPages, setReviewPages] = useState<ReviewPagesData>({ active_id: null, pages: [] })
  const [pagesLoaded, setPagesLoaded] = useState(false)
  const [pagesError, setPagesError] = useState('')
  const [selectingPage, setSelectingPage] = useState(false)
  const pagesVersion = useRef(0)
  const pendingPageSelection = useRef(false)
  const [fileEvent, setFileEvent] = useState<StageView | null>(null)
  const [dismissedFileEvent, setDismissedFileEvent] = useState('')
  const activePage = reviewPages.pages.find(page => page.id === reviewPages.active_id)
  const [comparison, setComparison] = useState<ComparisonIds>([null, null])
  const [comparisonModal, setComparisonModal] = useState<[string, string] | null>(null)
  const comparisonPageId = useRef<string | null>(null)

  function updateReviewPages(saved: ReviewPagesData) {
    if (comparisonPageId.current !== saved.active_id) {
      setComparison([null, null])
      setComparisonModal(null)
      comparisonPageId.current = saved.active_id
    }
    setReviewPages(saved)
  }

  function handleSelectForDiff(id: string) {
    setComparison(([left, right]) => {
      if (left === id) return [null, right]
      if (right === id) return [left, null]
      if (!left) return [id, right]
      return [left, id]
    })
  }

  function handleCompare(left: string, right: string) {
    if (left === right) return
    setComparison([left, right])
    modalSequence.current++
    setModal(null)
    setComparisonModal([left, right])
  }

  useEffect(() => {
    let cancelled = false
    let inFlight = false
    async function poll() {
      if (cancelled || inFlight || pendingPageSelection.current) return
      inFlight = true
      const version = pagesVersion.current
      try {
        const saved = await fetchReviewPages()
        if (!cancelled && version === pagesVersion.current && !pendingPageSelection.current) {
          updateReviewPages(saved)
          setPagesLoaded(true)
          setPagesError('')
        }
      } catch {
        if (!cancelled && version === pagesVersion.current) setPagesError('Could not load saved review pages. Check the connection and try again.')
      } finally { inFlight = false }
    }
    void poll()
    const timer = setInterval(poll, STAGE_POLL_MS)
    return () => { cancelled = true; clearInterval(timer) }
  }, [])

  async function handleSelectPage(id: string) {
    if (pendingPageSelection.current) return
    pendingPageSelection.current = true
    pagesVersion.current++
    setSelectingPage(true)
    try {
      const saved = await selectReviewPage(id)
      updateReviewPages(saved)
      setPagesLoaded(true)
      setPagesError('')
    } catch (err) {
      setPagesError(err instanceof Error ? err.message : String(err))
    } finally {
      pendingPageSelection.current = false
      pagesVersion.current++
      setSelectingPage(false)
    }
  }

  useEffect(() => {
    let cancelled = false
    let inFlight = false
    async function poll() {
      if (cancelled || inFlight || pendingVerdicts.current) return
      inFlight = true
      const version = verdictVersion.current
      try {
        const data = await fetchVerdicts()
        if (!cancelled && version === verdictVersion.current && !pendingVerdicts.current) {
          setVerdicts(data.verdicts)
          setVerdictError('')
        }
      } catch {
        if (!cancelled) setVerdictError('Could not load saved marks. Retry after checking the connection.')
      } finally {
        inFlight = false
      }
    }
    void poll()
    const timer = setInterval(poll, STAGE_POLL_MS)
    return () => { cancelled = true; clearInterval(timer) }
  }, [])

  async function handleMark(id: string, mark: VerdictMark | null) {
    if (markingRows.current.has(id)) return
    markingRows.current.add(id)
    setMarking(new Set(markingRows.current))
    pendingVerdicts.current++; verdictVersion.current++
    try {
      const data = await setVerdict(id, mark)
      setVerdicts((current) => {
        const next = { ...current }
        if (data.verdicts[id]) next[id] = data.verdicts[id]
        else delete next[id]
        return next
      })
    } finally {
      pendingVerdicts.current--; verdictVersion.current++
      markingRows.current.delete(id)
      setMarking(new Set(markingRows.current))
    }
  }

  async function handleSend(ids: string[]) {
    const data = activePage ? await sendVerdicts(ids, activePage.id) : await sendVerdicts(ids)
    return data.last_sent!.sent_at
  }

  async function handleOpenModal(row: Pick<InventoryRow, 'id'>) {
    const sequence = ++modalSequence.current
    setModalError('')
    try {
      const payload = await openRow(row.id)
      if (sequence !== modalSequence.current) return
      setModal(payload)
      setRailRows((prev) => markRowReviewed(prev, row.id, payload.read_error))
    } catch (err) {
      if (sequence === modalSequence.current) setModalError(err instanceof Error ? err.message : String(err))
    }
  }

  function handleRowUpdated(row: InventoryRow) {
    setRailRows((current) => current.some((r) => r.id === row.id)
      ? current.map((r) => r.id === row.id ? row : r) : [...current, row])
    if (modal?.row.id === row.id) void handleOpenModal(row)
  }

  const selectedIdRef = useRef<string | null>(null)
  selectedIdRef.current = selectedId
  const openSeqRef = useRef(0)

  // Load the inventory for the left rail
  function reloadInventory() {
    return fetchInventory().then((d) => setRailRows(d.rows)).catch(() => setRailRows([]))
  }
  useEffect(() => {
    reloadInventory()
  }, [])

  // Load findings for the rail's triage queues
  function reloadFindings() {
    return fetchFindings().then((d) => setFindings(d.findings)).catch(() => setFindings([]))
  }
  useEffect(() => {
    reloadFindings()
  }, [])

  // Poll the stage; precedence (file_event > agent > user) resolved on every tick
  // so a lower-precedence poll result never clobbers an active higher one.
  useEffect(() => {
    let cancelled = false
    let inFlight = false
    function poll() {
      if (cancelled || inFlight) return
      inFlight = true
      fetchStage().then((d) => {
        if (cancelled) return
        setFileEvent(d.view?.source === 'file_event' ? d.view : null)
        setStageView((current) => {
          if (!d.view) {
            return current?.source === 'user' ? current : null
          }
          if (current?.source === 'user' && d.view.ts <= current.ts) {
            return current
          }
          const next = resolveStage(current, d.view)
          if (next) {
            setError(null)
          }
          return next
        })
      }).catch(() => {}).finally(() => { inFlight = false })
    }
    poll()
    const id = setInterval(poll, STAGE_POLL_MS)
    return () => { cancelled = true; clearInterval(id) }
  }, [])

  // Poll /api/watch so edits made while running are reconciled server-side;
  // the stage poll above then surfaces any resulting live view.
  useEffect(() => {
    let cancelled = false
    let inFlight = false
    function poll() {
      if (cancelled || inFlight) return
      inFlight = true
      pokeWatch().then((res) => {
        if (cancelled) return
        const hasAdded = res.added && res.added.length > 0
        const hasDeleted = res.deleted && res.deleted.length > 0
        const hasModified = res.modified && res.modified.length > 0

        if (hasAdded || hasDeleted || hasModified) {
          reloadInventory()
          reloadFindings()
        }

        const currentSelected = selectedIdRef.current
        if (currentSelected) {
          if (res.deleted && res.deleted.some((item) => item.id === currentSelected)) {
            setSelectedId(null)
            selectedIdRef.current = null
            setStageView((current) => (current?.source === 'user' ? null : current))
          } else if (res.modified && res.modified.some((item) => item.id === currentSelected)) {
            const reqId = ++openSeqRef.current
            openRow(currentSelected).then((payload) => {
              if (cancelled || reqId !== openSeqRef.current || selectedIdRef.current !== currentSelected) return
              setStageView((current) => {
                if (current && (current.source === 'agent' || current.source === 'file_event')) {
                  return current
                }
                return {
                  kind: 'skill_card',
                  source: 'user',
                  ts: new Date().toISOString(),
                  payload,
                }
              })
              setRailRows((prev) => markRowReviewed(prev, currentSelected, payload.read_error))
            }).catch(() => {})
          }
        }
      }).catch(() => {}).finally(() => { inFlight = false })
    }
    const id = setInterval(poll, WATCH_POLL_MS)
    return () => { cancelled = true; clearInterval(id) }
  }, [])

  async function handleSelectRow(row: InventoryRow) {
    if (!pagesLoaded || activePage || stageView?.kind === 'table') {
      await handleOpenModal(row)
      return
    }
    const reqId = ++openSeqRef.current
    setSelectedId(row.id)
    setLoading(true)
    setError(null)
    try {
      const payload = await openRow(row.id)
      if (reqId !== openSeqRef.current) return
      const view: StageView = {
        kind: 'skill_card',
        source: 'user',
        ts: new Date().toISOString(),
        payload,
      }
      setStageView(view)
      setRailRows((prev) => markRowReviewed(prev, row.id, payload.read_error))
    } catch (err) {
      if (reqId !== openSeqRef.current) return
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      if (reqId === openSeqRef.current) {
        setLoading(false)
      }
    }
  }

  // A live file_event diff hijacks the stage. Auto-collapse the rail to give it
  // room. Manual expansion is tied to this event's timestamp, so it resets for
  // the next file_event without an effect-driven state update.
  const isFileEvent = stageView?.source === 'file_event'
  const fileEventTs = isFileEvent ? stageView.ts : null
  const railCollapsed = !activePage && isFileEvent && expandedFileEventTs !== fileEventTs
  const fileEventKey = fileEvent ? JSON.stringify(fileEvent) : ''

  return (
    <ReviewContext.Provider value={{ rows: railRows, verdicts, marking, onMark: handleMark, onSend: handleSend, onRowUpdated: handleRowUpdated, onOpen: handleOpenModal,
      comparison, onSelectForDiff: handleSelectForDiff, onClearComparison: () => setComparison([null, null]), onCompare: handleCompare }}>
    <div className="skylls-shell">
      <div className={railCollapsed ? 'skylls-rail is-collapsed' : 'skylls-rail'}>
        <Rail
          rows={railRows}
          findings={findings}
          onDismiss={reloadFindings}
          selectedId={selectedId}
          onSelectRow={handleSelectRow}
        />
      </div>
      {railCollapsed && (
        <button
          className="skylls-expand"
          onClick={() => setExpandedFileEventTs(fileEventTs)}
          aria-label="Expand sidebar"
        >
          <PanelLeftOpen size={16} strokeWidth={1.5} />
        </button>
      )}
      <div className="skylls-stage">
        {verdictError && <div role="alert">{verdictError}</div>}
        {modalError && <div role="alert">{modalError}</div>}
        {pagesError && <div role="alert">{pagesError}</div>}
        {pagesLoaded && reviewPages.pages.length > 0 && <nav className="review-page-switcher" aria-label="Saved review pages">
          <label htmlFor="review-page-select">Review pages</label>
          <select id="review-page-select" disabled={selectingPage} value={reviewPages.active_id ?? ''}
            onChange={event => { void handleSelectPage(event.target.value) }}>
            {reviewPages.pages.map((page, index) => <option key={page.id} value={page.id}>
              {index + 1}. {new Date(page.created_at).toLocaleString()} - {page.ids.length} rows
            </option>)}
          </select>
        </nav>}
        {activePage ? <>
          {fileEvent && dismissedFileEvent !== fileEventKey && <aside className="review-file-notice" role="status">
            <span>A skill file changed. Your review page is still open.</span>
            <button aria-label="Dismiss file change notice" onClick={() => setDismissedFileEvent(fileEventKey)}>Dismiss</button>
          </aside>}
          <ReviewPage key={activePage.id} page={activePage} />
        </> : pagesLoaded ? <Stage view={stageView} loading={loading} error={error} />
          : !pagesError && <p role="status">Loading saved review pages…</p>}
      </div>
      {modal && <SkillModal payload={modal} onClose={() => { modalSequence.current++; setModal(null) }} />}
      {comparisonModal && <ComparisonModal key={JSON.stringify(comparisonModal)} ids={comparisonModal} onClose={() => setComparisonModal(null)} />}
    </div>
    </ReviewContext.Provider>
  )
}
