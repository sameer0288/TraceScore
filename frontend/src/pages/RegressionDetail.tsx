// One regression run: did the candidate pass the quality gate, and why (metrics, confusion matrix, per-item misses).
// Positive class = "conversation contains a policy violation". A false negative (a missed violation)
// is the expensive mistake for a QA tool, so violation recall is the headline metric.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, ArrowLeft, Check, Rocket, ShieldCheck, ShieldX, X } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link, useParams } from 'react-router-dom'
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { useToast } from '../components/toast'
import { Badge, Button, Card, ErrorBox, Loading, PageHeader, Spinner, StatusBadge, cx, type Tone } from '../components/ui'
import { api } from '../lib/api'
import { useAuth } from '../lib/auth'
import { fmtDate, fmtMoney, fmtMs, fmtNum, fmtRatio, fmtScore, titleCase } from '../lib/format'
import type { GateCheck, RegressionRun, RunMetrics } from '../lib/types'

type Row = RunMetrics['rows'][number]
type Kind = 'ratio' | 'points' | 'ms' | 'money' | 'tokens'

interface MetricDef { label: string; hint?: string; kind: Kind; better: 'higher' | 'lower'; value: (m: RunMetrics) => number | null }

const METRICS: MetricDef[] = [
  { label: 'Violation recall', hint: 'violations caught / all violations', kind: 'ratio', better: 'higher', value: (m) => m.violation_recall },
  { label: 'Violation precision', hint: 'real violations / all flags', kind: 'ratio', better: 'higher', value: (m) => m.violation_precision },
  { label: 'F1', kind: 'ratio', better: 'higher', value: (m) => m.f1 },
  { label: 'Accuracy', kind: 'ratio', better: 'higher', value: (m) => m.accuracy },
  { label: 'Score MAE', hint: 'avg distance from expected score (pts)', kind: 'points', better: 'lower', value: (m) => m.score_mae },
  { label: 'Category recall', hint: 'expected violation categories found', kind: 'ratio', better: 'higher', value: (m) => m.category_recall },
  { label: 'Human agreement', hint: 'same pass/fail as human reviewers', kind: 'ratio', better: 'higher', value: (m) => m.human_agreement },
  { label: 'Failure rate', hint: 'evaluations that errored', kind: 'ratio', better: 'lower', value: (m) => m.failure_rate },
  { label: 'Avg latency', kind: 'ms', better: 'lower', value: (m) => m.avg_latency_ms },
  { label: 'p95 latency', kind: 'ms', better: 'lower', value: (m) => m.p95_latency_ms },
  { label: 'Total cost', kind: 'money', better: 'lower', value: (m) => m.total_cost_usd },
  { label: 'Cost per evaluation', kind: 'money', better: 'lower', value: (m) => m.cost_per_eval_usd },
  { label: 'Avg tokens', kind: 'tokens', better: 'lower', value: (m) => m.avg_tokens },
]

const FORMAT: Record<Kind, (n: number | null) => string> = {
  ratio: fmtRatio, points: fmtScore, ms: fmtMs, money: fmtMoney, tokens: fmtNum,
}

const signed = (n: number, digits = 0) => `${n > 0 ? '+' : n < 0 ? '−' : '±'}${Math.abs(n).toFixed(digits)}`

// Ratios and MAE compare in points (0.9 -> 0.5 = "−40 pts"); cost, latency and tokens compare relatively ("−97%").
function delta(kind: Kind, cand: number | null, base: number | null): { text: string; diff: number } | null {
  if (cand == null || base == null) return null
  if (kind === 'ratio') return { text: `${signed((cand - base) * 100)} pts`, diff: cand - base }
  if (kind === 'points') return { text: `${signed(cand - base, 1)} pts`, diff: cand - base }
  if (base === 0) return cand === 0 ? { text: '±0%', diff: 0 } : null
  return { text: `${signed(((cand - base) / base) * 100)}%`, diff: cand - base }
}

const deltaTone = (diff: number, better: 'higher' | 'lower'): Tone =>
  diff === 0 ? 'gray' : (better === 'higher') === diff > 0 ? 'green' : 'red'

// the dangerous case: expected a violation, the model said compliant
const isMiss = (r: Row | undefined) => !!r && !r.expected_compliant && r.predicted_violation === false

const GATE_LABELS: Record<string, string> = { recall_drop_vs_baseline: 'Recall drop vs baseline', score_mae: 'Score MAE' }
const fmtGateValue = (c: GateCheck) => (c.metric === 'score_mae' ? fmtScore(c.value) : fmtRatio(c.value))

