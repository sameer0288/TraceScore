import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { RotateCcw, XCircle } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useToast } from '../components/toast'
import { Badge, Button, Card, DataTable, ErrorBox, Loading, PageHeader, Pagination, Select, Stat, StatusBadge } from '../components/ui'
import { api } from '../lib/api'
import { fmtAgo, fmtDate, titleCase } from '../lib/format'
import type { Job } from '../lib/types'

interface JobList { total: number; counts: Record<string, number>; items: Job[] }

export default function Jobs() {
  const qc = useQueryClient()
  const toast = useToast()
  const [status, setStatus] = useState('')
  const [offset, setOffset] = useState(0)
  const q = useQuery({
    queryKey: ['jobs', status, offset],
    queryFn: () => api<JobList>('/jobs', { query: { status, limit: 25, offset } }),
    refetchInterval: 3_000,
  })
  const done = (msg: string) => () => { toast.success(msg); qc.invalidateQueries({ queryKey: ['jobs'] }) }
  const cancel = useMutation({ mutationFn: (id: number) => api(`/jobs/${id}/cancel`, { method: 'POST' }), onSuccess: done('Cancel requested'), onError: toast.error })
  const retry = useMutation({ mutationFn: (id: number) => api(`/jobs/${id}/retry`, { method: 'POST' }), onSuccess: done('Job re-queued'), onError: toast.error })
  const retryAll = useMutation({
    mutationFn: () => api<{ retried: number }>('/jobs/retry-failed', { method: 'POST' }),
    onSuccess: (r) => { toast.success(`${r.retried} failed job(s) re-queued`); qc.invalidateQueries({ queryKey: ['jobs'] }) },
    onError: toast.error,
  })
  const c = q.data?.counts ?? {}

  return (
    <>
      <PageHeader title="Background jobs" subtitle="Evaluation and regression work processed by the worker pool (Postgres queue, SKIP LOCKED)"
        actions={<Button variant="secondary" onClick={() => retryAll.mutate()} loading={retryAll.isPending} disabled={!c.failed}><RotateCcw className="size-4" />Retry all failed</Button>} />
      <div className="mb-6 grid grid-cols-2 gap-3 sm:grid-cols-5">
        <Stat label="Queued" value={c.queued ?? 0} tone="slate" />
        <Stat label="Running" value={c.running ?? 0} tone="blue" />
        <Stat label="Succeeded" value={c.succeeded ?? 0} tone="green" />
        <Stat label="Failed" value={c.failed ?? 0} tone="red" />
        <Stat label="Cancelled" value={c.cancelled ?? 0} tone="slate" />
      </div>
      <Card title="Jobs" subtitle="Auto-refreshes every 3 seconds"
        actions={<div className="w-40"><Select value={status} onChange={(v) => { setStatus(v); setOffset(0) }} placeholder="All statuses"
          options={['queued', 'running', 'succeeded', 'failed', 'cancelled'].map((s) => ({ value: s, label: titleCase(s) }))} /></div>}>
        <ErrorBox error={q.error} />
        {q.isLoading ? <Loading /> : (
          <>
            <DataTable rows={q.data?.items ?? []} rowKey={(j) => j.id}
              columns={[
                { key: 'id', header: 'Job', cell: (j) => (
                  <div>
                    <p className="font-medium text-slate-900">#{j.id} · {titleCase(j.kind)}</p>
                    {j.evaluation_id && <Link to={`/evaluations/${j.evaluation_id}`} className="text-xs text-brand-600 hover:underline">evaluation {j.evaluation_id}</Link>}
                    {typeof j.payload.regression_run_id === 'number' && <Link to={`/regression/${j.payload.regression_run_id}`} className="text-xs text-brand-600 hover:underline">regression run {String(j.payload.regression_run_id)}</Link>}
                  </div>) },
                { key: 'status', header: 'Status', cell: (j) => (
                  <div className="flex flex-wrap items-center gap-1"><StatusBadge status={j.status} />{j.cancel_requested && j.status === 'running' && <Badge tone="amber">cancelling</Badge>}</div>) },
                { key: 'att', header: 'Attempts', cell: (j) => `${j.attempts} / ${j.max_attempts}` },
                { key: 'batch', header: 'Batch', cell: (j) => j.batch_id ? <span className="font-mono text-xs">{j.batch_id.slice(0, 8)}</span> : '—', hideOnMobile: true },
                { key: 'worker', header: 'Worker / heartbeat', cell: (j) => j.locked_by ? <span className="text-xs">{j.locked_by}<br /><span className="text-slate-400">{fmtAgo(j.heartbeat_at)}</span></span> : '—', hideOnMobile: true },
                { key: 'err', header: 'Last error', cell: (j) => <span className="line-clamp-2 max-w-xs text-xs text-rose-600">{j.last_error}</span>, hideOnMobile: true },
                { key: 'when', header: 'Created', cell: (j) => <span className="text-xs text-slate-500" title={fmtDate(j.created_at)}>{fmtAgo(j.created_at)}</span>, hideOnMobile: true },
                { key: 'act', header: '', cell: (j) => (
                  <div className="flex justify-end gap-1">
                    {(j.status === 'queued' || j.status === 'running') && (
                      <Button size="sm" variant="ghost" onClick={() => cancel.mutate(j.id)} aria-label={`Cancel job ${j.id}`}><XCircle className="size-4" />Cancel</Button>)}
                    {(j.status === 'failed' || j.status === 'cancelled') && (
                      <Button size="sm" variant="ghost" onClick={() => retry.mutate(j.id)} aria-label={`Retry job ${j.id}`}><RotateCcw className="size-4" />Retry</Button>)}
                  </div>) },
              ]} />
            <Pagination total={q.data?.total ?? 0} limit={25} offset={offset} onChange={setOffset} />
          </>
        )}
      </Card>
    </>
  )
}
