export const fmtNum = (n: number | null | undefined) => (n == null ? '—' : n.toLocaleString('en-US'))

export const fmtScore = (n: number | null | undefined) => (n == null ? '—' : n.toFixed(1))

export const fmtPct = (n: number | null | undefined, digits = 0) => (n == null ? '—' : `${n.toFixed(digits)}%`)

// ratios from regression metrics are 0..1
export const fmtRatio = (n: number | null | undefined) => (n == null ? '—' : `${(n * 100).toFixed(0)}%`)

export function fmtMoney(n: number | null | undefined) {
  if (n == null) return '—'
  if (n === 0) return '$0'
  if (n < 0.01) return `$${n.toFixed(4)}`
  return `$${n.toFixed(2)}`
}

export function fmtMs(n: number | null | undefined) {
  if (n == null) return '—'
  return n >= 1000 ? `${(n / 1000).toFixed(1)}s` : `${Math.round(n)}ms`
}

export function fmtDate(s: string | null | undefined, withTime = true) {
  if (!s) return '—'
  const d = new Date(s)
  return d.toLocaleString('en-GB', withTime
    ? { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }
    : { day: '2-digit', month: 'short', year: 'numeric' })
}

export function fmtAgo(s: string | null | undefined) {
  if (!s) return '—'
  const sec = (Date.now() - new Date(s).getTime()) / 1000
  if (sec < 60) return 'just now'
  if (sec < 3600) return `${Math.floor(sec / 60)}m ago`
  if (sec < 86400) return `${Math.floor(sec / 3600)}h ago`
  return `${Math.floor(sec / 86400)}d ago`
}

export const titleCase = (s: string | null | undefined) =>
  (s ?? '').replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase())

export function scoreTone(score: number | null | undefined): 'green' | 'amber' | 'red' | 'gray' {
  if (score == null) return 'gray'
  if (score >= 80) return 'green'
  if (score >= 60) return 'amber'
  return 'red'
}
