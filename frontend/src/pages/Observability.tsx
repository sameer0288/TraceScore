import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import {
  Badge, Card, DataTable, ErrorBox, Field, Loading, PageHeader, Pagination, Select, Stat, StatusBadge,
} from '../components/ui'
import { api } from '../lib/api'
import { fmtAgo, fmtMoney, fmtMs, fmtNum, titleCase } from '../lib/format'
import type { Evaluation, Page } from '../lib/types'

interface Summary {
  executions: number
  status: Record<string, number>
  error_codes: Record<string, number>
  providers: Record<string, number>
  llm_call_errors_retried: number
  fallbacks_used: number
  output_repairs: number
  injections_flagged: number
  stage_latency_ms: Record<string, { avg: number; max: number }>
}

const STAGE_ORDER = ['load', 'guard', 'retrieve', 'prompt', 'llm_call', 'parse', 'parse_repair', 'fallback', 'validate', 'score', 'persist']

export default function Observability() {
  const nav = useNavigate()
  const [filters, setFilters] = useState({ purpose: 'all', status: '', model: '' })
  const [offset, setOffset] = useState(0)
  const summary = useQuery({ queryKey: ['observability'], queryFn: () => api<Summary>('/observability/summary'), refetchInterval: 10_000 })
  const list = useQuery({
    queryKey: ['executions', filters, offset],
    queryFn: () => api<Page<Evaluation>>('/evaluations', { query: { ...filters, limit: 20, offset } }),
    refetchInterval: 5_000,
  })
  const s = summary.data
  const stages = s ? STAGE_ORDER.filter((k) => s.stage_latency_ms[k]).map((k) => ({ stage: k, ...s.stage_latency_ms[k] })) : []
  const set = (k: keyof typeof filters) => (v: string) => { setOffset(0); setFilters((f) => ({ ...f, [k]: v })) }

  return (
    <>
      <PageHeader title="AI observability" subtitle="Every evaluation execution: provider, model, prompt version, latency, tokens, cost, errors and processing stages" />
      {summary.isLoading && <Loading />}
      <ErrorBox error={summary.error} />
      {s && (
        <div className="mb-6 space-y-6">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Stat label="Executions (last 500)" value={fmtNum(s.executions)} sub={Object.entries(s.status).map(([k, v]) => `${v} ${k}`).join(' · ')} />
            <Stat label="Retried LLM calls" value={fmtNum(s.llm_call_errors_retried)} sub="timeouts, rate limits, 5xx" tone="amber" />
            <Stat label="Fallbacks / output repairs" value={`${s.fallbacks_used} / ${s.output_repairs}`} sub="secondary model · JSON repair round" tone="blue" />
            <Stat label="Injection attempts flagged" value={fmtNum(s.injections_flagged)} sub="routed to human review" tone="red" />
          </div>
          <div className="grid gap-6 lg:grid-cols-3">
            <Card title="Average latency by pipeline stage" className="lg:col-span-2">
              <div className="h-64">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={stages} margin={{ left: -10, right: 8, top: 8 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" vertical={false} />
                    <XAxis dataKey="stage" tick={{ fontSize: 10, fill: '#64748b' }} interval={0} angle={-25} textAnchor="end" height={50} />
                    <YAxis tickFormatter={(v: number) => fmtMs(v)} tick={{ fontSize: 11, fill: '#64748b' }} />
                    <Tooltip contentStyle={{ borderRadius: 8, fontSize: 12 }} formatter={(v) => fmtMs(Number(v))} />
                    <Bar dataKey="avg" name="Avg" fill="#6366f1" radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </Card>
            <Card title="Errors & providers">
              <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-400">Error codes</p>
              <div className="mb-4 flex flex-wrap gap-1.5">
                {Object.entries(s.error_codes).map(([k, v]) => <Badge key={k} tone="red">{k} · {v}</Badge>)}
                {!Object.keys(s.error_codes).length && <span className="text-sm text-slate-500">No errors</span>}
              </div>
              <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-400">Provider / model</p>
              <ul className="space-y-1.5 text-sm">
                {Object.entries(s.providers).map(([k, v]) => (
                  <li key={k} className="flex justify-between gap-2"><span className="truncate text-slate-600">{k}</span><span className="tabular-nums text-slate-900">{v}</span></li>
                ))}
              </ul>
            </Card>
          </div>
        </div>
      )}

      <Card title="Executions" subtitle="Click a row to inspect its full trace">
        <div className="mb-4 grid grid-cols-1 gap-3 sm:grid-cols-3">
          <Field label="Purpose">
            <Select value={filters.purpose} onChange={set('purpose')}
              options={['all', 'production', 'playground', 'regression'].map((p) => ({ value: p, label: titleCase(p) }))} />
          </Field>
          <Field label="Status">
            <Select value={filters.status} onChange={set('status')} placeholder="Any status"
              options={['queued', 'running', 'completed', 'failed', 'cancelled'].map((p) => ({ value: p, label: titleCase(p) }))} />
          </Field>
          <Field label="Model">
            <Select value={filters.model} onChange={set('model')} placeholder="Any model"
              options={['mock-strict', 'mock-lite', 'mock-broken', 'claude-opus-5-5', 'claude-sonnet-5-5', 'claude-haiku-5-5'].map((m) => ({ value: m, label: m }))} />
          </Field>
        </div>
        {list.isLoading ? <Loading /> : (
          <>
            <DataTable rows={list.data?.items ?? []} rowKey={(e) => e.id} onRowClick={(e) => nav(`/evaluations/${e.id}`)}
              columns={[
                { key: 'id', header: 'Execution', cell: (e) => (
                  <div className="min-w-0">
                    <p className="font-mono text-xs text-slate-900">{e.execution_id.slice(0, 8)}</p>
                    <p className="truncate text-xs text-slate-500">{e.conversation_subject}</p>
                  </div>) },
                { key: 'status', header: 'Status', cell: (e) => <StatusBadge status={e.status} /> },
                { key: 'purpose', header: 'Purpose', cell: (e) => <Badge>{e.purpose}</Badge>, hideOnMobile: true },
                { key: 'model', header: 'Provider / model', cell: (e) => (
                  <span className="text-xs">{e.provider} / {e.model_used ?? e.model}{e.model_used && e.model_used !== e.model && <Badge tone="amber" className="ml-1">fallback</Badge>}</span>), hideOnMobile: true },
                { key: 'prompt', header: 'Prompt', cell: (e) => <span className="text-xs">{e.prompt_label}</span>, hideOnMobile: true },
                { key: 'lat', header: 'Latency', cell: (e) => fmtMs(e.latency_ms) },
                { key: 'tok', header: 'Tokens', cell: (e) => fmtNum(e.input_tokens + e.output_tokens), hideOnMobile: true },
                { key: 'cost', header: 'Cost', cell: (e) => fmtMoney(e.cost_usd), hideOnMobile: true },
                { key: 'err', header: 'Error', cell: (e) => e.error_code ? <Badge tone="red">{e.error_code}</Badge> : <span className="text-slate-300">—</span> },
                { key: 'when', header: 'When', cell: (e) => <span className="text-xs text-slate-500">{fmtAgo(e.created_at)}</span>, hideOnMobile: true },
              ]} />
            <Pagination total={list.data?.total ?? 0} limit={20} offset={offset} onChange={setOffset} />
          </>
        )}
      </Card>
    </>
  )
}
