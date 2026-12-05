import { useQuery } from '@tanstack/react-query'
import {
  AlertTriangle, BadgeCheck, Bot, CircleDollarSign, ClipboardCheck, Coins, Gauge, MessagesSquare, Timer, UserCheck,
} from 'lucide-react'
import { Link, useNavigate } from 'react-router-dom'
import { Area, AreaChart, Bar, CartesianGrid, ComposedChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Badge, Card, ChannelBadge, DataTable, Empty, ErrorBox, Loading, PageHeader, ScoreBadge, Stat } from '../components/ui'
import { api } from '../lib/api'
import { useAuth } from '../lib/auth'
import { fmtAgo, fmtMoney, fmtMs, fmtNum, fmtPct, fmtScore } from '../lib/format'
import type { Alert, Evaluation } from '../lib/types'

interface DashboardData {
  total_conversations: number
  evaluated_conversations: number
  completed_evaluations: number
  pending_reviews: number
  average_quality_score: number | null
  pass_rate: number | null
  potential_violations: number
  human_reviewed: number
  ai_accuracy: { verdict_agreement: number | null; score_mae_vs_human: number | null; violation_flag_precision: number | null }
  tokens: { input: number; output: number; by_purpose: Record<string, { input_tokens: number; output_tokens: number; cost_usd: number }> }
  estimated_cost_usd: number
  average_latency_ms: number | null
  queue: Record<string, number>
  unread_alerts: number
  trend: { date: string; count: number; avg_score: number | null; violations: number }[]
  recent_violations: Evaluation[]
}

