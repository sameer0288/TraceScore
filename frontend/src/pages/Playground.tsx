// Model comparison playground: one conversation, 2-4 configurations, results side by side.
// Runs are queued as normal evaluations (purpose=playground) and polled until all are done.
import { useMutation, useQuery } from '@tanstack/react-query'
import { AlertTriangle, ArrowRight, Play, Plus, X } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { ConversationPicker } from '../components/reliability/ConversationPicker'
import { useToast } from '../components/toast'
import {
  Badge, Button, Card, ErrorBox, Field, Loading, PageHeader, PassBadge, ScoreBadge, Select, Spinner, StatusBadge, VerdictBadge, cx,
  type Tone,
} from '../components/ui'
import { api } from '../lib/api'
import { fmtMoney, fmtMs, fmtNum, fmtScore } from '../lib/format'
import type { CriteriaVersion, EvalConfig, EvaluationDetail, ModelInfo, PromptVersion } from '../lib/types'

interface Slot { mode: 'saved' | 'adhoc'; configId: string; model: string; promptId: string; criteriaId: string }

interface Comparison {
  comparison_id: string
  conversation_id: number
  summary: {
    done: boolean
    verdicts_agree: boolean | null
    violations_agree: boolean | null
    score_spread: number | null
    cheapest_id: number | null
    fastest_id: number | null
  }
  criteria_table: { criterion: string; scores: (number | null)[] }[]
  runs: EvaluationDetail[]
}

const EMPTY: Slot = { mode: 'saved', configId: '', model: '', promptId: '', criteriaId: '' }
const letter = (i: number) => String.fromCharCode(65 + i) // run A, B, C, D
const RUN_GRID: Record<number, string> = { 1: '', 2: 'md:grid-cols-2', 3: 'md:grid-cols-2 xl:grid-cols-3', 4: 'md:grid-cols-2 xl:grid-cols-4' }

// Slot 1 = production config. Slot 2 = the prompt from ?prompt= (run ad-hoc with production's model and criteria),
// otherwise another saved config.
function defaultSlots(configs: EvalConfig[], promptId: string | null): Slot[] {
  const prod = configs.find((c) => c.status === 'production') ?? configs[0]
  const first: Slot = { ...EMPTY, configId: prod ? String(prod.id) : '' }
  if (promptId) {
    return [first, { mode: 'adhoc', configId: '', model: prod?.model ?? '', promptId, criteriaId: prod ? String(prod.criteria_version_id) : '' }]
  }
  const other = configs.find((c) => c.id !== prod?.id && c.status !== 'retired')
  return [first, { ...EMPTY, configId: other ? String(other.id) : '' }]
}

const slotReady = (s: Slot) => (s.mode === 'saved' ? !!s.configId : !!(s.model && s.promptId && s.criteriaId))

