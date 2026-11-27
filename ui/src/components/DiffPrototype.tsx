// Prototype: Three variants of the diff view, switchable via ?variant=, on the existing Stage component.
import { useState, useEffect, useRef, useMemo, type CSSProperties } from 'react'
import type { DiffPayload } from '../types'
import './DiffPrototype.css'

// --- Realistic sample fixtures for instant prototype evaluation ---

const CLOUDFLARE_LEFT = `---
name: cloudflare
description: Deploy, monitor, and configure Cloudflare Workers and KV namespaces.
triggers:
  - cf
  - cloudflare
  - wrangler
---

# Cloudflare Worker Deployment

Use Wrangler CLI to inspect and deploy edge workers.

## Commands
- \`npx wrangler dev\` to start local simulation
- \`npx wrangler deploy\` to deploy to edge
- \`npx wrangler kv:key get\` to read KV store

## Safety
Never commit Cloudflare API tokens to git. Store in .env or secrets.`

const CLOUDFLARE_RIGHT = `---
name: cloudflare
description: Edge compute and KV store orchestrator using Cloudflare Wrangler v3 with automated staging checks.
triggers:
  - cf
  - cloudflare
  - wrangler
  - edge-worker
---

# Cloudflare Worker Deployment & KV Management

Use Wrangler CLI v3 to inspect, validate, and deploy edge workers.

## Commands
- \`npx wrangler dev --port 8787\` to start local simulation
- \`npx wrangler deploy --env production\` to deploy to edge
- \`npx wrangler kv:key get\` to read KV store
- \`npx wrangler tail\` to stream live execution logs

## Automated Verification
Run edge validation scripts before publishing:
\`\`\`bash
npm run test:edge
\`\`\`

## Safety
Never commit Cloudflare API tokens to git. Use loopback credentials.`

const TDD_LEFT = `# tdd

Test-driven development workflow.

1. Write a failing test.
2. Run test to verify failure.
3. Write minimal code to pass.
4. Refactor.`

const TDD_RIGHT = `# tdd

Test-driven development workflow (ASD-STE100 aligned).

1. Write a failing unit test.
2. Run pytest or vitest to confirm failure.
3. Write minimal surgical code to make test pass.
4. Refactor and verify test suite passes.`

interface DiffLine {
  type: 'equal' | 'delete' | 'insert'
  leftLineNo?: number
  rightLineNo?: number
  text: string
}

interface DiffHunk {
  leftStart: number
  leftCount: number
  rightStart: number
  rightCount: number
  header: string
  lines: DiffLine[]
}

// Simple Myers-style LCS diff algorithm
function computeLineDiff(leftText: string, rightText: string): DiffLine[] {
  const left = leftText.split('\n')
  const right = rightText.split('\n')
  const n = left.length
  const m = right.length

  // Bound memory for large files; the fallback is a valid coarse edit sequence.
  if (n * m > 1_000_000) {
    let prefix = 0
    while (prefix < n && prefix < m && left[prefix] === right[prefix]) prefix++
    let suffix = 0
    while (suffix < n - prefix && suffix < m - prefix && left[n - suffix - 1] === right[m - suffix - 1]) suffix++
    return [
      ...left.slice(0, prefix).map((text, i): DiffLine => ({ type: 'equal', text, leftLineNo: i + 1, rightLineNo: i + 1 })),
      ...left.slice(prefix, n - suffix).map((text, i): DiffLine => ({ type: 'delete', text, leftLineNo: prefix + i + 1 })),
      ...right.slice(prefix, m - suffix).map((text, i): DiffLine => ({ type: 'insert', text, rightLineNo: prefix + i + 1 })),
      ...left.slice(n - suffix).map((text, i): DiffLine => ({ type: 'equal', text, leftLineNo: n - suffix + i + 1, rightLineNo: m - suffix + i + 1 })),
    ]
  }

  // Build matrix for LCS
  const dp: number[][] = Array.from({ length: n + 1 }, () => new Array(m + 1).fill(0))
  for (let i = 0; i < n; i++) {
    for (let j = 0; j < m; j++) {
      if (left[i] === right[j]) {
        dp[i + 1][j + 1] = dp[i][j] + 1
      } else {
        dp[i + 1][j + 1] = Math.max(dp[i + 1][j], dp[i][j + 1])
      }
    }
  }

  // Backtrack to find diff
  let i = n
  let j = m
  let leftLine = n
  let rightLine = m

  const rev: DiffLine[] = []
  while (i > 0 || j > 0) {
    if (i > 0 && j > 0 && left[i - 1] === right[j - 1]) {
      rev.push({ type: 'equal', leftLineNo: leftLine--, rightLineNo: rightLine--, text: left[i - 1] })
      i--
      j--
    } else if (j > 0 && (i === 0 || dp[i][j - 1] >= dp[i - 1][j])) {
      rev.push({ type: 'insert', rightLineNo: rightLine--, text: right[j - 1] })
      j--
    } else if (i > 0) {
      rev.push({ type: 'delete', leftLineNo: leftLine--, text: left[i - 1] })
      i--
    }
  }

  return rev.reverse()
}

