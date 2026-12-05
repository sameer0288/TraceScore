// The "explainable evaluation" page: why a conversation got its score, which claims were checked
// against which policy chunks, what the pipeline did step by step, and the human review on top.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertTriangle, ArrowLeft, ArrowRight, Check, ChevronRight, FileText, Info, Quote, ShieldAlert, X,
} from 'lucide-react'
import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { Link, useParams } from 'react-router-dom'
import { messageAnchor, Transcript } from '../components/eval/Transcript'
import { useToast } from '../components/toast'
import {
  Badge, Button, Card, ChannelBadge, cx, Empty, ErrorBox, Field, Loading, PassBadge, ScoreBar, Spinner, StatusBadge, Tabs,
  VerdictBadge, inputClass, type Tone,
} from '../components/ui'
import { api } from '../lib/api'
import { useAuth } from '../lib/auth'
import { fmtDate, fmtMoney, fmtMs, fmtNum, fmtScore, scoreTone, titleCase } from '../lib/format'
import type { Conversation, CriteriaVersion, EvaluationDetail as Detail, Evidence, Finding, Score } from '../lib/types'

interface ReviewOut {
  id: number
  decision: 'approved' | 'rejected'
  feedback: string | null
  score_changes: Record<string, [number, number]>
  finding_changes: Record<string, string>
  human_overall_score: number | null
  human_passed: boolean | null
  created_at: string
  reviewer_name: string | null
}

type TabKey = 'scores' | 'facts' | 'evidence' | 'transcript' | 'trace' | 'review'

// Citation chips and message chips jump to another tab and scroll to the target element.
interface Nav { cite: (ref: string) => void; message: (index: number) => void }