export default function Dashboard() {
  const { user, can, orgs, orgId } = useAuth()
  const nav = useNavigate()
  const q = useQuery({ queryKey: ['dashboard'], queryFn: () => api<DashboardData>('/dashboard'), refetchInterval: 15_000 })
  const alerts = useQuery({ queryKey: ['alerts', 'unread'], queryFn: () => api<Alert[]>('/alerts', { query: { unread_only: true } }),
    enabled: can('analytics.read') })
  const d = q.data
  const org = orgs.find((o) => o.id === orgId)

  return (
    <>
      <PageHeader title={`Welcome back, ${user?.name.split(' ')[0]}`}
        subtitle={user?.role === 'support_agent' ? 'Quality results for your own conversations' : `Quality overview for ${org?.name ?? 'your organization'}`} />
      {q.isLoading && <Loading />}
      <ErrorBox error={q.error} />
      {alerts.data && alerts.data.length > 0 && (
        <div className="mb-6 space-y-2">
          {alerts.data.slice(0, 2).map((a) => (
            <div key={a.id} className="flex items-start gap-3 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm">
              <AlertTriangle className="mt-0.5 size-4 shrink-0 text-rose-600" />
              <div className="min-w-0 flex-1">
                <p className="font-medium text-rose-800">AI quality alert</p>
                <p className="text-rose-700">{a.message}</p>
              </div>
              {typeof a.data.regression_run_id === 'number' && (
                <Link to={`/regression/${a.data.regression_run_id}`} className="shrink-0 text-xs font-medium text-rose-700 underline">View run</Link>
              )}
            </div>
          ))}
        </div>
      )}
      {d && (
        <div className="space-y-6">
          <div className="grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-4 xl:grid-cols-5">
            <Stat label="Conversations" value={fmtNum(d.total_conversations)} sub={`${fmtNum(d.evaluated_conversations)} evaluated`} icon={<MessagesSquare className="size-4" />} />
            <Stat label="Avg quality score" value={fmtScore(d.average_quality_score)} sub={`${fmtPct(d.pass_rate)} pass rate`} icon={<Gauge className="size-4" />} tone="green" />
            <Stat label="Policy violations" value={fmtNum(d.potential_violations)} sub="potential, flagged by AI" icon={<AlertTriangle className="size-4" />} tone="red" />
            <Stat label="Pending reviews" value={fmtNum(d.pending_reviews)} sub={`${fmtNum(d.human_reviewed)} human-reviewed`} icon={<ClipboardCheck className="size-4" />} tone="amber" />
            <Stat label="AI ↔ human agreement" value={fmtPct(d.ai_accuracy.verdict_agreement)}
              sub={d.ai_accuracy.score_mae_vs_human != null ? `±${d.ai_accuracy.score_mae_vs_human} pts score gap` : 'no reviews yet'}
              icon={<UserCheck className="size-4" />} tone="blue" />
            <Stat label="Violation flag precision" value={fmtPct(d.ai_accuracy.violation_flag_precision)} sub="AI flags confirmed by reviewers" icon={<BadgeCheck className="size-4" />} tone="green" />
            <Stat label="Tokens used" value={fmtNum(d.tokens.input + d.tokens.output)} sub={`${fmtNum(d.tokens.input)} in · ${fmtNum(d.tokens.output)} out`} icon={<Coins className="size-4" />} tone="slate" />
            <Stat label="Estimated AI cost" value={fmtMoney(d.estimated_cost_usd)} sub="incl. playground & regression" icon={<CircleDollarSign className="size-4" />} tone="slate" />
            <Stat label="Avg evaluation latency" value={fmtMs(d.average_latency_ms)} sub="end-to-end pipeline" icon={<Timer className="size-4" />} tone="slate" />
            <Stat label="Evaluations" value={fmtNum(d.completed_evaluations)} sub={`${d.queue.queued ?? 0} queued · ${d.queue.running ?? 0} running`} icon={<Bot className="size-4" />} />
          </div>

          <div className="grid gap-6 lg:grid-cols-3">
            <Card title="Quality trend" subtitle="Average score and violations per day, last 30 days" className="lg:col-span-2">
              {d.trend.length ? (
                <div className="h-64">
                  <ResponsiveContainer width="100%" height="100%">
                    <ComposedChart data={d.trend} margin={{ left: -20, right: 8, top: 8 }}>
                      <defs>
                        <linearGradient id="score" x1="0" y1="0" x2="0" y2="1">
                          <stop offset="0%" stopColor="#6366f1" stopOpacity={0.3} />
                          <stop offset="100%" stopColor="#6366f1" stopOpacity={0} />
                        </linearGradient>
                      </defs>
                      <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" vertical={false} />
                      <XAxis dataKey="date" tickFormatter={(v: string) => v.slice(5)} tick={{ fontSize: 11, fill: '#64748b' }} />
                      <YAxis yAxisId="s" domain={[0, 100]} tick={{ fontSize: 11, fill: '#64748b' }} />
                      <YAxis yAxisId="v" orientation="right" allowDecimals={false} hide />
                      <Tooltip contentStyle={{ borderRadius: 8, fontSize: 12 }} />
                      <Bar yAxisId="v" dataKey="violations" fill="#fda4af" radius={[3, 3, 0, 0]} barSize={10} name="Violations" />
                      <Area yAxisId="s" type="monotone" dataKey="avg_score" stroke="#4f46e5" strokeWidth={2} fill="url(#score)" name="Avg score" connectNulls />
                    </ComposedChart>
                  </ResponsiveContainer>
                </div>
              ) : <Empty title="No evaluations yet" hint="Run a batch evaluation from the Conversations page." />}
            </Card>
            <Card title="AI spend by purpose" subtitle="Production vs testing workloads">
              <ul className="space-y-3">
                {Object.entries(d.tokens.by_purpose).map(([purpose, v]) => (
                  <li key={purpose} className="flex items-center justify-between text-sm">
                    <span className="capitalize text-slate-600">{purpose}</span>
                    <span className="text-right">
                      <span className="block font-medium tabular-nums text-slate-900">{fmtMoney(v.cost_usd)}</span>
                      <span className="block text-xs text-slate-500">{fmtNum(v.input_tokens + v.output_tokens)} tokens</span>
                    </span>
                  </li>
                ))}
                {!Object.keys(d.tokens.by_purpose).length && <li className="text-sm text-slate-500">No spend yet.</li>}
              </ul>
              {d.trend.length > 0 && (
                <div className="mt-4 h-20">
                  <ResponsiveContainer width="100%" height="100%">
                    <AreaChart data={d.trend}>
                      <Area type="monotone" dataKey="count" stroke="#94a3b8" fill="#e2e8f0" name="Evaluations" />
                      <Tooltip contentStyle={{ borderRadius: 8, fontSize: 12 }} />
                    </AreaChart>
                  </ResponsiveContainer>
                </div>
              )}
            </Card>
          </div>

          <Card title="Recent potential violations" actions={can('reviews.write') && <Link to="/reviews" className="text-xs font-medium text-brand-600 hover:underline">Open review queue →</Link>}>
            <DataTable rows={d.recent_violations} rowKey={(r) => r.id} onRowClick={(r) => nav(`/evaluations/${r.id}`)}
              empty={<Empty title="No violations flagged" hint="Nice. Conversations with contradicted policy claims will show up here." />}
              columns={[
                { key: 'subject', header: 'Conversation', cell: (r) => <span className="font-medium text-slate-900">{r.conversation_subject}</span> },
                { key: 'agent', header: 'Agent', cell: (r) => r.agent_name, hideOnMobile: true },
                { key: 'channel', header: 'Channel', cell: (r) => <ChannelBadge channel={r.channel} />, hideOnMobile: true },
                { key: 'score', header: 'Score', cell: (r) => <ScoreBadge score={r.overall_score} /> },
                { key: 'review', header: 'Review', cell: (r) => r.review_status === 'pending' ? <Badge tone="amber">Pending</Badge> : <Badge tone={r.review_status === 'approved' ? 'green' : 'gray'}>{r.review_status}</Badge> },
                { key: 'when', header: 'When', cell: (r) => <span className="text-xs text-slate-500">{fmtAgo(r.created_at)}</span>, hideOnMobile: true },
              ]} />
          </Card>
        </div>
      )}
    </>
  )
}