function groupIntoHunks(lines: DiffLine[], context = 3): DiffHunk[] {
  const hunks: DiffHunk[] = []
  const changeIndices: number[] = []
  lines.forEach((l, idx) => {
    if (l.type !== 'equal') changeIndices.push(idx)
  })

  if (changeIndices.length === 0) return []

  let hunkStartIdx = Math.max(0, changeIndices[0] - context)
  let hunkEndIdx = Math.min(lines.length - 1, changeIndices[0] + context)

  for (let k = 1; k < changeIndices.length; k++) {
    const nextChange = changeIndices[k]
    if (nextChange - context <= hunkEndIdx + 1) {
      hunkEndIdx = Math.min(lines.length - 1, nextChange + context)
    } else {
      hunks.push(buildHunkObject(lines.slice(hunkStartIdx, hunkEndIdx + 1)))
      hunkStartIdx = Math.max(0, nextChange - context)
      hunkEndIdx = Math.min(lines.length - 1, nextChange + context)
    }
  }

  hunks.push(buildHunkObject(lines.slice(hunkStartIdx, hunkEndIdx + 1)))
  return hunks
}

function buildHunkObject(lines: DiffLine[]): DiffHunk {
  const firstLeft = lines.find((l) => l.leftLineNo !== undefined)?.leftLineNo ?? 1
  const firstRight = lines.find((l) => l.rightLineNo !== undefined)?.rightLineNo ?? 1
  const leftCount = lines.filter((l) => l.type !== 'insert').length
  const rightCount = lines.filter((l) => l.type !== 'delete').length
  return {
    leftStart: firstLeft,
    leftCount,
    rightStart: firstRight,
    rightCount,
    header: `@@ -${firstLeft},${leftCount} +${firstRight},${rightCount} @@`,
    lines,
  }
}