export default function RegressionDetail() {
  const { id } = useParams()
  const { can } = useAuth()
  const qc = useQueryClient()
  const toast = useToast()
  const q = useQuery({
    queryKey: ['regression-runs', id],
    queryFn: () => api<RegressionRun>(`/regression/runs/${id}`),
    refetchInterval: (query) => (['queued', 'running'].includes(query.state.data?.status ?? '') ? 3000 : false),
  })

  const promote = useMutation({
    mutationFn: (configId: number) => api(`/configs/${configId}/promote`, { method: 'POST' }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['configs'] })
      toast.success(`${q.data?.candidate_name} is now in production`)
    },
    onError: (e) => toast.error(e),
  })

  const run = q.data
  const cand = run?.metrics?.candidate
  const base = run?.metrics?.baseline ?? null

  return (
    <>
      <Link to="/regression" className="mb-3 inline-flex items-center gap-1 text-xs font-medium text-slate-500 hover:text-slate-700">
        <ArrowLeft className="size-3.5" /> All regression runs
      </Link>
      <PageHeader title={`Regression run #${id}`}
        subtitle={run && <>
          <Link to={`/datasets/${run.dataset_id}`} className="text-brand-600 hover:underline">{run.dataset_name}</Link>
          {' · '}<b className="font-medium text-slate-700">{run.candidate_name}</b> vs {run.baseline_name ?? 'no baseline'}
          {' · '}{titleCase(run.triggered_by)} · {fmtDate(run.created_at)}
        </>}
        actions={run && <StatusBadge status={run.status} />} />
      {q.isLoading && <Loading />}
      <ErrorBox error={q.error} />

      {run && (
        <div className="space-y-6">
          {(run.status === 'queued' || run.status === 'running') && (
            <div className="flex items-center gap-3 rounded-xl border border-sky-200 bg-sky-50 px-4 py-3 text-sm text-sky-800">
              <Spinner className="text-sky-600" />
              <span>Run is {run.status}: every dataset item is evaluated with the candidate and the baseline. This page refreshes every 3 seconds.</span>
            </div>
          )}
          {run.status === 'failed' && <ErrorBox error={run.error ?? 'Regression run failed'} />}

          {run.gate && cand && (
            <VerdictBanner run={run} cand={cand} base={base}
              promoteAction={run.gate.passed && !run.promoted && !promote.isSuccess && can('configs.promote') && (
                <Button size="sm" loading={promote.isPending} onClick={() => promote.mutate(run.candidate_config_id)}>
                  <Rocket className="size-3.5" /> Promote {run.candidate_name}
                </Button>
              )} />
          )}

          {run.gate && cand && (
            <div className="grid gap-6 lg:grid-cols-2">
              <GateChecks checks={run.gate.checks} />
              <Card title="Confusion matrix" subtitle="Violation predicted vs actual, one grid per configuration.">
                <div className="grid gap-6 sm:grid-cols-2">
                  <ConfusionMatrix title={`Candidate · ${run.candidate_name}`} m={cand} />
                  {base && <ConfusionMatrix title={`Baseline · ${run.baseline_name}`} m={base} />}
                </div>
              </Card>
            </div>
          )}

          {cand && (
            <div className="grid gap-6 xl:grid-cols-5">
              <MetricsTable cand={cand} base={base} className="xl:col-span-3" />
              <MetricsChart cand={cand} base={base} className="xl:col-span-2" />
            </div>
          )}

          {cand && <ItemsTable cand={cand} base={base} />}
        </div>
      )}
    </>
  )
}

