import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import {
  Bar, BarChart, CartesianGrid, Cell, Legend, Line, LineChart, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts'
import { Badge, Card, DataTable, Empty, ErrorBox, Field, Loading, PageHeader, Select, Stat, inputClass } from '../components/ui'
import { api } from '../lib/api'
import { fmtMoney, fmtMs, fmtNum, fmtPct, fmtScore, titleCase } from '../lib/format'
import type { CriteriaVersion, EvalConfig } from '../lib/types'

interface Report {
  evaluations: number
  quality_trend: { date: string; count: number; avg_score: number | null; pass_rate: number; violations: number }[]
  recurring_complaints: { topic: string; count: number }[]
  sentiment: Record<string, number>
  compliance_issues: { category: string; count: number; contradicted: number; unsupported: number; confirmed_by_human: number; rejected_by_human: number; example: string | null }[]
  claim_verdicts: Record<string, number>
  review_disagreement: {
    reviewed: number
    verdict_agreement: number | null
    score_mae: number | null
    by_criterion: { criterion: string; reviewed: number; overridden: number; override_rate: number; mean_abs_diff_points: number }[]
  }
  costs: { date: string; cost_usd: number; tokens: number; count: number }[]
  model_performance: {
    config_id: number | null; config_name: string; model: string; evaluations: number; failure_rate: number; avg_score: number | null
    pass_rate: number | null; violation_rate: number | null; avg_latency_ms: number | null; p95_latency_ms: number | null
    cost_per_eval_usd: number | null; human_agreement: number | null
  }[]
}

const PIE = ['#10b981', '#f59e0b', '#f43f5e', '#94a3b8']
const VERDICT_COLORS: Record<string, string> = { verified: '#10b981', unsupported: '#f59e0b', contradicted: '#f43f5e', insufficient_evidence: '#94a3b8' }

export default function Analytics() {
  const [filters, setFilters] = useState({ date_from: '', date_to: '', channel: '', criterion: '', config_id: '' })
  const set = (k: keyof typeof filters) => (v: string) => setFilters((f) => ({ ...f, [k]: v }))
  const report = useQuery({ queryKey: ['analytics', filters], queryFn: () => api<Report>('/analytics', { query: filters }) })
  const configs = useQuery({ queryKey: ['configs'], queryFn: () => api<EvalConfig[]>('/configs') })
  const criteria = useQuery({ queryKey: ['criteria'], queryFn: () => api<CriteriaVersion[]>('/criteria') })
  const criterionKeys = [...new Set((criteria.data ?? []).flatMap((c) => c.criteria.map((x) => x.key)))]
  const r = report.data

  return (
    <>
      <PageHeader title="Analytics & reporting" subtitle="Quality trends, complaints, compliance issues, review disagreement, AI cost and model performance" />
      <Card className="mb-6" bodyClass="grid grid-cols-2 gap-3 md:grid-cols-5">
        <Field label="From"><input type="date" className={inputClass} value={filters.date_from} onChange={(e) => set('date_from')(e.target.value)} /></Field>
        <Field label="To"><input type="date" className={inputClass} value={filters.date_to} onChange={(e) => set('date_to')(e.target.value)} /></Field>
        <Field label="Channel">
          <Select value={filters.channel} onChange={set('channel')} placeholder="All channels"
            options={['chat', 'email', 'phone'].map((c) => ({ value: c, label: titleCase(c) }))} />
        </Field>
        <Field label="Criterion">
          <Select value={filters.criterion} onChange={set('criterion')} placeholder="Overall score"
            options={criterionKeys.map((k) => ({ value: k, label: titleCase(k) }))} />
        </Field>
        <Field label="Model configuration" className="col-span-2 md:col-span-1">
          <Select value={filters.config_id} onChange={set('config_id')} placeholder="All configurations"
            options={(configs.data ?? []).map((c) => ({ value: c.id, label: c.name }))} />
        </Field>
      </Card>

      {report.isLoading && <Loading />}
      <ErrorBox error={report.error} />
      {r && r.evaluations === 0 && <Card><Empty title="No evaluations match these filters" /></Card>}
      {r && r.evaluations > 0 && (
        <div className="space-y-6">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Stat label="Evaluations" value={fmtNum(r.evaluations)} />
            <Stat label="Human reviewed" value={fmtNum(r.review_disagreement.reviewed)} tone="blue" />
            <Stat label="AI ↔ human verdict agreement" value={fmtPct(r.review_disagreement.verdict_agreement)} tone="green" />
            <Stat label="Total AI cost" value={fmtMoney(r.costs.reduce((s, c) => s + c.cost_usd, 0))} tone="slate" />
          </div>

          <div className="grid gap-6 lg:grid-cols-2">
            <Card title="Quality trend" subtitle={filters.criterion ? `${titleCase(filters.criterion)} score per day` : 'Average score and pass rate per day'}>
              <div className="h-64">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={r.quality_trend} margin={{ left: -20, right: 8, top: 8 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" vertical={false} />
                    <XAxis dataKey="date" tickFormatter={(v: string) => v.slice(5)} tick={{ fontSize: 11, fill: '#64748b' }} />
                    <YAxis domain={[0, 100]} tick={{ fontSize: 11, fill: '#64748b' }} />
                    <Tooltip contentStyle={{ borderRadius: 8, fontSize: 12 }} />
                    <Legend wrapperStyle={{ fontSize: 12 }} />
                    <Line type="monotone" dataKey="avg_score" name="Avg score" stroke="#4f46e5" strokeWidth={2} dot={false} connectNulls />
                    <Line type="monotone" dataKey="pass_rate" name="Pass rate %" stroke="#10b981" strokeWidth={2} dot={false} />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </Card>
            <Card title="Recurring complaints" subtitle="Topics customers raised, extracted by the evaluator">
              {r.recurring_complaints.length ? (
                <div className="h-64">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={r.recurring_complaints} layout="vertical" margin={{ left: 10, right: 16 }}>
                      <XAxis type="number" allowDecimals={false} tick={{ fontSize: 11, fill: '#64748b' }} />
                      <YAxis type="category" dataKey="topic" width={110} tick={{ fontSize: 11, fill: '#475569' }} tickFormatter={titleCase} />
                      <Tooltip contentStyle={{ borderRadius: 8, fontSize: 12 }} />
                      <Bar dataKey="count" fill="#818cf8" radius={[0, 4, 4, 0]} name="Conversations" />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              ) : <Empty title="No complaint topics" />}
            </Card>
          </div>

          <div className="grid gap-6 lg:grid-cols-3">
            <Card title="Common compliance issues" subtitle="Policy violations by category" className="lg:col-span-2">
              <DataTable rows={r.compliance_issues} rowKey={(i) => i.category}
                empty={<Empty title="No compliance issues found" />}
                columns={[
                  { key: 'cat', header: 'Category', cell: (i) => <span className="font-medium text-slate-900">{titleCase(i.category)}</span> },
                  { key: 'n', header: 'Violations', cell: (i) => <Badge tone="red">{i.count}</Badge> },
                  { key: 'c', header: 'Contradicted', cell: (i) => i.contradicted, hideOnMobile: true },
                  { key: 'u', header: 'Unsupported claims', cell: (i) => i.unsupported, hideOnMobile: true },
                  { key: 'h', header: 'Human confirmed / rejected', cell: (i) => `${i.confirmed_by_human} / ${i.rejected_by_human}`, hideOnMobile: true },
                  { key: 'e', header: 'Example', cell: (i) => <span className="line-clamp-2 max-w-xs text-xs text-slate-500">{i.example}</span>, hideOnMobile: true },
                ]} />
            </Card>
            <Card title="Claim verification outcomes" subtitle="How agent claims checked out against documentation">
              <div className="h-56">
                <ResponsiveContainer width="100%" height="100%">
                  <PieChart>
                    <Pie data={Object.entries(r.claim_verdicts).map(([name, value]) => ({ name, value }))} dataKey="value" nameKey="name" innerRadius={45} outerRadius={75} paddingAngle={2}>
                      {Object.keys(r.claim_verdicts).map((k, i) => <Cell key={k} fill={VERDICT_COLORS[k] ?? PIE[i % PIE.length]} />)}
                    </Pie>
                    <Tooltip contentStyle={{ borderRadius: 8, fontSize: 12 }} formatter={(v, n) => [v, titleCase(String(n))]} />
                    <Legend wrapperStyle={{ fontSize: 11 }} formatter={(v) => titleCase(String(v))} />
                  </PieChart>
                </ResponsiveContainer>
              </div>
            </Card>
          </div>

          <Card title="Human review disagreement" subtitle={`Where reviewers changed the AI's criterion scores · average score gap ${fmtScore(r.review_disagreement.score_mae)} pts`}>
            <DataTable rows={r.review_disagreement.by_criterion} rowKey={(c) => c.criterion}
              empty={<Empty title="No reviews in this period" hint="Reviewer corrections will appear here." />}
              columns={[
                { key: 'c', header: 'Criterion', cell: (c) => <span className="font-medium text-slate-900">{titleCase(c.criterion)}</span> },
                { key: 'r', header: 'Reviewed', cell: (c) => c.reviewed },
                { key: 'o', header: 'Overridden', cell: (c) => c.overridden },
                { key: 'rate', header: 'Override rate', cell: (c) => <Badge tone={c.override_rate > 30 ? 'red' : c.override_rate > 10 ? 'amber' : 'green'}>{fmtPct(c.override_rate)}</Badge> },
                { key: 'd', header: 'Mean gap', cell: (c) => `${c.mean_abs_diff_points} pts`, hideOnMobile: true },
              ]} />
          </Card>

          <div className="grid gap-6 lg:grid-cols-2">
            <Card title="AI evaluation cost" subtitle="Estimated spend and tokens per day">
              <div className="h-60">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={r.costs} margin={{ left: -10, right: 8, top: 8 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" vertical={false} />
                    <XAxis dataKey="date" tickFormatter={(v: string) => v.slice(5)} tick={{ fontSize: 11, fill: '#64748b' }} />
                    <YAxis tickFormatter={(v: number) => `$${v.toFixed(2)}`} tick={{ fontSize: 11, fill: '#64748b' }} />
                    <Tooltip contentStyle={{ borderRadius: 8, fontSize: 12 }} formatter={(v) => fmtMoney(Number(v))} />
                    <Bar dataKey="cost_usd" name="Cost" fill="#6366f1" radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </Card>
            <Card title="Customer sentiment">
              <div className="h-60">
                <ResponsiveContainer width="100%" height="100%">
                  <PieChart>
                    <Pie data={Object.entries(r.sentiment).map(([name, value]) => ({ name, value }))} dataKey="value" nameKey="name" outerRadius={80} label={(e) => titleCase(String(e.name))}>
                      {Object.keys(r.sentiment).map((k) => <Cell key={k} fill={{ positive: '#10b981', neutral: '#94a3b8', negative: '#f43f5e' }[k] ?? '#818cf8'} />)}
                    </Pie>
                    <Tooltip contentStyle={{ borderRadius: 8, fontSize: 12 }} />
                  </PieChart>
                </ResponsiveContainer>
              </div>
            </Card>
          </div>

          <Card title="Model performance" subtitle="Production evaluations per model configuration">
            <DataTable rows={r.model_performance} rowKey={(m) => `${m.config_id}-${m.model}`}
              columns={[
                { key: 'n', header: 'Configuration', cell: (m) => <div><p className="font-medium text-slate-900">{m.config_name}</p><p className="text-xs text-slate-500">{m.model}</p></div> },
                { key: 'e', header: 'Evals', cell: (m) => m.evaluations },
                { key: 's', header: 'Avg score', cell: (m) => fmtScore(m.avg_score) },
                { key: 'p', header: 'Pass rate', cell: (m) => fmtPct(m.pass_rate), hideOnMobile: true },
                { key: 'v', header: 'Violation rate', cell: (m) => fmtPct(m.violation_rate), hideOnMobile: true },
                { key: 'h', header: 'Human agreement', cell: (m) => fmtPct(m.human_agreement), hideOnMobile: true },
                { key: 'l', header: 'Latency avg / p95', cell: (m) => `${fmtMs(m.avg_latency_ms)} / ${fmtMs(m.p95_latency_ms)}`, hideOnMobile: true },
                { key: 'c', header: 'Cost / eval', cell: (m) => fmtMoney(m.cost_per_eval_usd) },
                { key: 'f', header: 'Failures', cell: (m) => fmtPct(m.failure_rate), hideOnMobile: true },
              ]} />
          </Card>
        </div>
      )}
    </>
  )
}