// -------------------------------------------------------------
// VARIANT A: Adaptive Unified Diff (Compact single-column view)
// -------------------------------------------------------------
export function VariantA({ left, right }: { left: { label: string; content: string }; right: { label: string; content: string } }) {
  const [showAllContext, setShowAllContext] = useState(false)
  const [internalSplit, setInternalSplit] = useState(false)
  const allLines = useMemo(() => computeLineDiff(left.content, right.content), [left.content, right.content])
  const hunks = useMemo(() => groupIntoHunks(allLines, 3), [allLines])

  const additions = allLines.filter((l) => l.type === 'insert').length
  const deletions = allLines.filter((l) => l.type === 'delete').length

  return (
    <div style={containerStyle}>
      <div className="diff-prototype-header" style={headerStyle}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
          <span style={{ fontWeight: 700, fontSize: 14, color: '#fff' }}>Unified Diff</span>
          <span style={badgeStyle('#2ecc71')}>+{additions}</span>
          <span style={badgeStyle('#e74c3c')}>-{deletions}</span>
        </div>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
          <span style={{ fontSize: 12, color: '#888' }}>{left.label} ➔ {right.label}</span>
          <button
            onClick={() => setShowAllContext(!showAllContext)}
            style={buttonStyle}
          >
            {showAllContext ? 'Collapse context' : 'Show full file'}
          </button>
          <button
            onClick={() => setInternalSplit(!internalSplit)}
            style={{ ...buttonStyle, background: internalSplit ? '#3498db' : 'rgba(255,255,255,0.08)' }}
          >
            {internalSplit ? 'Switch to Unified' : 'Split preview'}
          </button>
        </div>
      </div>

      {hunks.length === 0 && <p>No changes.</p>}
      {internalSplit ? (
        <SplitDiff left={left} right={right} />
      ) : (
        <div style={{ border: '1px solid rgba(255,255,255,0.1)', borderRadius: 8, overflow: 'hidden' }}>
          {(showAllContext ? [{ header: 'Full File View', lines: allLines }] : hunks).map((hunk, hIdx) => (
            <div key={hIdx}>
              <div style={hunkHeaderStyle}>
                <span>{hunk.header}</span>
              </div>
              <div>
                {hunk.lines.map((line, lIdx) => {
                  const bg = line.type === 'insert' ? 'rgba(46, 204, 113, 0.15)' : line.type === 'delete' ? 'rgba(231, 76, 60, 0.18)' : 'transparent'
                  const color = line.type === 'insert' ? '#85e89d' : line.type === 'delete' ? '#fdaeb7' : '#ccc'
                  const sign = line.type === 'insert' ? '+' : line.type === 'delete' ? '-' : ' '

                  return (
                    <div key={lIdx} style={{ display: 'flex', background: bg, fontFamily: 'monospace', fontSize: 12.5, lineHeight: '20px' }}>
                      <div style={lineNoStyle}>{line.leftLineNo ?? ''}</div>
                      <div style={lineNoStyle}>{line.rightLineNo ?? ''}</div>
                      <div style={{ width: 20, textAlign: 'center', color, userSelect: 'none' }}>{sign}</div>
                      <div style={{ flex: 1, paddingRight: 8, whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', color }}>
                        {line.text}
                      </div>
                    </div>
                  )
                })}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

// -------------------------------------------------------------
// VARIANT B: Synchronized Split Diff (Side-by-side with word diff)
// -------------------------------------------------------------
export function SplitDiff({ left, right, neutralLabels = false }: { left: { label: string; content: string }; right: { label: string; content: string }; neutralLabels?: boolean }) {
  const aligned = useMemo(() => {
    const result: { left?: DiffLine; right?: DiffLine }[] = []
    let deleted: DiffLine[] = []
    let inserted: DiffLine[] = []
    function flush() {
      for (let i = 0; i < Math.max(deleted.length, inserted.length); i++) {
        result.push({ left: deleted[i], right: inserted[i] })
      }
      deleted = []; inserted = []
    }
    for (const line of computeLineDiff(left.content, right.content)) {
      if (line.type === 'equal') { flush(); result.push({ left: line, right: line }) }
      else if (line.type === 'delete') deleted.push(line)
      else inserted.push(line)
    }
    flush()
    return result
  }, [left.content, right.content])

  const leftPaneRef = useRef<HTMLDivElement>(null)
  const rightPaneRef = useRef<HTMLDivElement>(null)
  const isSyncing = useRef(false)

  const handleScroll = (source: 'left' | 'right') => {
    if (isSyncing.current) return
    isSyncing.current = true
    if (source === 'left' && leftPaneRef.current && rightPaneRef.current) {
      rightPaneRef.current.scrollTop = leftPaneRef.current.scrollTop
    } else if (source === 'right' && leftPaneRef.current && rightPaneRef.current) {
      leftPaneRef.current.scrollTop = rightPaneRef.current.scrollTop
    }
    requestAnimationFrame(() => {
      isSyncing.current = false
    })
  }

  return (
    <div style={containerStyle}>
      <div className="diff-prototype-header" style={headerStyle}>
        <div style={{ fontWeight: 700, fontSize: 14, color: '#fff' }}>Side-by-Side Split Diff</div>
        <div style={{ fontSize: 12, color: '#aaa' }}>Synchronized scrolling enabled</div>
      </div>

      <div className="diff-prototype-split" style={{ display: 'flex', gap: 12, height: '70vh' }}>
        {/* Left Pane */}
        <div style={{ flex: 1, display: 'flex', flexDirection: 'column', border: '1px solid rgba(255,255,255,0.1)', borderRadius: 8, overflow: 'hidden' }}>
          <div style={{ padding: '8px 12px', background: 'rgba(255,255,255,0.06)', fontWeight: 600, fontSize: 12, color: '#e74c3c', borderBottom: '1px solid rgba(255,255,255,0.08)' }}>
            {left.label} ({neutralLabels ? 'Left' : 'Surviving / Reference'})
          </div>
          <div
            ref={leftPaneRef}
            onScroll={() => handleScroll('left')}
            style={{ flex: 1, overflow: 'auto', background: 'rgba(0,0,0,0.2)' }}
          >
            {aligned.map((pair, idx) => {
              const line = pair.left
              const text = line?.text
              const exists = !!line
              const isDiff = line?.type === 'delete'
              const bg = isDiff ? 'rgba(231, 76, 60, 0.18)' : 'transparent'
              const color = isDiff ? '#fdaeb7' : exists ? '#ccc' : '#555'

              return (
                <div key={idx} data-diff={line?.type ?? 'empty'} style={{ display: 'flex', background: bg, fontFamily: 'monospace', fontSize: 12.5, lineHeight: '20px' }}>
                  <div style={lineNoStyle}>{line?.leftLineNo ?? ''}</div>
                  <div style={{ flex: 1, padding: '0 8px', whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', color }}>
                    {exists ? text : ' '}
                  </div>
                </div>
              )
            })}
          </div>
        </div>

        {/* Right Pane */}
        <div style={{ flex: 1, display: 'flex', flexDirection: 'column', border: '1px solid rgba(255,255,255,0.1)', borderRadius: 8, overflow: 'hidden' }}>
          <div style={{ padding: '8px 12px', background: 'rgba(255,255,255,0.06)', fontWeight: 600, fontSize: 12, color: '#2ecc71', borderBottom: '1px solid rgba(255,255,255,0.08)' }}>
            {right.label} ({neutralLabels ? 'Right' : 'Absorbed / Incoming'})
          </div>
          <div
            ref={rightPaneRef}
            onScroll={() => handleScroll('right')}
            style={{ flex: 1, overflow: 'auto', background: 'rgba(0,0,0,0.2)' }}
          >
            {aligned.map((pair, idx) => {
              const line = pair.right
              const text = line?.text
              const exists = !!line
              const isDiff = line?.type === 'insert'
              const bg = isDiff ? 'rgba(46, 204, 113, 0.15)' : 'transparent'
              const color = isDiff ? '#85e89d' : exists ? '#ccc' : '#555'

              return (
                <div key={idx} data-diff={line?.type ?? 'empty'} style={{ display: 'flex', background: bg, fontFamily: 'monospace', fontSize: 12.5, lineHeight: '20px' }}>
                  <div style={lineNoStyle}>{line?.rightLineNo ?? ''}</div>
                  <div style={{ flex: 1, padding: '0 8px', whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', color }}>
                    {exists ? text : ' '}
                  </div>
                </div>
              )
            })}
          </div>
        </div>
      </div>
    </div>
  )
}

// -------------------------------------------------------------
// VARIANT C: Hunk-Card Stream (Focus cards + jump chips)
// -------------------------------------------------------------
function VariantC({ left, right }: { left: { label: string; content: string }; right: { label: string; content: string } }) {
  const allLines = useMemo(() => computeLineDiff(left.content, right.content), [left.content, right.content])
  const hunks = useMemo(() => groupIntoHunks(allLines, 3), [allLines])
  const [reviewedHunks, setReviewedHunks] = useState<Record<number, boolean>>({})

  const toggleReviewed = (idx: number) => {
    setReviewedHunks((prev) => ({ ...prev, [idx]: !prev[idx] }))
  }

  return (
    <div style={containerStyle}>
      <div className="diff-prototype-header" style={headerStyle}>
        <div>
          <div style={{ fontWeight: 700, fontSize: 14, color: '#fff' }}>Hunk-Card Review Stream</div>
          <div style={{ fontSize: 12, color: '#aaa' }}>Review changes in isolated blocks without full file scrolling</div>
        </div>
        <div style={{ display: 'flex', gap: 6 }}>
          {hunks.map((_, idx) => (
            <button
              key={idx}
              onClick={() => {
                const el = document.getElementById(`hunk-card-${idx}`)
                el?.scrollIntoView({ behavior: 'smooth', block: 'center' })
              }}
              style={{
                ...buttonStyle,
                background: reviewedHunks[idx] ? '#27ae60' : 'rgba(255,255,255,0.08)',
                color: '#fff',
                fontSize: 11,
              }}
            >
              Hunk {idx + 1} {reviewedHunks[idx] ? '✓' : ''}
            </button>
          ))}
        </div>
      </div>

      {hunks.length === 0 && <p>No changes.</p>}
      <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
        {hunks.map((hunk, idx) => {
          const isReviewed = reviewedHunks[idx]
          const adds = hunk.lines.filter((l) => l.type === 'insert').length
          const dels = hunk.lines.filter((l) => l.type === 'delete').length

          return (
            <div
              key={idx}
              id={`hunk-card-${idx}`}
              style={{
                background: isReviewed ? 'rgba(39, 174, 96, 0.08)' : 'rgba(255,255,255,0.04)',
                border: `1px solid ${isReviewed ? '#27ae60' : 'rgba(255,255,255,0.12)'}`,
                borderRadius: 8,
                overflow: 'hidden',
                transition: 'all 0.2s ease',
              }}
            >
              <div style={{
                display: 'flex', justifyContent: 'space-between', alignItems: 'center',
                padding: '10px 14px', background: 'rgba(255,255,255,0.04)', borderBottom: '1px solid rgba(255,255,255,0.08)',
              }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                  <span style={{ fontWeight: 700, fontSize: 13, color: '#fff' }}>Hunk {idx + 1}</span>
                  <code style={{ fontSize: 11.5, color: '#888' }}>{hunk.header}</code>
                  <span style={badgeStyle('#2ecc71')}>+{adds}</span>
                  <span style={badgeStyle('#e74c3c')}>-{dels}</span>
                </div>
                <button
                  aria-pressed={!!isReviewed}
                  onClick={() => toggleReviewed(idx)}
                  style={{
                    ...buttonStyle,
                    background: isReviewed ? '#27ae60' : 'rgba(255,255,255,0.1)',
                    color: isReviewed ? '#fff' : '#ccc',
                  }}
                >
                  {isReviewed ? '✓ Reviewed' : 'Mark Reviewed'}
                </button>
              </div>

              <div style={{ padding: '4px 0' }}>
                {hunk.lines.map((line, lIdx) => {
                  const bg = line.type === 'insert' ? 'rgba(46, 204, 113, 0.15)' : line.type === 'delete' ? 'rgba(231, 76, 60, 0.18)' : 'transparent'
                  const color = line.type === 'insert' ? '#85e89d' : line.type === 'delete' ? '#fdaeb7' : '#ccc'
                  const sign = line.type === 'insert' ? '+' : line.type === 'delete' ? '-' : ' '

                  return (
                    <div key={lIdx} style={{ display: 'flex', background: bg, fontFamily: 'monospace', fontSize: 12.5, lineHeight: '20px' }}>
                      <div style={lineNoStyle}>{line.leftLineNo ?? ''}</div>
                      <div style={lineNoStyle}>{line.rightLineNo ?? ''}</div>
                      <div style={{ width: 20, textAlign: 'center', color, userSelect: 'none' }}>{sign}</div>
                      <div style={{ flex: 1, paddingRight: 8, whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', color }}>
                        {line.text}
                      </div>
                    </div>
                  )
                })}
              </div>
            </div>
          )
        })}
      </div>
    </div>
  )
}

// -------------------------------------------------------------
// FLOATING PROTOTYPE SWITCHER (Sub-shape A / UI.md requirement)
// -------------------------------------------------------------
export function DiffPrototype({ payload }: { payload?: DiffPayload | null }) {
  const [sampleIdx, setSampleIdx] = useState<number>(payload ? 2 : 0)
  const [variant, setVariant] = useState<'A' | 'B' | 'C'>(() => {
    if (typeof window !== 'undefined') {
      const p = new URLSearchParams(window.location.search).get('variant')
      if (p === 'A' || p === 'B' || p === 'C') return p
    }
    return 'A'
  })

  // Synchronize variant with URL search params
  const setVariantWithUrl = (v: 'A' | 'B' | 'C') => {
    setVariant(v)
    if (typeof window !== 'undefined') {
      const url = new URL(window.location.href)
      url.searchParams.set('variant', v)
      window.history.replaceState({}, '', url.toString())
    }
  }

  // Keyboard navigation ← and →
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      const activeEl = document.activeElement
      if (activeEl?.closest('input, textarea, select, [contenteditable], dialog[open]')) {
        return
      }
      if (e.key === 'ArrowLeft') {
        e.preventDefault()
        setVariantWithUrl(variant === 'A' ? 'C' : variant === 'B' ? 'A' : 'B')
      } else if (e.key === 'ArrowRight') {
        e.preventDefault()
        setVariantWithUrl(variant === 'A' ? 'B' : variant === 'B' ? 'C' : 'A')
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [variant])

  // Resolve diff data
  const data = useMemo(() => {
    if (payload && payload.left && payload.right && sampleIdx === 2) {
      return payload
    }
    if (sampleIdx === 1) {
      return {
        left: { label: 'claude:global:skill:tdd', content: TDD_LEFT },
        right: { label: 'hermes:global:skill:tdd', content: TDD_RIGHT },
      }
    }
    return {
      left: { label: 'claude:global:skill:cloudflare', content: CLOUDFLARE_LEFT },
      right: { label: 'hermes:global:skill:cloudflare', content: CLOUDFLARE_RIGHT },
    }
  }, [payload, sampleIdx])

  const variantLabels = {
    A: 'Variant A - Adaptive Unified View (Single Column)',
    B: 'Variant B - Synchronized Split View (Two Columns)',
    C: 'Variant C - Hunk-Card Stream (Review Cards)',
  }

  return (
    <div className="diff-prototype" style={{ position: 'relative', minHeight: '100%', paddingBottom: 100 }}>
      <a href={window.location.pathname} className="diff-prototype-link">Close layout comparison</a>
      {/* Sample Fixture Selector */}
      <div className="diff-prototype-samples" style={{ marginBottom: 16, display: 'flex', alignItems: 'center', gap: 8, background: 'rgba(255,255,255,0.03)', padding: '6px 12px', borderRadius: 6 }}>
        <span style={{ fontSize: 12, color: '#888', fontWeight: 600 }}>PROTOTYPE DATA:</span>
        <button
          onClick={() => setSampleIdx(0)}
          style={{ ...buttonStyle, background: sampleIdx === 0 ? '#4A90D9' : 'rgba(255,255,255,0.08)' }}
        >
          Cloudflare Divergence
        </button>
        <button
          onClick={() => setSampleIdx(1)}
          style={{ ...buttonStyle, background: sampleIdx === 1 ? '#4A90D9' : 'rgba(255,255,255,0.08)' }}
        >
          TDD Refactor
        </button>
        {payload && (
          <button
            onClick={() => setSampleIdx(2)}
            style={{ ...buttonStyle, background: sampleIdx === 2 ? '#4A90D9' : 'rgba(255,255,255,0.08)' }}
          >
            Live Presented Diff
          </button>
        )}
      </div>

      {/* Render Active Variant */}
      {variant === 'A' && <VariantA key={sampleIdx} left={data.left} right={data.right} />}
      {variant === 'B' && <SplitDiff key={sampleIdx} left={data.left} right={data.right} />}
      {variant === 'C' && <VariantC key={sampleIdx} left={data.left} right={data.right} />}

      {/* Floating Bottom Switcher (UI.md sub-shape requirement) */}
      <div className="diff-prototype-switcher" style={floatingSwitcherStyle}>
        <button
          onClick={() => setVariantWithUrl(variant === 'A' ? 'C' : variant === 'B' ? 'A' : 'B')}
          aria-label="Previous variant"
          style={arrowButtonStyle}
        >
          ◀
        </button>
        <div style={{ fontSize: 12.5, fontWeight: 600, color: '#fff', padding: '0 8px', textAlign: 'center' }}>
          {variantLabels[variant]}
        </div>
        <button
          onClick={() => setVariantWithUrl(variant === 'A' ? 'B' : variant === 'B' ? 'C' : 'A')}
          aria-label="Next variant"
          style={arrowButtonStyle}
        >
          ▶
        </button>
      </div>
    </div>
  )
}

// --- Styles ---

const containerStyle: CSSProperties = {
  display: 'flex',
  flexDirection: 'column',
  gap: 12,
}

const headerStyle: CSSProperties = {
  display: 'flex',
  justifyContent: 'space-between',
  alignItems: 'center',
  padding: '10px 14px',
  background: 'rgba(255,255,255,0.04)',
  borderRadius: 8,
  border: '1px solid rgba(255,255,255,0.08)',
}

const hunkHeaderStyle: CSSProperties = {
  background: 'rgba(52, 152, 219, 0.15)',
  padding: '4px 12px',
  fontFamily: 'monospace',
  fontSize: 11.5,
  color: '#8ec0f8',
  borderTop: '1px solid rgba(255,255,255,0.08)',
  borderBottom: '1px solid rgba(255,255,255,0.08)',
}

const lineNoStyle: CSSProperties = {
  width: 44,
  flexShrink: 0,
  textAlign: 'right',
  paddingRight: 8,
  color: '#555',
  userSelect: 'none',
  borderRight: '1px solid rgba(255,255,255,0.06)',
}

const badgeStyle = (color: string): CSSProperties => ({
  background: color,
  color: '#000',
  fontWeight: 700,
  fontSize: 11,
  padding: '1px 6px',
  borderRadius: 10,
})

const buttonStyle: CSSProperties = {
  background: 'rgba(255,255,255,0.08)',
  border: '1px solid rgba(255,255,255,0.15)',
  borderRadius: 4,
  color: '#ccc',
  fontSize: 12,
  padding: '4px 8px',
  cursor: 'pointer',
}

const floatingSwitcherStyle: CSSProperties = {
  position: 'fixed',
  bottom: 20,
  left: '50%',
  transform: 'translateX(-50%)',
  display: 'flex',
  alignItems: 'center',
  gap: 8,
  background: '#1e2025',
  border: '1px solid rgba(255, 255, 255, 0.25)',
  boxShadow: '0 8px 24px rgba(0, 0, 0, 0.5)',
  borderRadius: 24,
  padding: '6px 14px',
  zIndex: 1000,
}

const arrowButtonStyle: CSSProperties = {
  background: 'rgba(255,255,255,0.1)',
  border: 'none',
  borderRadius: '50%',
  width: 26,
  height: 26,
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  color: '#fff',
  cursor: 'pointer',
  fontSize: 11,
}
