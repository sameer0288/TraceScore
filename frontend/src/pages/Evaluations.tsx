import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { AlertTriangle } from 'lucide-react'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Badge, Card, DataTable, Empty, ErrorBox, Field, Loading, PageHeader, Pagination, PassBadge, ScoreBadge, Select, StatusBadge } from '../components/ui'
import { api } from '../lib/api'
import { useAuth } from '../lib/auth'
import { fmtAgo, fmtMoney, fmtMs } from '../lib/format'
import type { Evaluation, ModelInfo, Page } from '../lib/types'

const LIMIT = 25
const opts = (...values: string[]) => values.map((v) => ({ value: v, label: v[0].toUpperCase() + v.slice(1).replace(/_/g, ' ') }))
const YES_NO = [{ value: 'true', label: 'Yes' }, { value: 'false', label: 'No' }]

interface Filters { purpose: string; status: string; passed: string; has_violation: string; review_status: string; model: string }

export default function Evaluations() {
  const { can } = useAuth()
  const nav = useNavigate()
  const [filters, setFilters] = useState<Filters>({ purpose: 'production', status: '', passed: '', has_violation: '', review_status: '', model: '' })
  const [offset, setOffset] = useState(0)
  const setFilter = (k: keyof Filters, v: string) => {
    setFilters((f) => ({ ...f, [k]: v }))
    setOffset(0)
  }

  const list = useQuery({
    queryKey: ['evaluations', filters, offset],
    queryFn: () => api<Page<Evaluation>>('/evaluations', { query: { ...filters, limit: LIMIT, offset } }),
    placeholderData: keepPreviousData,
  })
  const models = useQuery({ queryKey: ['models'], queryFn: () => api<ModelInfo[]>('/models'), enabled: can('configs.read'), staleTime: Infinity })

  return (
    <>
      <PageHeader title="Evaluations" subtitle="Every AI evaluation run, with its score, verdict and cost" />
      <Card>
        <div className="mb-4 grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
          <Field label="Purpose">
            <Select value={filters.purpose} onChange={(v) => setFilter('purpose', v)} options={opts('production', 'playground', 'regression', 'all')} />
          </Field>
          <Field label="Status">
            <Select value={filters.status} onChange={(v) => setFilter('status', v)} placeholder="Any" options={opts('queued', 'running', 'completed', 'failed', 'cancelled')} />
          </Field>
          <Field label="Passed">
            <Select value={filters.passed} onChange={(v) => setFilter('passed', v)} placeholder="Any" options={YES_NO} />
          </Field>
          <Field label="Violation">
            <Select value={filters.has_violation} onChange={(v) => setFilter('has_violation', v)} placeholder="Any" options={YES_NO} />
          </Field>
          <Field label="Review">
            <Select value={filters.review_status} onChange={(v) => setFilter('review_status', v)} placeholder="Any" options={opts('none', 'pending', 'approved', 'rejected')} />
          </Field>
          {can('configs.read') && (
            <Field label="Model">
              <Select value={filters.model} onChange={(v) => setFilter('model', v)} placeholder="Any"
                options={(models.data ?? []).map((m) => ({ value: m.id, label: m.label }))} />
            </Field>
          )}
        </div>

        <ErrorBox error={list.error} />
        {list.isLoading ? <Loading /> : list.data && (
          <>
            <DataTable rows={list.data.items} rowKey={(r) => r.id} onRowClick={(r) => nav(`/evaluations/${r.id}`)}
              empty={<Empty title="No evaluations match" hint="Run evaluations from the Conversations page or relax the filters." />}
              columns={[
                { key: 'subject', header: 'Conversation', cell: (r) => (
                  <div className="min-w-0 max-w-[14rem] sm:max-w-xs">
                    <p className="truncate font-medium text-slate-900">{r.conversation_subject ?? `Conversation #${r.conversation_id}`}</p>
                    <p className="truncate text-xs text-slate-500">{r.agent_name ?? '—'}</p>
                  </div>
                ) },
                { key: 'score', header: 'Score', cell: (r) => r.status === 'completed' ? <ScoreBadge score={r.overall_score} /> : <StatusBadge status={r.status} /> },
                { key: 'passed', header: 'Result', cell: (r) => r.status === 'completed' ? <PassBadge passed={r.passed} /> : null },
                { key: 'violation', header: 'Violation', hideOnMobile: true, cell: (r) => r.has_violation
                  ? <span className="inline-flex items-center gap-1 text-xs font-medium text-rose-700"><AlertTriangle className="size-3.5" /> Yes</span>
                  : <span className="text-xs text-slate-400">—</span> },
                { key: 'review', header: 'Review', hideOnMobile: true, cell: (r) => r.review_status === 'none' ? <Badge>None</Badge> : <StatusBadge status={r.review_status} /> },
                { key: 'model', header: 'Model', hideOnMobile: true, cell: (r) => <span className="whitespace-nowrap text-xs">{r.model}</span> },
                { key: 'latency', header: 'Latency', hideOnMobile: true, cell: (r) => <span className="tabular-nums text-xs">{fmtMs(r.latency_ms)}</span> },
                { key: 'cost', header: 'Cost', hideOnMobile: true, cell: (r) => <span className="tabular-nums text-xs">{fmtMoney(r.cost_usd)}</span> },
                { key: 'created', header: 'Created', hideOnMobile: true, cell: (r) => <span className="whitespace-nowrap text-xs text-slate-500">{fmtAgo(r.created_at)}</span> },
              ]} />
            <Pagination total={list.data.total} limit={LIMIT} offset={offset} onChange={setOffset} />
          </>
        )}
      </Card>
    </>
  )
}