export default function Playground() {
  const [params] = useSearchParams()
  const toast = useToast()
  const configs = useQuery({ queryKey: ['configs'], queryFn: () => api<EvalConfig[]>('/configs') })
  const models = useQuery({ queryKey: ['models'], queryFn: () => api<ModelInfo[]>('/models'), staleTime: Infinity })
  const prompts = useQuery({ queryKey: ['prompts'], queryFn: () => api<PromptVersion[]>('/prompts') })
  const criteria = useQuery({ queryKey: ['criteria'], queryFn: () => api<CriteriaVersion[]>('/criteria') })

  const [conversationId, setConversationId] = useState<number | null>(() => Number(params.get('conversation')) || null)
  // null until the user edits a slot; until then the defaults are derived from the loaded configs
  const [edited, setEdited] = useState<Slot[] | null>(null)
  const slots = edited ?? (configs.data ? defaultSlots(configs.data, params.get('prompt')) : [EMPTY, EMPTY])
  const [comparisonId, setComparisonId] = useState<string | null>(null)

  const updateSlot = (i: number, p: Partial<Slot>) => setEdited(slots.map((s, j) => (j === i ? { ...s, ...p } : s)))

  const run = useMutation({
    mutationFn: () => api<{ comparison_id: string }>('/playground/run', {
      body: {
        conversation_id: conversationId,
        configs: slots.map((s) => (s.mode === 'saved'
          ? { config_id: Number(s.configId) }
          : { model: s.model, prompt_version_id: Number(s.promptId), criteria_version_id: Number(s.criteriaId) })),
      },
    }),
    onSuccess: (r) => setComparisonId(r.comparison_id),
    onError: (e) => toast.error(e),
  })

  const cmp = useQuery({
    queryKey: ['playground', comparisonId],
    queryFn: () => api<Comparison>(`/playground/${comparisonId}`),
    enabled: !!comparisonId,
    refetchInterval: (query) => (query.state.data?.summary.done ? false : 1500),
  })

  const loading = configs.isLoading || models.isLoading || prompts.isLoading || criteria.isLoading
  const loadError = configs.error ?? models.error ?? prompts.error ?? criteria.error
  const canRun = conversationId != null && slots.every(slotReady)

  return (
    <>
      <PageHeader title="Playground"
        subtitle="Run one conversation through several configurations and compare scores, verdicts, latency and cost. Playground runs never count in dashboards." />
      {loading && <Loading />}
      <ErrorBox error={loadError} />
      {!loading && !loadError && (
        <div className="space-y-6">
          <Card title="1. Conversation">
            <ConversationPicker value={conversationId} onChange={setConversationId} />
          </Card>

          <Card title="2. Configurations" subtitle="A saved configuration, or an ad-hoc mix of model, prompt and criteria (drafts allowed).">
            <div className="grid gap-4 md:grid-cols-2">
              {slots.map((s, i) => (
                <SlotEditor key={i} index={i} slot={s} onChange={(p) => updateSlot(i, p)}
                  onRemove={slots.length > 2 ? () => setEdited(slots.filter((_, j) => j !== i)) : undefined}
                  configs={configs.data ?? []} models={models.data ?? []} prompts={prompts.data ?? []} criteria={criteria.data ?? []} />
              ))}
            </div>
            <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
              <Button variant="secondary" size="sm" disabled={slots.length >= 4} onClick={() => setEdited([...slots, EMPTY])}>
                <Plus className="size-3.5" /> Add configuration
              </Button>
              <div className="flex items-center gap-3">
                {!canRun && <span className="text-xs text-slate-500">Pick a conversation and complete every slot.</span>}
                <Button disabled={!canRun} loading={run.isPending} onClick={() => run.mutate()}><Play className="size-4" /> Run comparison</Button>
              </div>
            </div>
          </Card>

          {comparisonId && (
            <Results cmp={cmp.data} error={cmp.error} configs={configs.data ?? []} models={models.data ?? []} />
          )}
        </div>
      )}
    </>
  )
}