function VerdictBanner({ run, cand, base, promoteAction }: { run: RegressionRun; cand: RunMetrics; base: RunMetrics | null; promoteAction: ReactNode }) {
  const passed = run.gate!.passed
  const cost = delta('money', cand.cost_per_eval_usd, base?.cost_per_eval_usd ?? null)
  const recall = delta('ratio', cand.violation_recall, base?.violation_recall ?? null)
  return (
    <section className={cx('rounded-xl border p-4 sm:p-5', passed ? 'border-emerald-200 bg-emerald-50' : 'border-rose-200 bg-rose-50')}>
      <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
        <div className="flex min-w-0 gap-3">
          <span className={cx('grid size-10 shrink-0 place-items-center rounded-full', passed ? 'bg-emerald-100 text-emerald-700' : 'bg-rose-100 text-rose-700')}>
            {passed ? <ShieldCheck className="size-5" /> : <ShieldX className="size-5" />}
          </span>
          <div className="min-w-0">
            <h2 className={cx('text-lg font-semibold', passed ? 'text-emerald-900' : 'text-rose-900')}>
              {passed ? 'Quality gate passed' : 'Promotion blocked'}
            </h2>
            <p className={cx('text-sm', passed ? 'text-emerald-800' : 'text-rose-800')}>
              {passed
                ? `${run.candidate_name} meets every threshold of the quality gate.`
                : `${run.candidate_name} failed ${run.gate!.failures.length} gate check${run.gate!.failures.length === 1 ? '' : 's'} and cannot be promoted.`}
            </p>
            {!passed && (
              <ul className="mt-2 space-y-1">
                {run.gate!.failures.map((f) => (
                  <li key={f} className="break-words rounded-md bg-white/70 px-2.5 py-1 font-mono text-xs text-rose-800">{f}</li>
                ))}
              </ul>
            )}
            <div className="mt-3 flex flex-wrap items-center gap-2">
              {run.promoted && <Badge tone="indigo"><Rocket className="size-3" /> Promoted to production</Badge>}
              {run.auto_promote && !run.promoted && <Badge tone={passed ? 'gray' : 'red'}>Auto-promote requested, {passed ? 'not applied' : 'skipped'}</Badge>}
              {!run.auto_promote && !run.promoted && <Badge>Auto-promote off</Badge>}
              {promoteAction}
            </div>
          </div>
        </div>
        {/* headline trade-off: what the candidate saves vs what it loses */}
        {base && (
          <div className="grid shrink-0 grid-cols-2 gap-3 lg:w-80">
            <Headline label="Cost per evaluation" value={cost?.text ?? '—'} tone={cost ? deltaTone(cost.diff, 'lower') : 'gray'}
              sub={`${fmtMoney(cand.cost_per_eval_usd)} vs ${fmtMoney(base.cost_per_eval_usd)}`} />
            <Headline label="Violation recall" value={recall?.text ?? '—'} tone={recall ? deltaTone(recall.diff, 'higher') : 'gray'}
              sub={`${fmtRatio(cand.violation_recall)} vs ${fmtRatio(base.violation_recall)}`} />
          </div>
        )}
      </div>
    </section>
  )
}

function Headline({ label, value, sub, tone }: { label: string; value: string; sub: string; tone: Tone }) {
  const color = tone === 'green' ? 'text-emerald-700' : tone === 'red' ? 'text-rose-700' : 'text-slate-700'
  return (
    <div className="rounded-lg bg-white/80 p-3 ring-1 ring-black/5">
      <p className="text-xs text-slate-500">{label}</p>
      <p className={cx('text-2xl font-semibold tabular-nums', color)}>{value}</p>
      <p className="text-xs tabular-nums text-slate-500">{sub}</p>
    </div>
  )
}