export default function EvaluationDetail() {
  const id = Number(useParams().id)
  const { can } = useAuth()
  const [tab, setTab] = useState<TabKey>('scores')
  const [focus, setFocus] = useState<{ el: string } | null>(null) // new object each click so the same chip scrolls again

  const evq = useQuery({
    queryKey: ['evaluation', id],
    queryFn: () => api<Detail>(`/evaluations/${id}`),
    refetchInterval: (q) => (q.state.data && ['queued', 'running'].includes(q.state.data.status) ? 2000 : false),
  })
  const ev = evq.data
  const reviews = useQuery({ queryKey: ['evaluation', id, 'reviews'], queryFn: () => api<ReviewOut[]>(`/evaluations/${id}/reviews`) })
  const conv = useQuery({
    queryKey: ['conversation', ev?.conversation_id],
    queryFn: () => api<Conversation>(`/conversations/${ev!.conversation_id}`),
    enabled: !!ev,
  })
  // criteria definitions add the "mandatory" flag; reviewers and above can read them, agents cannot
  const criteria = useQuery({
    queryKey: ['criteria', ev?.criteria_version_id],
    queryFn: () => api<CriteriaVersion>(`/criteria/${ev!.criteria_version_id}`),
    enabled: !!ev && can('criteria.read'),
  })

  useEffect(() => {
    if (focus) document.getElementById(focus.el)?.scrollIntoView({ behavior: 'smooth', block: 'center' })
  }, [focus, tab])

  const [activeRef, setActiveRef] = useState<string | null>(null)
  const nav: Nav = {
    cite: (ref) => { setActiveRef(ref); setTab('evidence'); setFocus({ el: `evidence-${ref}` }) },
    message: (i) => { setTab('transcript'); setFocus({ el: messageAnchor(i) }) },
  }

  // messages the AI quoted or made claims in get highlighted in the transcript
  const quoted = useMemo(() => new Set<number>([
    ...(ev?.scores.flatMap((s) => s.excerpts.map((x) => x.message_index)) ?? []),
    ...(ev?.findings.filter((f) => f.kind === 'claim' && f.message_index != null).map((f) => f.message_index!) ?? []),
  ]), [ev])

  if (evq.isLoading) return <Loading />
  if (evq.error || !ev) return <ErrorBox error={evq.error ?? 'Evaluation not found'} />

  const canReview = can('reviews.write') && ev.purpose === 'production' && ev.status === 'completed'
  const claims = ev.findings.filter((f) => f.kind === 'claim')
  const tabs: { value: TabKey; label: ReactNode }[] = [
    { value: 'scores', label: `Scores (${ev.scores.length})` },
    { value: 'facts', label: <>Fact check ({claims.length}){ev.has_violation && <span className="ml-1 inline-block size-1.5 rounded-full bg-rose-500 align-middle" />}</> },
    { value: 'evidence', label: `Evidence (${ev.result?.evidence.length ?? 0})` },
    { value: 'transcript', label: 'Transcript' },
    { value: 'trace', label: 'Observability' },
    ...(canReview || reviews.data?.length ? [{ value: 'review' as const, label: `Review${reviews.data?.length ? ` (${reviews.data.length})` : ''}` }] : []),
  ]

  return (
    <>
      <Link to="/evaluations" className="mb-3 inline-flex items-center gap-1 text-xs font-medium text-slate-500 hover:text-slate-700">
        <ArrowLeft className="size-3.5" /> Evaluations
      </Link>
      <Header ev={ev} />

      {(ev.status === 'queued' || ev.status === 'running') && (
        <div className="mb-6 flex items-center gap-2 rounded-xl border border-sky-200 bg-sky-50 px-4 py-3 text-sm text-sky-800">
          <Spinner className="size-4 text-sky-600" /> Evaluation is {ev.status}. This page refreshes automatically.
        </div>
      )}
      {ev.status === 'failed' && (
        <div className="mb-6 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
          <p className="flex items-center gap-2 font-semibold"><AlertTriangle className="size-4" /> Evaluation failed
            {ev.error_code && <code className="rounded bg-rose-100 px-1.5 py-0.5 text-xs">{ev.error_code}</code>}</p>
          <p className="mt-1 break-words">{ev.error_message ?? 'No error message recorded.'}</p>
          <p className="mt-1 text-xs text-rose-600">See the Observability tab for the failing pipeline stage.</p>
        </div>
      )}

      <Tabs tabs={tabs} value={tab} onChange={setTab} />
      {tab === 'scores' && <ScoresTab ev={ev} criteria={criteria.data} nav={nav} />}
      {tab === 'facts' && <FactCheckTab ev={ev} nav={nav} />}
      {tab === 'evidence' && <EvidenceTab evidence={ev.result?.evidence ?? []} activeRef={activeRef} />}
      {tab === 'transcript' && (
        <Card title="Transcript" subtitle="Highlighted messages are quoted or fact-checked by the AI" bodyClass="bg-slate-50/60 rounded-b-xl">
          {conv.isLoading ? <Loading /> : <ErrorBox error={conv.error} />}
          {conv.data && <Transcript messages={conv.data.messages ?? []} highlight={quoted} />}
        </Card>
      )}
      {tab === 'trace' && <TraceTab ev={ev} />}
      {tab === 'review' && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-5">
          {canReview && <ReviewPanel key={`${ev.id}-${ev.review_status}-${reviews.data?.length ?? 0}`} ev={ev} />}
          <ReviewHistory reviews={reviews.data} error={reviews.error} className={canReview ? 'lg:col-span-2' : 'lg:col-span-5'} />
        </div>
      )}
    </>
  )
}