function SlotEditor({ index, slot, onChange, onRemove, configs, models, prompts, criteria }: {
  index: number; slot: Slot; onChange: (p: Partial<Slot>) => void; onRemove?: () => void
  configs: EvalConfig[]; models: ModelInfo[]; prompts: PromptVersion[]; criteria: CriteriaVersion[]
}) {
  // drafts are allowed in the playground, so label anything that is not published
  const versionLabel = (v: { name: string; version: number; status: string }) =>
    `${v.name} v${v.version}${v.status === 'published' ? '' : ` (${v.status})`}`
  return (
    <div className="rounded-lg border border-slate-200 p-3">
      <div className="mb-3 flex items-center justify-between gap-2">
        <span className="text-sm font-semibold text-slate-900">Run {letter(index)}</span>
        <div className="flex items-center gap-1">
          <div className="inline-flex rounded-lg bg-slate-100 p-0.5 text-xs" role="group" aria-label={`Run ${letter(index)} source`}>
            {(['saved', 'adhoc'] as const).map((m) => (
              <button key={m} type="button" aria-pressed={slot.mode === m} onClick={() => onChange({ mode: m })}
                className={cx('rounded-md px-2.5 py-1 font-medium', slot.mode === m ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-500')}>
                {m === 'saved' ? 'Saved config' : 'Ad-hoc'}
              </button>
            ))}
          </div>
          {onRemove && (
            <button type="button" onClick={onRemove} aria-label={`Remove run ${letter(index)}`} className="rounded-md p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600">
              <X className="size-4" />
            </button>
          )}
        </div>
      </div>
      {slot.mode === 'saved' ? (
        <Field label="Configuration">
          <Select value={slot.configId} onChange={(v) => onChange({ configId: v })} placeholder="Choose…"
            options={configs.filter((c) => c.status !== 'retired').map((c) => ({ value: c.id, label: `${c.name}${c.status === 'production' ? ' (production)' : ''}` }))} />
        </Field>
      ) : (
        <div className="space-y-3">
          <Field label="Model">
            <Select value={slot.model} onChange={(v) => onChange({ model: v })} placeholder="Choose…"
              options={models.map((m) => ({ value: m.id, label: `${m.label}${m.simulated ? ' (simulated)' : ''}` }))} />
          </Field>
          <Field label="Prompt version">
            <Select value={slot.promptId} onChange={(v) => onChange({ promptId: v })} placeholder="Choose…"
              options={prompts.map((p) => ({ value: p.id, label: versionLabel(p) }))} />
          </Field>
          <Field label="Criteria version">
            <Select value={slot.criteriaId} onChange={(v) => onChange({ criteriaId: v })} placeholder="Choose…"
              options={criteria.map((c) => ({ value: c.id, label: versionLabel(c) }))} />
          </Field>
        </div>
      )}
    </div>
  )
}

function Results({ cmp, error, configs, models }: { cmp: Comparison | undefined; error: unknown; configs: EvalConfig[]; models: ModelInfo[] }) {
  if (error) return <ErrorBox error={error} />
  if (!cmp) return <Loading label="Queuing runs…" />
  const { summary, runs } = cmp
  const configName = (r: EvaluationDetail) => configs.find((c) => c.id === r.config_id)?.name ?? 'Ad-hoc'
  const modelLabel = (id: string | null) => models.find((m) => m.id === id)?.label ?? id ?? '—'
  const completed = runs.filter((r) => r.status === 'completed')

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-2">
        {!summary.done && <Badge tone="blue"><Spinner className="size-3" /> Running {runs.length - completed.length} of {runs.length}…</Badge>}
        {summary.verdicts_agree != null && <Chip ok={summary.verdicts_agree} yes="Pass/fail verdicts agree" no="Pass/fail verdicts differ" />}
        {summary.violations_agree != null && <Chip ok={summary.violations_agree} yes="Violation flags agree" no="Violation flags differ" />}
        {summary.score_spread != null && <Badge tone={summary.score_spread > 10 ? 'amber' : 'gray'}>Score spread {fmtScore(summary.score_spread)} pts</Badge>}
        {summary.cheapest_id != null && <Badge tone="green">Cheapest: run {letter(runs.findIndex((r) => r.id === summary.cheapest_id))}</Badge>}
        {summary.fastest_id != null && <Badge tone="blue">Fastest: run {letter(runs.findIndex((r) => r.id === summary.fastest_id))}</Badge>}
        <Link to={`/conversations/${cmp.conversation_id}`} className="ml-auto text-xs font-medium text-brand-600 hover:underline">View conversation →</Link>
      </div>

      <div className={cx('grid gap-4', RUN_GRID[runs.length])}>
        {runs.map((r, i) => (
          <RunCard key={r.id} run={r} title={`Run ${letter(i)} · ${configName(r)}`} modelLabel={modelLabel}
            cheapest={r.id === summary.cheapest_id} fastest={r.id === summary.fastest_id} />
        ))}
      </div>

      {cmp.criteria_table.length > 0 && <CriteriaComparison cmp={cmp} />}

      {completed.length > 1 && (
        <div className="grid gap-6 md:grid-cols-2">
          <MiniBarChart title="Cost per evaluation" data={runs.map((r, i) => ({ name: `Run ${letter(i)}`, value: r.cost_usd }))} format={fmtMoney} color="#6366f1" />
          <MiniBarChart title="Latency" data={runs.map((r, i) => ({ name: `Run ${letter(i)}`, value: r.latency_ms ?? 0 }))} format={fmtMs} color="#0ea5e9" />
        </div>
      )}
    </div>
  )
}

function Chip({ ok, yes, no }: { ok: boolean; yes: string; no: string }) {
  return <Badge tone={ok ? 'green' : 'red'}>{ok ? yes : no}</Badge>
}

function RunCard({ run, title, modelLabel, cheapest, fastest }: {
  run: EvaluationDetail; title: string; modelLabel: (id: string | null) => string; cheapest: boolean; fastest: boolean
}) {
  const claims = run.findings.filter((f) => f.kind === 'claim')
  const usedFallback = run.model_used && run.model_used !== run.model
  return (
    <Card className="min-w-0" title={title} subtitle={`${modelLabel(run.model)} · ${run.prompt_label} · ${run.criteria_label}`}
      actions={<StatusBadge status={run.status} />}>
      {(run.status === 'queued' || run.status === 'running') && (
        <div className="flex items-center gap-2 py-6 text-sm text-slate-500"><Spinner /> Evaluating…</div>
      )}
      {run.status === 'failed' && <ErrorBox error={`${run.error_code ?? 'error'}: ${run.error_message ?? 'evaluation failed'}`} />}
      {run.status === 'completed' && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-3xl font-semibold tabular-nums text-slate-900">{fmtScore(run.overall_score)}</span>
            <PassBadge passed={run.passed} />
            {run.has_violation
              ? <Badge tone="red"><AlertTriangle className="size-3" /> Violation</Badge>
              : <Badge tone="green">No violation</Badge>}
            {cheapest && <Badge tone="green">Cheapest</Badge>}
            {fastest && <Badge tone="blue">Fastest</Badge>}
          </div>
          <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-sm">
            <Stat label="Latency" value={fmtMs(run.latency_ms)} />
            <Stat label="Cost" value={fmtMoney(run.cost_usd)} />
            <Stat label="Tokens in / out" value={`${fmtNum(run.input_tokens)} / ${fmtNum(run.output_tokens)}`} />
            <Stat label="Model used" value={<>{modelLabel(run.model_used)}{usedFallback && <Badge tone="amber" className="ml-1">Fallback</Badge>}</>} />
          </dl>
          <div>
            <h4 className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-slate-500">Policy claims ({claims.length})</h4>
            {claims.length ? (
              <ul className="space-y-1.5">
                {claims.map((f) => (
                  <li key={f.id} className={cx('rounded-lg border px-2.5 py-2 text-xs', f.policy_violation ? 'border-rose-200 bg-rose-50/60' : 'border-slate-200')}>
                    <p className="break-words text-slate-700">{f.text}</p>
                    <div className="mt-1 flex flex-wrap gap-1">
                      <VerdictBadge verdict={f.verdict} />
                      {f.policy_violation && <Badge tone="red">{f.category ?? 'violation'}</Badge>}
                    </div>
                  </li>
                ))}
              </ul>
            ) : <p className="text-xs text-slate-500">No policy claims extracted.</p>}
          </div>
        </div>
      )}
      <Link to={`/evaluations/${run.id}`} className="mt-4 inline-flex items-center gap-1 text-xs font-medium text-brand-600 hover:underline">
        Open evaluation #{run.id} <ArrowRight className="size-3" />
      </Link>
    </Card>
  )
}