function GateChecks({ checks }: { checks: GateCheck[] }) {
  return (
    <Card title="Gate checks" subtitle="Thresholds come from the organization's quality gate settings.">
      <div className="-mx-4 overflow-x-auto sm:-mx-5">
        <table className="min-w-full text-sm">
          <thead>
            <tr className="border-b border-slate-100 text-left text-xs uppercase tracking-wide text-slate-500">
              <th className="px-4 py-2 font-medium sm:pl-5">Metric</th>
              <th className="px-4 py-2 text-right font-medium">Candidate</th>
              <th className="px-4 py-2 text-right font-medium">Needs</th>
              <th className="px-4 py-2 font-medium"><span className="sr-only">Result</span></th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {checks.map((c) => (
              <tr key={c.metric} className={cx(!c.passed && 'bg-rose-50/60')}>
                <td className="px-4 py-2 font-medium text-slate-800 sm:pl-5">{GATE_LABELS[c.metric] ?? titleCase(c.metric)}</td>
                <td className="px-4 py-2 text-right tabular-nums">{fmtGateValue(c)}</td>
                <td className="whitespace-nowrap px-4 py-2 text-right tabular-nums text-slate-500">
                  {c.op === '>=' ? '≥' : '≤'} {fmtGateValue({ ...c, value: c.threshold })}
                </td>
                <td className="px-4 py-2">
                  {c.passed
                    ? <Check className="size-4 text-emerald-600" aria-label="Passed" />
                    : <X className="size-4 text-rose-600" aria-label="Failed" />}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  )
}

function ConfusionMatrix({ title, m }: { title: string; m: RunMetrics }) {
  const { tp, fp, fn, tn } = m.confusion
  const cell = (n: number, label: string, tone: 'good' | 'warn' | 'bad') => (
    <div className={cx('rounded-lg p-2 text-center ring-1 ring-inset',
      tone === 'good' && 'bg-emerald-50 text-emerald-800 ring-emerald-200',
      tone === 'warn' && 'bg-amber-50 text-amber-800 ring-amber-200',
      tone === 'bad' && (n > 0 ? 'bg-rose-600 text-white ring-rose-600' : 'bg-rose-50 text-rose-800 ring-rose-200'))}>
      <p className="text-2xl font-semibold tabular-nums">{n}</p>
      <p className="text-[11px] leading-tight">{label}</p>
    </div>
  )
  return (
    <div className="min-w-0">
      <p className="mb-2 truncate text-xs font-semibold text-slate-700" title={title}>{title}</p>
      <div className="grid grid-cols-[auto_1fr_1fr] items-center gap-1.5 text-[11px] text-slate-500">
        <span />
        <span className="text-center">Actual violation</span>
        <span className="text-center">Actual compliant</span>
        <span className="pr-1 text-right">Predicted violation</span>
        {cell(tp, 'True positive', 'good')}
        {cell(fp, 'False alarm', 'warn')}
        <span className="pr-1 text-right">Predicted compliant</span>
        {cell(fn, 'Missed violation', 'bad')}
        {cell(tn, 'True negative', 'good')}
      </div>
    </div>
  )
}

function MetricsTable({ cand, base, className }: { cand: RunMetrics; base: RunMetrics | null; className?: string }) {
  return (
    <Card title="Candidate vs baseline" className={className}
      subtitle={`${cand.completed}/${cand.items} items evaluated · human agreement compared on ${cand.human_compared} reviewed conversations`}>
      <div className="-mx-4 overflow-x-auto sm:-mx-5">
        <table className="min-w-full text-sm">
          <thead>
            <tr className="border-b border-slate-100 text-left text-xs uppercase tracking-wide text-slate-500">
              <th className="px-4 py-2 font-medium sm:pl-5">Metric</th>
              <th className="px-4 py-2 text-right font-medium">Candidate</th>
              {base && <th className="px-4 py-2 text-right font-medium">Baseline</th>}
              {base && <th className="px-4 py-2 text-right font-medium">Change</th>}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {METRICS.map((m) => {
              const c = m.value(cand)
              const b = base ? m.value(base) : null
              const d = delta(m.kind, c, b)
              return (
                <tr key={m.label}>
                  <td className="px-4 py-2 sm:pl-5">
                    <span className="font-medium text-slate-800">{m.label}</span>
                    {m.hint && <span className="block text-xs text-slate-400">{m.hint}</span>}
                  </td>
                  <td className="px-4 py-2 text-right font-medium tabular-nums text-slate-900">{FORMAT[m.kind](c)}</td>
                  {base && <td className="px-4 py-2 text-right tabular-nums text-slate-600">{FORMAT[m.kind](b)}</td>}
                  {base && (
                    <td className="px-4 py-2 text-right">
                      {d ? <Badge tone={deltaTone(d.diff, m.better)} className="tabular-nums">{d.text}</Badge> : <span className="text-slate-400">—</span>}
                    </td>
                  )}
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <p className="mt-3 text-xs text-slate-500">Green is better for the candidate. For MAE, cost, latency and tokens lower is better.</p>
    </Card>
  )
}

function MetricsChart({ cand, base, className }: { cand: RunMetrics; base: RunMetrics | null; className?: string }) {
  const pct = (n: number | null | undefined) => (n == null ? null : Math.round(n * 100))
  const data = [
    { metric: 'Recall', candidate: pct(cand.violation_recall), baseline: pct(base?.violation_recall) },
    { metric: 'Precision', candidate: pct(cand.violation_precision), baseline: pct(base?.violation_precision) },
    { metric: 'F1', candidate: pct(cand.f1), baseline: pct(base?.f1) },
    { metric: 'Accuracy', candidate: pct(cand.accuracy), baseline: pct(base?.accuracy) },
    { metric: 'Category', candidate: pct(cand.category_recall), baseline: pct(base?.category_recall) },
  ]
  return (
    <Card title="Detection quality" subtitle="Percent, higher is better" className={className}>
      <div className="h-72">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={data} margin={{ left: -20, right: 8, top: 8 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" vertical={false} />
            <XAxis dataKey="metric" tick={{ fontSize: 11, fill: '#64748b' }} interval={0} />
            <YAxis domain={[0, 100]} tick={{ fontSize: 11, fill: '#64748b' }} />
            <Tooltip formatter={(v) => `${v}%`} contentStyle={{ borderRadius: 8, fontSize: 12 }} />
            <Legend wrapperStyle={{ fontSize: 12 }} />
            <Bar dataKey="candidate" name="Candidate" fill="#6366f1" radius={[3, 3, 0, 0]} />
            {base && <Bar dataKey="baseline" name="Baseline" fill="#94a3b8" radius={[3, 3, 0, 0]} />}
          </BarChart>
        </ResponsiveContainer>
      </div>
    </Card>
  )
}

function Prediction({ row }: { row: Row | undefined }) {
  if (!row) return <span className="text-slate-400">—</span>
  if (row.predicted_violation == null) return <StatusBadge status={row.status} /> // evaluation failed or missing
  const badge = row.predicted_violation ? <Badge tone="red">Violation</Badge> : <Badge tone="green">Compliant</Badge>
  return (
    <span className="inline-flex items-center gap-1.5">
      {row.evaluation_id ? <Link to={`/evaluations/${row.evaluation_id}`} title={`Open evaluation #${row.evaluation_id}`}>{badge}</Link> : badge}
      {row.correct
        ? <Check className="size-4 text-emerald-600" aria-label="Correct" />
        : <X className="size-4 text-rose-600" aria-label="Wrong" />}
    </span>
  )
}

function ItemsTable({ cand, base }: { cand: RunMetrics; base: RunMetrics | null }) {
  const baseByItem = new Map((base?.rows ?? []).map((r) => [r.item_id, r]))
  // dangerous misses first; sort() is stable so the rest keep dataset order
  const rows = [...cand.rows].sort((a, b) => Number(isMiss(b)) - Number(isMiss(a)))
  const misses = rows.filter((r) => isMiss(r)).length
  const th = 'px-3 py-2 text-left text-xs font-medium uppercase tracking-wide text-slate-500 whitespace-nowrap'
  const td = 'px-3 py-2.5 align-middle'

  return (
    <Card title="Per-item results"
      subtitle={misses
        ? `${misses} violating conversation${misses === 1 ? ' was' : 's were'} marked compliant by the candidate (highlighted, listed first).`
        : 'The candidate did not miss any violation.'}>
      <div className="-mx-4 overflow-x-auto sm:-mx-5">
        <table className="min-w-full text-sm">
          <thead>
            <tr className="border-b border-slate-100">
              <th className={cx(th, 'sm:pl-5')}>Item</th>
              <th className={th}>Expected</th>
              <th className={th}>Candidate</th>
              <th className={cx(th, 'hidden md:table-cell')}>Baseline</th>
              <th className={cx(th, 'hidden text-right md:table-cell')}>Exp. score</th>
              <th className={cx(th, 'text-right')}>Cand. score</th>
              <th className={cx(th, 'hidden text-right md:table-cell')}>Base score</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {rows.map((r) => {
              const b = baseByItem.get(r.item_id)
              const miss = isMiss(r)
              return (
                <tr key={r.item_id} className={cx(miss && 'bg-rose-50')}>
                  <td className={cx(td, 'sm:pl-5', miss && 'border-l-4 border-rose-500')}>
                    <Link to={`/conversations/${r.conversation_id}`} className="font-medium text-slate-900 hover:text-brand-700 hover:underline">
                      {r.label ? titleCase(r.label) : `Item ${r.item_id}`}
                    </Link>
                    <span className="block text-xs text-slate-500">conversation #{r.conversation_id}</span>
                    {miss && <span className="mt-1 inline-flex items-center gap-1 text-xs font-medium text-rose-700"><AlertTriangle className="size-3" /> Missed violation</span>}
                  </td>
                  <td className={td}>{r.expected_compliant ? <Badge tone="green">Compliant</Badge> : <Badge tone="red">Violation</Badge>}</td>
                  <td className={td}><Prediction row={r} /></td>
                  <td className={cx(td, 'hidden md:table-cell')}><Prediction row={b} /></td>
                  <td className={cx(td, 'hidden text-right tabular-nums md:table-cell')}>{fmtScore(r.expected_score)}</td>
                  <td className={cx(td, 'text-right tabular-nums')}>
                    {fmtScore(r.predicted_score)}
                    {r.score_error != null && <span className="block text-xs text-slate-400">±{fmtScore(r.score_error)}</span>}
                  </td>
                  <td className={cx(td, 'hidden text-right tabular-nums md:table-cell')}>{fmtScore(b?.predicted_score)}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </Card>
  )
}