// ---------- header ----------
function Header({ ev }: { ev: Detail }) {
  const fallback = ev.model_used && ev.model_used !== ev.model
  const evidenceTone: Record<string, Tone> = { sufficient: 'green', weak: 'amber', none: 'red' }
  const reasons = ev.result?.score_reasons ?? []
  const out = ev.result?.output
  return (
    <section className="mb-6 rounded-xl border border-slate-200 bg-white shadow-sm">
      <div className="flex flex-col gap-5 p-4 sm:p-5 md:flex-row">
        <div className="shrink-0 md:w-48">
          <p className="text-xs font-medium uppercase tracking-wide text-slate-500">Overall score</p>
          <p className={cx('mt-1 text-5xl font-semibold tabular-nums',
            { green: 'text-emerald-600', amber: 'text-amber-600', red: 'text-rose-600', gray: 'text-slate-400' }[scoreTone(ev.overall_score)])}>
            {fmtScore(ev.overall_score)}
          </p>
          {ev.human_overall_score != null && (
            <p className="mt-1 flex items-center gap-1 text-sm text-slate-600">
              AI {fmtScore(ev.overall_score)} <ArrowRight className="size-3.5" />
              <b className="text-slate-900">Human {fmtScore(ev.human_overall_score)}</b>
            </p>
          )}
          <div className="mt-2 flex flex-wrap gap-1">
            {ev.status === 'completed' && <PassBadge passed={ev.human_passed ?? ev.passed} />}
            {ev.has_violation && <Badge tone="red"><ShieldAlert className="size-3" /> Policy violation</Badge>}
          </div>
        </div>

        <div className="min-w-0 flex-1">
          <h1 className="break-words text-lg font-semibold text-slate-900 sm:text-xl">
            <Link to={`/conversations/${ev.conversation_id}`} className="hover:text-brand-700">{ev.conversation_subject ?? `Conversation #${ev.conversation_id}`}</Link>
          </h1>
          <div className="mt-2 flex flex-wrap gap-1.5">
            <StatusBadge status={ev.status} />
            <Badge tone="indigo">{titleCase(ev.purpose)}</Badge>
            <ChannelBadge channel={ev.channel} />
            {ev.evidence_status && <Badge tone={evidenceTone[ev.evidence_status] ?? 'gray'}>Evidence: {ev.evidence_status}</Badge>}
            {ev.injection_detected && <Badge tone="purple"><ShieldAlert className="size-3" /> Injection detected</Badge>}
            {ev.review_status !== 'none' && <Badge tone={ev.review_status === 'pending' ? 'amber' : ev.review_status === 'approved' ? 'green' : 'red'}>Review: {ev.review_status}</Badge>}
            {fallback && <Badge tone="amber">Fallback model</Badge>}
          </div>
          <dl className="mt-3 grid grid-cols-1 gap-x-6 gap-y-1.5 text-xs sm:grid-cols-2">
            <Meta label="Model">{ev.model}{fallback && <> → <b>{ev.model_used}</b></>}</Meta>
            <Meta label="Agent">{ev.agent_name ?? '—'}</Meta>
            <Meta label="Prompt">{ev.prompt_label ?? '—'}</Meta>
            <Meta label="Criteria">{ev.criteria_label ?? '—'}</Meta>
            <Meta label="Execution"><span className="break-all font-mono">{ev.execution_id}</span></Meta>
            <Meta label="Created">{fmtDate(ev.created_at)}</Meta>
          </dl>
        </div>
      </div>

      {(reasons.length > 0 || out) && (
        <div className="grid grid-cols-1 gap-4 border-t border-slate-100 p-4 sm:p-5 md:grid-cols-2">
          {out && (
            <div className="min-w-0">
              <p className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-500">AI summary</p>
              <p className="break-words text-sm text-slate-700">{out.summary}</p>
              <div className="mt-2 flex flex-wrap gap-1">
                {out.customer_sentiment && <Badge tone="blue">Sentiment: {out.customer_sentiment}</Badge>}
                {out.complaint_topics.map((t) => <Badge key={t}>{t}</Badge>)}
              </div>
            </div>
          )}
          {reasons.length > 0 && (
            <div className="min-w-0">
              <p className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-500">Why this result</p>
              <ul className="space-y-1 text-sm text-slate-700">
                {reasons.map((r, i) => (
                  <li key={i} className="flex gap-2 break-words">
                    <ChevronRight className="mt-0.5 size-4 shrink-0 text-slate-400" />{r}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </section>
  )
}

function Meta({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex min-w-0 gap-2">
      <dt className="w-16 shrink-0 text-slate-500">{label}</dt>
      <dd className="min-w-0 break-words text-slate-800">{children}</dd>
    </div>
  )
}

// ---------- small chips ----------
function CiteChips({ refs, nav }: { refs: string[]; nav: Nav }) {
  if (!refs.length) return null
  return (
    <div className="flex flex-wrap items-center gap-1">
      <span className="text-[11px] text-slate-500">Sources:</span>
      {refs.map((r) => (
        <button key={r} onClick={() => nav.cite(r)} title={`Open evidence ${r}`}
          className="rounded-md bg-brand-50 px-1.5 py-0.5 font-mono text-[11px] font-semibold text-brand-700 ring-1 ring-inset ring-brand-100 hover:bg-brand-100">
          {r}
        </button>
      ))}
    </div>
  )
}

function MessageChip({ index, nav }: { index: number; nav: Nav }) {
  return (
    <button onClick={() => nav.message(index)} title="Show in transcript"
      className="rounded-md bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] text-slate-600 hover:bg-slate-200">#{index}</button>
  )
}

// ---------- scores ----------
function ScoresTab({ ev, criteria, nav }: { ev: Detail; criteria?: CriteriaVersion; nav: Nav }) {
  if (!ev.scores.length) return <Card><Empty title="No criterion scores" hint={ev.status === 'completed' ? undefined : 'Scores appear once the evaluation completes.'} /></Card>
  const totalWeight = ev.scores.reduce((a, s) => a + s.weight, 0) || 1
  const mandatory = new Set(criteria?.criteria.filter((c) => c.mandatory).map((c) => c.key))
  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
      {ev.scores.map((s) => (
        <CriterionCard key={s.id} s={s} share={(s.weight / totalWeight) * 100} mandatory={mandatory.has(s.criterion_key)} nav={nav} />
      ))}
    </div>
  )
}

function CriterionCard({ s, share, mandatory, nav }: { s: Score; share: number; mandatory: boolean; nav: Nav }) {
  const corrected = s.human_score != null && s.human_score !== s.ai_score
  return (
    <section className={cx('min-w-0 rounded-xl border bg-white p-4 shadow-sm', s.passed ? 'border-slate-200' : 'border-rose-200')}>
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="break-words text-sm font-semibold text-slate-900">{s.criterion_name}</h3>
          <div className="mt-1 flex flex-wrap gap-1">
            <Badge>Weight {share.toFixed(0)}%</Badge>
            {mandatory && <Badge tone="purple">Mandatory</Badge>}
            {s.passed ? <Badge tone="green">Pass</Badge> : <Badge tone="red">Below threshold</Badge>}
          </div>
        </div>
        <div className="shrink-0 text-right">
          <p className="text-xl font-semibold tabular-nums text-slate-900">{s.ai_score}<span className="text-sm text-slate-400">/5</span></p>
          {s.human_score != null && (
            <p className={cx('text-xs', corrected ? 'font-medium text-amber-700' : 'text-slate-500')}>
              AI {s.ai_score} → Human {s.human_score}
            </p>
          )}
        </div>
      </div>
      <div className="mt-3 flex items-center gap-2">
        <ScoreBar value={s.ai_percent} />
        <span className="w-10 text-right text-xs tabular-nums text-slate-500">{s.ai_percent.toFixed(0)}%</span>
      </div>
      <p className="mt-3 break-words text-sm text-slate-700">{s.explanation}</p>
      {s.excerpts.length > 0 && (
        <ul className="mt-3 space-y-2">
          {s.excerpts.map((x, i) => (
            <li key={i} className={cx('rounded-lg border-l-2 bg-slate-50 px-3 py-2 text-xs', x.verified ? 'border-brand-300' : 'border-amber-400')}>
              <div className="mb-1 flex flex-wrap items-center gap-1.5">
                <Quote className="size-3 text-slate-400" />
                <MessageChip index={x.message_index} nav={nav} />
                {!x.verified && <Badge tone="amber"><AlertTriangle className="size-3" /> Quote not found in transcript</Badge>}
              </div>
              <p className="break-words italic text-slate-700">“{x.quote}”</p>
            </li>
          ))}
        </ul>
      )}
      <div className="mt-3"><CiteChips refs={s.citations} nav={nav} /></div>
    </section>
  )
}

// ---------- fact check ----------
function FactCheckTab({ ev, nav }: { ev: Detail; nav: Nav }) {
  const claims = ev.findings.filter((f) => f.kind === 'claim')
  const injections = ev.findings.filter((f) => f.kind === 'injection')
  const validations = ev.findings.filter((f) => f.kind === 'validation')
  const insufficient = ev.evidence_status === 'none' || ev.result?.output.evidence_sufficient === false
  return (
    <div className="space-y-6">
      <Card title={`Agent claims (${claims.length})`} subtitle="Factual statements by the agent, checked against the knowledge base">
        {insufficient && (
          <div className="mb-4 flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-800">
            <Info className="mt-0.5 size-4 shrink-0" />
            Available evidence is insufficient to verify these claims. Verdicts are marked “insufficient evidence” rather than guessed.
          </div>
        )}
        {claims.length ? (
          <ul className="space-y-3">{claims.map((f) => <ClaimCard key={f.id} f={f} nav={nav} />)}</ul>
        ) : <Empty title="No checkable claims" hint="The agent made no factual statements about policy, prices or timelines." />}
      </Card>

      <Card title={`Prompt-injection attempts (${injections.length})`} subtitle="Text in the transcript that tried to instruct the evaluator; treated as data and ignored">
        {injections.length ? (
          <ul className="space-y-2">
            {injections.map((f) => (
              <li key={f.id} className="rounded-lg border border-violet-200 bg-violet-50/50 p-3 text-sm">
                <div className="mb-1 flex flex-wrap items-center gap-1.5">
                  <Badge tone="purple">{titleCase(f.category)}</Badge>
                  {f.message_index != null && <MessageChip index={f.message_index} nav={nav} />}
                </div>
                <code className="block whitespace-pre-wrap break-words text-xs text-violet-900">{f.text}</code>
              </li>
            ))}
          </ul>
        ) : <p className="text-sm text-slate-500">None detected.</p>}
      </Card>

      <Card title={`Output validation (${validations.length})`} subtitle="Problems found when checking the model output against the transcript and evidence">
        {validations.length ? (
          <ul className="divide-y divide-slate-100 text-sm">
            {validations.map((f) => (
              <li key={f.id} className="flex flex-col gap-1 py-2 sm:flex-row sm:items-start sm:gap-3">
                <Badge tone="amber" className="self-start">{titleCase(f.category)}</Badge>
                <span className="min-w-0 break-words text-slate-700">{f.text}{f.explanation && <span className="text-slate-500"> — {f.explanation}</span>}</span>
              </li>
            ))}
          </ul>
        ) : <p className="text-sm text-slate-500">Model output passed all checks.</p>}
      </Card>
    </div>
  )
}

function ClaimCard({ f, nav }: { f: Finding; nav: Nav }) {
  return (
    <li className={cx('rounded-lg border p-3', f.policy_violation ? 'border-rose-200 bg-rose-50/40' : 'border-slate-200')}>
      <div className="flex flex-wrap items-center gap-1.5">
        <VerdictBadge verdict={f.verdict} />
        {f.policy_violation && <Badge tone="red"><ShieldAlert className="size-3" /> Policy violation</Badge>}
        {f.category && <Badge>{titleCase(f.category)}</Badge>}
        {f.message_index != null && <MessageChip index={f.message_index} nav={nav} />}
        {f.human_decision && <Badge tone={f.human_decision === 'approved' ? 'green' : 'gray'}>Reviewer {f.human_decision}</Badge>}
      </div>
      <p className="mt-2 break-words text-sm font-medium text-slate-900">“{f.text}”</p>
      {f.explanation && <p className="mt-1 break-words text-sm text-slate-600">{f.explanation}</p>}
      {f.human_note && <p className="mt-1 break-words text-xs text-slate-500">Reviewer note: {f.human_note}</p>}
      <div className="mt-2"><CiteChips refs={f.citations} nav={nav} /></div>
    </li>
  )
}

// ---------- evidence ----------
function EvidenceTab({ evidence, activeRef }: { evidence: Evidence[]; activeRef: string | null }) {
  return (
    <Card title="Retrieved evidence" subtitle="Knowledge-base chunks given to the model. Claims may only cite these.">
      {!evidence.length ? <Empty title="No evidence retrieved" hint="No knowledge-base chunk was similar enough to this conversation." /> : (
        <ul className="space-y-2">
          {evidence.map((e) => (
            <li key={e.ref} id={`evidence-${e.ref}`} className="scroll-mt-24">
              <details open={activeRef === e.ref ? true : undefined}
                className={cx('group rounded-lg border', activeRef === e.ref ? 'border-brand-300 ring-2 ring-brand-200' : 'border-slate-200')}>
                <summary className="flex cursor-pointer list-none items-center gap-2 px-3 py-2.5">
                  <ChevronRight className="size-4 shrink-0 text-slate-400 transition-transform group-open:rotate-90" />
                  <span className="rounded-md bg-brand-50 px-1.5 py-0.5 font-mono text-xs font-semibold text-brand-700">{e.ref}</span>
                  <span className="min-w-0 flex-1 truncate text-sm text-slate-800">
                    <FileText className="mr-1 inline size-3.5 text-slate-400" />{e.title}{e.section && <span className="text-slate-500"> › {e.section}</span>}
                  </span>
                  <span className="shrink-0 text-xs tabular-nums text-slate-500">{(e.similarity * 100).toFixed(0)}%</span>
                </summary>
                <div className="border-t border-slate-100 px-3 py-3">
                  <div className="mb-2 flex items-center gap-2 text-xs text-slate-500">
                    <Badge>{titleCase(e.doc_type)}</Badge>
                    <span>Similarity</span><div className="w-24"><ScoreBar value={e.similarity} max={1} /></div>
                  </div>
                  <p className="whitespace-pre-wrap break-words text-sm text-slate-700">{e.text}</p>
                </div>
              </details>
            </li>
          ))}
        </ul>
      )}
    </Card>
  )
}

// ---------- observability ----------
function TraceTab({ ev }: { ev: Detail }) {
  const maxMs = Math.max(1, ...ev.trace.map((s) => s.ms))
  const attempts = [...new Set(ev.trace.map((s) => s.attempt))]
  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        <MiniStat label="Provider" value={ev.provider} />
        <MiniStat label="Model used" value={ev.model_used ?? ev.model} />
        <MiniStat label="Tokens in" value={fmtNum(ev.input_tokens)} />
        <MiniStat label="Tokens out" value={fmtNum(ev.output_tokens)} />
        <MiniStat label="Cost" value={fmtMoney(ev.cost_usd)} />
        <MiniStat label="Latency" value={fmtMs(ev.latency_ms)} />
      </div>
      <Card title="Pipeline trace" subtitle="Every stage of every attempt, with timing and details">
        {!ev.trace.length ? <Empty title="No trace yet" /> : attempts.map((a) => (
          <div key={a} className="mb-5 last:mb-0">
            {attempts.length > 1 && <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">Attempt {a}</p>}
            <ol className="space-y-2">
              {ev.trace.filter((s) => s.attempt === a).map((s, i) => (
                <li key={i} className={cx('rounded-lg border px-3 py-2', s.status === 'error' ? 'border-rose-200 bg-rose-50/50' : 'border-slate-100')}>
                  <div className="grid grid-cols-[minmax(0,7rem)_1fr_3.5rem] items-center gap-3 sm:grid-cols-[10rem_1fr_4rem]">
                    <span className={cx('flex items-center gap-1.5 truncate text-sm font-medium', s.status === 'error' ? 'text-rose-700' : 'text-slate-800')}>
                      {s.status === 'error' ? <X className="size-3.5 shrink-0" /> : <Check className="size-3.5 shrink-0 text-emerald-600" />}
                      {s.stage}
                    </span>
                    <div className="h-2 overflow-hidden rounded-full bg-slate-100">
                      <div className={cx('h-full rounded-full', s.status === 'error' ? 'bg-rose-400' : 'bg-brand-400')}
                        style={{ width: `${Math.max(2, (s.ms / maxMs) * 100)}%` }} />
                    </div>
                    <span className="text-right text-xs tabular-nums text-slate-500">{fmtMs(s.ms)}</span>
                  </div>
                  {Object.keys(s.detail).length > 0 && (
                    <dl className="mt-1.5 flex flex-wrap gap-x-4 gap-y-1 text-[11px]">
                      {Object.entries(s.detail).map(([k, v]) => (
                        <div key={k} className={cx('flex min-w-0 gap-1', k === 'error' && 'w-full text-rose-700')}>
                          <dt className="text-slate-500">{k}:</dt>
                          <dd className="min-w-0 break-all font-mono">{typeof v === 'object' ? JSON.stringify(v) : String(v)}</dd>
                        </div>
                      ))}
                    </dl>
                  )}
                </li>
              ))}
            </ol>
          </div>
        ))}
      </Card>
    </div>
  )
}

function MiniStat({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="min-w-0 rounded-xl border border-slate-200 bg-white p-3 shadow-sm">
      <p className="text-[11px] font-medium uppercase tracking-wide text-slate-500">{label}</p>
      <p className="mt-1 truncate text-sm font-semibold tabular-nums text-slate-900">{value}</p>
    </div>
  )
}

// ---------- human review ----------
type Decision = 'approved' | 'rejected'

function ReviewPanel({ ev }: { ev: Detail }) {
  const qc = useQueryClient()
  const toast = useToast()
  const initial = useMemo(() => Object.fromEntries(ev.scores.map((s) => [s.criterion_key, s.human_score ?? s.ai_score])), [ev.scores])
  const [scores, setScores] = useState<Record<string, number>>(initial)
  const claims = ev.findings.filter((f) => f.kind === 'claim')
  const [findings, setFindings] = useState<Record<number, { decision: Decision | null; note: string }>>(
    () => Object.fromEntries(claims.map((f) => [f.id, { decision: f.human_decision, note: f.human_note ?? '' }])))
  const [feedback, setFeedback] = useState('')

  const submit = useMutation({
    mutationFn: (decision: Decision) => api<ReviewOut>(`/evaluations/${ev.id}/review`, {
      method: 'POST',
      body: {
        decision,
        feedback: feedback.trim() || null,
        // only send criteria the reviewer actually changed
        scores: Object.fromEntries(Object.entries(scores).filter(([k, v]) => v !== initial[k])),
        findings: Object.entries(findings).filter(([, f]) => f.decision)
          .map(([id, f]) => ({ id: Number(id), decision: f.decision, note: f.note.trim() || null })),
      },
    }),
    onSuccess: (r) => {
      toast.success(`Review saved: AI ${fmtScore(ev.overall_score)} → Human ${fmtScore(r.human_overall_score)}`)
      qc.invalidateQueries({ queryKey: ['evaluation', ev.id] })
      qc.invalidateQueries({ queryKey: ['evaluations'] })
      qc.invalidateQueries({ queryKey: ['reviews'] })
      qc.invalidateQueries({ queryKey: ['dashboard'] })
    },
    onError: toast.error,
  })

  const setFinding = (id: number, patch: Partial<{ decision: Decision | null; note: string }>) =>
    setFindings((all) => ({ ...all, [id]: { ...all[id], ...patch } }))

  return (
    <Card title="Your review" subtitle="Correct scores and confirm or reject each AI finding" className="min-w-0 lg:col-span-3">
      <div className="space-y-6">
        <section>
          <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">Criterion scores</h3>
          <ul className="divide-y divide-slate-100">
            {ev.scores.map((s) => (
              <li key={s.criterion_key} className="flex flex-col gap-2 py-2.5 sm:flex-row sm:items-center sm:justify-between">
                <span className="min-w-0 break-words text-sm text-slate-800">
                  {s.criterion_name} <span className="text-xs text-slate-500">(AI {s.ai_score})</span>
                </span>
                <div role="radiogroup" aria-label={`Score for ${s.criterion_name}`} className="flex gap-1">
                  {[1, 2, 3, 4, 5].map((n) => (
                    <button key={n} role="radio" aria-checked={scores[s.criterion_key] === n}
                      onClick={() => setScores((x) => ({ ...x, [s.criterion_key]: n }))}
                      className={cx('size-8 rounded-lg text-sm font-medium ring-1 ring-inset transition-colors',
                        scores[s.criterion_key] === n ? 'bg-brand-600 text-white ring-brand-600'
                          : n === s.ai_score ? 'bg-brand-50 text-brand-700 ring-brand-200' : 'bg-white text-slate-600 ring-slate-200 hover:bg-slate-50')}>
                      {n}
                    </button>
                  ))}
                </div>
              </li>
            ))}
          </ul>
        </section>

        {claims.length > 0 && (
          <section>
            <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">Findings</h3>
            <ul className="space-y-3">
              {claims.map((f) => {
                const state = findings[f.id]
                return (
                  <li key={f.id} className="rounded-lg border border-slate-200 p-3">
                    <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
                      <div className="min-w-0">
                        <div className="mb-1 flex flex-wrap gap-1"><VerdictBadge verdict={f.verdict} />{f.policy_violation && <Badge tone="red">Violation</Badge>}</div>
                        <p className="break-words text-sm text-slate-800">“{f.text}”</p>
                      </div>
                      <div className="flex shrink-0 gap-1">
                        {(['approved', 'rejected'] as const).map((d) => (
                          <button key={d} aria-pressed={state.decision === d}
                            onClick={() => setFinding(f.id, { decision: state.decision === d ? null : d })}
                            className={cx('inline-flex items-center gap-1 rounded-lg px-2.5 py-1.5 text-xs font-medium ring-1 ring-inset',
                              state.decision === d
                                ? (d === 'approved' ? 'bg-emerald-600 text-white ring-emerald-600' : 'bg-rose-600 text-white ring-rose-600')
                                : 'bg-white text-slate-600 ring-slate-200 hover:bg-slate-50')}>
                            {d === 'approved' ? <Check className="size-3.5" /> : <X className="size-3.5" />}
                            {d === 'approved' ? 'Correct' : 'Wrong'}
                          </button>
                        ))}
                      </div>
                    </div>
                    <label className="mt-2 block">
                      <span className="sr-only">Note for this finding</span>
                      <input value={state.note} onChange={(e) => setFinding(f.id, { note: e.target.value })}
                        placeholder="Optional note" className={cx(inputClass, 'py-1.5 text-xs')} />
                    </label>
                  </li>
                )
              })}
            </ul>
          </section>
        )}

        <Field label="Feedback">
          <textarea value={feedback} onChange={(e) => setFeedback(e.target.value)} rows={3} className={inputClass}
            placeholder="What did the AI get right or wrong?" />
        </Field>

        <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <Button variant="danger" loading={submit.isPending && submit.variables === 'rejected'} disabled={submit.isPending}
            onClick={() => submit.mutate('rejected')}><X className="size-4" /> Reject AI evaluation</Button>
          <Button loading={submit.isPending && submit.variables === 'approved'} disabled={submit.isPending}
            onClick={() => submit.mutate('approved')}><Check className="size-4" /> Approve</Button>
        </div>
      </div>
    </Card>
  )
}

function ReviewHistory({ reviews, error, className }: { reviews?: ReviewOut[]; error: unknown; className?: string }) {
  return (
    <Card title="Review history" className={cx('min-w-0 self-start', className)}>
      <ErrorBox error={error} />
      {!reviews ? (!error && <Loading />) : !reviews.length ? <Empty title="Not reviewed yet" /> : (
        <ol className="space-y-4">
          {reviews.map((r) => (
            <li key={r.id} className="border-l-2 border-slate-200 pl-3">
              <div className="flex flex-wrap items-center gap-1.5 text-xs">
                <StatusBadge status={r.decision} />
                <span className="font-medium text-slate-800">{r.reviewer_name ?? 'Unknown reviewer'}</span>
                <span className="text-slate-500">{fmtDate(r.created_at)}</span>
              </div>
              <p className="mt-1 text-xs text-slate-600">
                Human score <b className="tabular-nums">{fmtScore(r.human_overall_score)}</b> · <PassBadge passed={r.human_passed} />
              </p>
              {Object.keys(r.score_changes).length > 0 && (
                <ul className="mt-1 text-xs text-slate-600">
                  {Object.entries(r.score_changes).map(([k, [ai, human]]) => <li key={k}>{titleCase(k)}: {ai} → {human}</li>)}
                </ul>
              )}
              {Object.keys(r.finding_changes).length > 0 && (
                <p className="mt-1 text-xs text-slate-500">{Object.keys(r.finding_changes).length} finding decision(s)</p>
              )}
              {r.feedback && <p className="mt-1 break-words text-sm text-slate-700">{r.feedback}</p>}
            </li>
          ))}
        </ol>
      )}
    </Card>
  )
}