function Stat({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs text-slate-500">{label}</dt>
      <dd className="break-words font-medium tabular-nums text-slate-900">{value}</dd>
    </div>
  )
}

// One row per criterion, one column per run; rows where the runs disagree are highlighted.
function CriteriaComparison({ cmp }: { cmp: Comparison }) {
  const nameOf = (key: string) => cmp.runs.flatMap((r) => r.scores).find((s) => s.criterion_key === key)?.criterion_name ?? key
  const scoreTone = (s: number | null): Tone => (s == null ? 'gray' : s >= 4 ? 'green' : s === 3 ? 'amber' : 'red')
  return (
    <Card title="Criteria comparison" subtitle="Per-criterion scores (1–5). Highlighted rows are where the configurations disagree.">
      <div className="-mx-4 overflow-x-auto sm:-mx-5">
        <table className="min-w-full text-sm">
          <thead>
            <tr className="border-b border-slate-100">
              <th className="px-4 py-2 text-left text-xs font-medium uppercase tracking-wide text-slate-500 sm:pl-5">Criterion</th>
              {cmp.runs.map((r, i) => (
                <th key={r.id} className="px-4 py-2 text-center text-xs font-medium uppercase tracking-wide text-slate-500">Run {letter(i)}</th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {cmp.criteria_table.map((row) => {
              const differs = new Set(row.scores.filter((s) => s != null)).size > 1
              return (
                <tr key={row.criterion} className={cx(differs && 'bg-amber-50')}>
                  <td className="px-4 py-2 sm:pl-5">
                    <span className="font-medium text-slate-800">{nameOf(row.criterion)}</span>
                    {differs && <span className="ml-2 text-xs text-amber-700">differs</span>}
                  </td>
                  {row.scores.map((s, i) => (
                    <td key={i} className="px-4 py-2 text-center"><Badge tone={scoreTone(s)} className="tabular-nums">{s ?? '—'}</Badge></td>
                  ))}
                </tr>
              )
            })}
            <tr className="bg-slate-50 font-medium">
              <td className="px-4 py-2 sm:pl-5 text-slate-900">Overall</td>
              {cmp.runs.map((r) => (
                <td key={r.id} className="px-4 py-2 text-center"><ScoreBadge score={r.overall_score} /></td>
              ))}
            </tr>
          </tbody>
        </table>
      </div>
    </Card>
  )
}

function MiniBarChart({ title, data, format, color }: { title: string; data: { name: string; value: number }[]; format: (n: number) => string; color: string }) {
  return (
    <Card title={title}>
      <div className="h-52">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={data} margin={{ left: 0, right: 8, top: 8 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" vertical={false} />
            <XAxis dataKey="name" tick={{ fontSize: 11, fill: '#64748b' }} />
            <YAxis tickFormatter={format} width={64} tick={{ fontSize: 11, fill: '#64748b' }} />
            <Tooltip formatter={(v) => format(Number(v))} contentStyle={{ borderRadius: 8, fontSize: 12 }} />
            <Bar dataKey="value" name={title} fill={color} radius={[4, 4, 0, 0]} barSize={36} />
          </BarChart>
        </ResponsiveContainer>
      </div>
    </Card>
  )
}
